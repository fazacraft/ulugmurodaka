import pytest

from app.config import Settings
from app.session import Session, read

LOGIN = "uztelecom\\v.aliyev"


def feed(*texts, session=None):
    rest = ""
    for text in texts:
        found = read(text, session, 9)
        assert found, text
        session, rest = found
    return session, rest


def test_reads_messages_in_order():
    s, rest = feed(LOGIN, "p#1&2")
    assert (s.login, s.password, s.waiting, rest) == (LOGIN, "p#1&2", "", "")


def test_new_login_forgets_everything_but_the_address():
    s, _ = feed("https://a.uz/", LOGIN, "bir", "uztelecom\\b.valiyev")
    assert s == Session(url="https://a.uz/", login="uztelecom\\b.valiyev", waiting="password")


def test_new_address_keeps_login():
    s, _ = feed(LOGIN, "bir", "https://b.uz/")
    assert (s.url, s.login, s.password, s.waiting) == ("https://b.uz/", LOGIN, "bir", "")


@pytest.mark.parametrize("text,login,password", [
    ("uztelecom\\b.valiyev", "uztelecom\\b.valiyev", ""),  # loginni tuzatdi
    ("ab\\cd12", LOGIN, "ab\\cd12"),  # teskari chiziqli parol
    ("700002251", LOGIN, "700002251"),  # raqamli parol
])
def test_backslash_or_digits_while_waiting_for_password(text, login, password):
    s, _ = feed(LOGIN, text)
    assert (s.login, s.password) == (login, password)


def test_list_after_access_in_one_message_is_returned():
    s, rest = feed(f"{LOGIN}\nparol1\n700002251\n700002252")
    assert s.waiting == "" and s.password == "parol1" and rest == "700002251\n700002252"


@pytest.mark.parametrize("session,text", [
    (None, "salom"), (None, "700002251"), (Session(), "salom dunyo"),
    (Session(login=LOGIN, waiting="password"), "700002251\n700002252"),
    (Session(login=LOGIN, waiting="password"), "Parol:"),
    (Session(login=LOGIN, waiting="password"), "termiz shahar"),
    (Session(login=LOGIN, waiting="password"), "Hudud: termiz"),
    (Session(login=LOGIN, password="x", waiting=""), "termiz"),
    (Session(login=LOGIN, password="x", waiting=""), "700002251"),
])
def test_other_text_is_not_access(session, text):
    assert read(text, session, 9) is None


def test_password_is_hidden_and_settings_are_per_job():
    s, _ = feed(LOGIN, "maxfiy1")
    base = Settings(_env_file=None)
    mine = s.settings(base)
    assert "maxfiy1" not in repr(s) + repr(mine)
    assert (mine.oss_login, mine.oss_url) == (LOGIN, base.oss_url) and base.oss_login == ""
