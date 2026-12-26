from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def _split(raw: str) -> list[str]:
    return [x.strip() for x in raw.split(",") if x.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: str = ""
    # Bo'sh — hech kimga ruxsat yo'q (bot ishlab turgan tizimda vazifa yopadi)
    allowed_ids: str = ""

    oss_url: str = "https://oss.uztelecom.uz/"
    oss_login: str = ""
    oss_password: SecretStr = SecretStr("")
    headless: bool = False
    # O'rnatilgan Google Chrome; alohida `playwright install` kerak emas
    browser_channel: str = "chrome"
    # Saytdan bitta javobni kutish chegarasi, soniya
    step_timeout: float = 20
    # Qidiruv tugab, ro'yxat shuncha vaqt bo'sh turgandan keyingina "topilmadi" deyiladi, soniya
    empty_wait: float = 1

    task_type: str = "Линейный цех. Снятие"
    skip_executors: str = "Инфосистемы"
    # Oynada «Результат» so'ralsa: uskuna qaytarilgan (yes) yoki qaytarilmagan (no). Bo'sh — vazifa odamga qoladi
    returned: Literal["", "yes", "no"] = ""
    number_digits: int = 9
    max_errors_in_row: int = 5
    # Yopishda bir vaqtda nechta oyna ishlaydi. Birinchisi HEADLESS bo'yicha, qolganlari doim ko'rinmaydi
    workers: int = 4
    # Sinov shuncha yopsa bo'ladigan vazifa topilguncha yuradi, lekin trial_limit tadan ko'p raqam ko'rmaydi
    trial_size: int = 3
    trial_limit: int = 20

    data_dir: Path = Path("data")

    @property
    def has_login(self) -> bool:
        return bool(self.oss_login and self.oss_password.get_secret_value())

    @property
    def allowed(self) -> set[int]:
        return {int(x) for x in _split(self.allowed_ids)}

    @property
    def skipped_names(self) -> list[str]:
        return [x.lower() for x in _split(self.skip_executors)]
