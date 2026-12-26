"""Buyruqlar boshidan oxirigacha: Excel ro'yxat, haqiqiy Chrome, lokal nusxa, jurnal, hisobot."""

from __future__ import annotations

import asyncio
import os
import signal
import sys
from asyncio.subprocess import PIPE, STDOUT
from pathlib import Path

from openpyxl import load_workbook

from tests.mock_oss import LOGIN, PASSWORD, MockOss
from tests.test_full import excel
from tests.test_oss import number, task

CLI = Path(__file__).parents[1] / "cli.py"


async def start(mock: MockOss, tmp: Path, *args: str) -> asyncio.subprocess.Process:
    env = {"OSS_URL": mock.url, "OSS_LOGIN": LOGIN, "OSS_PASSWORD": PASSWORD, "HEADLESS": "true", "STEP_TIMEOUT": "4",
           "EMPTY_WAIT": "0.8", "PYTHONDONTWRITEBYTECODE": "1"}
    return await asyncio.create_subprocess_exec(  # alohida guruh: Ctrl+C testining signali pytest'ga tegmasin
        sys.executable, str(CLI), *args, cwd=tmp, env=os.environ | env, stdin=PIPE, stdout=PIPE, stderr=STDOUT,
        start_new_session=True)


async def cli(mock: MockOss, tmp: Path, *args: str, answer: str = "") -> str:
    process = await start(mock, tmp, *args)
    out, _ = await asyncio.wait_for(process.communicate(answer.encode()), 60)
    assert PASSWORD not in out.decode()
    return out.decode()


def closed(mock: MockOss) -> list[str]:
    return [mock.tasks[c["id"]].number for c in mock.calls]


def test_trial_refusal_and_first_two(tmp_path):
    tasks = [task(0, done="24.12.2026 23:10"), *(task(i) for i in range(1, 6))]
    (tmp_path / "royxat.xlsx").write_bytes(excel(tasks))

    async def scenario():
        async with MockOss(tasks) as mock:
            trial = await cli(mock, tmp_path, "run", "royxat.xlsx")
            assert "yopsa bo'ladi: 3" in trial and "Tugadi" in trial
            assert "Bekor qilindi" in await cli(mock, tmp_path, "run", "royxat.xlsx", "--save", answer="yo'q\n")
            assert mock.calls == []
            few = await cli(mock, tmp_path, "run", "royxat.xlsx", "--save", "--limit", "2", answer="ha\n")
            assert closed(mock) == [number(1), number(2)] and "yopildi: 2" in few

    asyncio.run(scenario())


def test_whole_list_then_check_and_report(tmp_path):
    tasks = [task(i, result=i == 3, who="Алиев Вали Каримович" if i == 4 else "") for i in range(9)]
    absent = task(20)
    (tmp_path / "royxat.xlsx").write_bytes(excel([*tasks, absent]))

    async def scenario():
        async with MockOss(tasks) as mock:
            done = await cli(mock, tmp_path, "run", "royxat.xlsx", "--save", "--returned", "no", answer="ha\n")
            assert sorted(closed(mock)) == [t.number for t in tasks] and len(mock.logins) == 2  # 10 ta raqamga 2 ta oyna
            assert "yopildi: 9" in done and "topilmadi: 1" in done and "2 ta oynada" in done
            again = await cli(mock, tmp_path, "run", "royxat.xlsx", "--save", "--limit", "1", answer="ha\n")
            assert len(mock.calls) == 9 and "avval yopilgan 9, qolgani 1" in again

            assert "9 tasi mos, 0 tasi mos emas" in await cli(mock, tmp_path, "verify", "royxat.xlsx")
            tasks[0].who, tasks[1].done = "Boshqa odam", ""  # keyin saytda kimdir o'zgartirgan
            wrong = await cli(mock, tmp_path, "verify", "royxat.xlsx", "--sample", "0")
            assert "7 tasi mos, 2 tasi mos emas" in wrong and number(0) in wrong and number(1) in wrong
            assert len(mock.calls) == 9
            return await cli(mock, tmp_path, "report", "royxat.xlsx")

    told = asyncio.run(scenario())
    assert "yopildi: 9" in told and "topilmadi: 1" in told  # tekshiruv jurnalga aralashmagan
    book = load_workbook(told.split("Hisobot: ")[1].strip())
    assert [row[0].value for row in book["Hal qilinmagan"].iter_rows(min_row=2)] == [absent.number]
    assert len(list((tmp_path / "data/reports").iterdir())) == 3  # ikki yurish va umumiysi


def test_ctrl_c_finishes_the_current_number(tmp_path):
    tasks = [task(i) for i in range(6)]
    (tmp_path / "royxat.xlsx").write_bytes(excel(tasks))

    async def scenario():
        async with MockOss(tasks) as mock:
            process = await start(mock, tmp_path, "run", "royxat.xlsx", "--save", "--workers", "1")
            process.stdin.write(b"ha\n")
            seen = ""
            while "yopildi" not in seen:
                seen += (await asyncio.wait_for(process.stdout.readline(), 30)).decode()
            await asyncio.sleep(1)  # keyingi raqamning o'rtasi
            os.killpg(process.pid, signal.SIGINT)  # terminaldagi Ctrl+C butun guruhga boradi
            seen += (await asyncio.wait_for(process.stdout.read(), 30)).decode()
            return seen, await process.wait(), mock

    seen, code, mock = asyncio.run(scenario())
    assert "To'xtadi: to'xtatildi" in seen and f"yopildi: {len(mock.calls)}" in seen and code == 0
    assert 1 <= len(mock.calls) < 6 and "tasdiqlanmadi" not in seen and "WARNING" not in seen
