"""Ro'yxatni boshidan oxirigacha bajarish: bir nechta oyna, qayta urinish, to'xtash shartlari, jurnal."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from playwright.async_api import Error as PlaywrightError

from app.config import Settings
from app.journal import Journal
from app.oss import Fatal, Oss, OssError, Result, first_line

log = logging.getLogger(__name__)

PER_WINDOW = 5  # bundan kam raqam tegsa, yana bitta oyna ochib saytga kirishning foydasi yo'q


def spread(numbers: list[str], count: int) -> list[str]:
    """Ro'yxatning boshidan oxirigacha bir tekis olingan `count` ta raqam: boshidagilar o'xshash bo'lishi mumkin."""
    return numbers[::max(len(numbers) // count, 1)][:count]


@dataclass
class Batch:
    total: int
    save: bool
    id: str = field(default_factory=lambda: datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    results: list[Result] = field(default_factory=list)
    windows: int = 1  # nechta oyna ishlayapti
    stopped: str = ""  # bo'sh bo'lmasa — oxirigacha yetmagan, sababi
    problem: Fatal | None = None
    filter: str = ""  # saytda turgan «Фильтр» nomi
    report: Path | None = None
    missed: set[str] = field(default_factory=set)  # bir marta topilmagan, oxirida yana qidiriladiganlar
    _began: float = field(default_factory=time.monotonic)
    _ended: float | None = None

    @property
    def counts(self) -> Counter[str]:
        return Counter(r.status for r in self.results)

    @property
    def elapsed(self) -> float:
        return (self._ended or time.monotonic()) - self._began

    @property
    def left(self) -> float | None:
        done = len(self.results)
        return self.elapsed / done * (self.total - done) if done else None

    def finish(self) -> None:
        self._ended = time.monotonic()


Progress = Callable[[Batch], Awaitable[None]]
Ask = Callable[[str], Awaitable[Any]]


class Runner:
    def __init__(self, settings: Settings, journal: Journal, engine: Callable[..., Oss] = Oss) -> None:
        self._s = settings
        self._journal = journal
        self._engine = engine
        self._stop = asyncio.Event()
        self._reason = ""  # odam emas, botning o'zi to'xtatgan bo'lsa sababi
        self.batch: Batch | None = None  # hozir bajarilayotgani

    def stop(self) -> None:
        """Har oyna joriy raqamini tugatib to'xtaydi."""
        self._stop.set()

    async def run(
        self, numbers: list[str], *, save: bool, progress: Progress | None = None, ask: Ask | None = None,
        settings: Settings | None = None, dates: dict[str, set[str]] | None = None, trace: int = 0, enough: int = 0,
    ) -> Batch:
        """settings — shu ishning o'z logini (bo'lmasa umumiy sozlama), dates — ro'yxatdagi «Дата задания»lar,
        enough — shuncha vazifa yopilsa (sinovda: yopsa bo'ladigani topilsa) yetadi (0: ro'yxat oxirigacha)."""
        if self.batch:
            raise RuntimeError("oldingi ish hali tugamagan")
        self._stop.clear()
        self._reason = ""
        settings = settings or self._s
        batch = self.batch = Batch(total=len(numbers), save=save)
        # Aniq sondagi vazifa va qo'lda kirish bitta oynada
        count = min(settings.workers, len(numbers) // PER_WINDOW) if settings.has_login and not enough else 1
        log.info("%s boshlandi: %d ta raqam", "yopish" if save else "sinov", batch.total)
        first = self._engine(settings, trace=trace, ask=ask, dates=dates)
        hidden = settings.model_copy(update={"headless": True})
        others = [self._engine(hidden, trace=0, ask=None, dates=dates) for _ in range(count - 1)]
        try:
            await self._work(first, others, batch, deque(numbers), progress, enough)
            if self._stop.is_set() and len(batch.results) < batch.total:
                batch.stopped = self._reason or "to'xtatildi"
        except Fatal as e:
            batch.stopped, batch.problem = str(e), e
        finally:
            self.batch = None
            batch.finish()
        log.info("ish tugadi: %d/%d %s", len(batch.results), batch.total, batch.stopped)
        if batch.results:
            path = self._s.data_dir / "reports" / f"{batch.id}.xlsx"
            batch.report = self._journal.report(numbers, path, batch.id)
        return batch

    async def _work(
        self, first: Oss, others: list[Oss], batch: Batch, numbers: deque[str], progress: Progress | None, enough: int,
    ) -> None:
        """Oynalar bitta navbatdan oladi: raqam faqat bittasiga tushadi. Birortasidagi jiddiy xato hammasini to'xtatadi."""
        entered, door = asyncio.Event(), asyncio.Lock()

        async def window(oss: Oss) -> None:
            try:
                if oss is first:
                    await self._enter(oss)
                    batch.filter = oss.filter
                    entered.set()
                else:  # birinchisi kirgach, bittalab: xato parol bir marta sinaladi
                    await entered.wait()
                    async with door:
                        if self._stop.is_set() or not await self._join(oss):
                            return
                    batch.windows += 1
                await self._loop(oss, batch, numbers, progress, enough)
            except BaseException:
                self._stop.set()  # qolganlari joriy raqamini tugatib to'xtasin: saqlash yarmida uzilmaydi
                raise
            finally:
                entered.set()
                await oss.stop()

        ended = await asyncio.gather(*map(window, [first, *others]), return_exceptions=True)
        if problems := [e for e in ended if e]:
            raise min(problems, key=lambda e: isinstance(e, Fatal))  # kutilmagan xato muhimroq

    async def _enter(self, oss: Oss) -> None:
        await oss.start()
        try:
            await self._open(oss)
        except Fatal:
            raise
        except (OssError, PlaywrightError) as e:
            await self._dump(oss, "ochilmadi")
            raise self._fatal(oss, e) from e

    async def _join(self, oss: Oss) -> bool:
        """Qo'shimcha oyna. Ochilmasa, ish qolganlari bilan davom etadi."""
        try:
            await self._enter(oss)
        except Fatal as e:
            log.warning("qo'shimcha oyna ochilmadi: %s", e)
            return False
        return True

    async def _loop(
        self, oss: Oss, batch: Batch, numbers: deque[str], progress: Progress | None, enough: int,
    ) -> None:
        errors = 0
        while numbers and not self._stop.is_set():
            number = numbers.popleft()
            result = await self._one(oss, number, batch.save)
            if result.status == "not_found":
                if number not in batch.missed:  # band paytda sayt bor vazifani ham ko'rsatmay qoladi: oxirida yana qidiramiz
                    batch.missed.add(number)
                    numbers.append(number)
                    continue
                result.note = "ikki marta qidirildi"
            self._journal.add(batch.id, result)
            batch.results.append(result)
            log.info("%s %s %s %s", number, result.status, result.task_id, result.note)
            if progress:
                await progress(batch)
            if enough and batch.counts["closed" if batch.save else "trial"] >= enough:
                return
            errors = errors + 1 if result.status in ("error", "unconfirmed") else 0
            if errors >= self._s.max_errors_in_row:
                self._reason = f"ketma-ket {errors} ta xato"
                self._stop.set()

    async def _open(self, oss: Oss) -> None:
        """Saytni ochadi. Odam o'zi kirishini kutayotganda ham «To'xtatish» darhol ishlaydi."""
        opening, stop = asyncio.ensure_future(oss.open()), asyncio.ensure_future(self._stop.wait())
        await asyncio.wait((opening, stop), return_when=asyncio.FIRST_COMPLETED)
        stop.cancel()
        if not opening.done():
            opening.cancel()
            await asyncio.wait((opening,))
            raise Fatal("to'xtatildi")
        await opening

    @staticmethod
    def _fatal(oss: Oss, e: Exception) -> Fatal:
        return Fatal("brauzer oynasi yopilgan" if oss.closed else first_line(e))

    async def _one(self, oss: Oss, number: str, save: bool) -> Result:
        try:
            return await oss.process(number, save=save)
        except Fatal:
            raise
        except (OssError, PlaywrightError) as e:
            log.warning("%s: %s — sahifani yangilab qayta urinaman", number, first_line(e))
        # process() exception bersa, «Сохранить» bosilmagan: qayta urinish ikki marta saqlamaydi
        try:
            await self._open(oss)
            return await oss.process(number, save=save)
        except Fatal:
            raise
        except (OssError, PlaywrightError) as e:
            if oss.closed:
                raise self._fatal(oss, e) from e
            await self._dump(oss, f"xato-{number}")
            return Result(number, "error", note=first_line(e))

    async def _dump(self, oss: Oss, name: str) -> None:
        try:
            await oss.dump(name)
        except PlaywrightError as e:
            log.warning("ekran saqlanmadi: %s", first_line(e))
