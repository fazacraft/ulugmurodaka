"""Telegram'siz: soxta Bot API sessiyasi va soxta sayt moduli."""

from __future__ import annotations

import asyncio
import itertools
from datetime import datetime

import pytest
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError
from aiogram.types import CallbackQuery, Chat, Document, File, Message, Update, User

from app import bot as bot_module
from app.bot import Desk, build_dispatcher
from app.config import Settings
from app.journal import Journal
from app.oss import BadLogin, Result
from app.runner import Runner

OWNER, STRANGER, COLLEAGUE = 111, 222, 333
LIST = "\n".join(str(700002250 + i) for i in range(5))
LOGIN, PASSWORD = "uztelecom\\v.aliyev", "Maxfiy#77"
_ids = itertools.count(1)
DISPATCHER = build_dispatcher(None, None)  # router faqat bitta Dispatcher'ga ulanadi


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, dict]] = []
        self.broken: set[str] = set()
        self.file = b""

    async def make_request(self, bot, method, timeout=None):
        name, payload = type(method).__name__, method.model_dump(exclude_none=True)
        self.calls.append((name, payload))
        if name in self.broken:
            raise TelegramNetworkError(method=method, message="uzildi")
        if name == "GetFile":
            return File(file_id="f", file_unique_id="u", file_path="royxat.csv")
        if name in ("SendMessage", "SendDocument", "EditMessageText"):
            return Message(message_id=next(_ids), date=datetime.now(), chat=Chat(id=OWNER, type="private"))
        return True

    async def stream_content(self, *args, **kwargs):
        yield self.file

    async def close(self) -> None:
        pass


class FakeOss:
    closed, filter = False, "ТЕРМИЗ Шахар"
    already: set[str] = set()  # saytda avvaldan yopilganlari
    absent: set[str] = set()  # saytda yo'qlari

    def __init__(self, seen: list, gate: asyncio.Event | None, settings: Settings) -> None:
        self.seen, self.gate, self.s = seen, gate, settings

    async def start(self): ...
    async def stop(self): ...
    async def dump(self, name): ...

    async def open(self):
        if "xato" in self.s.oss_password.get_secret_value():
            raise BadLogin("login yoki parol noto'g'ri")

    async def process(self, number: str, *, save: bool) -> Result:
        if self.gate:
            await self.gate.wait()
        self.seen.append((number, save))
        if number in self.already | self.absent:
            return Result(number, "already" if number in self.already else "not_found")
        return Result(number, "closed" if save else "trial", f"8{number}", "Алиев В.", "izoh <b>")


class Harness:
    def __init__(self, tmp_path, gate=None, engine=None, **options) -> None:
        self.seen: list[tuple[str, bool]] = []
        self.opened: list[Settings] = []  # har ishga berilgan sozlama
        self.session = FakeSession()
        self.bot = Bot("1:x", session=self.session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        settings = Settings(_env_file=None, data_dir=tmp_path, **{"allowed_ids": str(OWNER)} | options)
        journal = Journal(tmp_path / "j.db")

        def fake(s: Settings, **_) -> FakeOss:
            self.opened.append(s)
            return FakeOss(self.seen, gate, s)

        self.desk = Desk(self.bot, settings, journal, Runner(settings, journal, engine or fake))
        self.data = dict(settings=settings, desk=self.desk)

    async def say(self, user_id: int = OWNER, **content) -> int:
        message = self._message(user_id, **content)
        await self._feed(message=message)
        return message.message_id

    async def access(self, login: str = LOGIN, password: str = PASSWORD) -> None:
        for text in (login, password):
            await self.say(text=text)

    async def press(self, data: str, user_id: int = OWNER) -> None:
        user = User(id=user_id, is_bot=False, first_name="A")
        await self._feed(callback_query=CallbackQuery(
            id="1", from_user=user, chat_instance="1", data=data, message=self._message(user_id, text="x")))

    async def finish(self) -> None:
        await asyncio.gather(*self.desk.tasks)

    async def _feed(self, **update) -> None:
        await DISPATCHER.feed_update(self.bot, Update(update_id=next(_ids), **update), **self.data)

    @staticmethod
    def _message(user_id: int, **content) -> Message:
        return Message(message_id=next(_ids), date=datetime.now(), chat=Chat(id=user_id, type="private"),
                       from_user=User(id=user_id, is_bot=False, first_name="A"), **content)

    def sent(self, name: str = "SendMessage") -> list[dict]:
        return [p for n, p in self.session.calls if n == name]

    @property
    def last(self) -> str:
        return self.sent()[-1]["text"]

    def buttons(self) -> list[str]:
        return [b["callback_data"] for row in self.sent()[-1]["reply_markup"]["inline_keyboard"] for b in row]


def test_stranger_gets_only_own_id(tmp_path):
    async def scenario():
        h = Harness(tmp_path)
        await h.say(STRANGER, text=LIST)
        await h.access()
        await h.say(OWNER, text=LIST)
        await h.press(h.buttons()[1], STRANGER)
        await h.finish()
        return h

    h = asyncio.run(scenario())
    assert str(STRANGER) in h.sent()[0]["text"] and "reply_markup" not in h.sent()[0]
    assert h.seen == []


def test_trial_then_close_then_repeat(tmp_path):
    async def scenario():
        h = Harness(tmp_path)
        await h.access()
        await h.say(text=LIST + "\nизвините")
        trial, close, *_ = h.buttons()
        assert "raqam olinmagan qatorlar: 1" in h.sent()[-1]["text"]
        await h.press(trial)
        await h.finish()
        assert h.seen == [(str(700002250 + i), False) for i in range(3)]
        assert "hech narsa saqlanmadi" in h.sent()[-1]["text"] and "izoh &lt;b&gt;" in h.sent()[-1]["text"]
        assert h.sent("SendDocument") == []

        h.seen.clear()
        await h.press(close)
        await h.finish()
        assert h.seen == [(n, True) for n in LIST.splitlines()]
        assert "5 tadan 5 tasi yopildi" in h.sent()[-1]["text"] and len(h.sent("SendDocument")) == 1

        await h.press(close)  # eski tugma ikkinchi marta ishlamaydi
        await h.say(text=LIST)
        await h.finish()
        return h

    h = asyncio.run(scenario())
    assert len(h.seen) == 5 and "eskirgan" in h.sent("AnswerCallbackQuery")[-1]["text"]
    assert "Hammasi avval yopilgan" in h.sent()[-1]["text"]


@pytest.mark.parametrize("done, seen", [(50, range(0, 61, 5)), (100, range(0, 100, 5))])
def test_trial_goes_along_the_list_until_three_can_be_closed(tmp_path, monkeypatch, done, seen):
    numbers = [str(700002200 + i) for i in range(100)]
    monkeypatch.setattr(FakeOss, "already", set(numbers[:done]))

    async def scenario():
        h = Harness(tmp_path)
        await h.access()
        await h.say(text="\n".join(numbers))
        await h.press(h.buttons()[0])
        await h.finish()
        return h

    h = asyncio.run(scenario())
    assert h.seen == [(numbers[i], False) for i in seen] and f"{len(seen)} ta ko'rildi" in h.last


def test_close_takes_exactly_what_the_button_says(tmp_path, monkeypatch):
    monkeypatch.setattr(FakeOss, "already", {"700002251"})

    async def scenario():
        h = Harness(tmp_path)
        await h.access()
        await h.say(text=LIST)
        for press in h.buttons()[:2]:  # sinov «avvaldan yopilgan» topsa ham, yopishda ro'yxat qisqarmaydi
            await h.press(press)
            await h.finish()
        return h

    h = asyncio.run(scenario())
    assert len(h.seen) == 4 + 5 and "5 tadan 4 tasi yopildi" in h.last and "avvaldan yopilgan: 1" in h.last


def test_second_job_waits_and_stop_works(tmp_path):
    async def scenario():
        gate = asyncio.Event()
        h = Harness(tmp_path, gate)
        await h.access()
        await h.say(text=LIST)
        first = h.buttons()[1]
        await h.say(text="700009999")
        second = h.buttons()[1]
        await h.press(first)
        await h.press(second)
        assert "tugamagan" in h.sent("AnswerCallbackQuery")[-1]["text"]
        await asyncio.sleep(0.05)
        await h.press("stop")
        gate.set()
        await h.finish()
        return h

    h = asyncio.run(scenario())
    assert len(h.seen) == 1 and "To'xtadi: to'xtatildi. 1/5" in h.sent()[-2]["text"].replace("&#x27;", "'")
    # Qolgani faylni qayta yubormasdan davom ettiriladi
    assert "avval yopgan, o'tkazib yuboriladi: 1" in h.last and "Yopish (4 ta)" in str(h.sent()[-1]["reply_markup"])


def test_two_people_do_not_mix(tmp_path):
    theirs = {OWNER: (LOGIN, PASSWORD, LIST), COLLEAGUE: ("uztelecom\\b.valiyev", "Boshqa#88", "700009999")}

    async def scenario():
        gate = asyncio.Event()
        h = Harness(tmp_path, gate, allowed_ids=f"{OWNER}, {COLLEAGUE}")
        for texts in zip(*theirs.values()):  # ikkalasi navbatma-navbat yozadi
            for user_id, text in zip(theirs, texts):
                await h.say(user_id, text=text)
        offers = {p["chat_id"]: p for p in h.sent()[-2:]}
        trial = {}
        for user_id, (login, *_) in theirs.items():
            assert login in offers[user_id]["text"]
            trial[user_id] = offers[user_id]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]

        await h.press(trial[OWNER])
        await asyncio.sleep(0.05)
        await h.press(trial[COLLEAGUE], COLLEAGUE)
        assert "tugamagan" in h.sent("AnswerCallbackQuery")[-1]["text"]
        await h.say(COLLEAGUE, text="/status")
        assert "boshqa odam boshlagan" in h.last and "uztelecom" not in h.last
        await h.say(OWNER, text="/status")
        assert "boshqa odam" not in h.last and LOGIN in h.last

        gate.set()
        await h.finish()
        assert h.sent()[-1]["chat_id"] == OWNER and "700002250" in h.last
        await h.press(trial[COLLEAGUE], COLLEAGUE)
        await h.finish()
        assert h.sent()[-1]["chat_id"] == COLLEAGUE and "700009999" in h.last
        return h

    h = asyncio.run(scenario())
    assert [(s.oss_login, s.oss_password.get_secret_value()) for s in h.opened] == [x[:2] for x in theirs.values()]


def test_telegram_outage_does_not_stop_the_work(tmp_path, monkeypatch):
    monkeypatch.setattr(bot_module, "PROGRESS_EVERY", 0)

    async def scenario():
        h = Harness(tmp_path)
        await h.access()
        await h.say(text=LIST)
        close = h.buttons()[1]
        h.session.broken = {"EditMessageText", "EditMessageReplyMarkup", "SendDocument"}
        await h.press(close)
        await h.finish()
        return h

    h = asyncio.run(scenario())
    assert len(h.seen) == 5 and len(h.sent("EditMessageText")) == 5


@pytest.mark.parametrize("name,file,reply", [
    ("royxat.csv", b"700002250\n700002251\n", "2 ta raqam"),
    ("royxat.pdf", b"x", "xlsx, csv yoki txt"),
    ("bosh.txt", b"salom", "raqam topilmadi"),
])
def test_files(tmp_path, name, file, reply):
    async def scenario():
        h = Harness(tmp_path)
        await h.access()
        h.session.file = file
        await h.say(document=Document(file_id="f", file_unique_id="u", file_name=name, file_size=len(file)))
        return h.sent()[-1]["text"]

    assert reply in asyncio.run(scenario())


def play(scenario):
    return asyncio.run(scenario())


def test_forwarded_messages_become_one_job(tmp_path):
    async def scenario():
        h = Harness(tmp_path)
        h.session.file = LIST.encode()
        await h.say(text="Assalomu alaykum")
        assert h.last.endswith("/help") and h.desk.sessions == {}
        await h.say(text=LOGIN)
        secret = await h.say(text=PASSWORD)
        await h.say(text="termiz shaxar")  # birga forward qilingan ortiqcha gap xalaqit bermaydi
        assert "Raqamlar ro'yxatini yuboring" in h.last
        await h.say(document=Document(file_id="f", file_unique_id="u", file_name="shaxar.csv", file_size=9))
        assert LOGIN in h.last and "5 ta raqam" in h.last
        deleted = [d["message_id"] for d in h.sent("DeleteMessage")]
        assert secret in deleted and len(deleted) == 4  # parol va botning uchta savoli
        await h.press(h.buttons()[1])
        await h.finish()
        return h

    h = play(scenario)
    s = h.opened[0]
    assert (s.oss_login, s.oss_password.get_secret_value()) == (LOGIN, PASSWORD)
    assert s.oss_url == "https://oss.uztelecom.uz/" and [save for _, save in h.seen] == [True] * 5
    assert PASSWORD not in str(h.session.calls)


def test_everything_in_one_message_with_another_address(tmp_path):
    async def scenario():
        h = Harness(tmp_path)
        text = f"https://oss2.example.uz/\nLogin: {LOGIN}\nParol: {PASSWORD}\n{LIST}"
        message = await h.say(text=text)
        assert [d["message_id"] for d in h.sent("DeleteMessage")] == [message] and len(h.sent()) == 1
        await h.press(h.buttons()[0])
        await h.finish()
        return h.opened[0]

    s = play(scenario)
    assert (s.oss_url, s.oss_login) == ("https://oss2.example.uz/", LOGIN)


def test_each_offer_keeps_its_own_login(tmp_path):
    async def scenario():
        h = Harness(tmp_path)
        await h.access()
        await h.say(text="700002250")
        first = h.buttons()[1]
        await h.access("uztelecom\\b.valiyev", "Ikkinchi1")
        await h.say(text="700002251")
        second = h.buttons()[1]
        for close in (first, second):
            await h.press(close)
            await h.finish()
        return h

    h = play(scenario)
    assert [s.oss_login for s in h.opened] == [LOGIN, "uztelecom\\b.valiyev"]
    assert h.seen == [("700002250", True), ("700002251", True)]


@pytest.mark.parametrize("first_press", [0, 1])
def test_wrong_password_is_asked_again_and_never_reused(tmp_path, first_press):
    async def scenario():
        h = Harness(tmp_path)
        await h.access(password="xatoParol1")
        await h.say(text="700009999")
        other = h.buttons()[1]  # shu parolli yana bir ro'yxat
        await h.say(text=LIST)
        buttons = h.buttons()
        await h.press(buttons[first_press])
        await h.finish()
        assert "noto&#x27;g&#x27;ri" in h.sent()[-2]["text"] and "Parolni yuboring" in h.last
        for old in (other, buttons[0], buttons[1]):
            await h.press(old)
            assert "eskirgan" in h.sent("AnswerCallbackQuery")[-1]["text"]
        await h.say(text=PASSWORD)
        assert LOGIN in h.last and "5 ta raqam" in h.last  # login va ro'yxat qayta so'ralmaydi
        await h.press(h.buttons()[1])
        await h.finish()
        return h

    h = play(scenario)
    assert [s.oss_password.get_secret_value() for s in h.opened] == ["xatoParol1", PASSWORD] and len(h.seen) == 5


def test_nothing_found_names_the_filter_on_the_site(tmp_path, monkeypatch):
    monkeypatch.setattr(FakeOss, "absent", set(LIST.splitlines()))

    async def scenario():
        h = Harness(tmp_path)
        await h.access()
        await h.say(text=LIST)
        await h.press(h.buttons()[0])
        await h.finish()
        return h

    assert "Hech biri topilmadi" in (last := play(scenario).last) and "«ТЕРМИЗ Шахар» filtri" in last


def test_list_may_come_first(tmp_path):
    async def scenario():
        h = Harness(tmp_path)
        await h.say(text=LIST)
        assert "5 ta raqam qabul qilindi" in h.last and "Loginni yuboring" in h.last
        await h.access()
        await h.press(h.buttons()[1])
        await h.finish()
        return h

    h = play(scenario)
    assert h.opened[0].oss_login == LOGIN and len(h.seen) == 5


def test_commands_and_chatter_are_not_taken_as_password(tmp_path):
    async def scenario():
        h = Harness(tmp_path)
        await h.say(text="/login")
        await h.say(text="v.aliyev")
        for text in ("/cancel", "Assalomu alaykum aka", LIST):
            await h.say(text=text)
            assert h.desk.sessions[OWNER].waiting == "password"
        assert "5 ta raqam qabul qilindi" in h.last and "Parolni yuboring" in h.last
        await h.say(text=PASSWORD)
        await h.say(text="/status")
        return h

    h = play(scenario)
    assert "v.aliyev" in h.last and PASSWORD not in str(h.session.calls)


def test_fixed_login_from_env_needs_only_the_list(tmp_path):
    async def scenario():
        h = Harness(tmp_path, oss_login=LOGIN, oss_password=PASSWORD)
        await h.say(text=LIST)
        return h

    h = play(scenario)
    assert LOGIN in h.last and len(h.buttons()) == 3
