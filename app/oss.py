"""СТП (oss.uztelecom.uz) bilan brauzer orqali ishlash.

Sayt Blazor Server: ochiq HTTP API yo'q, hamma harakat WebSocket orqali ketadi, shuning uchun brauzer kerak.
Selektorlar jonli sahifadan olingan, haqiqiy yopishda sinalgan (2026-12-26).
Kutilgan narsa topilmasa kod taxmin qilmaydi: xato beradi va hech narsa saqlamaydi.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import shutil
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

from playwright.async_api import ElementHandle, Locator, Page, async_playwright
from playwright.async_api import Error as PlaywrightError

from app.config import Settings
from app.parse import when

NUMBER_LABEL = "№ внешний"
FILTER_LABEL = "Фильтр"
# Yopilgan vazifa sarlavhasining oxiri: "(выполнено 25.12.2026 12:05)" yoki "(отменено 24.12.2026 17:10)"
FINAL = re.compile(r"(?<!не )(выполнено|отменено) \d{2}\.\d{2}\.\d{4}[ \d:]*")
FINAL_STATUS = {"выполнено": "already", "отменено": "cancelled"}
COUNTER = re.compile(r"Заданий:\s*(\d+)")
DIALOG_TITLE = re.compile(r"Выполнение задания\s+(\d+)")
PICK_EXECUTOR = "Выберите исполнителя"
# Ba'zi vazifada uskuna qaytarilgani ham so'raladi: Settings.returned -> ro'yxatdagi javob
RESULT_LABEL = "Результат"
RETURNED = {"yes": "Выполнен демонтаж/ Возврат выполнен", "no": "Выполнен демонтаж/ Возврат не выполнен"}
# Yashil galochka tooltip'i bo'yicha qidiriladi. Aynan bittasi mos kelishi shart.
COMPLETE = "^(выполнить|завершить)"
LINE = re.compile(r"\bL\d{6,}\b")
# Tarmoq uzilsa sahifani qayta ochish oldidan kutish, soniya
RECONNECT_PAUSES = (0, 5, 20)
# Kirish oynasi paydo bo'lgach yana bir marta qayta chiziladi va shungacha yozilganini o'chiradi: yozishdan oldin
# shuncha soniya kutiladi. Sayt baribir «Не указан логин или пароль» desa, keyingisi bilan boshidan
LOGIN_PAUSES = (1, 3, 6)
HUMAN_WAIT = 300  # odam oynada o'zi kirishini kutish, soniya
SETTLE = 0.5  # sayt serverining javobi shu vaqtda yetib kelishi kerak, soniya

# dump() JSON'ida faqat shu matnlar ochiq qoladi, qolgani (abonent ismi, manzil...) x bilan yopiladi
UI_TEXT = [
    "Авторизация", "Язык", "Сервер", "Логин", "Пароль", "Запомнить", "Войти", "Ошибка", "Неверный логин",
    "Готов", "Задания", "Заявки", "Инциденты", "Клиенты", "WFM", "Фильтр", "Ресурсы", "Исполнители", "Легенда",
    "Основные", "№ задания", "Номер заявки", "№ внешний", "№ Л/С", "Активные", "Внешний", "Дата задания",
    "Тип задания", "Тип клиента", "Сервис", "Заданий:", "Данные", "Работы", "Комментари", "Процессы", "История",
    "Аудит", "Текущий фильтр", "Статус", "Атрибут", "Значение", "Наряд", "Абонент", "Выполнение задания", "Для выполнения необходимо",
    "Выберите исполнителя", "Сохранить", "Отмена",
]

# Tashqi raqami `number` bo'lgan qatorlar, ustunlar sarlavhasi bo'yicha: har xodimda ular boshqacha tartibda turadi.
# Tafsilot panelining ham o'z jadvali bor, unda «Внешний номер» ustuni yo'q.
ROWS_JS = r"""number => {
  const texts = e => [...e.querySelectorAll('*')].flatMap(x => [...x.childNodes])
    .filter(n => n.nodeType === 3).map(n => n.data.trim());
  return [...document.querySelectorAll('tr.datagrid-row')].flatMap((tr, index) => {
    const heads = [...tr.closest('table').querySelectorAll('th')].map(texts);
    const cell = label => {
      const c = tr.cells[heads.findIndex(h => h.includes(label))];
      return c ? c.title || c.textContent.trim() : '';
    };
    return cell('Внешний номер') === number
      ? [{index, date: cell('Дата задания'), kind: cell('Тип задания'), line: cell('Ресурс'), who: cell('Исполнители')}] : [];
  });
}"""

# Tafsilot paneli: sarlavhasi "<tur> от <sana> до <sana> (выполнено ...)", ichida "Атрибут" jadvali.
# Sarlavha bir nechta bo'lakdan iborat bo'lishi mumkin, shuning uchun butun qatori olinadi.
DETAILS_JS = r"""() => {
  const re = /от \d{2}\.\d{2}\.\d{4} [\d:]+ до \d{2}\.\d{2}\.\d{4}/, height = e => e.getBoundingClientRect().height;
  const head = [...document.querySelectorAll('body *')].find(e =>
    re.test(e.textContent) && ![...e.children].some(c => re.test(c.textContent)) && height(e));
  let line = head, panel = head;
  while (line && height(line.parentElement) < 45) line = line.parentElement;
  while (panel && !panel.innerText.includes('Атрибут')) panel = panel.parentElement;
  return panel ? {header: line.innerText.replace(/\s+/g, ' ').trim(), text: panel.innerText} : null;
}"""

# Lupa belgisida tooltip yo'q: u «Сохранить фильтр»ning chap yonidagi tugma
SEARCH_JS = r"""() => {
  const box = e => e.getBoundingClientRect();
  const buttons = [...document.querySelectorAll('button')].filter(e => box(e).width);
  const save = buttons.findIndex(e => e.title === 'Сохранить фильтр'), search = buttons[save - 1];
  if (!search || Math.abs(box(search).y - box(buttons[save]).y) > 5) return null;
  return box(buttons[save]).x - box(search).right < 20 ? search : null;
}"""

# Yangilash belgisining tooltip'i: "Обновлено в 10:23:17 (17.680)". Har qidiruv tugaganda almashadi
STAMP_JS = """() => document.querySelector('[title^="Обновлено"]')?.title || ''"""

ICON_JS = r"""pattern => {
  const re = new RegExp(pattern, 'i');
  const hits = [...document.querySelectorAll('[title], [aria-label], [alt]')].filter(e => {
    const r = e.getBoundingClientRect();
    return r.width > 0 && r.width <= 48 && r.height > 0 && r.height <= 48
      && ['title', 'aria-label', 'alt'].some(a => re.test((e.getAttribute(a) || '').trim()));
  });
  const outer = hits.filter(e => !hits.some(o => o !== e && o.contains(e)));
  return outer.length === 1 ? outer[0] : null;
}"""

DISABLED_JS = r"""e => !!e.closest('[disabled], [aria-disabled="true"]') || /disabled/i.test(e.getAttribute('class') || '')"""

# Ijrochilar ro'yxati virtual: sahifada faqat bir qismi turadi va surilganda elementlar boshqa odamga o'tadi.
# shown: katak surmasdan bosiladigan joyda. chosen: belgini sayt serveri qabul qilgan (`checked` xossasi
# brauzerda bosilgan zahoti yonadi, `checked` sinfi esa server javobidan keyin).
PEOPLE_JS = r"""boxes => boxes.map(b => {
  const r = b.getBoundingClientRect(), own = y => b.parentElement.contains(document.elementFromPoint(r.x + r.width / 2, y));
  // Bir pikseli kesilgan bo'lsa ham bosish ro'yxatni suradi, shunda sayt uni qayta chizib, bosilganini yo'qotishi mumkin
  const list = b.closest('.scrollcontainer')?.getBoundingClientRect(), whole = !list || r.top >= list.top && r.bottom <= list.bottom;
  return {name: ((b.labels && b.labels[0]) || b.parentElement).innerText.trim(), shown: whole && own(r.top + 1) && own(r.bottom - 1),
          chosen: b.classList.contains('checked')};
})"""

SCROLL_JS = r"""(box, part) => {
  const list = box.closest('.scrollcontainer');
  if (list) list.scrollTop = part * (list.scrollHeight - list.clientHeight);
}"""

# Oynada ijrochi va izohdan boshqa to'ldiriladigan maydonlarning sarlavhalari. `label` da `answer` turgan bo'lsa hisobmas
FIELDS_JS = r"""(fields, [label, answer]) => fields.flatMap(e => {
  const found = document.evaluate('preceding::label[1]', e, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
  const name = found.singleNodeValue?.textContent.trim() || 'sarlavhasiz';
  return answer && name === label && e.value.trim() === answer ? [] : [name];
})"""

DUMP_JS = r"""known => {
  const mask = s => known.some(k => s.includes(k)) ? s : s.replace(/[\p{L}\d]/gu, 'x');
  return [...document.querySelectorAll('body *')].flatMap(e => {
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height) return [];
    const o = {tag: e.tagName.toLowerCase(), box: [r.x, r.y, r.width, r.height].map(Math.round)};
    for (const a of ['id', 'class', 'type', 'role', 'disabled']) if (e.hasAttribute(a)) o[a] = e.getAttribute(a);
    const icon = r.width <= 60 && r.height <= 60;
    for (const a of ['title', 'aria-label', 'alt', 'placeholder'])
      if (e.getAttribute(a)) o[a] = icon ? e.getAttribute(a) : mask(e.getAttribute(a));
    if (icon && e.getAttribute('style')) o.style = e.getAttribute('style').slice(0, 160);
    const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.data.trim()).filter(Boolean).join(' ');
    if (own) o.text = mask(own);
    return [o];
  });
}"""


class OssError(Exception):
    """Shu raqamda xato. «Сохранить» hali bosilmagan, qayta urinsa bo'ladi."""


class Fatal(OssError):
    """Davom etishning ma'nosi yo'q: sayt yopiq, login noto'g'ri, brauzer yopilgan."""


class BadLogin(Fatal):
    """Sayt login yoki parolni qabul qilmadi."""


class NeedsHuman(Exception):
    """Sayt ishlayapti, lekin bu vazifani bot o'zi hal qilmasligi kerak."""


@dataclass
class Result:
    number: str
    # closed | trial | already | cancelled | not_found | manual | unconfirmed | error
    status: str
    task_id: str = ""
    executor: str = ""
    note: str = ""


@dataclass
class Row:
    """Jadval qatori. Ustunlarni har xodim o'zicha sozlaydi: ko'rsatilmagani bo'sh qoladi."""

    index: int = field(compare=False)  # sahifadagi nechanchi qator
    date: str
    kind: str
    line: str
    who: str = field(compare=False)  # biriktirilgan ijrochilar

    def __post_init__(self) -> None:
        self.date = when(self.date)
        self.line = found.group() if (found := LINE.search(self.line)) else ""


async def until(check: Callable[[], Awaitable[Any]], timeout: float) -> Any:
    """`check` rost qiymat qaytarguncha kutadi; vaqt tugasa None."""
    end = time.monotonic() + timeout
    while True:
        value = await check()
        if value or time.monotonic() > end:
            return value or None
        await asyncio.sleep(0.1)


class Oss:
    def __init__(
        self, settings: Settings, rng: random.Random | None = None, trace: int = 0,
        ask: Callable[[str], Awaitable[Any]] | None = None, dates: dict[str, set[str]] | None = None,
    ) -> None:
        self._s = settings
        self._rng = rng or random.Random()
        self._trace = trace  # dastlabki nechta raqamning ekranlari saqlansin
        self._ask = ask  # odamdan yordam so'rash: Telegram yoki terminalga yozadi
        self._dates = dates or {}  # raqam -> ro'yxatdagi «Дата задания»
        self._timeout = settings.step_timeout
        self._pw = self._browser = None
        self.filter = ""  # saytda turgan «Фильтр» nomi; bot unga tegmaydi
        self._page: Page | None = None
        self._ready = False
        self._fatal: Fatal | None = None
        self._tasks: dict[str, str] = {}  # vazifa ID -> tashqi raqam

    # --- Brauzer va kirish ---

    async def start(self) -> None:
        if self._trace:  # rasmlarda abonent ma'lumoti bor: faqat oxirgi ishniki tursin
            shutil.rmtree(self._s.data_dir / "inspect", ignore_errors=True)
        self._pw = await async_playwright().start()
        try:
            self._browser = await self._pw.chromium.launch(  # Ctrl+C vazifaning o'rtasida Chrome'ni yopib qo'ymasin
                headless=self._s.headless, channel=self._s.browser_channel or None, handle_sigint=False,
            )
            # Har safar toza oyna: login har ishda boshqa, oldingi xodimning sessiyasi qolmasin
            context = await self._browser.new_context(locale="ru-RU", viewport={"width": 1600, "height": 950})
            context.set_default_timeout(self._timeout * 1000)
            self._page = await context.new_page()
        except PlaywrightError as e:
            raise Fatal(f"brauzer ochilmadi: {first_line(e)}") from e

    async def stop(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._pw:
            await self._pw.stop()

    @property
    def closed(self) -> bool:
        return self._page is None or self._page.is_closed()

    async def open(self) -> None:
        """Saytni (qayta) ochadi, kerak bo'lsa kiradi."""
        if self._fatal:
            raise self._fatal  # noto'g'ri parol bilan qayta-qayta urinib akkaunt bloklanmasin
        try:
            await self._open()
        except Fatal as e:
            self._fatal = e
            raise

    async def _open(self) -> None:
        self._ready = False
        field, enter = self._number_field, self._page.get_by_text("Войти", exact=True)
        for pause in LOGIN_PAUSES:
            await self._goto()
            self._check_host()
            if await self._first_visible(field, enter) is field:
                break
            await asyncio.sleep(pause)
            if await self._login(field, enter):
                break
        else:
            raise Fatal("sayt yozilgan login va parolni qabul qilib ulgurmadi, birozdan keyin qayta urining")
        # Boshlang'ich filtr qo'llanib bo'lsin: u kechikib kelsa, yozilgan raqamni o'chirib yuborishi mumkin
        await until(self._stamp, 5)
        self.filter = (await self._input_after(FILTER_LABEL).input_value()).strip()
        self._ready = True

    async def _goto(self) -> None:
        for pause in RECONNECT_PAUSES:
            await asyncio.sleep(pause)
            try:
                await self._page.goto(self._s.oss_url, wait_until="domcontentloaded")
                return
            except PlaywrightError as e:
                if self.closed:
                    raise Fatal("brauzer oynasi yopilgan") from e
                error = e
        raise Fatal(f"sayt ochilmadi: {first_line(error)}") from error

    async def _first_visible(self, *options: Locator) -> Locator:
        # locator.or_().first yaramaydi: DOM'da birinchi turgan yashirin elementni kutib qoladi
        async def check() -> Locator | None:
            for option in options:
                if await option.first.is_visible():
                    return option
            return None

        found = await until(check, self._timeout)
        if found is None:
            raise OssError("sahifa kutilgandek ochilmadi")
        return found

    def _check_host(self) -> None:
        expected, actual = urlparse(self._s.oss_url).hostname, urlparse(self._page.url).hostname
        if actual != expected:
            raise Fatal(
                f"sayt ochilmadi, {actual} ga o'tkazib yubordi. Bot turgan kompyuterni boshqa internetga ulab "
                "(masalan, telefon hotspot), qayta urining. Sayt manzili o'zgargan bo'lsa, yangisini yuboring"
            )

    async def _login(self, field: Locator, enter: Locator) -> bool:
        """False: yozilgani saytga yetib bormagan. Bu xato parol emas, qayta urinsa bo'ladi."""
        if not self._s.has_login:
            if self._s.headless:
                raise Fatal("OSS_LOGIN/OSS_PASSWORD bo'sh, HEADLESS=true bo'lsa qo'lda kirib bo'lmaydi")
            if self._ask:
                await self._ask("Bot turgan kompyuterdagi Chrome oynasida saytga o'zingiz kiring. "
                                f"{HUMAN_WAIT // 60} daqiqa kutaman.")
            try:
                await field.wait_for(timeout=HUMAN_WAIT * 1000)
            except PlaywrightError as e:
                raise Fatal("5 daqiqa ichida saytga kirilmadi") from e
            return True
        self._check_host()  # parol faqat o'z saytiga yoziladi
        await self._input_after("Логин").fill(self._s.oss_login)
        await self._input_after("Пароль").fill(self._s.oss_password.get_secret_value())
        await enter.click()
        failed = self._page.get_by_text("Ошибка", exact=True).filter(visible=True)
        if await self._first_visible(field, failed) is field:
            return True
        reason = failed.first.locator("xpath=following::textarea[1]")  # sababi yozuv emas, maydon qiymati
        said = " ".join((await until(reason.input_value, 2) or "sababi yozilmagan").split())
        if "Не указан логин" in said:
            return False
        if "Неверный логин" in said:
            raise BadLogin("login yoki parol noto'g'ri")
        raise Fatal(f"sayt kirgizmadi: {said[:150]}")

    def _input_after(self, label: str) -> Locator:
        return self._page.locator(f"xpath=(//*[normalize-space(text())='{label}'])[1]/following::input[1]")

    @property
    def _number_field(self) -> Locator:
        return self._input_after(NUMBER_LABEL)

    # --- Bitta raqam ---

    async def process(self, number: str, *, save: bool) -> Result:
        """save=False — hammasini qiladi, oxirida «Отмена» bosadi.

        «Сохранить» bosilguncha chiqqan xato exception bo'ladi (qayta urinish xavfsiz);
        bosilgandan keyin exception yo'q, doim Result qaytadi.
        """
        if not self._ready:
            await self.open()
        try:
            result = await self._process(number, save)
        except NeedsHuman as e:
            await self._snap("qolda")
            result = Result(number, "manual", note=str(e))
        except (OssError, PlaywrightError):
            self._ready = False  # sahifada ochiq oyna qolgan bo'lishi mumkin: keyingi urinish yangisidan boshlansin
            raise
        self._trace = max(self._trace - 1, 0)
        return result

    async def _process(self, number: str, save: bool) -> Result:
        selected = await self._select(number)
        if selected is None:
            return Result(number, "not_found")
        row, header = selected
        if final := FINAL.search(header):
            return Result(number, FINAL_STATUS[final[1]], executor=row.who, note=final[0])

        await (await self._complete_button()).click()
        title = self._page.get_by_text(DIALOG_TITLE).last
        await title.wait_for()
        await self._snap("oyna")
        dialog = title.locator("xpath=ancestor::*[.//*[normalize-space()='Сохранить']][1]")
        task_id = DIALOG_TITLE.search(await title.inner_text()).group(1)
        try:
            if self._tasks.setdefault(task_id, number) != number:
                raise OssError(f"oyna boshqa raqamniki ({self._tasks[task_id]}, vazifa {task_id})")
            executor, note = await self._fill(row, dialog)
            await self._snap("ijrochi")
        except (OssError, NeedsHuman):
            await self._cancel(dialog, title)
            raise
        if not save:
            await self._cancel(dialog, title)
            return Result(number, "trial", task_id, executor, note)
        return await self._save(row, dialog, title, Result(number, "closed", task_id, executor, note))

    async def _select(self, number: str) -> tuple[Row, str] | None:
        """Raqamning vazifasini topib ustiga bosadi: (qator, tafsilot panelining sarlavhasi). Vazifa bo'lmasa None."""
        if await self._number_field.input_value() == number:  # filtr o'zgarmasa lupa yonmaydi: sahifani yangilaymiz
            await self.open()
        old = await self._details()
        rows = await self._search(number)
        await self._snap("qidiruv")
        if not rows:
            return None
        row = self._choose(number, rows)
        await self._page.locator("tr.datagrid-row").nth(row.index).get_by_text(number, exact=True).first.click()

        async def loaded() -> dict[str, str] | None:
            # Oldingi vazifaning paneli hali almashmagan bo'lishi mumkin. Sana ko'p vazifada bir xil, liniya esa boshqa
            new = await self._details()
            if not new or row.date and row.date != when(new["header"]):
                return None
            if row.line:
                return new if row.line in LINE.findall(new["text"]) else None
            if old and new["text"] == old["text"]:
                return None
            await asyncio.sleep(1)  # liniyasi noma'lum: panel to'liq kelganini o'zgarmay turganidan bilamiz
            return new if await self._details() == new else None

        details = await until(loaded, self._timeout)
        await self._snap("tafsilot")
        if details is None:
            raise OssError("tafsilot paneli bu qatorga mos kelmadi")
        kind = re.split(r"\s*\bот \d", details["header"])[0]
        if reason := self._unfit(number, kind, when(details["header"])):
            raise NeedsHuman(reason)
        return row, details["header"]

    def _choose(self, number: str, rows: list[Row]) -> Row:
        """Raqamda bir nechta vazifa bo'lsa, ro'yxatdagisi: turi va sanasi mos yagona qator."""
        reasons = [self._unfit(number, r.kind, r.date) for r in rows]
        fit = [r for r, reason in zip(rows, reasons) if not reason]
        if len(fit) == 1:
            return fit[0]
        if len(rows) == 1:
            raise NeedsHuman(reasons[0])
        listed = "; ".join(f"{r.kind} {r.date}".strip() for r in fit or rows)
        raise NeedsHuman(f"bu raqamda {len(rows)} ta vazifa, mosi {len(fit)} ta: {listed}")

    def _unfit(self, number: str, kind: str, date: str) -> str:
        """Nega bu vazifa ro'yxatdagisi emas. Noma'lum qiymat (jadvalda yashirilgan ustun) to'siq bo'lmaydi."""
        if kind and self._s.task_type.lower() not in kind.lower():
            return f"turi boshqa: {kind}"
        listed = self._dates.get(number)
        if listed and date and date not in listed:
            return f"sanasi boshqa: saytda {date}, faylda {', '.join(sorted(listed))}"
        return ""

    async def _search(self, number: str) -> list[Row]:
        before = await self._stamp()
        entry = self._number_field
        await entry.fill(number)
        await entry.press("Tab")
        button = (await self._page.evaluate_handle(SEARCH_JS)).as_element()
        if button is None:
            raise OssError("qidiruv tugmasi (lupa) topilmadi")
        await button.click()  # filtr o'zgarmaguncha tugma o'chiq turadi, yonishini o'zi kutadi

        end, finished = time.monotonic() + self._timeout, None
        while time.monotonic() < end:
            total, rows = await self._total(), await self._rows(number)
            if total and len(rows) == total:  # hammasi o'qildi, begona qator yo'q
                return rows
            if await self._stamp() != before:  # qidiruv tugagan
                if not total and await self._stays_without(number):
                    return []
                finished = finished or time.monotonic()
                if total and time.monotonic() - finished > 1:  # guruhlar yopiq kelgan
                    await self._page.locator("button[title='Развернуть']").first.click()
                    finished = end
            await asyncio.sleep(0.1)
        if finished and total:
            raise OssError(f"saytda {total} ta vazifa chiqdi, jadvaldan {len(rows)} tasi o'qildi. "
                           "Jadvalda «Внешний номер» ustuni ko'rinib turishi kerak")
        raise OssError("qidiruv natijasi kelmadi")

    async def _complete_button(self) -> ElementHandle:
        async def enabled() -> ElementHandle | None:
            button = await self._icon(COMPLETE)
            return button if button and not await button.evaluate(DISABLED_JS) else None

        button = await until(enabled, 3)
        if button is None:
            if await self._icon(COMPLETE):
                raise NeedsHuman("«Выполнить» tugmasi o'chiq")
            raise OssError("«Выполнить» belgisi aniq topilmadi")
        return button

    async def _fill(self, row: Row, dialog: Locator) -> tuple[str, str]:
        """Oynani to'ldiradi: (ijrochi, hisobotga izoh)."""
        notes = []
        if await until(dialog.get_by_text(PICK_EXECUTOR, exact=True).is_visible, 3):
            executor = await self._pick_executor(dialog)
        else:  # ijrochisi oldindan biriktirilgan: sayt boshqasini tanlatmaydi, o'sha bilan yopiladi
            executor = row.who
            if not executor:
                raise NeedsHuman("oynada ijrochi tanlash yo'q")
            if self._skipped(executor):
                raise NeedsHuman(f"vazifaga {executor} biriktirilgan")
            notes.append("ijrochisi oldindan biriktirilgan")
        answer, label = RETURNED.get(self._s.returned), dialog.get_by_text(RESULT_LABEL, exact=True)
        if answer and await label.count():
            await self._choose_result(label, answer)
            notes.append(answer)
        # Javobi berilmagan maydonni faqat odam biladi, bo'sh qolsa sayt saqlamaydi
        fields = dialog.locator("input:not([type=checkbox]), select").filter(visible=True)
        if names := await fields.evaluate_all(FIELDS_JS, [RESULT_LABEL, answer]):
            raise NeedsHuman(f"oynada «{', '.join(names)}» ham so'ralyapti, buni odam tanlashi kerak")
        return executor, "; ".join(notes)

    async def _choose_result(self, label: Locator, answer: str) -> None:
        await label.locator("xpath=following::button[1]").click()
        await self._page.get_by_text(answer, exact=True).click()
        field = label.locator("xpath=following::input[1]")

        async def accepted() -> bool:
            return (await field.input_value()).strip() == answer

        if not await until(accepted, self._timeout):
            raise OssError("sayt «Результат» javobini qabul qilmadi")
        await asyncio.sleep(SETTLE)

    def _skipped(self, name: str) -> bool:
        return any(s in name.lower() for s in self._s.skipped_names)

    async def _pick_executor(self, dialog: Locator) -> str:
        boxes, toggle = dialog.locator("input[type=checkbox]"), dialog.get_by_text(PICK_EXECUTOR, exact=True)
        # Ro'yxat ochiq bo'lib, ismlar hali kelmagan bo'lishi mumkin: bosilsa yopilib qoladi
        opened = dialog.locator(".expanded").filter(has_text=PICK_EXECUTOR)
        if not (await boxes.first.is_visible() or await opened.count()):
            await toggle.click()
        await boxes.first.wait_for()
        # Ro'yxatning tasodifiy joyiga suramiz, keyin ko'rinib turganlardan tanlaymiz: bosish payti hech narsa siljimaydi
        await boxes.first.evaluate(SCROLL_JS, self._rng.random())
        people = await self._settled(boxes)
        fit = [i for i, p in enumerate(people) if p["shown"] and p["name"] and not self._skipped(p["name"])]
        if not fit:
            raise NeedsHuman("mos ijrochi yo'q")
        index = self._rng.choice(fit)
        name = people[index]["name"]
        await boxes.nth(index).check()

        async def accepted() -> bool:
            return [p["name"] for p in await boxes.evaluate_all(PEOPLE_JS) if p["chosen"]] == [name]

        if not await until(accepted, self._timeout):
            raise OssError(f"sayt ijrochini qabul qilmadi: {name}")
        return name

    async def _settled(self, boxes: Locator) -> list[dict[str, Any]]:
        """Ijrochilar ro'yxati, sayt uni yangilab bo'lgach (ketma-ket ikki o'qishda bir xil)."""
        people: list[dict[str, Any]] = []

        async def same() -> bool:
            nonlocal people
            before, people = people, await boxes.evaluate_all(PEOPLE_JS)
            if before == people and any(p["shown"] for p in people):
                return True
            await asyncio.sleep(SETTLE)
            return False

        if not await until(same, self._timeout):
            raise OssError("ijrochilar ro'yxati to'xtovsiz o'zgaryapti")
        return people

    async def _cancel(self, dialog: Locator, title: Locator) -> None:
        await dialog.get_by_text("Отмена", exact=True).click()
        await title.wait_for(state="hidden")

    async def _save(self, row: Row, dialog: Locator, title: Locator, done: Result) -> Result:
        async def completed() -> str | None:
            if await title.is_visible():  # oyna ochiq: sayt hali qabul qilmagan
                return None
            details = await self._details()
            if details and "выполнено" in FINAL.findall(details["header"]):
                return "выполнено"
            # Filtr faqat ochiq vazifalarni ko'rsatsa, yopilgani ro'yxatdan chiqib ketadi
            return "ro'yxatdan chiqdi" if await self._stays_without(done.number, row) else None

        def confirmed(seen: str) -> Result:
            return replace(done, note="; ".join(filter(None, [seen, done.note])))

        try:
            await dialog.get_by_text("Сохранить", exact=True).click()
            seen = await until(completed, self._timeout)
            await self._snap("saqlangach")
            if seen:
                return confirmed(seen)
        except PlaywrightError:
            pass
        # Tasdiq ko'rinmadi. Qayta saqlamaymiz: sahifani yangilab, vazifa holatini saytdan o'qiymiz.
        try:
            await self.open()
            selected = await self._select(done.number)
        except (OssError, NeedsHuman, PlaywrightError) as e:
            return replace(done, status="unconfirmed", note=first_line(e))
        if selected is None:
            return replace(done, status="unconfirmed", note="saqlashdan keyin vazifa ro'yxatda ko'rinmadi")
        if "выполнено" in FINAL.findall(selected[1]):
            return confirmed("выполнено")
        return replace(done, status="error", note="saqlash bosildi, lekin vazifa ochiq qoldi")

    # --- Sahifani o'qish ---

    async def _icon(self, pattern: str) -> ElementHandle | None:
        return (await self._page.evaluate_handle(ICON_JS, pattern)).as_element()

    async def _details(self) -> dict[str, str] | None:
        return await self._page.evaluate(DETAILS_JS)

    async def _stamp(self) -> str:
        return await self._page.evaluate(STAMP_JS)

    async def _total(self) -> int:
        return int(COUNTER.search(await self._page.get_by_text(COUNTER).first.inner_text()).group(1))

    async def _rows(self, number: str) -> list[Row]:
        return [Row(**r) for r in await self._page.evaluate(ROWS_JS, number)]

    async def _stays_without(self, number: str, row: Row | None = None) -> bool:
        """Ro'yxatda `row` (berilmasa — bironta ham vazifa) yo'q va jadval yangilanayotgan lahza emas."""
        ready = self._page.get_by_text("Готов", exact=True).first
        for pause in (self._s.empty_wait, 0):
            total, rows = await self._total(), await self._rows(number)
            if len(rows) != total or (row in rows if row else rows) or not await ready.is_visible():
                return False
            await asyncio.sleep(pause)
        return True

    # --- Tashxis ---

    async def _snap(self, name: str) -> None:
        if self._trace:
            await self.dump(name)

    async def dump(self, name: str) -> Path:
        """Ekran rasmi va elementlar ro'yxati: selektorlarni jonli saytga moslash uchun.

        Rasmda abonent ma'lumoti bor — faqat shu kompyuterda qolsin. JSON'da begona matnlar yopilgan.
        """
        folder = self._s.data_dir / "inspect"
        folder.mkdir(parents=True, exist_ok=True)
        base = folder / f"{time.strftime('%m%d-%H%M%S')}-{name}"
        await self._page.screenshot(path=f"{base}.png")
        items = await self._page.evaluate(DUMP_JS, UI_TEXT)
        path = Path(f"{base}.json")
        path.write_text("[\n" + ",\n".join(json.dumps(i, ensure_ascii=False) for i in items) + "\n]\n", "utf-8")
        return path


def first_line(error: BaseException) -> str:
    return (str(error).splitlines() or [type(error).__name__])[0][:200]
