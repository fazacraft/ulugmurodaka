"""Har bir raqam natijasi: qayta yuborilgan ro'yxatda yopilganlar takrorlanmaydi, keyin tekshirsa bo'ladi."""

from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook

from app.oss import Result

STATUS = {
    "closed": "yopildi",
    "trial": "yopsa bo'ladi",
    "already": "avvaldan yopilgan",
    "cancelled": "saytda bekor qilingan",
    "not_found": "topilmadi",
    "manual": "qo'lda ko'rish kerak",
    "unconfirmed": "tasdiqlanmadi, saytdan tekshiring",
    "error": "xato",
    "": "hali ko'rilmagan",
}
SETTLED = {"closed", "already", "cancelled"}  # bularda qiladigan ish qolmagan


class Journal:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS results (at TEXT, batch TEXT, number TEXT, status TEXT,"
            " task_id TEXT, executor TEXT, note TEXT)"
        )
        self._db.execute("CREATE INDEX IF NOT EXISTS results_number ON results (number, status)")

    def add(self, batch: str, r: Result) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO results VALUES (?, ?, ?, ?, ?, ?, ?)",
                (datetime.now().isoformat(" ", "seconds"), batch, r.number, r.status, r.task_id, r.executor, r.note),
            )

    def closed(self) -> set[str]:
        rows = self._db.execute("SELECT DISTINCT number FROM results WHERE status IN ('closed', 'already')")
        return {n for (n,) in rows}

    def results(self, batch: str = "") -> dict[str, sqlite3.Row]:
        """Har raqamning oxirgi natijasi. Bir marta yopilgani keyin nima chiqsa ham «yopildi» bo'lib qoladi."""
        rows = self._db.execute(
            "SELECT number, status, task_id, executor, note, at FROM results"
            f" WHERE {'batch = ?' if batch else 'status != ?'} ORDER BY status = 'closed', rowid", (batch or "trial",),
        )
        return {r["number"]: r for r in rows}

    def report(self, numbers: list[str], path: Path, batch: str = "") -> Path:
        """Excel hisobot, qatorlari `numbers` (yuborilgan ro'yxat) tartibida. `batch` berilsa, faqat shu ish natijasi."""
        found = self.results(batch)
        rows = [found.get(n) or {"number": n, "status": "", "task_id": "", "executor": "", "note": "", "at": ""}
                for n in numbers]
        book = Workbook()
        totals = book.active
        totals.title = "Umumiy"
        totals.append(["Natija", "Soni"])
        for status, count in Counter(r["status"] for r in rows).most_common():
            totals.append([STATUS[status], count])
        totals.append(["Jami", len(rows)])
        full, unsettled = book.create_sheet("Natija"), book.create_sheet("Hal qilinmagan")
        for sheet in (full, unsettled):
            sheet.append(["Внешний номер", "Natija", "Vazifa ID", "Ijrochi", "Izoh", "Biz yopgan vaqt"])
        for r in rows:
            line = [r["number"], STATUS[r["status"]], r["task_id"], r["executor"], r["note"],
                    r["at"] if r["status"] == "closed" else ""]
            full.append(line)
            if r["status"] not in SETTLED:
                unsettled.append(line)
        people = book.create_sheet("Ijrochilar")
        people.append(["Ijrochi", "Yopilgan vazifalar"])
        names = (name.strip() for r in rows if r["status"] == "closed" for name in r["executor"].split(","))
        for name, count in Counter(names).most_common():
            people.append([name, count])
        wide = (16, 32, 14, 40, 60, 20)
        for sheet, widths in ((totals, (34, 10)), (full, wide), (unsettled, wide), (people, (40, 20))):
            sheet.freeze_panes = "A2"
            for column, width in zip("ABCDEF", widths):
                sheet.column_dimensions[column].width = width
        full.auto_filter.ref = full.dimensions
        path.parent.mkdir(parents=True, exist_ok=True)
        book.save(path)
        return path
