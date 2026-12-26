"""Telegram xabaridan saytdagi yopilgan vazifagacha: bot + haqiqiy Chrome + lokal nusxa."""

from __future__ import annotations

import asyncio
import io

import pytest
from aiogram.types import Document
from openpyxl import Workbook

from app.oss import Oss
from tests.mock_oss import LOGIN, PASSWORD, MockOss, Task
from tests.test_bot import Harness


def excel(tasks) -> bytes:
    book, buffer = Workbook(), io.BytesIO()
    book.active.append(["Клиент", "Телефон", "Внешний номер", "Дата задания"])
    for t in tasks:
        book.active.append(["TEST", 900000000 + int(t.number) % 1000, int(t.number), t.date])
    book.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize("password", [PASSWORD, "adashgan1"])
def test_from_forwarded_messages_to_closed_tasks(tmp_path, password):
    tasks = [Task(id=f"90001440{i}", number=f"70000220{i}", line=f"L10000030{i}") for i in range(5)]
    tasks[1].cancelled = "24.12.2026 17:10"
    other = Task(id="900099999", number=tasks[2].number, line=tasks[2].line, date="15.10.2026 09:00:00")

    async def scenario():
        async with MockOss([other, *tasks]) as mock:
            h = Harness(tmp_path, engine=Oss, oss_url=mock.url, headless=True, step_timeout=3, empty_wait=0.8)
            h.session.file = excel(tasks)
            await h.access(LOGIN, password)
            await h.say(document=Document(file_id="f", file_unique_id="u", file_name="shaxar.xlsx", file_size=9))
            if password != PASSWORD:
                await h.press(h.buttons()[0])
                await h.finish()
                assert mock.logins == [(LOGIN, password)] and "Parolni yuboring" in h.last
                await h.say(text=PASSWORD)
            trial, close, *_ = h.buttons()
            await h.press(trial)
            await h.finish()
            assert mock.calls == [] and "4 ta ko'rildi" in h.last  # uchtasini topguncha bittasi bekor qilingan chiqdi
            assert h.last.count("yopsa bo'ladi") == 4 and "отменено 24.12.2026 17:10" in h.last  # 3 ta + jami
            await h.press(close)
            await h.finish()
            return h, mock

    h, mock = asyncio.run(scenario())
    assert [c["id"] for c in mock.calls] == [t.id for t in tasks if not t.cancelled]
    assert "5 tadan 4 tasi yopildi" in h.last and "bekor qilingan: 1" in h.last
    assert password not in str(h.session.calls) and PASSWORD not in str(h.session.calls)
