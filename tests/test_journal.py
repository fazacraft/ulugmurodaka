from __future__ import annotations

from openpyxl import load_workbook

from app.journal import Journal
from app.oss import Result

CLOSED, FOUND_LATER, MANUAL, BY_STAFF, NEW = (f"70000225{i}" for i in range(5))


def test_report_of_the_whole_list(tmp_path):
    """Ro'yxat bir necha marta yurgizilgan: har raqamda eng oxirgi hukm, lekin yopgani o'zgarmaydi."""
    journal = Journal(tmp_path / "j.db")
    for batch, result in [
        ("1", Result(CLOSED, "trial", "81", "Валиев А.")),
        ("2", Result(CLOSED, "closed", "81", "Алиев В., Валиев А.", "выполнено")),
        ("2", Result(FOUND_LATER, "not_found")), ("2", Result(BY_STAFF, "error", "84", note="uzildi")),
        ("2", Result("700009999", "closed", "89", "Алиев В.")),  # boshqa ro'yxatniki
        ("3", Result(CLOSED, "already", executor="Алиев В., Валиев А.")), ("3", Result(MANUAL, "manual", note="turi boshqa")),
        ("3", Result(FOUND_LATER, "closed", "82", "Алиев В.", "выполнено")), ("3", Result(BY_STAFF, "already", executor="Каримов С.")),
        ("4", Result(MANUAL, "trial", "83", "Алиев В.")),
    ]:
        journal.add(batch, result)

    book = load_workbook(journal.report([NEW, MANUAL, CLOSED, FOUND_LATER, BY_STAFF], tmp_path / "r.xlsx"))
    rows = [[c.value for c in row] for row in book["Natija"].iter_rows(min_row=2)]
    assert [(r[0], r[1]) for r in rows] == [
        (NEW, "hali ko'rilmagan"), (MANUAL, "qo'lda ko'rish kerak"), (CLOSED, "yopildi"), (FOUND_LATER, "yopildi"),
        (BY_STAFF, "avvaldan yopilgan")]
    assert [bool(r[5]) for r in rows] == [False, False, True, True, False]
    assert [row[0].value for row in book["Hal qilinmagan"].iter_rows(min_row=2)] == [NEW, MANUAL]
    assert dict(row for row in book["Umumiy"].iter_rows(min_row=2, values_only=True)) == {
        "yopildi": 2, "hali ko'rilmagan": 1, "qo'lda ko'rish kerak": 1, "avvaldan yopilgan": 1, "Jami": 5}
    assert dict(book["Ijrochilar"].iter_rows(min_row=2, values_only=True)) == {"Алиев В.": 2, "Валиев А.": 1}

    one = load_workbook(journal.report([MANUAL, FOUND_LATER, BY_STAFF], tmp_path / "b.xlsx", "2"))["Natija"]
    assert [row[1].value for row in one.iter_rows(min_row=2)] == ["hali ko'rilmagan", "topilmadi", "xato"]
