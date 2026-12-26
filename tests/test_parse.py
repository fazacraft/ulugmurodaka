import io
from datetime import datetime

import pytest
from openpyxl import Workbook

from app.parse import ParseError, from_file, from_text


def xlsx(*rows, **more) -> bytes:
    book = Workbook()
    for row in rows:
        book.active.append(row)
    for title, extra in more.items():
        sheet = book.create_sheet(title)
        for row in extra:
            sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_text_separators_order_and_duplicates():
    p = from_text("700002251\n700002252, 700002253;700002254 700002251\n\n1) 700002255", 9)
    assert p.numbers == ["700002251", "700002252", "700002253", "700002254", "700002255"]
    assert p.duplicates == 1 and p.skipped == []


def test_text_ignores_lines_phones_and_accounts():
    p = from_text("Линия L100000368\n+998900000024\nЛС 1921100000\nзаявка 700002251", 9)
    assert p.numbers == ["700002251"]
    assert p.skipped == ["Линия L100000368", "+998900000024", "ЛС 1921100000"]


def test_text_with_two_candidates_is_not_guessed():
    p = from_text("700002251 Aliyev 900000024", 9)
    assert p.numbers == [] and p.skipped == ["700002251 Aliyev 900000024"]


def test_xlsx_takes_column_by_header():
    data = xlsx(["Клиент", "Телефон", "Внешний номер"], ["A", 900000024, 700002251], ["B", "900000025", "700 002 252"],
                ["C", 900000026, 700002253.0], ["D", 900000027, "yo'q"], ["E", 1, None])
    p = from_file("Ro'yxat.XLSX", data, 9)
    assert p.numbers == ["700002251", "700002252", "700002253"] and p.skipped == ["yo'q"]


def test_xlsx_single_column_without_header_and_second_sheet():
    data = xlsx(["№", "raqam"], [1, 700002251], [2, 700002252], Boshqa=[["izoh"], [700002253]])
    p = from_file("a.xlsx", data, 9)
    assert p.numbers == ["700002251", "700002252", "700002253"] and p.skipped == []


def test_task_dates_come_with_the_numbers():
    data = xlsx(["Туман", "Внешний номер", "Дата задания", "Ресурс"], [None] * 4,
                ["A", 700002251, "21.12.2026 09:00:00", "Линия L100000301"],
                ["A", 700002252, datetime(2026, 10, 15, 9), None], ["A", 700002253, "keyin", None],
                ["B", 700002251, "15.10.2026 9:00", None])
    p = from_file("a.xlsx", data, 9)
    assert p.numbers == ["700002251", "700002252", "700002253"] and p.duplicates == 1
    assert p.dates == {"700002251": {"21.12.2026 09:00", "15.10.2026 09:00"}, "700002252": {"15.10.2026 09:00"}}


def test_xlsx_two_numeric_columns_refused():
    with pytest.raises(ParseError, match=r"A \(700002251\), B \(900000024\)"):
        from_file("a.xlsx", xlsx([700002251, 900000024]), 9)


def test_csv_cp1251_semicolon():
    data = "Телефон;Внешний номер\n900000024;700002251\n900000025;700002252\n".encode("cp1251")
    assert from_file("a.csv", data, 9).numbers == ["700002251", "700002252"]


@pytest.mark.parametrize("name,data", [("a.pdf", b"x"), ("royxat", b"700002251"), ("a.xlsx", b"not a zip")])
def test_unreadable_files(name, data):
    with pytest.raises(ParseError):
        from_file(name, data, 9)
