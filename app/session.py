"""Bitta ish: sayt manzili, login, parol va raqamlar. Har safar boshqa xodimniki bo'lishi mumkin.

Faqat xotirada turadi: diskka ham, logga ham yozilmaydi.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from pydantic import SecretStr

from app.config import Settings
from app.parse import Parsed, from_text

LOGIN = re.compile(r"[\w.-]+\\[\w.-]+")  # uztelecom\v.aliyev
URL = re.compile(r"https?://\S+", re.I)
PREFIX = re.compile(r"^\s*(?:login|логин|parol|пароль|password|sayt|сайт|url)\s*[:=]\s*", re.I)


@dataclass(frozen=True)
class Session:
    url: str = ""  # bo'sh: sozlamadagi OSS_URL
    login: str = ""
    password: str = field(default="", repr=False)
    waiting: str = "login"  # login -> password -> "" (hammasi bor)
    parsed: Parsed | None = field(default=None, repr=False)

    @classmethod
    def default(cls, base: Settings) -> Session:
        """.env'da doimiy login bo'lsa o'sha, bo'lmasa loginni kutadigan bo'sh sessiya."""
        if not base.has_login:
            return cls()
        return cls(login=base.oss_login, password=base.oss_password.get_secret_value(), waiting="")

    def take(self, value: str) -> Session:
        """Kutilayotgan ma'lumot keldi."""
        if self.waiting == "login":
            return replace(self, login=value, waiting="password")
        return replace(self, password=value, waiting="")

    def settings(self, base: Settings) -> Settings:
        return base.model_copy(update={
            "oss_url": self.url or base.oss_url, "oss_login": self.login, "oss_password": SecretStr(self.password),
        })


def read(text: str, current: Session | None, digits: int) -> tuple[Session, str] | None:
    """Matn boshidagi manzil, login va parolni oladi: (sessiya, qolgan matn). Ular yo'q bo'lsa None.

    Login yangi ish boshlaydi, undan keyingi matn parol bo'ladi.
    """
    lines = [v for line in text.splitlines() if (v := PREFIX.sub("", line).strip())]
    session, total = current, len(lines)
    while lines and (updated := _next(session, lines, digits)):
        session = updated
        del lines[0]
    return (session, "\n".join(lines)) if len(lines) < total else None


def _next(session: Session | None, lines: list[str], digits: int) -> Session | None:
    line, waiting = lines[0], session.waiting if session else ""
    if URL.fullmatch(line):
        return replace(session or Session(), url=line)
    if LOGIN.fullmatch(line) and (waiting != "password" or _corrects(line, session.login)):
        # Ro'yxat loginni kutib turgan bo'lsa saqlanadi, avvalgi tugallangan ishniki esa yo'q
        parsed = session.parsed if waiting else None
        return Session(url=session.url if session else "", parsed=parsed).take(line)
    if not waiting or re.search(r"\s", line):
        return None
    if waiting == "password":  # raqamlar ro'yxati parol emas
        fits = len(from_text("\n".join(lines[:2]), digits).numbers) < 2
    else:
        fits = not from_text(line, digits).numbers
    return session.take(line) if fits else None


def _corrects(line: str, login: str) -> bool:
    r"""Parol kutilayotganda "domen\ism" keldi: tuzatilgan loginmi yoki shunday parolmi."""
    line, login = line.lower(), login.lower()
    return line.split("\\")[0] == login.split("\\")[0] or line.endswith("\\" + login)
