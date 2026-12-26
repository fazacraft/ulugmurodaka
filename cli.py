"""Telegram'siz ishlatish.

    python cli.py run royxat.xlsx            sinov: uchta yopsa bo'ladigan vazifa topguncha yuradi, saqlamaydi
    python cli.py run royxat.xlsx --save     haqiqatan yopadi, avval yopilganlarini o'tkazib yuboradi
    python cli.py verify royxat.xlsx         biz yopganlardan 60 tasini saytdan qayta o'qib, jurnalga solishtiradi
    python cli.py report royxat.xlsx         butun ro'yxat bo'yicha Excel hisobot, saytga kirmaydi
    python cli.py inspect 700002251          bitta raqamda sinov, har qadamda ekran va elementlar data/inspect ga

Kirish: --login (parol alohida so'raladi) yoki OSS_LOGIN va OSS_PASSWORD. Ikkalasi ham bo'lmasa, ochilgan
oynada o'zingiz kirasiz. Ctrl+C joriy raqamni oxiriga yetkazib to'xtatadi.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import random
import signal
import sys
from datetime import date
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import SecretStr

from app.config import Settings
from app.journal import STATUS, Journal
from app.parse import Parsed, ParseError, from_file
from app.runner import Batch, Runner, spread


async def show(batch: Batch) -> None:
    r = batch.results[-1]
    print(f"{len(batch.results)}/{batch.total}  {r.number}  {STATUS[r.status]}  {r.executor}  {r.note}", flush=True)


async def ask(text: str) -> None:
    print(f"!!! {text}", flush=True)


async def run(args: argparse.Namespace, settings: Settings, journal: Journal, parsed: Parsed) -> None:
    closed = journal.closed()
    fresh = [n for n in parsed.numbers if n not in closed]
    print(f"{len(parsed.numbers)} ta raqam, takror {parsed.duplicates}, olinmagan qator {len(parsed.skipped)}, "
          f"avval yopilgan {len(parsed.numbers) - len(fresh)}, qolgani {len(fresh)}")
    if not fresh:
        return
    count = min(args.limit or len(fresh), len(fresh))
    if args.save and input(f"{count} tagacha vazifa saytda haqiqatan yopiladi. Davom etish uchun «ha» yozing: ") != "ha":
        sys.exit("Bekor qilindi.")
    runner = Runner(settings, journal)
    # Joriy raqam oxiriga yetkaziladi (add_signal_handler Windows'da yo'q)
    loop = asyncio.get_running_loop()
    signal.signal(signal.SIGINT, lambda *_: loop.call_soon_threadsafe(runner.stop))
    numbers = fresh if args.save else spread(fresh, settings.trial_limit)
    batch = await runner.run(
        numbers, save=args.save, progress=show, ask=ask, dates=parsed.dates, trace=1 if args.save else len(numbers),
        enough=args.limit or (0 if args.save else settings.trial_size),
    )
    print("\n" + "\n".join(f"{STATUS[s]}: {n}" for s, n in batch.counts.most_common()))
    print(f"{len(batch.results)} ta raqam ko'rildi, {batch.windows} ta oynada, {batch.elapsed:.0f} soniya")
    print(f"To'xtadi: {batch.stopped}" if batch.stopped else "Tugadi")


async def verify(args: argparse.Namespace, settings: Settings, journal: Journal, parsed: Parsed) -> None:
    results = journal.results()
    ours = {n: results[n]["executor"] for n in parsed.numbers if n in results and results[n]["status"] == "closed"}
    if not ours:
        sys.exit("Bu ro'yxatdan biz yopgani yo'q.")
    numbers = random.sample(sorted(ours), min(args.sample or len(ours), len(ours)))
    with TemporaryDirectory() as folder:  # qayta o'qilgani asosiy jurnal va hisobotlarga aralashmasin
        aside = settings.model_copy(update={"data_dir": Path(folder)})
        batch = await Runner(aside, Journal(Path(folder) / "journal.db")).run(numbers, save=False, dates=parsed.dates)
    wrong = [r for r in batch.results if (r.status, r.executor) != ("already", ours[r.number])]
    print(f"Biz yopgan {len(ours)} tadan {len(batch.results)} tasi saytdan qayta o'qildi: "
          f"{len(batch.results) - len(wrong)} tasi mos, {len(wrong)} tasi mos emas")
    for r in wrong:
        print(f"{r.number}: saytda «{STATUS[r.status]}», ijrochi «{r.executor}» {r.note}; jurnalda «{ours[r.number]}»")
    if batch.stopped:
        sys.exit(f"To'xtadi: {batch.stopped}")


def report(args: argparse.Namespace, settings: Settings, journal: Journal, parsed: Parsed) -> None:
    path = settings.data_dir / "reports" / f"{args.file.stem}-hisobot-{date.today()}.xlsx"
    journal.report(parsed.numbers, path)
    results = journal.results()
    statuses = [results[n]["status"] if n in results else "" for n in parsed.numbers]
    print("\n".join(f"{STATUS[s]}: {statuses.count(s)}" for s in STATUS if s in statuses))
    print(f"jami: {len(statuses)}\nHisobot: {path.resolve()}")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    access, listed, windows = (argparse.ArgumentParser(add_help=False) for _ in range(3))
    access.add_argument("--url", help="sayt manzili")
    access.add_argument("--login")
    listed.add_argument("file", type=Path, help="ro'yxat: xlsx, csv yoki txt")
    windows.add_argument("--workers", type=int, help="bir vaqtda nechta oyna ishlasin")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("inspect", parents=[access], help="bitta raqamda sinov")
    one.add_argument("number")
    job = commands.add_parser("run", parents=[access, listed, windows], help="sinov; --save bilan haqiqatan yopadi")
    job.add_argument("--save", action="store_true", help="haqiqatan yopish")
    job.add_argument("--limit", type=int, help="shuncha vazifa yopilgach (sinovda: yopsa bo'ladigani topilgach) to'xtash")
    job.add_argument("--returned", choices=("yes", "no"),
                     help="sayt «Результат» so'rasa: uskuna qaytarilganmi. Berilmasa bunday vazifalar qoldiriladi")
    check = commands.add_parser("verify", parents=[access, listed, windows], help="yopilganlarini saytdan tekshirish")
    check.add_argument("--sample", type=int, default=60, help="nechtasini (0: hammasini)")
    commands.add_parser("report", parents=[listed], help="butun ro'yxat bo'yicha Excel hisobot")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    names = {"url": "oss_url", "login": "oss_login", "workers": "workers", "returned": "returned"}
    given = {field: value for name, field in names.items() if (value := getattr(args, name, None))}
    if "oss_login" in given:
        given["oss_password"] = SecretStr(getpass("Parol: "))
    settings = Settings().model_copy(update=given)
    journal = Journal(settings.data_dir / "journal.db")
    if args.command == "inspect":
        batch = await Runner(settings, journal).run([args.number], save=False, progress=show, ask=ask, trace=1)
        print(batch.stopped or f"Tayyor: {settings.data_dir / 'inspect'}")
        return
    try:
        parsed = from_file(args.file.name, args.file.read_bytes(), settings.number_digits)
    except (OSError, ParseError) as e:
        sys.exit(str(e))
    if args.command == "report":
        report(args, settings, journal, parsed)
    else:
        await (run if args.command == "run" else verify)(args, settings, journal, parsed)


if __name__ == "__main__":
    asyncio.run(main())
