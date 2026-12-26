"""СТП'ning lokal nusxasi (testlar uchun), sahifa tuzilishi jonli saytdan olingan (2026-12-26).

"skin" a — jonli saytdagidek, b — ehtimoliy boshqa holat: ijrochilar ro'yxati yopiq, panelning jadvali sarlavhasidan
oldin almashadi, qidiruv payti ham «Готов» turadi.
Holatni o'zgartirgan har bir so'rov `calls` ga yoziladi: test aynan nima bosilganini tekshiradi.
"""

from __future__ import annotations

import asyncio
import json
import random
from dataclasses import dataclass, field

from aiohttp import web

# O'ylab topilgan ismlar. Ro'yxat jonli saytdagidek uzun: sahifada bir vaqtda faqat bir qismi turadi
EXECUTORS = [f"{family} {name}" for name in ("Вали Каримович", "Тўлқин Рустам ўғли", "Санжар Олимович", "Икром Шухрат угли")
             for family in ("Алиев", "Ғаниев", "Ботиров", "Давронов", "Эшматов", "Тошматов", "Холматов")]
EXECUTORS.insert(12, "Инфосистемы ТЕСТ")
REMOVAL = "Линейный цех. Снятие (демонтаж линии/обрудования)"
LOGIN, PASSWORD = "Uztelecom\\test.user", "p#1&2'q"
FILTER = "АНГОР Тумани"


@dataclass
class Task:
    id: str
    number: str
    line: str
    kind: str = REMOVAL
    date: str = "21.12.2026 09:00:00"  # saytda ham ko'p vazifada bir xil
    done: str = ""
    cancelled: str = ""
    remark: str = ""  # sarlavhadagi boshqa izoh
    result: bool = False  # oynada «Результат» ham so'raladi: ijrochilar yopiq keladi, bo'sh qolsa saqlanmaydi
    who: str = ""  # «Исполнители» ustuni. Oldindan biriktirilgan bo'lsa, oyna ijrochi tanlatmaydi
    filter: str = FILTER  # qaysi filtrda ko'rinadi
    executors: list[str] = field(default_factory=lambda: list(EXECUTORS))


class MockOss:
    def __init__(self, tasks: list[Task], skin: str = "a", latency: float = 0.12, port: int = 0) -> None:
        self.tasks = {t.id: t for t in tasks}
        self.skin, self.latency, self.port = skin, latency, port
        self.calls: list[dict] = []
        self.logins: list[tuple[str, str]] = []
        self.sessions: dict[str, str] = {}  # cookie -> login
        self.accounts = {LOGIN: PASSWORD}
        self.filters: dict[str, str] = {}  # login -> kirganda turadigan filtri
        self.only_open = False  # filtr yopilgan vazifani ko'rsatmaydi: saqlangach ro'yxatdan chiqib ketadi
        self.folded = False  # har qidiruvda jadval guruhlari yopiq keladi
        self.hidden: list[str] = []  # xodim jadvalda yashirgan ustunlar
        self.panel_lag = 0.0  # tafsilot paneli shuncha kech keladi, soniya
        self.deaf = False  # lupa bosiladi, lekin qidiruv ishlamaydi
        self.blink: set[str] = set()  # shu raqamlarning birinchi qidiruvi bo'sh keladi
        self.searched: list[str] = []
        self.save_mode = "ok"  # ok | lost (saqlanadi, javob kelmaydi) | reject (xato, oyna ochiq qoladi)
        self.wrong_dialog = False  # galochka oldin tanlangan vazifaning oynasini ochadi
        self.drop_on: str | None = None  # shu raqam qidirilganda sessiya o'ladi va ekran qotadi
        self.redirect: str | None = None
        self.login_error = "Неверный логин или пароль"
        self.form_lag = 300  # kirish oynasi shuncha ms dan keyin qayta chiziladi va yozilganini o'chiradi
        self._rng = random.Random(7)

    async def __aenter__(self) -> MockOss:
        app = web.Application()
        app.add_routes([
            web.get("/", self._page), web.post("/login", self._login), web.get("/search", self._search),
            web.get("/task/{id}", self._task), web.post("/act", self._act), web.get("/filter", self._filter),
        ])
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", self.port)
        await site.start()
        self.port = self._runner.addresses[0][1]
        self.url = f"http://localhost:{self.port}/"
        return self

    async def __aexit__(self, *exc) -> None:
        await self._runner.cleanup()

    async def _lag(self) -> None:
        await asyncio.sleep(self.latency * self._rng.uniform(0.5, 2.5))

    def _known(self, request: web.Request) -> bool:
        return request.cookies.get("sid") in self.sessions

    async def _page(self, request: web.Request) -> web.Response:
        if self.redirect:
            raise web.HTTPMovedPermanently(self.redirect)
        state = {
            "skin": self.skin, "in": self._known(request), "wrong": self.wrong_dialog, "onlyOpen": self.only_open,
            "folded": self.folded, "hidden": self.hidden, "deaf": self.deaf, "formLag": self.form_lag,
        }
        return web.Response(text=PAGE.replace("%STATE%", json.dumps(state)), content_type="text/html")

    async def _login(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.logins.append((body["login"], body["password"]))
        if self.accounts.get(body["login"]) != body["password"]:
            return web.json_response({"error": self.login_error}, status=401)
        sid = f"s{len(self.logins)}"
        self.sessions[sid] = body["login"]
        response = web.json_response({})
        response.set_cookie("sid", sid)
        return response

    async def _filter(self, request: web.Request) -> web.Response:
        await self._lag()
        return web.json_response(self.filters.get(self.sessions[request.cookies["sid"]], FILTER))

    async def _search(self, request: web.Request) -> web.Response:
        await self._lag()
        number = request.query["number"]
        self.searched.append(number)
        if number == self.drop_on:
            self.drop_on = None
            self.sessions.clear()
        if not self._known(request):
            return web.json_response({}, status=401)
        if number in self.blink:
            self.blink.remove(number)
            return web.json_response([])
        return web.json_response([
            vars(t) for t in self.tasks.values()
            if t.number == number and t.filter == request.query["filter"] and not (self.only_open and t.done)
        ])

    async def _task(self, request: web.Request) -> web.Response:
        await self._lag()
        await asyncio.sleep(self.panel_lag)
        return web.json_response(vars(self.tasks[request.match_info["id"]]))

    async def _act(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.calls.append(body | {"window": request.cookies.get("sid")})
        await self._lag()
        if body["action"] != "complete":
            return web.json_response({})
        task = self.tasks[body["id"]]
        if self.save_mode == "reject" or task.result and not body["result"]:
            return web.json_response({"error": "Ошибка выполнения"}, status=400)
        task.done, task.who = "25.12.2026 12:05", ", ".join(body["executors"]) or task.who
        return web.json_response({}, status=503 if self.save_mode == "lost" else 200)


PAGE = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>СТП 5.6.3</title><style>
body{margin:0;font:13px Arial} .top{background:#222;color:#aaa;height:32px;display:flex;justify-content:space-between}
.main{display:flex} .left{width:540px} .right{flex:1;min-width:0} button{padding:3px;height:25px;border:0}
.icon{display:inline-block;width:17px;height:17px;background:#59c} [disabled] .icon{background:#ccc}
.datagrid{max-height:260px;overflow:auto;border:1px solid #abc} table{white-space:nowrap}
td,th{max-width:200px;overflow:hidden;text-overflow:ellipsis;text-align:left;padding:3px 8px;min-width:20px}
.btn-chromeless-primary{display:block;max-width:777px} .nav a{padding:0 8px}
.modal,.shade{position:fixed;inset:0;background:#0008} .modal-dialog,.login{width:360px;margin:150px auto;background:#fff;padding:10px}
.virtual-container{height:200px;overflow:auto} .virtual-container>div{box-sizing:border-box} .listbox-item{height:25px}
.tree{position:fixed;left:45%;top:45%;background:#fff;border:1px solid #abc} .checkbox-input.checked{outline:2px solid #06a} [hidden]{display:none!important}
</style></head><body>
<div id="login" class="login"><h3>Авторизация</h3>
  <div><label>Язык</label><select><option>Русский (Россия)</option></select></div>
  <div><label>Сервер</label><select><option>СТП продуктив</option></select></div>
  <div><label>Логин</label><div><input id="u"></div></div>
  <div><label>Пароль</label><div><input id="p" type="password"><span title="Показать пароль"></span></div></div>
  <label class="checkbox"><input type="checkbox" class="checkbox-input"><span>Запомнить</span></label>
  <div id="lerr" hidden><div class="bg-danger">Ошибка</div><div class="textarea-wrapper readonly"><textarea readonly></textarea></div></div>
  <button id="enter">Войти</button></div>
<div id="app" hidden>
<div class="top"><span id="state">Готов</span><span><a>Задания</a> <a>Заявки</a> <a>Инциденты</a> <a>Клиенты</a> <a>WFM</a></span></div>
<div class="main"><div class="left">
  <div><label>Фильтр</label> <input id="filter" class="inner-input"><button data-act="search"><div class="icon"></div></button>
    <button title="Сохранить фильтр" data-act="savefilter"><div class="icon"></div></button>
    <button title="Очистить фильтр" data-act="clear"><div class="icon"></div></button></div>
  <div><a>Фильтр</a> <a>Ресурсы</a> <a>Исполнители</a> <a>Легенда</a></div>
  <div><b>Основные</b></div><div id="fields"></div>
  <div><label><input type="checkbox">Активные</label></div>
  <div>Задание</div><div>Статус задания</div><div>Время выполнения</div></div>
<div class="right"><div><button id="fresh" data-act="refresh"><div class="icon"></div></button>
  <button title="Экспортировать" data-act="export"><div class="icon"></div></button>
  <button title="Свернуть" data-act="fold"><div class="icon"></div></button>
  <button title="Развернуть" data-act="unfold"><div class="icon"></div></button> <span id="count">Заданий: 0</span></div>
  <div id="grid"></div><div id="pane"></div></div></div></div>
<div id="modals"></div>
<script>
const site = %STATE%, $ = s => document.querySelector(s);
const S = {filter: {}, name: '', list: [], open: true, sel: null, prev: null, dead: false};
const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
const state = t => { if (site.skin === 'a') $('#state').textContent = t; };
$('#login').hidden = site.in; $('#app').hidden = !site.in;
let alive = false;                             // shungacha yozilgani serverga yetib bormaydi
setTimeout(() => { alive = true; $('#u').value = $('#p').value = ''; }, site.formLag);
const refuse = text => { $('#lerr textarea').value = text; $('#lerr').hidden = false; };
$('#enter').onclick = async () => {
  if (!alive || !$('#u').value || !$('#p').value) { refuse('Не указан логин или пароль'); return; }
  const r = await fetch('/login', {method: 'POST', body: JSON.stringify({login: $('#u').value, password: $('#p').value})});
  if (r.ok) { $('#login').hidden = true; $('#app').hidden = false; loadFilter(); } else refuse((await r.json()).error);
};
const stamp = () => { $('#fresh').title = `Обновлено в ${new Date().toLocaleTimeString('ru')} (${performance.now().toFixed(3)})`; };
async function loadFilter() {                  // kechikib keladi va hamma maydonni o'z holatiga qaytaradi
  S.name = await (await fetch('/filter')).json(); $('#filter').value = S.name; S.filter = {};
  document.querySelectorAll('[data-f]').forEach(e => { e.value = ''; }); stamp();
}
if (site.in) loadFilter();
$('#fields').innerHTML = [['№ задания', 'Идентификатор задания'], ['Номер заявки', 'Номер заявки'],
  ['№ внешний', 'Внешний номер заявки'], ['№ Л/С', 'Лицевой счёт'], ['Клиент', ''], ['Адрес', ''], ['Ресурс', '']]
  .map(([l, t]) => `<div title="${t}"><label>${l}</label> <span><input class="inner-input" data-f="${l}"></span></div>`).join('');
// Blazor @bind kabi: qiymat faqat change'da olinadi. Lupa filtr o'zgargandagina yonadi, Enter qidirmaydi
document.addEventListener('change', e => { if (e.target.dataset.f) {
  S.filter[e.target.dataset.f] = e.target.value; $('[data-act=search]').disabled = false; } });
document.addEventListener('click', e => {
  const b = e.target.closest('[data-act]'); if (!b || S.dead || b.disabled) return;
  const a = b.dataset.act;
  if (a === 'search') search();
  else if (a === 'complete') dialog();
  else if (a === 'row') select(b.dataset.id);
  else if (a === 'unfold') { S.open = true; grid(); }
  else act({action: a, id: S.sel && S.sel.id});
});
const act = b => fetch('/act', {method: 'POST', body: JSON.stringify(b)});
async function search() {
  if (S.dead || site.deaf) return; state('Загрузка'); $('[data-act=search]').disabled = true;
  const r = await fetch('/search?' + new URLSearchParams({number: S.filter['№ внешний'] || '', filter: S.name}));
  if (!r.ok) { S.dead = true; return; }        // Blazor circuit uzilgandagidek: ekran turadi, hech narsa ishlamaydi
  S.list = await r.json(); S.open = !site.folded; $('#count').textContent = 'Заданий: ' + S.list.length;
  grid(); stamp(); state('Готов');
}
const table = (heads, rows) => `<div class="datagrid"><table class="table"><thead><tr>${heads.map(h =>
  `<th class="datagrid-column"><div><span class="cell-padding">${h}</span></div></th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>`;
const row = (cells, attrs = '') => `<tr class="datagrid-row" ${attrs}>${cells.map(c =>
  `<td class="datagrid-cell" title="${esc(c)}"><div class="datagrid-cell-content"><span class="cell-padding">${esc(c)}</span></div></td>`).join('')}</tr>`;
const COLUMNS = {'': t => '', 'Внешний номер': t => t.number, 'Дата обращения': t => '20.12.2026 06:23', 'Дата задания': t => t.date,
  'Срок заявки': t => '25.12.2026 18:00', 'Исполнители': t => t.who, 'Тип задания': t => t.kind,
  'Адрес': t => 'Сурхондарё вилояти, Ангор тумани', 'Ресурс': t => 'Линия ' + t.line, 'Логин Интернет': t => t.number};
function grid() {
  const heads = Object.keys(COLUMNS).filter(h => !site.hidden.includes(h));
  const group = `<tr class="datagrid-row"><td class="datagrid-cell-group" colspan="${heads.length}">Подразделение ЭАТС-312 (${S.list.length})</td></tr>`;
  $('#grid').innerHTML = table(heads, S.list.length ? group + (S.open ? S.list : [])
    .map(t => row(heads.map(h => COLUMNS[h](t)), `data-act="row" data-id="${t.id}"`)).join('') : '');
}
const TOOLS = [['Обновить', 'refresh'], ['Блокировать', 'lock'], ['Разблокировать', 'unlock'], ['Выполнить', 'complete'],
  ['Запретить/снять запрет на изменение', 'deny'], ['Передать в другое подразделение', 'forward'], ['Изменить состав исполнителей', 'assign'],
  ['Снять исполнителей с выбранных заданий', 'unassign'], ['Автоматический подбор исполнителей', 'auto'], ['Взять в работу', 'take']];
async function select(id) {                    // javob kelguncha eski sarlavha turaveradi, b'da jadvali bo'shab
  if (site.skin === 'b' && $('#pane tbody')) $('#pane tbody').innerHTML = '';
  const t = await (await fetch('/task/' + id)).json(); S.prev = S.sel; S.sel = t;
  const final = (t.done ? ` (выполнено ${t.done})` : '') + (t.cancelled ? ` (отменено ${t.cancelled})` : ''), off = final ? 'disabled' : '';
  const head = esc(`${t.kind} от ${t.date} до 25.12.2026 18:00${final}${t.remark}`);
  $('#pane').innerHTML = `<button class="btn-chromeless btn-chromeless-primary" title="${head}"><span class="text-truncate">${head}</span></button><div>`
    + TOOLS.map(([title, act], i) => `<button class="btn-chromeless" title="${title}" data-act="${act}" ${i ? off : ''}><div class="icon"></div></button>`).join('')
    + `</div><div class="nav"><a>Данные</a><a>Инциденты</a><a>Исполнители</a><a>Комментарии</a><a>История</a></div>`
    + table(['', '<button title="Свернуть"></button><button title="Развернуть"></button><span>Атрибут</span>', 'Значение'], [
      ['Важная информация', 'Требуется снятие линии ' + t.line], ['ЛС', '1921100000'], ['Клиент', 'TESTOV TEST'],
      ['Контактная информация', 'TESTOV TEST к\\т:900000000'], ['Линия', t.line]].map(r => row(['', ...r])).join(''));
}
function dialog() {
  const t = site.wrong && S.prev ? S.prev : S.sel, unfolded = site.skin === 'a' && !t.result;
  $('#modals').innerHTML = `<div class="modal fade show" role="dialog"><div class="modal-dialog"><div class="modal-content">
   <div class="modal-header"><h6 class="modal-title">Выполнение задания ${t.id}</h6> <button title="Развернуть"></button></div>
   <div class="modal-body">${t.who ? '' : `<div>Для выполнения необходимо назначить исполнителя</div>
   <div class="expander ${unfolded ? 'expanded' : ''}"><div class="expander-header" id="pick"><div class="icon"></div><span>Выберите исполнителя</span></div>
   <div class="expander-content" ${unfolded ? '' : 'hidden'}><div class="scrollcontainer virtual-container"><div id="people"></div></div></div></div>`}
   ${t.result ? `<label class="label">Результат</label><div class="textbox-wrapper"><input class="inner-input" type="text" id="result">
     <button type="button" class="textbox-button" id="drop"><span class="icon"></span></button></div>` : ''}
   <textarea placeholder="Комментарий к выполнению задания"></textarea><div id="derr"></div></div>
   <div class="modal-footer"><button class="btn" id="ok"><span class="text-truncate">Сохранить</span></button>
   <button class="btn" id="no"><span class="text-truncate">Отмена</span></button></div></div></div></div>`;
  const close = () => { $('#modals').innerHTML = ''; };
  const list = $('.virtual-container'), picked = new Set(), lag = () => 60 + Math.random() * 200;
  let version = 0, result = '';
  if (t.result) $('#drop').onclick = () => setTimeout(() => {      // papkalar tanlanmaydi, faqat oxirgi ikkitasi
    $('#modals').insertAdjacentHTML('beforeend', '<div class="tree"></div>');
    ['Единый справочник шифров повреждений', 'Контроль возврата оборудования', 'Выполнен демонтаж/ Возврат выполнен',
     'Выполнен демонтаж/ Возврат не выполнен'].forEach((text, i) => {
      $('.tree').insertAdjacentHTML('beforeend', `<div><span>${text}</span></div>`);
      if (i > 1) $('.tree').lastChild.onclick = () => setTimeout(() => { result = $('#result').value = text; $('.tree').remove(); }, lag());
    });
  }, lag());
  // Virtual ro'yxat: sahifada faqat ko'rinadigan qismi turadi, surilganda elementlar server javobidan keyin boshqa odamga o'tadi
  const render = () => {
    version++;
    const from = Math.max(Math.floor(list.scrollTop / 25) - 3, 0), part = t.executors.slice(from, from + 14), box = $('#people');
    box.style.cssText = `padding-top:${from * 25}px;height:${(t.executors.length - from) * 25}px`;
    while (box.children.length > part.length) box.lastChild.remove();
    while (box.children.length < part.length) box.insertAdjacentHTML('beforeend',
      '<div class="listbox-item"><label class="checkbox"><input type="checkbox" class="checkbox-input"><span></span></label></div>');
    part.forEach((n, i) => { const e = box.children[i].querySelector('input'); e.nextSibling.textContent = n;
      e.checked = picked.has(n); e.classList.toggle('checked', e.checked); });
  };
  if (list) list.onscroll = () => setTimeout(render, lag());
  if (list) list.onchange = e => {                       // ro'yxat shu orada qayta chizilsa, bosilgani yo'qoladi
    const name = e.target.nextSibling.textContent, seen = version;
    setTimeout(() => { if (seen !== version) return; picked.delete(name) || picked.add(name); render(); }, lag());
  };
  if (list) setTimeout(render, 300);
  if (list) $('#pick').onclick = () => { $('.expander-content').hidden = !$('.modal .expander').classList.toggle('expanded'); };
  $('#no').onclick = close;
  $('#ok').onclick = async () => {
    const who = [...picked];
    if (!who.length && !t.who) { $('#derr').textContent = 'Не выбран исполнитель'; return; }
    const r = await act({action: 'complete', id: t.id, executors: who, comment: $('.modal textarea').value, result});
    if (r.status === 400) { $('#derr').textContent = (await r.json()).error; return; }
    if (!r.ok) { S.dead = true; return; }
    close();
    if (site.onlyOpen) { await search(); $('#pane').innerHTML = ''; } else select(t.id);
  };
}
</script></body></html>"""
