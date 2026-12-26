---
name: oss-yopish
description: >-
  Uztelecom СТП/OSS saytida (oss.uztelecom.uz) ro'yxatdagi vazifalarni yopish: har bir tashqi raqam (№ внешний)
  uchun «Выполнить» → ijrochi → «Сохранить», keyin saytdan qayta tekshirish va Excel hisobot. User login, parol va
  raqamlar ro'yxatini (Excel, chat skrinshoti yoki matn) tashlab «shuni qil», «yopib ber», «davom et»
  desa, buyurtmachidan yangi ro'yxat yoki qolgan raqamlar bo'yicha javob kelsa, yopilganlarini tekshirish yoki
  hisobot so'ralsa, shu skill'ni ishlat, «skill» yoki «oss» so'zi aytilmasa ham. Telegram bot kodini yozish yoki
  tuzatish uchun emas.
---

# СТП ro'yxatini yopish

Buyurtmachi login, parol va tashqi raqamlar ro'yxatini beradi, har bir raqamdagi vazifani saytda yopish kerak.
Hamma ish `~/personal_project/oss-bot` dagi `cli.py` orqali bo'ladi, buyruqlar shu papkadan yuriladi.
Bu ishlab turgan tizim va yopilgan vazifani ortga qaytarish yo'li noma'lum, shuning uchun tartib shunday: sinov, 10 ta,
tekshiruv, keyin qolgani.

## Kelishilgan qoidalar

- Ijrochi tasodifiy, faqat «Инфосистемы» emas. Izoh yozilmaydi.
- Ijrochisi oldindan biriktirilgan vazifa o'sha ijrochi bilan yopiladi.
- Faqat uchta narsa kerak: login, parol, ro'yxat. Hudud, manzil yoki filtr so'rama.
- `--save` faqat user shu ro'yxatni yopishni aniq aytgan bo'lsa («qil», «bajar», «yop»). Aytmagan bo'lsa, sinovni
  o'tkazib, natijasi bilan birga so'ra.
- Parolni faylga, xotiraga va javobga yozma. Sayt parolni rad etsa, qayta urinma: akkaunt bloklanishi mumkin,
  userdan to'g'risini so'ra.

## Buyruqlar

Kirish ma'lumoti har buyruqda qayta beriladi. Skrinshotda kelgan bo'lsa (chatdagi rasmlar:
`ls -t /private/tmp/claude-*/*/*/images/*.png`), parolni ko'zda ko'chirma, skript uni rasmdan o'zi o'qib uzatadi:

```sh
cd ~/personal_project/oss-bot && HEADLESS=true .venv/bin/python .claude/skills/oss-yopish/scripts/rasmdan.py RASM.png -- \
  .venv/bin/python cli.py run ROYXAT.xlsx
```

Avval `--` siz yurgizib, chiqqan login va parol shaklini rasm bilan solishtir. Matn bo'lib kelgan bo'lsa:

```sh
cd ~/personal_project/oss-bot && OSS_LOGIN='uztelecom\v.aliyev' OSS_PASSWORD='…' HEADLESS=true .venv/bin/python cli.py run ROYXAT.xlsx
```

Quyida qisqalik uchun faqat `cli.py` qismi yozilgan.

## Tartib

1. **Tarmoq.** `curl -s -o /dev/null -m 10 -w '%{http_code} %{redirect_url}\n' https://oss.uztelecom.uz/` 200 bersin.
   google.com ga o'tkazsa, tarmoq to'g'ri kelmaydi: userdan telefon hotspotiga ulanishni so'ra.
2. **Bot band emasmi.** `tail -3 data/bot.log`: oxirgi ish «boshlandi» bo'lib, «ish tugadi» chiqmagan bo'lsa, kut.
   Bir ro'yxatni bot va `cli.py` bir vaqtda yopmasin.
3. **Sinov:** `run ROYXAT.xlsx`. Hech narsa saqlamaydi, uchta «yopsa bo'ladi» topguncha yuradi. Topilmasa yoki
   xato chiqsa, davom etma, sababini `data/inspect/` dagi ekranlardan ko'r.
4. **Birinchi 10 ta:** `echo ha |` bilan `run ROYXAT.xlsx --save --limit 10`, keyin `verify ROYXAT.xlsx`.
   Hammasi mos chiqsagina davom et.
5. **Qolgani, fonda:** `run ROYXAT.xlsx --save > LOG 2>&1` (yana `echo ha |` bilan), 4 ta oynada ketadi. 300 tadan
   ko'p bo'lsa `--workers 8`, undan oshirma. Userga taxminiy vaqtni ayt: bitta raqamga 4 oynada 1 soniya, 8 oynada 0,5.
   Mac yopilmasin, tarmoq uzilmasin. Shu payt test yoki boshqa og'ir ish yurgizma, sayt javobi kechikib xato ko'payadi.
6. **Xato yoki tasdiqlanmagani qolsa,** 5-buyruqni yana bir marta yurgiz: yopilganlarini o'zi o'tkazib yuboradi.
7. **Tekshiruv:** `verify ROYXAT.xlsx` (tasodifiy 60 tasi). Keyin `report ROYXAT.xlsx`: butun ro'yxat
   bo'yicha Excel `data/reports/` da.

To'xtatish: `pkill -INT -f '^[^ ]*[Pp]ython cli.py run'`. Har oyna joriy raqamini tugatadi, keyin qolganidan davom
ettirsa bo'ladi. `kill -9` saqlashni yarmida uzib qo'yishi mumkin.

## Natijalar

| Natija | Nima qilinadi |
|---|---|
| avvaldan yopilgan, saytda bekor qilingan | hech narsa, hisobotda soni aytiladi |
| qo'lda: «Результат» ham so'ralyapti | sayt uskuna qaytarilganini so'rayapti, buni faqat odam biladi. Sonini aytib userdan so'ra. Javobi bilan qayta yurgiz: `--returned no` (Возврат не выполнен) yoki `--returned yes`. Oldingi ro'yxatning javobini ishlatma |
| qo'lda: turi yoki sanasi boshqa, bir nechta vazifa | bot ataylab tegmagan. Raqamini va izohini userga ber |
| topilmadi | ikki marta qidirilgan. Boshqa filtr yoki loginni o'zing sinama, buyurtmachidan so'raladi |
| tasdiqlanmadi | saqlash bosilgan, holati o'qilmagan. 6-qadam uni saytdan qayta o'qiydi |

Hal qilinmaganlari Excel'ning «Hal qilinmagan» varag'ida sababi bilan turadi.

## Hisobot

Userga qisqa jadval (yopildi, avvaldan yopilgan, bekor, topilmadi, qaror kerak), tekshiruv natijasi va Excel yo'li.
Buyurtmachiga yuborishga tayyor matnni ham ber, savollar bo'lsa raqamlari bilan. Namuna (sonlari o'ylab topilgan):

> Assalomu alaykum! royxat.xlsx dagi 500 ta raqamni ko'rib chiqdik: 320 tasini yopdik, 160 tasi avvaldan yopilgan,
> 8 tasi bekor qilingan ekan. 12 tasi shu loginda topilmadi, ro'yxati Excel'ning «Hal qilinmagan» varag'ida. Ular boshqa filtr yoki boshqa loginda bo'lishi mumkinmi?

Hisobotda raqam, vazifa ID va ijrochi bor, uni faqat buyurtmachiga yuborsa bo'ladi. User bergan ro'yxat va
`data/inspect/*.png` da abonentlarning ma'lumoti ochiq: hech qayerga yuborma, joylama va git'ga qo'shma.

## Sayt o'zgargan bo'lsa

`cli.py inspect RAQAM` har qadamning ekranini va elementlarini `data/inspect/` ga yozadi, saqlamaydi. Selektorlar
`app/oss.py` boshida. O'zgarishni avval sinov nusxasiga (`tests/mock_oss.py`) kirit, keyin kodni tuzat va
`.venv/bin/python -m pytest -q -n 8 tests` yurgiz. Jonli saytda `--save` bilan sinama.

Yangi holat yoki user qarori chiqsa, `data/ish-logi.md` ga yoz, doimiysini shu faylga ham qo'sh. Oldingi ishlarning
raqamlari va sayt haqidagi topilmalar o'sha logda.
