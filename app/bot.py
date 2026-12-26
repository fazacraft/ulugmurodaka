"""Telegram qismi: login, parol va ro'yxatni yig'adi, tasdiq so'raydi, jarayon va hisobotni yuboradi."""

from __future__ import annotations

import asyncio
import io
import logging
import secrets
import time
from dataclasses import replace
from html import escape
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message, TelegramObject,
)

from app.config import Settings
from app.journal import STATUS, Journal
from app.oss import BadLogin
from app.parse import Parsed, ParseError, from_file, from_text
from app.runner import Batch, Runner, spread
from app.session import Session, read

log = logging.getLogger(__name__)
router = Router()

HELP = (
    "Shularni ketma-ket yuboring, boshqa chatdan «forward» qilsangiz ham bo'ladi:\n"
    "1. login, masalan <code>uztelecom\\v.aliyev</code>\n"
    "2. parol (o'qib bo'lgach, xabaringizni o'chiraman)\n"
    "3. tashqi raqamlar (№ внешний): fayl (xlsx, csv, txt) yoki matn. 400 tadan ko'p bo'lsa fayl qiling\n\n"
    "Keyin avval «Sinov»ni bosing: bot hammasini qiladi, lekin saqlamaydi.\n\n"
    "Yangi login kelsa yangi ish boshlanadi. Sayt manzili o'zgargan bo'lsa, uni ham yuboring (https://…).\n\n"
    "/login — boshqa login kiritish\n/status — hozirgi holat\n/stop — to'xtatish"
)
QUESTIONS = {
    "login": "Loginni yuboring, masalan <code>uztelecom\\v.aliyev</code>.",
    "password": "Parolni yuboring. O'qib bo'lgach, xabaringizni o'chiraman.",
    "": "Raqamlar ro'yxatini yuboring: fayl (xlsx, csv, txt) yoki matn.",
}
PROGRESS_EVERY = 5  # soniya
MAX_FILE = 20 * 1024 * 1024  # Bot API bundan kattasini yuklab bermaydi


class Access(BaseMiddleware):
    async def __call__(
        self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]], event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user, chat, settings = data.get("event_from_user"), data.get("event_chat"), data["settings"]
        if user is None or chat is None or chat.type != "private":
            return None
        if user.id in settings.allowed:
            return await handler(event, data)
        await event.answer(f"🔒 Ruxsat yo'q. Sizning ID: {user.id}")
        return None


# --- Matnlar ---

def duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return f"{round(seconds)} soniya"
    return f"{minutes // 60} soat {minutes % 60} daqiqa" if minutes >= 60 else f"{minutes} daqiqa"


def breakdown(batch: Batch) -> str:
    return "\n".join(f"• {STATUS[s]}: {n}" for s, n in batch.counts.most_common())


def progress_text(batch: Batch) -> str:
    head = f"{'⏳ Yopilmoqda' if batch.save else '🧪 Sinov'}: {len(batch.results)}/{batch.total}"
    if batch.windows > 1:
        head += f", {batch.windows} ta oynada"
    left = f"\nTaxminan {duration(batch.left)} qoldi" if batch.left else ""
    return f"{head}\n{breakdown(batch)}{left}"


def final_text(batch: Batch) -> str:
    done = len(batch.results)
    if batch.stopped:
        head = f"⚠️ To'xtadi: {escape(batch.stopped)}. {done}/{batch.total} ta ko'rildi."
    elif batch.save:
        head = f"✅ Tugadi: {batch.total} tadan {batch.counts['closed']} tasi yopildi."
    else:
        head = f"🧪 Sinov tugadi: {done} ta ko'rildi, hech narsa saqlanmadi."
    if not done:
        return head
    text = f"{head}\n{breakdown(batch)}\nVaqt: {duration(batch.elapsed)}"
    if batch.counts["not_found"] == done:
        text += "\nHech biri topilmadi: ro'yxat boshqa loginniki bo'lishi mumkin."
        if batch.filter:
            text += f" Saytda «{escape(batch.filter)}» filtri turibdi."
    if not batch.save:
        text += "\n\n" + "\n".join(
            f"<code>{r.number}</code> — {STATUS[r.status]}" + (f" ({escape(r.note)})" if r.note else "")
            for r in batch.results
        )
    return text


def list_text(parsed: Parsed, fresh: int) -> str:
    lines = [f"📋 {len(parsed.numbers)} ta raqam: {parsed.numbers[0]} … {parsed.numbers[-1]}"]
    if parsed.duplicates:
        lines.append(f"• takrorlangani olib tashlandi: {parsed.duplicates}")
    if parsed.skipped:
        sample = "; ".join(escape(s[:40]) for s in parsed.skipped[:3])
        lines.append(f"• raqam olinmagan qatorlar: {len(parsed.skipped)} (masalan: {sample})")
    if fresh < len(parsed.numbers):
        lines.append(f"• bot avval yopgan, o'tkazib yuboriladi: {len(parsed.numbers) - fresh}")
    return "\n".join(lines)


def access_text(session: Session) -> str:
    """Hozirgacha ma'lum bo'lgani. Parolning o'zi hech qachon ko'rsatilmaydi."""
    if session.waiting == "login":
        return f"🌐 {escape(session.url)}" if session.url else ""
    lines = [f"🔑 <b>{escape(session.login)}</b>"]
    if session.url:
        lines.append(f"🌐 {escape(session.url)}")
    return "\n".join(lines)


def button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def keyboard(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


STOP = keyboard([button("⏹ To'xtatish", "stop")])


async def quietly(call: Awaitable[Any]) -> Any:
    """Telegram javob bermasa ham vazifalarni yopish davom etadi."""
    try:
        return await call
    except TelegramAPIError as e:
        log.warning("Telegram: %s", e)
        return None


# --- Ish stoli ---

class Desk:
    """Kim nimani yuborgani, qaysi ishlar tugma bosilishini kutayotgani va qaysi biri bajarilayotgani."""

    def __init__(self, bot: Bot, settings: Settings, journal: Journal, runner: Runner) -> None:
        self.bot, self.settings, self.journal, self.runner = bot, settings, journal, runner
        self.sessions: dict[int, Session] = {}
        self.offers: dict[str, tuple[Session, list[str]]] = {}  # tugma kaliti -> ish va unda va'da qilingan raqamlar
        self.tasks: set[asyncio.Task] = set()  # havola saqlanmasa task yo'qolib qolishi mumkin
        self.owner = 0  # oxirgi ishni boshlagan odam
        self._questions: dict[int, int] = {}  # foydalanuvchi -> botning oxirgi savoli; yangisi uni almashtiradi

    async def receive(self, message: Message, text: str, parsed: Parsed | None = None) -> None:
        """Matndagi kirish ma'lumotlari va raqamlarni joriy sessiyaga qo'shadi."""
        user_id = message.from_user.id
        session = self.sessions.get(user_id)
        found = read(text, session, self.settings.number_digits)
        if found:
            session, text = found
            if session.password and session.password in (message.text or message.caption):
                if not await quietly(message.delete()):
                    await message.answer("Parolli xabarni o'chira olmadim, o'zingiz o'chirib qo'ying.")
        parsed = parsed or from_text(text, self.settings.number_digits)
        if parsed.numbers:
            session = replace(session or Session.default(self.settings), parsed=parsed)
        elif not found and (not session or session.parsed and not session.waiting):
            await message.answer(
                f"Bu xabarda login ham, {self.settings.number_digits} xonali raqam ham topilmadi. Yordam: /help"
            )
            return
        self.sessions[user_id] = session
        await self.show(user_id)

    async def show(self, user_id: int) -> None:
        """Nima yetishmasa o'shani so'raydi, hammasi bor bo'lsa ishni taklif qiladi."""
        if question := self._questions.pop(user_id, None):
            await quietly(self.bot.delete_message(user_id, question))
        session = self.sessions[user_id]
        if session.parsed and not session.waiting:
            await self.offer(user_id, session)
            return
        listed = f"📋 {len(session.parsed.numbers)} ta raqam qabul qilindi." if session.parsed else ""
        text = "\n".join(filter(None, [listed, access_text(session)]))
        sent = await self.bot.send_message(user_id, f"{text}\n\n{QUESTIONS[session.waiting]}".strip())
        self._questions[user_id] = sent.message_id

    async def offer(self, user_id: int, job: Session) -> None:
        closed = self.journal.closed()
        fresh = [n for n in job.parsed.numbers if n not in closed]
        text = f"{list_text(job.parsed, len(fresh))}\n\n{access_text(job)}"
        if not fresh:
            await self.bot.send_message(user_id, f"{text}\n\nHammasi avval yopilgan, qiladigan ish yo'q.")
            return
        key = secrets.token_hex(4)
        self.offers[key] = job, fresh
        trial = min(self.settings.trial_size, len(fresh))
        await self.bot.send_message(user_id, text, reply_markup=keyboard(
            [button(f"🧪 Sinov ({trial} ta, saqlamaydi)", f"trial:{key}")],
            [button(f"▶️ Yopish ({len(fresh)} ta)", f"close:{key}")],
            [button("✖️ Bekor", f"drop:{key}")],
        ))

    def start(self, user_id: int, job: Session, numbers: list[str], save: bool) -> None:
        self.owner = user_id
        task = asyncio.create_task(self._work(user_id, job, numbers, save))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _work(self, user_id: int, job: Session, numbers: list[str], save: bool) -> None:
        panel = await quietly(self.bot.send_message(user_id, "Brauzer ochilyapti…", reply_markup=STOP))
        updated = time.monotonic()

        async def progress(batch: Batch) -> None:
            nonlocal updated
            if panel and time.monotonic() - updated >= PROGRESS_EVERY:
                updated = time.monotonic()
                await quietly(self.bot.edit_message_text(
                    progress_text(batch), chat_id=user_id, message_id=panel.message_id, reply_markup=STOP,
                ))

        try:
            batch = await self.runner.run(
                numbers, save=save, progress=progress, settings=job.settings(self.settings), dates=job.parsed.dates,
                trace=1 if save else len(numbers), enough=0 if save else self.settings.trial_size,
            )
        except Exception as e:
            log.exception("ish yiqildi")
            await quietly(self.bot.send_message(
                user_id, f"❌ Kutilmagan xato: {escape(str(e)[:300])}\nBatafsil logda."))
            if save:
                await quietly(self.offer(user_id, job))
            return
        finally:
            if panel:
                await quietly(self.bot.edit_message_reply_markup(chat_id=user_id, message_id=panel.message_id))
        await quietly(self.bot.send_message(user_id, final_text(batch)))
        if batch.report and save:
            await quietly(self.bot.send_document(user_id, FSInputFile(batch.report)))
        await quietly(self._resume(user_id, job, batch))

    async def _resume(self, user_id: int, job: Session, batch: Batch) -> None:
        """Oxiriga yetmagan ish: xato parolni qayta so'raydi, qolgan raqamlarni yana taklif qiladi."""
        if isinstance(batch.problem, BadLogin):
            # Shu parol bilan boshqa urinilmasin: akkaunt bloklanishi mumkin
            for k, (other, _) in list(self.offers.items()):
                if (other.login, other.password) == (job.login, job.password):
                    del self.offers[k]
            job = replace(job, password="", waiting="password")
        elif not (batch.stopped and batch.save):  # sinovning tugmalari hali ishlaydi
            return
        if self.sessions.get(user_id, job).login == job.login:
            self.sessions[user_id] = job
            await self.show(user_id)
        elif not job.waiting:  # foydalanuvchi allaqachon boshqa login bilan band
            await self.offer(user_id, job)


def build_dispatcher(settings: Settings, desk: Desk) -> Dispatcher:
    dp = Dispatcher(settings=settings, desk=desk)
    dp.message.outer_middleware(Access())
    dp.callback_query.outer_middleware(Access())
    dp.include_router(router)
    return dp


# --- Buyruqlar ---

@router.message(CommandStart())
@router.message(Command("help"))
async def start(message: Message) -> None:
    await message.answer(HELP)


@router.message(Command("login"))
async def login(message: Message, desk: Desk) -> None:
    user_id = message.from_user.id
    current = desk.sessions.get(user_id)
    desk.sessions[user_id] = Session(url=current.url if current else "")
    await desk.show(user_id)


@router.message(Command("status"))
async def status(message: Message, desk: Desk) -> None:
    user_id, batch = message.from_user.id, desk.runner.batch
    session = desk.sessions.get(user_id)
    text = progress_text(batch) if batch else "Hozir ish yo'q."
    if batch and desk.owner != user_id:  # birovning ishi yoniga o'z logini chiqib qolmasin
        text += "\n\nBu ishni boshqa odam boshlagan, tugashini kuting."
    elif session:
        text += f"\n\n{access_text(session)}"
    await message.answer(text.strip())


@router.message(Command("stop"))
async def stop_command(message: Message, desk: Desk) -> None:
    if desk.runner.batch:
        desk.runner.stop()
        await message.answer("Joriy raqam tugashi bilan to'xtaydi.")
    else:
        await message.answer("Hozir ish yo'q.")


@router.callback_query(F.data == "stop")
async def stop_button(query: CallbackQuery, desk: Desk) -> None:
    desk.runner.stop()
    await query.answer("Joriy raqam tugashi bilan to'xtaydi.")


@router.message(F.text.regexp(r"^/\w+(@\w+)?$"))
async def unknown_command(message: Message) -> None:  # parol deb olinmasin
    await message.answer("Bunday buyruq yo'q. Yordam: /help")


# --- Kirish ma'lumotlari, ro'yxat, tugmalar ---

@router.message(F.document)
async def file_list(message: Message, bot: Bot, desk: Desk) -> None:
    if (message.document.file_size or 0) > MAX_FILE:
        await message.answer("Fayl 20 MB dan katta, bo'lib yuboring.")
        return
    await quietly(bot.send_chat_action(message.chat.id, "typing"))
    buffer = io.BytesIO()
    await bot.download(message.document, destination=buffer)
    digits = desk.settings.number_digits
    try:  # katta Excel bir necha soniya o'qiladi, bu payt yopish to'xtab turmasin
        parsed = await asyncio.to_thread(from_file, message.document.file_name or "", buffer.getvalue(), digits)
    except ParseError as e:
        await message.answer(str(e))
        return
    if not parsed.numbers:
        await message.answer(f"Faylda {digits} xonali raqam topilmadi.")
        return
    await desk.receive(message, message.caption or "", parsed)


@router.message(F.text)
async def text_message(message: Message, desk: Desk) -> None:
    await desk.receive(message, message.text)


@router.callback_query(F.data.regexp(r"^(trial|close|drop):"))
async def choose(query: CallbackQuery, desk: Desk) -> None:
    action, key = query.data.split(":")
    if key not in desk.offers:
        await query.answer("Bu ro'yxat eskirgan, qayta yuboring.", show_alert=True)
        return
    if action != "drop" and desk.tasks:
        await query.answer("Oldingi ish tugamagan. /status", show_alert=True)
        return
    await query.answer()
    user_id, (job, numbers) = query.from_user.id, desk.offers[key]
    if action == "trial":  # sinovdan keyin shu xabardagi «Yopish» ishlayveradi
        desk.start(user_id, job, spread(numbers, desk.settings.trial_limit), save=False)
        return
    del desk.offers[key]
    await quietly(query.message.edit_reply_markup(reply_markup=None))
    session = desk.sessions.get(user_id)
    if session and session.parsed is job.parsed:  # ro'yxat ishlatildi, keyingi xabarlarda qayta chiqmasin
        desk.sessions[user_id] = replace(session, parsed=None)
    if action == "close":
        desk.start(user_id, job, numbers, save=True)
    else:
        await query.message.answer("Bekor qilindi.")
