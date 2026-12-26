"""Tashqi raqamlar ro'yxatini matn yoki fayldan (txt, csv, xlsx) o'qish."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Sequence
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException


class ParseError(Exception):
    pass


@dataclass
class Parsed:
    numbers: list[str] = field(default_factory=list)  # tartibi saqlangan, takrorsiz
    # raqam -> fayldagi «Дата задания»: saytda bir raqamda bir nechta vazifa bo'lsa, qaysi biri ekani shundan bilinadi
    dates: dict[str, set[str]] = field(default_factory=dict)
    duplicates: int = 0
    skipped: list[str] = field(default_factory=list)  # raqam olinmagan qatorlar

    def add(self, number: str, date: str = "") -> None:
        if date:
            self.dates.setdefault(number, set()).add(date)
        if number in self._seen:
            self.duplicates += 1
        else:
            self._seen.add(number)
            self.numbers.append(number)

    def __post_init__(self) -> None:
        self._seen: set[str] = set(self.numbers)


def when(value: object) -> str:
    """«21.12.2026 09:00:00» yoki Excel sanasi -> "21.12.2026 09:00"; sana bilan vaqt bo'lmasa bo'sh."""
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    found = re.search(r"(\d{2}\.\d{2}\.\d{4})\s+(\d{1,2}):(\d{2})", str(value))
    return f"{found[1]} {found[2]:0>2}:{found[3]}" if found else ""


def from_text(text: str, digits: int) -> Parsed:
    # L100000368 (liniya) yoki +998... (telefon) ichidagi raqamlar olinmaydi
    token = re.compile(rf"(?<![\w+]){'[0-9]' * digits}(?!\w)")
    out = Parsed()
    for line in filter(None, map(str.strip, text.splitlines())):
        found = token.findall(line)
        # So'z aralash qatorda bir nechta mos raqam bo'lsa (masalan telefon ham), taxmin qilmaymiz
        if not found or (len(found) > 1 and re.search(r"[^\W\d_]", line)):
            out.skipped.append(line)
            continue
        for number in found:
            out.add(number)
    return out


def from_file(name: str, data: bytes, digits: int) -> Parsed:
    ext = name.lower().rsplit(".", 1)[-1]
    if ext == "xlsx":
        try:
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except (BadZipFile, InvalidFileException, KeyError) as e:
            raise ParseError("Excel fayl ochilmadi, buzilgan bo'lishi mumkin.") from e
        # Excel ba'zan million bo'sh qator saqlaydi, ular xotiraga olinmaydi
        return _from_tables([
            (ws.title, [r for r in ws.iter_rows(values_only=True) if any(v is not None for v in r)])
            for ws in book.worksheets
        ], digits)
    if ext == "csv":
        text = _decode(data)
        delimiter = max(";,\t", key=text.count)
        return _from_tables([(name, list(csv.reader(io.StringIO(text), delimiter=delimiter)))], digits)
    if ext == "txt":
        return from_text(_decode(data), digits)
    raise ParseError("Bu turdagi faylni o'qiy olmayman. xlsx, csv yoki txt yuboring.")


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError("Fayl kodirovkasini aniqlab bo'lmadi, UTF-8 qilib saqlang.")


def _cell(value: object) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return "" if value is None else re.sub(r"\s", "", str(value))


def _from_tables(tables: list[tuple[str, list[Sequence[object]]]], digits: int) -> Parsed:
    out = Parsed()
    for title, rows in tables:
        cells = [[_cell(v) for v in row] for row in rows]
        column, start = _pick_column(title, cells, digits)
        if column is None:
            continue
        header = cells[start - 1] if start else []
        dated = next((j for j, value in enumerate(header) if "датазадания" in value.lower()), None)
        for row, raw in zip(cells[start:], rows[start:]):
            value = row[column] if column < len(row) else ""
            if re.fullmatch(rf"[0-9]{{{digits}}}", value):
                out.add(value, when(raw[dated]) if dated is not None and dated < len(raw) else "")
            elif value:
                out.skipped.append(value)
    return out


def _pick_column(title: str, cells: list[list[str]], digits: int) -> tuple[int | None, int]:
    """Qaysi ustun va qaysi qatordan. Sarlavha «внешн…» bo'lsa — o'sha; aks holda yagona mos ustun."""
    for i, row in enumerate(cells[:20]):
        for j, value in enumerate(row):
            if "внешн" in value.lower():
                return j, i + 1

    samples: dict[int, str] = {}
    for row in cells:
        for j, value in enumerate(row):
            if re.fullmatch(rf"[0-9]{{{digits}}}", value):
                samples.setdefault(j, value)
    if len(samples) > 1:
        listed = ", ".join(f"{get_column_letter(j + 1)} ({v})" for j, v in sorted(samples.items()))
        raise ParseError(
            f"«{title}»da {digits} xonali raqamlar bir nechta ustunda: {listed}. "
            "Kerakli ustun sarlavhasini «Внешний номер» deb yozing yoki faqat o'shani qoldiring."
        )
    if not samples:
        return None, 0
    column = next(iter(samples))
    # Sarlavha qatori "o'tkazib yuborilgan" bo'lib ko'rinmasin
    start = next(i for i, row in enumerate(cells) if column < len(row) and row[column] == samples[column])
    return column, start
