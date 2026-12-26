"""Haqiqiy Chrome (headless) + lokal nusxa. Jonli saytga hech narsa yuborilmaydi."""

from __future__ import annotations

import asyncio
import json
import logging
import random
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app.config import Settings
from app.journal import Journal
from app.oss import BadLogin, Fatal, Oss, OssError
from app.runner import Batch, Runner
from tests.mock_oss import EXECUTORS, FILTER, LOGIN, PASSWORD, MockOss, Task

ONT = "Администраторы ШПД. Снятие регистрации ONT на OLT"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("app.oss.SETTLE", 0.35)  # nusxaning eng sekin javobidan uzunroq
    monkeypatch.setattr("app.oss.LOGIN_PAUSES", (0.5, 1.5))


def task(n: int, **kw) -> Task:
    return Task(id=f"9000144{n:02}", number=f"7000022{n:02}", line=f"L1000003{n:02}", **kw)


def twin(n: int, **kw) -> Task:
    """task(n) bilan bir raqamdagi boshqa vazifa."""
    return Task(id=f"9000999{n:02}", number=number(n), line=f"L1000003{n:02}", **kw)


def number(n: int) -> str:
    return f"7000022{n:02}"


def config(mock: MockOss, tmp: Path, **kw) -> Settings:
    base = dict(oss_url=mock.url, oss_login=LOGIN, oss_password=PASSWORD, headless=True, step_timeout=3,
                empty_wait=0.8, data_dir=tmp, workers=1)
    return Settings(_env_file=None, **(base | kw))


def run(tmp: Path, tasks: list[Task], numbers: list[str], *, save: bool, engine=Oss, options=None, skin="a",
        trace=0, ask=None, dates=None, enough=0, **mock_state) -> tuple[Batch, MockOss]:
    async def scenario():
        async with MockOss(tasks, skin=skin) as mock:
            for key, value in mock_state.items():
                setattr(mock, key, value)
            settings = config(mock, tmp, **(options or {}))
            runner = Runner(settings, Journal(tmp / "j.db"), engine)
            return await runner.run(numbers, save=save, trace=trace, ask=ask, dates=dates, enough=enough), mock

    return asyncio.run(scenario())


def statuses(batch: Batch) -> list[str]:
    return [r.status for r in batch.results]


@pytest.mark.parametrize("skin", ["a", "b"])
def test_closes_exactly_the_listed_tasks(tmp_path, caplog, skin):
    tasks = [task(i) for i in range(12)]
    numbers = [number(i) for i in range(10)]  # oxirgi ikkitasi ro'yxatda yo'q
    batch, mock = run(tmp_path, tasks, numbers, save=True, skin=skin,
                      engine=lambda *args, **kw: Oss(*args, rng=random.Random(1), **kw))

    assert statuses(batch) == ["closed"] * 10 and batch.stopped == "" and not caplog.records  # bir urinishda
    assert [c["id"] for c in mock.calls] == [t.id for t in tasks[:10]]  # tartib bilan, bir martadan, boshqa tugmasiz
    for call, result in zip(mock.calls, batch.results):
        assert call["action"] == "complete" and call["comment"] == ""
        assert call["executors"] == [result.executor]
        assert result.executor in EXECUTORS and "Инфосистемы" not in result.executor
    places = {EXECUTORS.index(r.executor) for r in batch.results}
    assert len(places) > 5 and max(places) > 14  # tasodifiy va faqat oyna ochilganda yuklangan qismidan emas

    sheet = load_workbook(batch.report)["Natija"]
    assert [row[0].value for row in sheet.iter_rows(min_row=2)] == numbers


def test_clicking_a_name_never_moves_the_list(tmp_path):
    """Katagi 1 pikselga kesilgan ism tanlansa, bosish ro'yxatni suradi, sayt uni qayta chizadi va bosilgani yo'qoladi."""
    cut = 204  # shu joyda birinchi katakdan 1 piksel ko'rinmaydi
    tops = []

    class Edge:
        def random(self):
            return cut / (len(EXECUTORS) * 25 - 200)  # qator 25 piksel, ro'yxatning ko'rinadigan qismi 200

        def choice(self, fit):
            return fit[0]

    class Watching(Oss):
        async def _pick_executor(self, dialog):
            name = await super()._pick_executor(dialog)
            tops.append(await dialog.locator(".scrollcontainer").evaluate("e => e.scrollTop"))
            return name

    batch, _ = run(tmp_path, [task(0)], [number(0)], save=True,
                   engine=lambda *args, **kw: Watching(*args, rng=Edge(), **kw))
    assert statuses(batch) == ["closed"] and tops == [cut]


@pytest.mark.parametrize("skin", ["a", "b"])
def test_trial_changes_nothing(tmp_path, skin):
    batch, mock = run(tmp_path, [task(0), task(1)], [number(0), number(1)], save=False, skin=skin)
    assert statuses(batch) == ["trial", "trial"] and batch.results[0].task_id == task(0).id
    assert mock.calls == [] and not any(t.done for t in mock.tasks.values())


@pytest.mark.parametrize("skin", ["a", "b"])
def test_tasks_that_must_be_left_alone(tmp_path, skin):
    tasks = [
        task(0), task(1, done="24.12.2026 23:10"), task(3), twin(3, date="15.10.2026 09:00:00"),
        task(4, kind="Линейный цех. Устранение повреждения"), task(5, executors=["Инфосистемы ТЕСТ"]),
        task(6, cancelled="24.12.2026 17:10"), task(7, kind=ONT), task(8),
    ]
    batch, mock = run(tmp_path, tasks, [number(i) for i in range(9)], save=True, skin=skin)
    results = sorted(batch.results, key=lambda r: r.number)
    assert [r.status for r in results] == [
        "closed", "already", "not_found", "manual", "manual", "manual", "cancelled", "manual", "closed"]
    notes = [r.note for r in results]
    assert "24.12.2026 23:10" in notes[1] and "2 ta vazifa" in notes[3] and "15.10.2026" in notes[3]
    assert "Устранение" in notes[4] and "mos ijrochi" in notes[5]
    assert notes[6] == "отменено 24.12.2026 17:10" and "ONT" in notes[7]
    assert [c["id"] for c in mock.calls] == [task(0).id, task(8).id]


@pytest.mark.parametrize("state", [{}, {"only_open": True}])
def test_the_task_meant_by_the_list_is_picked_among_others(tmp_path, state):
    october, december = "15.10.2026 09:00", "21.12.2026 09:00"
    tasks = [
        twin(0, kind=ONT, date="25.12.2026 15:09:59"), task(0),
        task(1), twin(1, date=f"{october}:00"),
        task(2), task(3, date=f"{october}:00"), twin(3, date="01.12.2026 09:00:00"),
    ]
    dates = {number(0): {december}, number(1): {october}, number(2): {october}, number(3): {december}}
    batch, mock = run(tmp_path, tasks, [number(i) for i in range(4)], save=True, dates=dates, **state)
    assert statuses(batch) == ["closed", "closed", "manual", "manual"]
    assert [c["id"] for c in mock.calls] == [task(0).id, twin(1).id]
    assert batch.results[2].note == f"sanasi boshqa: saytda {december}, faylda {october}"
    assert "mosi 0 ta" in batch.results[3].note


@pytest.mark.parametrize("skin", ["a", "b"])
@pytest.mark.parametrize("save", [False, True])
def test_dialog_with_another_field_is_left_to_a_person(tmp_path, caplog, skin, save):
    tasks = [task(0, result=True), task(1)]
    batch, mock = run(tmp_path, tasks, [number(0), number(1)], save=save, skin=skin)
    assert statuses(batch) == ["manual", "closed" if save else "trial"] and "«Результат»" in batch.results[0].note
    assert [c["id"] for c in mock.calls] == [task(1).id] * save and not caplog.records


@pytest.mark.parametrize("returned, answer", [
    ("no", "Выполнен демонтаж/ Возврат не выполнен"), ("yes", "Выполнен демонтаж/ Возврат выполнен")])
def test_result_is_answered_as_told(tmp_path, caplog, returned, answer):
    batch, mock = run(tmp_path, [task(0, result=True), task(1)], [number(0), number(1)], save=True,
                      options={"returned": returned})
    assert statuses(batch) == ["closed", "closed"] and [c["result"] for c in mock.calls] == [answer, ""]
    assert [r.note for r in batch.results] == [f"выполнено; {answer}", "выполнено"] and not caplog.records


def test_assigned_executor_is_kept(tmp_path, caplog):
    pair = f"{EXECUTORS[0]}, {EXECUTORS[3]}"
    tasks = [task(0, who=pair), task(1, who="Инфосистемы ТЕСТ"), task(2)]
    batch, mock = run(tmp_path, tasks, [number(i) for i in range(3)], save=True)
    assert statuses(batch) == ["closed", "manual", "closed"] and not caplog.records
    assert batch.results[0].executor == pair and "biriktirilgan" in batch.results[0].note
    assert [(c["id"], c["executors"]) for c in mock.calls] == [(task(0).id, []), (task(2).id, [batch.results[2].executor])]


def test_assigned_executor_that_cannot_be_seen_is_left_to_a_person(tmp_path):
    batch, mock = run(tmp_path, [task(0, who=EXECUTORS[0])], [number(0)], save=True, hidden=["Исполнители"])
    assert statuses(batch) == ["manual"] and mock.calls == []


def test_missed_task_is_searched_again_at_the_end(tmp_path):
    batch, mock = run(tmp_path, [task(0), task(1)], [number(0), number(5), number(1)], save=True, blink={number(0)})
    assert [(r.number, r.status) for r in batch.results] == [
        (number(1), "closed"), (number(0), "closed"), (number(5), "not_found")]
    assert mock.searched.count(number(5)) == 2 and "ikki marta" in batch.results[2].note


def test_the_same_number_can_be_searched_twice_in_a_row(tmp_path, caplog):
    batch, mock = run(tmp_path, [task(0)], [number(5)], save=True)
    assert statuses(batch) == ["not_found"] and mock.searched == [number(5)] * 2 and not caplog.records


def test_closing_can_stop_after_a_few(tmp_path):
    tasks = [task(i, done="24.12.2026 23:10" if i == 1 else "") for i in range(12)]
    batch, mock = run(tmp_path, tasks, [number(i) for i in range(12)], save=True, enough=2, options={"workers": 4})
    assert statuses(batch) == ["closed", "already", "closed"] and len(mock.logins) == 1 and batch.stopped == ""


def test_date_is_checked_even_if_its_column_is_hidden(tmp_path):
    dates = {number(0): {"15.10.2026 09:00"}, number(1): {"21.12.2026 09:00"}}
    batch, mock = run(tmp_path, [task(0), task(1)], [number(0), number(1)], save=True, dates=dates, hidden=["Дата задания"])
    assert statuses(batch) == ["manual", "closed"] and [c["id"] for c in mock.calls] == [task(1).id]


def test_dialog_of_another_task_is_never_saved(tmp_path):
    batch, mock = run(tmp_path, [task(0), task(1)], [number(0), number(1)], save=True, wrong_dialog=True)
    # 1-raqam: oldingi vazifa yo'q, oyna to'g'ri. 2-raqam: oyna 1-vazifaniki chiqadi
    assert [c["id"] for c in mock.calls][:1] == [task(0).id]
    assert task(0).id not in [c["id"] for c in mock.calls[1:]]
    assert batch.results[0].status == "closed"


@pytest.mark.parametrize("skin", ["a", "b"])
def test_slow_panel_of_the_previous_task_is_not_taken_for_the_next(tmp_path, skin):
    tasks = [task(0, done="24.12.2026 23:10"), task(1), task(2, cancelled="24.12.2026 17:10")]
    batch, mock = run(tmp_path, tasks, [number(i) for i in range(3)], save=False, skin=skin, panel_lag=1.6)
    assert statuses(batch) == ["already", "trial", "cancelled"]


def test_dialog_left_open_does_not_hurt_the_next_number(tmp_path, caplog):
    tasks = [task(0, executors=[]), task(1)]  # birinchisida ijrochilar ro'yxati kelmaydi
    batch, mock = run(tmp_path, tasks, [number(0), number(1)], save=True, options={"step_timeout": 2})
    assert statuses(batch) == ["error", "closed"] and [c["id"] for c in mock.calls] == [task(1).id]
    assert number(0) in caplog.text and number(1) not in caplog.text  # ikkinchisi bir urinishda yopildi


def test_lost_confirmation_is_read_back_not_saved_twice(tmp_path):
    batch, mock = run(tmp_path, [task(0), task(1)], [number(0), number(1)], save=True, save_mode="lost")
    assert statuses(batch) == ["closed", "closed"]
    assert len(mock.calls) == 2


def test_rejected_save_is_reported(tmp_path):
    batch, mock = run(tmp_path, [task(0)], [number(0)], save=True, save_mode="reject")
    assert statuses(batch) == ["error"] and "ochiq qoldi" in batch.results[0].note
    assert len(mock.calls) == 1


def test_session_loss_midway_logs_in_again(tmp_path):
    batch, mock = run(tmp_path, [task(i) for i in range(4)], [number(i) for i in range(4)], save=True, drop_on=number(2))
    assert statuses(batch) == ["closed"] * 4 and len(mock.logins) == 2
    assert [c["id"] for c in mock.calls] == [task(i).id for i in range(4)]


def test_wrong_password_is_tried_once(tmp_path):
    batch, mock = run(tmp_path, [task(0)], [number(0)], save=True, options={"oss_password": "boshqa"})
    assert "noto'g'ri" in batch.stopped and batch.results == [] and len(mock.logins) == 1
    assert isinstance(batch.problem, BadLogin)


def test_login_typed_too_early_is_typed_again(tmp_path):
    batch, mock = run(tmp_path, [task(0)], [number(0)], save=True, form_lag=1200)  # birinchi yozilgani o'chib ketadi
    assert statuses(batch) == ["closed"] and mock.logins == [(LOGIN, PASSWORD)]


def test_other_login_problem_is_shown_as_the_site_says(tmp_path):
    batch, mock = run(tmp_path, [task(0)], [number(0)], save=True, options={"oss_password": "boshqa"},
                      login_error="Учетная запись заблокирована")
    assert "Учетная запись заблокирована" in batch.stopped and not isinstance(batch.problem, BadLogin)
    assert len(mock.logins) == 1


def test_redirect_elsewhere_stops_before_typing_password(tmp_path, caplog):
    caplog.set_level("INFO")
    async def scenario():
        async with MockOss([task(0)]) as other, MockOss([task(0)]) as mock:
            mock.redirect = other.url.replace("localhost", "127.0.0.1")
            settings = config(mock, tmp_path)
            return await Runner(settings, Journal(tmp_path / "j.db")).run([number(0)], save=True), mock, other

    batch, mock, other = asyncio.run(scenario())
    assert "127.0.0.1" in batch.stopped and mock.logins == other.logins == []
    assert batch.stopped in caplog.text  # sababni keyin logdan ham topish mumkin


def test_stops_after_errors_in_a_row(tmp_path):
    options = {"max_errors_in_row": 2, "step_timeout": 1.5}
    batch, mock = run(tmp_path, [task(i) for i in range(5)], [number(i) for i in range(5)], save=True,
                      save_mode="reject", options=options)
    assert statuses(batch) == ["error", "error"] and "2 ta xato" in batch.stopped and len(mock.calls) == 2


def test_inspect_dump_hides_subscriber_data(tmp_path):
    batch, mock = run(tmp_path, [task(0)], [number(0)], save=False, trace=1)
    dumps = sorted((tmp_path / "inspect").glob("*.json"))
    assert {p.stem.split("-")[-1] for p in dumps} == {"qidiruv", "tafsilot", "oyna", "ijrochi"}
    text = "".join(p.read_text("utf-8") for p in dumps)
    assert "TESTOV" not in text and "Сурхондарё" not in text and "Алиев" not in text and "900000000" not in text
    titles = {i.get("title") for p in dumps for i in json.loads(p.read_text("utf-8"))}
    assert {"Выполнить", "Передать в другое подразделение"} <= titles


def test_waits_for_network_to_come_back(tmp_path, monkeypatch):
    monkeypatch.setattr("app.oss.RECONNECT_PAUSES", (0, 0.5, 2))

    async def scenario():
        async with MockOss([]) as probe:
            port = probe.port  # bo'sh port raqamini bilib olamiz
        mock = MockOss([task(0)], port=port)
        mock.url = f"http://localhost:{port}/"
        job = asyncio.create_task(Runner(config(mock, tmp_path), Journal(tmp_path / "j.db")).run([number(0)], save=True))
        await asyncio.sleep(1.5)
        async with mock:
            return await job

    assert statuses(asyncio.run(scenario())) == ["closed"]


def test_browser_window_closed_by_user(tmp_path):
    class Closing(Oss):
        async def process(self, number_, *, save):
            if number_ == number(1):
                await self._page.context.close()
            return await super().process(number_, save=save)

    batch, mock = run(tmp_path, [task(i) for i in range(3)], [number(i) for i in range(3)], save=True, engine=Closing)
    assert statuses(batch) == ["closed"] and "oynasi yopilgan" in batch.stopped and len(mock.calls) == 1


def test_stop_finishes_current_number(tmp_path):
    async def scenario():
        async with MockOss([task(i) for i in range(4)]) as mock:
            runner = Runner(config(mock, tmp_path), Journal(tmp_path / "j.db"))

            async def progress(batch):
                if len(batch.results) == 2:
                    runner.stop()

            return await runner.run([number(i) for i in range(4)], save=True, progress=progress), mock

    batch, mock = asyncio.run(scenario())
    assert statuses(batch) == ["closed"] * 2 and batch.stopped == "to'xtatildi" and len(mock.calls) == 2


# --- Bir nechta oyna ---

MANY = 24


def many(tmp: Path, *, engine=Oss, options=None, progress=None, **mock_state) -> tuple[Batch, MockOss]:
    async def scenario():
        async with MockOss([task(i) for i in range(MANY)]) as mock:
            for key, value in mock_state.items():
                setattr(mock, key, value)
            runner = Runner(config(mock, tmp, **({"workers": 4} | (options or {}))), Journal(tmp / "j.db"), engine)

            async def tell(batch):
                if progress:
                    progress(runner, batch)

            return await runner.run([number(i) for i in range(MANY)], save=True, progress=tell), mock

    return asyncio.run(scenario())


def saved(mock: MockOss) -> list[str]:
    return sorted(mock.tasks[c["id"]].number for c in mock.calls)


def test_windows_share_one_list(tmp_path, caplog):
    batch, mock = many(tmp_path)
    assert statuses(batch) == ["closed"] * MANY and batch.stopped == "" and not caplog.records
    assert saved(mock) == [number(i) for i in range(MANY)]  # har biri bir martadan
    assert batch.windows == len(mock.logins) == len({c["window"] for c in mock.calls}) == 4
    sheet = load_workbook(batch.report)["Natija"]  # hisobot baribir ro'yxat tartibida
    assert [row[0].value for row in sheet.iter_rows(min_row=2)] == [number(i) for i in range(MANY)]


def test_wrong_password_is_tried_once_by_all_windows_together(tmp_path):
    batch, mock = many(tmp_path, options={"oss_password": "boshqa"})
    assert isinstance(batch.problem, BadLogin) and batch.results == [] and len(mock.logins) == 1


def test_window_that_does_not_open_is_dropped(tmp_path):
    made = []

    class Third(Oss):
        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            made.append(self)

        async def open(self):
            if self is made[2]:
                raise Fatal("sayt kirgizmadi")
            await super().open()

    batch, mock = many(tmp_path, engine=Third)
    assert statuses(batch) == ["closed"] * MANY and batch.stopped == "" and batch.windows == 3


def test_stop_lets_every_window_finish_its_number(tmp_path):
    batch, mock = many(tmp_path, progress=lambda runner, batch: len(batch.results) == 9 and runner.stop())
    assert batch.stopped == "to'xtatildi" and 9 <= len(batch.results) <= 12
    assert set(statuses(batch)) == {"closed"} and saved(mock) == sorted(r.number for r in batch.results)


@pytest.mark.parametrize("error, stopped", [(Fatal("oyna yopildi"), "oyna yopildi"), (ValueError("kutilmagan"), None)])
def test_trouble_in_one_window_stops_all_without_breaking_a_save(tmp_path, error, stopped):
    class Failing(Oss):
        async def process(self, number_, *, save):
            if number_ == number(10):
                raise error
            return await super().process(number_, save=save)

    seen = []
    try:
        batch, mock = many(tmp_path, engine=Failing, progress=lambda runner, batch: seen.append(list(batch.results)))
        assert batch.stopped == stopped
    except ValueError as e:
        assert e is error and stopped is None
    closed = {n for n in Journal(tmp_path / "j.db").closed()}
    assert number(10) not in closed and 10 <= len(closed) <= 13 and closed == {r.number for r in seen[-1]}


def test_window_that_keeps_failing_stops_the_job(tmp_path):
    made = []

    class Second(Oss):
        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            made.append(self)

        async def process(self, number_, *, save):
            if self is made[1]:
                raise OssError("ochilmadi")
            return await super().process(number_, save=save)

    batch, mock = many(tmp_path, engine=Second, options={"max_errors_in_row": 2})
    assert batch.stopped == "ketma-ket 2 ta xato" and batch.counts["error"] == 2
    assert batch.counts["closed"] == len(mock.calls) == len(batch.results) - 2 < MANY - 2


def test_number_of_windows(tmp_path):
    async def scenario(save, count, enough=0, **options):
        async with MockOss([task(i) for i in range(MANY)]) as mock:
            made = []

            class Counted(Watched if options else Oss):
                def __init__(self, *args, **kw):
                    super().__init__(*args, **kw)
                    made.append(self)

                async def process(self, number_, *, save):
                    raise Fatal("yetadi")

                async def open(self): ...

            runner = Runner(config(mock, tmp_path, workers=4, **options), Journal(tmp_path / "j.db"), Counted)
            await runner.run([number(i) for i in range(count)], save=save, enough=enough)
            return len(made)

    by_hand = {"oss_login": "", "oss_password": "", "headless": False}
    one = [(False, MANY, 3, {}), (True, MANY, 3, {}), (True, 9, 0, {}), (True, MANY, 0, by_hand)]
    more = [(True, 10, 0, {}), (True, MANY, 0, {}), (False, MANY, 0, {})]
    made = [asyncio.run(scenario(*case, **options)) for *case, options in one + more]
    assert made == [1, 1, 1, 1, 2, 4, 4]


# --- Har ishda boshqa login ---

CITY = "ТЕРМИЗ Шахар"


@pytest.mark.parametrize("skin", ["a", "b"])
@pytest.mark.parametrize("state", [
    {"only_open": True}, {"folded": True}, {"hidden": ["Дата задания", "Тип задания", "Ресурс"]},
], ids=lambda state: next(iter(state)))
def test_other_filters_and_grid_settings(tmp_path, caplog, state, skin):
    tasks = [task(0, remark=" (не выполнено в срок)"), task(1), task(2)]
    batch, mock = run(tmp_path, tasks, [number(i) for i in range(3)], save=True, skin=skin, **state)
    assert statuses(batch) == ["closed"] * 3 and [c["id"] for c in mock.calls] == [task(i).id for i in range(3)]
    assert [r.note for r in batch.results] == ["ro'yxatdan chiqdi" if "only_open" in state else "выполнено"] * 3
    assert not caplog.records  # hammasi birinchi urinishda


def test_hidden_number_column_is_named(tmp_path):
    batch, mock = run(tmp_path, [task(0)], [number(0)], save=True, hidden=["Внешний номер", "Логин Интернет"],
                      options={"step_timeout": 2.5})
    assert statuses(batch) == ["error"] and "«Внешний номер» ustuni" in batch.results[0].note and mock.calls == []


def test_unfinished_search_is_not_reported_as_not_found(tmp_path):
    batch, mock = run(tmp_path, [task(0)], [number(0)], save=True, deaf=True, options={"step_timeout": 1.5})
    assert statuses(batch) == ["error"] and "qidiruv natijasi kelmadi" in batch.results[0].note and mock.calls == []


@pytest.mark.parametrize("skin", ["a", "b"])
def test_filter_on_the_site_is_left_as_it_is(tmp_path, skin):
    batch, mock = run(tmp_path, [task(0), task(1, filter=CITY)], [number(0), number(1)], save=True, skin=skin)
    assert statuses(batch) == ["closed", "not_found"] and batch.filter == FILTER
    assert [c["action"] for c in mock.calls] == ["complete"]


class Watched(Oss):
    """Odam oynani ko'rib turgan rejim, lekin testda oyna ochilmaydi."""

    async def start(self):
        visible, self._s = self._s, self._s.model_copy(update={"headless": True})
        await super().start()
        self._s = visible
        Watched.page = self._page


def test_stop_works_while_waiting_for_a_human(tmp_path):
    async def scenario():
        async with MockOss([task(0)]) as mock:
            by_hand = config(mock, tmp_path, headless=False, oss_login="", oss_password="")
            runner = Runner(by_hand, Journal(tmp_path / "j.db"), Watched)

            async def ask(text):
                asyncio.get_running_loop().call_later(0.3, runner.stop)

            return await asyncio.wait_for(runner.run([number(0)], save=True, ask=ask), 15), mock

    batch, mock = asyncio.run(scenario())
    assert batch.stopped == "to'xtatildi" and batch.results == [] and mock.calls == []


def test_next_job_does_not_inherit_the_previous_login(tmp_path):
    async def scenario():
        async with MockOss([task(0), task(1, filter=CITY)]) as mock:
            other = {"oss_login": "Uztelecom\\boshqa.xodim", "oss_password": "ikkinchi"}
            mock.accounts[other["oss_login"]] = other["oss_password"]
            mock.filters[other["oss_login"]] = CITY
            runner = Runner(config(mock, tmp_path), Journal(tmp_path / "j.db"))
            first = await runner.run([number(0)], save=True)
            second = await runner.run([number(1)], save=True, settings=config(mock, tmp_path, **other))
            return first, second, mock

    first, second, mock = asyncio.run(scenario())
    assert statuses(first) == statuses(second) == ["closed"] and (first.filter, second.filter) == (FILTER, CITY)
    assert [login for login, _ in mock.logins] == [LOGIN, "Uztelecom\\boshqa.xodim"]


def test_password_stays_out_of_files_and_logs(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    run(tmp_path, [task(0)], [number(0)], save=False, trace=1)
    run(tmp_path, [task(0)], [number(0)], save=True, options={"oss_password": PASSWORD + "xato"})
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(files) > 3 and not [p for p in files if PASSWORD.encode() in p.read_bytes()]
    assert PASSWORD not in caplog.text


def test_only_the_last_trial_leaves_pictures(tmp_path):
    for _ in range(2):
        run(tmp_path, [task(0)], [number(0)], save=False, trace=1)
    assert len(list((tmp_path / "inspect").glob("*.png"))) == 4
