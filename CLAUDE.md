# oss-bot

СТП (oss.uztelecom.uz) dagi vazifalarni ro'yxat bo'yicha yopadigan Telegram bot va `cli.py`. O'rnatish va ishlatish
`README.md` da. Ro'yxatni o'zing yopishing kerak bo'lsa, tartibi `.claude/skills/oss-yopish/SKILL.md` da.

## Buzilmaydigan qoidalar

- **Jonli sayt ishlab turgan tizim.** `cli.py run … --save` faqat user shu ro'yxatni yopishni aniq aytganda.
  Kodni sinash uchun jonli sayt emas, `tests/mock_oss.py` ishlatiladi.
- **Kod taxmin qilmaydi.** Oynada notanish maydon, ikkita mos vazifa yoki boshqa sana chiqsa, vazifa saqlanmaydi va
  odamga qoldiriladi (`NeedsHuman`). Yangi holatni «o'tkazib yuborish» bilan emas, aniq qoida bilan hal qil.
- **Bitta vazifa bir marta saqlanadi.** «Сохранить» bosilgach xato chiqsa, qayta bosilmaydi: holat saytdan o'qiladi.
- **Xato parol bir marta sinaladi**, hamma oyna uchun bitta urinish. Parol faqat xotirada: log, jurnal va faylga
  tushmaydi.
- **Repoga kirmaydi:** `.env` (token, ID'lar) va `data/` (abonent ma'lumoti bor ekranlar, jurnal, hisobotlar). Test va
  hujjatlarda ham haqiqiy raqam, ism, login ishlatma, o'ylab topilganini yoz.

## Tuzilma

| Fayl | Vazifasi |
|---|---|
| `app/oss.py` | bitta brauzer oynasi: kirish, qidirish, ijrochi tanlash, saqlash, tasdiqlash. Selektorlar fayl boshida |
| `app/runner.py` | ro'yxatni bir nechta oynaga bo'lib beradi, qayta urinadi, to'xtash shartlari |
| `app/journal.py` | `data/journal.db`: har raqamning natijasi va Excel hisobot. Yopilgani qayta yopilmasligi shunga tayanadi |
| `app/session.py` | chatdagi login, parol va manzilni ajratadi. Bitta `Session` — bitta ish |
| `app/parse.py` | matn, txt, csv, xlsx dan raqam va sanalarni oladi |
| `app/bot.py`, `main.py` | Telegram qismi (aiogram) |
| `cli.py` | Telegram'siz: `run`, `verify`, `report`, `inspect` |
| `tests/mock_oss.py` | saytning lokal nusxasi, tuzilishi jonli sahifadan olingan |

## Sayt haqida

- Blazor Server: HTTP API yo'q, hamma harakat WebSocket orqali. Ekran server javobidan keyin yangilanadi, shuning uchun
  bosilgani o'tganini har doim ekrandan tekshir, vaqtga ishonma.
- Lupa filtr o'zgargandagina yonadi: o'sha raqamni yana qidirish uchun sahifa qayta ochiladi.
- Ijrochilar ro'yxati virtual: surilganda elementlar boshqa odamga o'tadi. Faqat to'liq ko'ringan katak bosiladi.
- Ijrochisi oldindan biriktirilgan vazifaning oynasida ijrochi tanlanmaydi, «Сохранить» ning o'zi yetadi.
- «Результат» so'raladigan oynada bo'sh qoldirilsa, sayt saqlamaydi.

## O'zgartirish tartibi

1. Yangi holatni avval `tests/mock_oss.py` ga kirit va yiqiladigan test yoz, keyin kodni tuzat.
2. `.venv/bin/python -m pytest -q -n 8 tests` (haqiqiy Chrome ochiladi, internet kerak emas).
3. Bot yangi kodni `./bot.sh restart` dan keyin oladi. Restart ishni uzadi va parollarni unutadi: avval
   `./bot.sh log 3` dan bot bo'sh turganini ko'r.
