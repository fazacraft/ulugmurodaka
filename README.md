# oss-bot

СТП (oss.uztelecom.uz) dagi vazifalarni ro'yxat bo'yicha yopadi. Har ish alohida: Telegram'ga login, parol va raqamlar ro'yxati ketma-ket yuboriladi (boshqa chatdan forward qilsa ham bo'ladi). Bot shu login bilan kiradi va har bir raqam uchun:

`№ внешний` → lupa → qator → yashil galochka → tasodifiy ijrochi («Инфосистемы»dan boshqa) → «Сохранить» → saytda «выполнено» chiqqanini tekshirish.

Oxirida Excel hisobot keladi: raqam, natija, vazifa ID, ijrochi, vaqt.

> **Holat (2026-12-26):** jonli saytda katta ro'yxatda ishlatilgan. Yopilganlaridan tasodifiy 60 tasi saytdan qayta o'qildi, hammasi mos chiqdi. Bitta raqamga 4 oynada 1 soniya, 8 oynada 0,5 soniya ketadi.

## O'rnatish

```sh
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt
cp .env.example .env    # BOT_TOKEN va ALLOWED_IDS
```

Google Chrome o'rnatilgan bo'lishi kerak. Bot sayt ochiladigan tarmoqdagi kompyuterda ishlaydi: ba'zi Wi-Fi tarmoqlar saytni google.com ga o'tkazib yuboradi, telefon hotspotida esa ochiladi. Telegram Serverless (`tgcloud`) to'g'ri kelmaydi: u yerda brauzer yo'q.

## Bitta ish

| Yuboriladi | Misol | Bot nima qiladi |
|---|---|---|
| sayt manzili (o'zgargan bo'lsa) | `https://…` | eslab qoladi, keyingi loginlar ham shu manzilda |
| login | `uztelecom\v.aliyev` | yangi ish boshlaydi; avvalgi ishning tugmalari o'z logini bilan qoladi |
| parol | | o'qiydi va xabarni chatdan o'chiradi |
| raqamlar | xlsx, csv, txt yoki matn | «Sinov» va «Yopish» tugmalarini chiqaradi. Fayldan «Внешний номер» va (bo'lsa) «Дата задания» ustunlari olinadi |

- Bitta xabarda har birini alohida qatorga yozsa ham bo'ladi. Domensiz login uchun avval `/login`.
- Parol faqat xotirada turadi: faylga va logga yozilmaydi, bot qayta yoqilsa unutiladi.
- Xato parol bir marta sinaladi, keyin bot to'g'risini so'raydi. Ro'yxatni qayta yuborish shart emas.
- Har ish toza Chrome oynasida ochiladi, oldingi xodimning sessiyasi qolmaydi. Yopishda bitta login bilan `WORKERS` ta oyna ishlaydi: birinchisi ko'rinadi, qolganlari orqada. Raqam faqat bitta oynaga tushadi.
- Ijrochisi oldindan biriktirilgan vazifa o'sha ijrochi bilan yopiladi.
- Saytdagi «Фильтр»ga bot tegmaydi, akkauntda turgani qoladi.
- Bir raqamda bir nechta vazifa bo'lsa, bot turi `TASK_TYPE` va sanasi fayldagi «Дата задания» bilan bir xil bo'lgan yagona vazifani oladi, qolganiga tegmaydi. Faylda sana bo'lib, saytda boshqa sana tursa, vazifa yopilmaydi.
- Saytdagi jadvalda «Внешний номер» ustuni ko'rinib turishi kerak. «Дата задания», «Тип задания» va «Ресурс» yashirilgan bo'lsa ham ishlaydi.
- To'xtagan ishning qolganini bot o'zi yana taklif qiladi.
- Bir nechta odam ishlatsa bo'ladi (`ALLOWED_IDS`): har kimning logini va ro'yxati alohida. Ishlar esa bittalab bajariladi, `/stop` kimniki bo'lsa ham hozirgi ishni to'xtatadi.

## Birinchi marta

1. Botga login, parol va ro'yxatni yuborib «Sinov»ni bosing. Bot ro'yxat bo'ylab yurib, uchta **«yopsa bo'ladi»** topganda to'xtaydi (ko'pi bilan 20 ta raqam ko'radi). Hech narsa saqlanmaydi.
2. Login va parolni, keyin «yopsa bo'ladi» chiqqan bitta raqamni matn qilib yuboring, «Yopish»ni bosing va saytdan tekshiring. Keyin to'liq ro'yxat (login bilan parolni qayta yuborish shart emas).

Sinov har qadamda (yopishda faqat birinchi raqamda) `data/inspect/` ga ekran rasmi va elementlar ro'yxatini yozadi, selektorlar shular bo'yicha `app/oss.py` boshida tuzatiladi. JSON'da abonent ma'lumoti yopilgan, **PNG'da ochiq**: hech kimga yubormang. Keyingi ish eskilarini o'chiradi.

## Ishlatish

```sh
./bot.sh start | stop | restart | status | log

# Telegram'siz. Parol alohida so'raladi; --login berilmasa ochilgan oynada o'zingiz kirasiz
.venv/bin/python cli.py run royxat.xlsx --login 'uztelecom\v.aliyev'           # sinov
.venv/bin/python cli.py run royxat.xlsx --login 'uztelecom\v.aliyev' --save    # haqiqatan yopadi
.venv/bin/python cli.py verify royxat.xlsx --login 'uztelecom\v.aliyev'        # yopilganlaridan 60 tasini saytdan qayta o'qiydi
.venv/bin/python cli.py report royxat.xlsx                                     # butun ro'yxat bo'yicha Excel
```

Claude Code uchun: ro'yxatni yopish tartibi `.claude/skills/oss-yopish/SKILL.md` da, kodni o'zgartirish qoidalari `CLAUDE.md` da.

| Natija | Ma'nosi |
|---|---|
| yopildi | saytda «выполнено» ko'rindi yoki vazifa ochiqlar ro'yxatidan chiqdi (qaysi biri «Izoh»da) |
| avvaldan yopilgan | saytda «выполнено» turibdi, bot tegmadi |
| saytda bekor qilingan | saytda «отменено» turibdi, yopib bo'lmaydi |
| topilmadi | ikki marta qidirildi, shu login va filtrda bunday vazifa yo'q |
| qo'lda ko'rish kerak | turi yoki sanasi ro'yxatdagidek emas, mos vazifa bittadan ko'p, mos ijrochi yo'q yoki sayt «Результат» (uskuna qaytarilganmi) so'rayapti; aynan qaysi biri «Izoh»da. «Результат» javobi oldindan ma'lum bo'lsa: `--returned yes` yoki `no`, bot uchun `.env` da `RETURNED` |
| tasdiqlanmadi | saqlash bosildi, lekin holatini o'qib bo'lmadi; saytdan qarang |
| xato | saqlanmadi, ro'yxatni qayta yuborsa bo'ladi |

Ro'yxatni qayta yuborish xavfsiz: yopilganlar o'tkazib yuboriladi. Ketma-ket 5 xatoda ish to'xtaydi. Hamma natija `data/journal.db` da.

## Test

```sh
.venv/bin/python -m pytest -q -n 8 tests    # lokal nusxa + Chrome, jonli saytga chiqmaydi
```
