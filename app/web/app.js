// Media Buyer OS — Brain: интерфейс (без сборки, vanilla JS). Внешний контент всегда экранируется.
const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const fmt = (v, d = 2) => v === null || v === undefined || v === "" ? "—" : (typeof v === "number" ? (Math.abs(v) >= 1000 ? v.toLocaleString("ru-RU", {maximumFractionDigits: 0}) : v.toLocaleString("ru-RU", {maximumFractionDigits: d})) : esc(v));
const _urlToken = new URLSearchParams(location.search).get("token");
if (_urlToken) { localStorage.setItem("mbb_token", _urlToken); history.replaceState(null, "", location.pathname + location.hash); }
let TOKEN = localStorage.getItem("mbb_token") || "";
let STATUS = null;
let CONV_ID = null;

async function api(path, opts = {}) {
  const headers = {Authorization: "Bearer " + TOKEN, ...(opts.headers || {})};
  let body = opts.body;
  if (body && !(body instanceof FormData)) { headers["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  const r = await fetch("/api" + path, {method: opts.method || (body ? "POST" : "GET"), headers, body});
  if (r.status === 401) { logout(); throw new Error("Требуется вход"); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(typeof data === "object" ? JSON.stringify(data.detail ?? data) : data);
  return data;
}
function logout() { localStorage.removeItem("mbb_token"); TOKEN = ""; $("#app").classList.add("hidden"); $("#login").classList.remove("hidden"); }
function modal(html) { $("#modalBody").innerHTML = html; $("#modal").classList.remove("hidden"); }
function closeModal() { $("#modal").classList.add("hidden"); }
const safeUrl = (u) => (/^(https?:\/\/|\/#)/i.test(String(u || "")) ? u : "#");
function tag(text, cls = "") { return `<span class="tag ${cls}">${esc(text)}</span>`; }
function testTag(x) { return x ? tag("ТЕСТ", "t-test") : ""; }
function errBox(e) { return `<div class="err">${esc(e.message || e)}</div>`; }
async function guard(el, fn) { try { await fn(); } catch (e) { el.insertAdjacentHTML("beforeend", errBox(e)); } }

const SECTIONS = [
  ["РАБОТА", null],
  ["home", "Главная"], ["mytasks", "Мои задачи"], ["agent", "AI-агент"],
  ["БИБЛИОТЕКИ", null],
  ["creatives", "Креативы"], ["approaches", "Подходы"], ["landings", "Лендинги"], ["knowledge", "База знаний"],
  ["АНАЛИТИКА", null],
  ["reco", "Рекомендации"], ["cranalytics", "Рейтинг креативов"], ["lanalytics", "Рейтинг лендингов"], ["funnel", "Воронка"], ["experiments", "Эксперименты"], ["reports", "Сводка и Telegram"], ["aio", "AIO (трекер)"],
  ["КОМАНДА", null],
  ["weeek", "WEEEK"], ["team", "Команда"], ["research", "Новости (Research)"],
  ["СИСТЕМА", null],
  ["memory", "Память агента"], ["integrations", "Подключения"], ["settings", "Настройки"],
];

function renderNav() {
  const cur = location.hash.slice(1).split("/")[0] || "home";
  $("#nav").innerHTML = SECTIONS.map(([id, name, stage]) => name === null ? `<div class="grp">${id}</div>` :
    `<a href="#${id}" class="${cur === id ? "on" : ""}">${name}${stage ? `<span class="stage">${stage}</span>` : ""}</a>`).join("");
}

async function boot() {
  try { STATUS = await api("/status"); } catch { return; }
  $("#login").classList.add("hidden"); $("#app").classList.remove("hidden");
  $("#sideFoot").innerHTML = `${esc(STATUS.user.name)} · ${esc(STATUS.user.role)}<br>режим: ${esc(STATUS.agent_mode)}<br><a href="#" onclick="logout();return false">выйти</a>`;
  const b = [];
  if (STATUS.test_mode) b.push("ТЕСТОВЫЙ РЕЖИМ: интеграции без ключей работают через имитацию. Тестовые данные помечены «ТЕСТ» и не являются результатами реальных кампаний.");
  if (!STATUS.integrations.llm.connected) b.push("LLM не подключён: анализ и агент работают в упрощённом режиме (задайте ANTHROPIC_API_KEY в .env).");
  if (STATUS.pending_actions) b.push(`Ожидают подтверждения: ${STATUS.pending_actions} действ. → AI Agent`);
  $("#banner").innerHTML = b.map((x) => `<div class="banner">${esc(x)}</div>`).join("");
  route();
}
window.addEventListener("hashchange", route);

function route() {
  renderNav();
  const [sec, arg] = location.hash.slice(1).split("/");
  const v = $("#view");
  v.innerHTML = "<div class='muted'>Загрузка…</div>";
  const fn = VIEWS[sec || "home"] || VIEWS.home;
  guard(v, () => fn(v, arg ? decodeURIComponent(arg) : null));
}

// ---------------- Главная ----------------
const VIEWS = {};
VIEWS.home = async (v) => {
  const d = await api("/dashboard");
  const r = d.report, t = r.totals_7d;
  v.innerHTML = `<h1>Главная</h1>
  <div class="grid g4">
    ${[["Расход 7д", t.spend], ["Регистрации 7д", t.registrations], ["FTD 7д", t.ftd], ["Revenue 7д", t.revenue]].map(([l, x]) => `<div class="card kpi"><div class="v">${fmt(x)}</div><div class="l">${l}</div></div>`).join("")}
  </div>
  <div class="muted small" style="margin:6px 0">${esc(r.note)} Период: ${esc(r.period)}</div>
  <h2>Что сделать сегодня <a class="small" href="#reco">все рекомендации →</a></h2><div id="homeReco"><span class="muted">…</span></div>
  <div class="grid g3">
    <div class="card"><h2>Аналитические выводы</h2>${d.insights.map((i) => `<div>${tag(i.epistemic_status, i.verified ? "t-ok" : "t-warn")} ${esc(i.title)}</div>`).join("") || "<span class='muted'>нет</span>"}</div>
    <div class="card"><h2>Активные задачи</h2>${d.active_tasks.map((t) => `<div class="tlink" onclick="openTask('${esc(t.id)}')">${testTag(t.is_test)}<span class="mono">${esc(t.id)}</span> ${esc(t.title)} <span class="muted">${esc(t.due ? String(t.due).slice(0, 10) : "")}</span></div>`).join("") || "<span class='muted'>нет</span>"}</div>
    <div class="card"><h2>Технические проблемы</h2>
      <div>Лендинги, high-замечаний: <b>${r.landing_issues}</b></div>
      <div>Креативы на проверке требований: <b>${r.creatives_pending_review}</b></div>
      <div>Просроченные задачи: <b>${r.tasks.overdue}</b></div></div>
    <div class="card"><h2>Новые материалы</h2>${d.recent_creatives.map((c) => `<div><a href="#creatives/${esc(c.code)}">${esc(c.code)}</a> ${esc(c.title)} ${testTag(c.is_test)}</div>`).join("") || "<span class='muted'>нет</span>"}</div>
    <div class="card"><h2>Недавние эксперименты</h2>${d.experiments.map((e) => `<div class="mono">${esc(e.code)} ${tag(e.status)}</div><div class="small muted">${esc(e.hypothesis)}</div>`).join("") || "<span class='muted'>нет</span>"}</div>
    <div class="card"><h2>Лучшие креативы</h2>${r.top_creatives.map((x) => `<div><a href="#creatives/${esc(x.creative)}">${esc(x.creative)}</a> ${tag(x.category, "t-ok")}</div>`).join("") || "<span class='muted'>нет данных за период</span>"}</div>
  </div>
  <h2>Диалог с агентом</h2><div class="card mini-chat" id="miniChat"></div>`;
  chatWidget($("#miniChat"), true);
  api("/recommendations?days=30").then((x) => { $("#homeReco").innerHTML = x.items.slice(0, 3).map(recoCard).join("") || "<span class='muted'>Пока нечего: загрузи статистику.</span>"; }).catch(() => { $("#homeReco").innerHTML = ""; });
};

// ---------------- Агент ----------------
VIEWS.agent = async (v) => {
  v.innerHTML = `<h1>AI-агент</h1><div class="row small">${["Мои задачи", "Сводка", "Что сделать сегодня?", "Рейтинг креативов", "Рейтинг лендов", "Воронка за 7 дней", "Кто чем занят", "Помощь"].map((q) => `<button class="sec" onclick="quickAsk('${q}')">${q}</button>`).join("")}</div>
  <div class="grid" style="grid-template-columns:1fr 320px"><div class="card" id="chatBox"></div>
  <div><div class="card"><h2>Ожидают подтверждения</h2><div id="pending"></div></div>
  <div class="card" style="margin-top:10px"><h2>Диалоги</h2><div id="convs"></div><button class="sec" onclick="CONV_ID=null;route()">Новый диалог</button></div></div></div>`;
  chatWidget($("#chatBox"), false);
  await loadPending();
  const convs = await api("/agent/conversations");
  $("#convs").innerHTML = convs.slice(0, 20).map((c) => `<div><a href="#" onclick="CONV_ID=${c.id};route();return false">#${c.id} ${esc(c.title)}</a></div>`).join("");
};
function quickAsk(q) { const ta = $("#chatBox textarea"); if (!ta) return; ta.value = q; $("#chatBox button").click(); }
async function loadPending() {
  const p = (await api("/agent/pending")).filter((x) => x.status === "pending");
  const el = $("#pending"); if (!el) return;
  el.innerHTML = p.map((x) => `<div class="card" style="margin-bottom:6px"><div><b>#${x.id}</b> ${esc(x.summary)}</div><details><summary class="small muted">подробности</summary><pre>${esc(JSON.stringify(x.params, null, 1))}</pre></details>
    <button onclick="decide(${x.id},true)">Подтвердить</button> <button class="sec" onclick="decide(${x.id},false)">Отклонить</button></div>`).join("") || "<span class='muted'>нет</span>";
}
async function decide(id, approve) {
  try { const r = await api(`/agent/pending/${id}`, {body: {approve}}); alertBox(approve ? "Выполнено: " + JSON.stringify(r.result) : "Отклонено"); } catch (e) { alertBox(e.message); }
  loadPending();
}
function alertBox(text) { modal(`<pre>${esc(text)}</pre>`); }
async function chatWidget(el, mini) {
  el.innerHTML = `<div class="chat" style="${mini ? "height:auto" : ""}"><div class="log"></div><div class="inp"><textarea placeholder="Например: Поставь таск на три креатива под Бразилию в формате интервью"></textarea><button>Отправить</button></div></div>`;
  const log = $(".log", el), ta = $("textarea", el), btn = $("button", el);
  if (CONV_ID && !mini) {
    const msgs = await api(`/agent/conversations/${CONV_ID}`);
    msgs.forEach((m) => addMsg(log, m.role, m.text, m.tool_calls));
  }
  const send = async () => {
    const text = ta.value.trim(); if (!text) return;
    ta.value = ""; addMsg(log, "user", text); btn.disabled = true;
    try {
      const r = await api("/agent/chat", {body: {message: text, conversation_id: CONV_ID}});
      CONV_ID = r.conversation_id; addMsg(log, "assistant", r.reply, r.tool_calls);
      if (r.tool_calls?.some((c) => c.status === "pending_confirmation")) loadPending();
    } catch (e) { addMsg(log, "assistant", "Ошибка: " + e.message); }
    btn.disabled = false;
  };
  btn.onclick = send;
  ta.onkeydown = (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(); };
}
function addMsg(log, role, text, calls) {
  const d = document.createElement("div"); d.className = "msg " + role;
  d.innerHTML = esc(text) + (calls?.length ? `<div class="calls">${calls.map((c) => tag(c.tool + (c.status !== "ok" ? " · " + c.status : ""), c.status === "error" ? "t-bad" : "")).join("")}</div>` : "");
  log.appendChild(d); log.scrollTop = log.scrollHeight;
}

// ---------------- Креативы ----------------
VIEWS.creatives = async (v, code) => {
  if (code) return creativeCard(v, code);
  v.innerHTML = `<h1>Креативы</h1>
  <div class="row"><input class="grow" id="q" placeholder="Поиск обычным языком: «видео до двух минут на португальском», «похожие на BR_041»">
  <input id="fgeo" placeholder="GEO" size="4"><select id="fkind"><option value="">тип</option>${["video", "image", "script", "text", "reference", "source", "ad"].map((k) => `<option>${k}</option>`).join("")}</select>
  <button id="go">Искать</button><button id="bulk">+ Загрузить пачкой</button><button class="sec" id="up">+ Один креатив</button><button class="sec" id="imp">Импорт папки</button><button class="sec" id="cmp">Сравнить отмеченные</button></div>
  <div id="qban"></div><div id="meta" class="muted small"></div><div class="card"><table><thead><tr><th></th><th>Код</th><th>Название</th><th>Тип</th><th>GEO/язык</th><th>Подход</th><th>Длит.</th><th>Анализ</th><th>Права</th><th>Требования</th></tr></thead><tbody id="rows"></tbody></table></div>`;
  const load = async () => {
    const q = $("#q").value, p = new URLSearchParams({q, geo: $("#fgeo").value, kind: $("#fkind").value});
    const r = await api("/creatives?" + p);
    $("#meta").textContent = r.mode !== "list" ? `режим: ${r.mode}; фильтры: ${JSON.stringify(r.applied_filters)}` : "";
    $("#rows").innerHTML = r.results.map((c) => `<tr class="click" onclick="if(event.target.type!=='checkbox')location.hash='creatives/${esc(c.code)}'">
      <td><input type="checkbox" value="${esc(c.code)}"></td><td class="mono">${esc(c.code)} ${testTag(c.is_test)}</td><td>${esc(c.title)}${c.version > 1 ? ` <span class="tag">v${c.version}</span>` : ""}</td><td>${esc(c.kind)}</td>
      <td>${esc(c.geo || "—")}/${esc(c.language || "—")}</td><td>${esc(c.approach || "—")}</td><td class="num">${fmt(c.duration_sec, 1)}</td>
      <td>${tag(c.analysis_status, c.analysis_status === "done" ? "t-ok" : c.analysis_status === "failed" ? "t-bad" : "")}</td>
      <td>${tag(c.rights_status, ["owned", "licensed"].includes(c.rights_status) ? "t-ok" : c.rights_status === "unknown" ? "t-warn" : "t-bad")}</td>
      <td>${tag(c.compliance_status, c.compliance_status === "needs_review" ? "t-warn" : "")}</td></tr>`).join("") || "<tr><td colspan=10 class='muted'>пусто</td></tr>";
  };
  $("#go").onclick = () => guard(v, load); $("#q").onkeydown = (e) => e.key === "Enter" && guard(v, load);
  $("#up").onclick = uploadForm; $("#imp").onclick = importForm; $("#bulk").onclick = bulkForm; queueBanner($("#qban"));
  $("#cmp").onclick = () => { const codes = [...document.querySelectorAll("#rows input:checked")].map((x) => x.value); if (codes.length < 2) return alertBox("Отметьте минимум 2 креатива"); compareView(codes); };
  await load();
};
const MEDIA_RE = /\.(mp4|mov|m4v|webm|avi|mkv|jpe?g|png|gif|webp)$/i;
async function filesFromDrop(items) {
  const out = [];
  const walk = (entry) => new Promise((res) => {
    if (entry.isFile) entry.file((f) => { out.push(f); res(); }, () => res());
    else if (entry.isDirectory) {
      const r = entry.createReader(); const all = [];
      const read = () => r.readEntries(async (ents) => { if (!ents.length) { for (const e of all) await walk(e); res(); } else { all.push(...ents); read(); } }, () => res());
      read();
    } else res();
  });
  const entries = [...items].map((i) => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  for (const e of entries) await walk(e);
  return out;
}
function bulkForm() {
  let files = [];
  modal(`<h1>Загрузить креативы пачкой</h1>
  <div id="drop" style="border:2px dashed var(--line);border-radius:8px;padding:28px;text-align:center;margin-bottom:10px">
    <b>Перетащи сюда файлы или целую папку</b><br><span class="muted small">видео и картинки: mp4, mov, webm, jpg, png…</span><br><br>
    <label class="btn" style="cursor:pointer">Выбрать файлы<input id="bf" type="file" multiple accept="video/*,image/*" style="display:none"></label>
    <label class="btn" style="cursor:pointer;margin-left:8px">Выбрать папку<input id="bd" type="file" webkitdirectory multiple style="display:none"></label>
  </div>
  <div class="small muted">Общие поля для всей пачки (можно не заполнять: GEO и код программа попробует взять из имени файла, например BR_041_interview.mp4)</div>
  <form id="bform" class="grid g2" onsubmit="return false">
    <label class="f">GEO<input name="geo" placeholder="BR"></label><label class="f">Язык<input name="language" placeholder="pt"></label>
    <label class="f">Формат<input name="format" placeholder="interview / ugc / news"></label><label class="f">Исполнитель<input name="performer"></label>
    <label class="f">Оффер<input name="offer"></label><label class="f">Права<select name="rights_status">${["unknown", "owned", "licensed", "restricted", "expired"].map((k) => `<option>${k}</option>`).join("")}</select></label>
    <label class="f">Теги (через запятую)<input name="tags"></label><label style="align-self:end"><input type="checkbox" name="queue" checked> сразу поставить на анализ (в фоне)</label>
  </form>
  <div class="row"><button id="bgo" disabled>Загрузить</button><span id="bsum" class="muted small">файлы не выбраны</span></div>
  <div id="blist" style="max-height:340px;overflow:auto"></div>`);
  const setFiles = (list) => {
    files = [...list].filter((f) => MEDIA_RE.test(f.name));
    const skipped = list.length - files.length;
    $("#bsum").textContent = files.length ? `выбрано файлов: ${files.length}${skipped ? `, пропущено не-медиа: ${skipped}` : ""}` : "подходящих файлов нет";
    $("#bgo").disabled = !files.length;
    $("#blist").innerHTML = files.map((f, i) => `<div class="kv small" id="bi${i}"><span>${esc(f.webkitRelativePath || f.name)}</span><span class="muted">${(f.size / 1048576).toFixed(1)} МБ · ждёт</span></div>`).join("");
  };
  $("#bf").onchange = (e) => setFiles(e.target.files);
  $("#bd").onchange = (e) => setFiles(e.target.files);
  const drop = $("#drop");
  drop.ondragover = (e) => { e.preventDefault(); drop.style.borderColor = "var(--acc)"; };
  drop.ondragleave = () => { drop.style.borderColor = "var(--line)"; };
  drop.ondrop = async (e) => { e.preventDefault(); drop.style.borderColor = "var(--line)"; setFiles(await filesFromDrop(e.dataTransfer.items)); };
  $("#bgo").onclick = async () => {
    const common = Object.fromEntries(new FormData($("#bform")));
    $("#bgo").disabled = true; let done = 0, dup = 0, err = 0, next = 0;
    const mark = (i, html) => { $(`#bi${i} span:last-child`).innerHTML = html; };
    const worker = async () => {
      while (next < files.length) {
        const i = next++; const f = files[i];
        mark(i, "<span class='muted'>загружаю…</span>");
        const fd = new FormData(); fd.append("file", f);
        for (const k of ["geo", "language", "format", "performer", "offer", "rights_status", "tags"]) if (common[k]) fd.append(k, common[k]);
        fd.append("analyze", "false"); fd.append("queue_analysis", common.queue ? "true" : "false");
        try {
          const r = await api("/creatives/upload", {body: fd});
          if (r.created) { done++; mark(i, `${tag(r.creative.code, "t-ok")} ${r.queued ? "<span class='muted'>в очереди на анализ</span>" : ""}`); }
          else { dup++; mark(i, `${tag("уже есть: " + r.creative.code, "t-warn")}`); }
        } catch (e) { err++; mark(i, `${tag("ошибка", "t-bad")} <span class="small">${esc(e.message)}</span>`); }
        $("#bsum").textContent = `готово ${done + dup + err} из ${files.length}: новых ${done}, дублей ${dup}, ошибок ${err}`;
      }
    };
    await Promise.all([worker(), worker()]);
    $("#bsum").innerHTML += ` <a href="javascript:void(0)" onclick="closeModal();route()">закрыть и обновить список</a>`;
  };
}
async function queueBanner(el) {
  const q = await api("/creatives/queue").catch(() => null);
  if (!q) return;
  const c = q.counts;
  el.innerHTML = c.queued + c.running ? `<div class="banner">Анализ в фоне: осталось ${c.queued + c.running}, готово ${c.done}${c.error ? `, с ошибкой ${c.error}` : ""}. Можно спокойно работать дальше.</div>` : (c.error ? `<div class="small muted">Анализ: ${c.error} с ошибкой.</div>` : "");
  if (c.queued + c.running) setTimeout(() => { if (document.body.contains(el)) { queueBanner(el); } }, 5000);
}
function uploadForm() {
  modal(`<h1>Загрузить креатив</h1><form id="uf" class="grid g2">
  <label class="f">Файл<input type="file" name="file"></label><label class="f">Название<input name="title"></label>
  <label class="f">Тип<select name="kind"><option value="">авто</option>${["video", "image", "script", "text", "reference", "source", "ad"].map((k) => `<option>${k}</option>`).join("")}</select></label>
  <label class="f">GEO<input name="geo" placeholder="BR"></label><label class="f">Язык<input name="language" placeholder="pt"></label>
  <label class="f">Формат<input name="format" placeholder="interview / ugc / news"></label><label class="f">Исполнитель<input name="performer"></label>
  <label class="f">Оффер<input name="offer"></label><label class="f">Новая версия креатива (код родителя)<input name="parent_code"></label>
  <label class="f">Права<select name="rights_status">${["unknown", "owned", "licensed", "restricted", "expired"].map((k) => `<option>${k}</option>`).join("")}</select></label>
  <label class="f">Теги (через запятую)<input name="tags"></label>
  <label class="f" style="grid-column:1/-1">Текст / сценарий<textarea name="text_content"></textarea></label>
  <div><button>Загрузить и проанализировать</button></div></form><div id="ures"></div>`);
  $("#uf").onsubmit = async (e) => {
    e.preventDefault(); $("#ures").innerHTML = "<span class='muted'>Загрузка и анализ (видео может обрабатываться до нескольких минут)…</span>";
    try { const r = await api("/creatives/upload", {body: new FormData(e.target)}); closeModal(); location.hash = "creatives/" + r.creative.code; }
    catch (err) { $("#ures").innerHTML = errBox(err); }
  };
}
function importForm() {
  modal(`<h1>Импорт из локальной папки</h1><p class="muted">Разрешены только папки из IMPORT_ROOTS (и STORAGE_DIR/inbox). Дубликаты по содержимому пропускаются.</p>
  <div class="row"><input id="ifold" class="grow" placeholder="/data/creatives/2026-12"><input id="igeo" placeholder="GEO" size="4"><label><input type="checkbox" id="ian" checked> анализировать</label><button id="igo">Импортировать</button></div><div id="ires"></div>`);
  $("#igo").onclick = async () => {
    $("#ires").innerHTML = "<span class='muted'>Импорт…</span>";
    try { const r = await api("/creatives/import/local", {body: {folder: $("#ifold").value, geo: $("#igeo").value || null, analyze: $("#ian").checked}}); $("#ires").innerHTML = `<pre>${esc(JSON.stringify(r, null, 1))}</pre>`; }
    catch (e) { $("#ires").innerHTML = errBox(e); }
  };
}
function descRows(desc) {
  if (!desc) return "";
  const names = {format: "Формат подачи", topic: "Тема", hook: "Хук", intro: "Вступление", main: "Основная часть", arguments: "Аргументация", product_demo: "Демонстрация продукта", cta: "CTA", editing_pace: "Темп монтажа", visual_style: "Визуальный стиль", subtitles: "Субтитры"};
  return `<table>${Object.entries(names).map(([k, n]) => { const f = desc[k] || {}; return `<tr><th style="width:150px">${n}</th><td>${esc(f.value)} ${f.needs_review ? tag("проверить", "t-warn") : ""}<div class="small muted">${esc(f.evidence || "")} ${esc(f.timecode || "")} ${f.confidence != null ? "· уверенность " + fmt(f.confidence) : ""}</div></td></tr>`; }).join("")}</table>`;
}
async function creativeCard(v, code) {
  const c = await api("/creatives/" + encodeURIComponent(code));
  const a = c.analysis || {}, d = a.description, tr = c.transcript || {}, st = c.statistics || {};
  v.innerHTML = `<h1><a href="#creatives">Креативы</a> / ${esc(c.code)} ${testTag(c.is_test)}</h1>
  <div class="grid g2"><div class="card"><h2>Карточка</h2><table>
    ${[["Название", c.title], ["Тип", c.kind], ["GEO / язык", `${c.geo || "—"} / ${c.language || "—"}`], ["Формат", c.format], ["Подход", c.approach], ["Оффер", c.offer], ["Исполнитель", c.performer], ["Версия", c.version], ["Источник", c.source], ["Создан", c.created_at], ["Первый запуск", c.first_launch_at], ["Длительность", c.duration_sec], ["Права", c.rights_status + (c.rights_notes ? " · " + c.rights_notes : "")]].map(([k, x]) => `<tr><th style="width:140px">${k}</th><td>${fmt(x)}</td></tr>`).join("")}
    </table>${c.has_file ? `<p><a href="/api/creatives/${esc(c.code)}/file" onclick="return dl(this)">Открыть файл</a></p>` : ""}
    <div class="row"><button onclick="reanalyze('${esc(c.code)}')">Переанализировать</button><button class="sec" onclick="editCreative('${esc(c.code)}')">Редактировать</button><button class="sec" onclick="archive('${esc(c.code)}')">${c.status === "active" ? "В архив" : "Из архива"}</button></div></div>
  <div class="card"><h2>Классификация подхода</h2>${(c.classifications || []).map((x) => `<div>${esc(x.approach)} — <span class="score">${fmt(x.confidence)}</span> ${tag(x.method)} ${x.confirmed ? tag("подтверждено", "t-ok") : `<button class="sec" onclick="confirmApproach('${esc(c.code)}',${x.approach_id})">Подтвердить</button>`}<div class="small muted">${esc(x.rationale)}</div></div>`).join("") || "<span class='muted'>нет</span>"}
    <h2>Проверка рекламных требований</h2>${tag(c.compliance_status, c.compliance_status === "needs_review" ? "t-warn" : "")}
    ${(c.compliance_notes || []).map((f) => `<div>${tag(f.severity, f.severity === "high" ? "t-bad" : "t-warn")} ${esc(f.issue)} <span class="muted mono">${esc(f.timecode || "")}</span> <span class="small muted">${esc(f.match || "")}</span></div>`).join("")}
    <div class="small muted">Автоматические находки требуют ручной проверки.</div>
    <h2>Версии</h2>${(c.versions || []).map((x) => `<div><a href="#creatives/${esc(x.code)}">${esc(x.code)}</a> v${x.version} ${esc(x.title)}</div>`).join("")}
    <h2>Связи</h2>${(c.links || []).map((l) => `<div>${tag(l.kind)} ${esc(l.ref)} <span class="muted">${esc(l.note)}</span></div>`).join("") || "<span class='muted'>нет</span>"}</div></div>
  ${a.keyframes?.length ? `<h2>Ключевые кадры (${a.scene_stats?.count} сцен, ${fmt(a.scene_stats?.cuts_per_min)} склеек/мин)</h2><div class="kf" id="kf"></div>` : ""}
  ${d ? `<h2>Структурное описание ${tag(a.method)}</h2><div class="card">${descRows(d)}
    ${(d.blocks || []).length ? `<h2>Смысловые блоки</h2>${d.blocks.map((b) => `<div><span class="mono">${fmt(b.start, 1)}–${fmt(b.end, 1)}</span> <b>${esc(b.name)}</b> ${esc(b.summary)}</div>`).join("")}` : ""}
    ${(d.claims || []).length ? `<h2>Рекламные утверждения</h2>${d.claims.map((x) => `<div><span class="mono">${esc(x.timecode)}</span> ${esc(x.text)} ${x.verifiable ? "" : tag("непроверяемо", "t-warn")}</div>`).join("")}` : ""}
    ${(d.not_determinable || []).length ? `<div class="small muted">Не определено: ${esc(d.not_determinable.join(", "))}</div>` : ""}</div>` : ""}
  ${(a.notes || []).length ? `<div class="small muted">${a.notes.map(esc).join("<br>")}</div>` : ""}
  <h2>Транскрипция ${tr.provider ? tag(tr.provider) : ""} ${tr.language ? tag(tr.language) : ""} ${tr.needs_review ? tag("авто, проверить", "t-warn") : ""}</h2>
  <div class="card">${tr.error ? `<div class="muted">${esc(tr.error)}</div>` : ""}${(tr.segments_ru || tr.segments || []).map((s) => `<div><span class="mono muted">${fmt(s.start, 1)}–${fmt(s.end, 1)}</span> ${esc(s.text)}${s.ru ? `<div class="small muted">${esc(s.ru)}</div>` : ""}</div>`).join("") || (c.text_content ? `<pre>${esc(c.text_content)}</pre>` : "")}</div>
  <h2>Статистика</h2><div class="card">${st.has_data ? statTable(st) : `<span class="muted">${esc(st.note || "нет")}</span>`}</div>
  <h2>Комментарии</h2><div class="card">${(c.comments || []).map((x) => `<div><b>${esc(x.author)}</b> <span class="muted small">${esc(x.at)}</span><div>${esc(x.text)}</div></div>`).join("")}
  <div class="row"><input id="cm" class="grow" placeholder="Комментарий"><button onclick="addComment('${esc(c.code)}')">Добавить</button></div></div>`;
  if (a.keyframes?.length) loadKeyframes(c.code, a.keyframes);
}
async function loadKeyframes(code, frames) {
  for (const f of frames) {
    const r = await fetch(`/api/creatives/${encodeURIComponent(code)}/keyframes/${encodeURIComponent(f.file)}`, {headers: {Authorization: "Bearer " + TOKEN}});
    if (!r.ok) continue;
    const img = document.createElement("img"); img.src = URL.createObjectURL(await r.blob()); img.title = f.time + " с";
    $("#kf")?.appendChild(img);
  }
}
async function dl(a) { const r = await fetch(a.href, {headers: {Authorization: "Bearer " + TOKEN}}); window.open(URL.createObjectURL(await r.blob())); return false; }
function statTable(st) {
  const m = st.metrics || {};
  const keys = [["spend", "Spend"], ["impressions", "Impr."], ["cpm", "CPM"], ["ctr", "CTR %"], ["link_ctr", "Link CTR %"], ["cpc", "CPC"], ["hook_rate", "Hook %"], ["hold_p50", "Hold 50%"], ["lpv", "LPV"], ["leads", "Leads"], ["registrations", "Regs"], ["ftd", "FTD"], ["cpl", "CPL"], ["cpa_ftd", "CPA FTD"], ["revenue", "Revenue"], ["profit", "Profit"], ["roi", "ROI %"], ["roas", "ROAS"]];
  return `<div class="small muted">Источники: ${esc((st.sources || []).join(", "))}; конверсии из: ${esc(st.conversion_source)}; сопоставление: ${esc((st.mapping || []).join(", "))}; период ${esc(st.first_day)} — ${esc(st.last_day)} ${st.has_test_data ? tag("ТЕСТОВЫЕ ДАННЫЕ", "t-test") : ""}</div>
  <table><tr>${keys.map(([, n]) => `<th>${n}</th>`).join("")}</tr><tr>${keys.map(([k]) => `<td class="num">${fmt(m[k])}</td>`).join("")}</tr></table>`;
}
async function reanalyze(code) { modal("<div class='muted'>Анализ…</div>"); try { const r = await api(`/creatives/${code}/analyze`, {body: {force: true}}); closeModal(); route(); } catch (e) { modal(errBox(e)); } }
async function archive(code) { await api(`/creatives/${code}/archive`, {method: "POST"}); route(); }
async function confirmApproach(code, id) { await api(`/creatives/${code}/approach`, {body: {approach_id: id}}); route(); }
async function addComment(code) { await api(`/creatives/${code}/comments`, {body: {text: $("#cm").value}}); route(); }
async function editCreative(code) {
  const c = await api("/creatives/" + code);
  const fields = ["title", "geo", "language", "format", "performer", "offer", "rights_status", "rights_notes", "compliance_status", "first_launch_at"];
  modal(`<h1>${esc(code)}</h1><form id="ef" class="grid g2">${fields.map((f) => `<label class="f">${f}<input name="${f}" value="${esc(c[f] ?? "")}"></label>`).join("")}<div><button>Сохранить</button></div></form>`);
  $("#ef").onsubmit = async (e) => { e.preventDefault(); const body = {}; new FormData(e.target).forEach((x, k) => { if (x !== "") body[k] = x; }); try { await api(`/creatives/${code}`, {method: "PATCH", body}); closeModal(); route(); } catch (err) { $("#ef").insertAdjacentHTML("beforeend", errBox(err)); } };
}
async function compareView(codes) {
  modal("<div class='muted'>Сравнение…</div>");
  try {
    const r = await api("/creatives/compare", {body: {codes}}); const s = r.summary;
    const rows = ["format", "approach", "duration_sec", "hook", "cta", "editing_pace", "visual_style", "landings", "test_period"];
    modal(`<h1>Сравнение креативов ${tag(s.method)}</h1><div class="card" style="overflow:auto"><table><tr><th></th>${r.table.map((t) => `<th>${esc(t.code)}</th>`).join("")}</tr>
    ${rows.map((k) => `<tr><th>${k}</th>${r.table.map((t) => `<td>${fmt(Array.isArray(t[k]) ? t[k].join(", ") : t[k])}</td>`).join("")}</tr>`).join("")}
    ${["spend", "ctr", "hook_rate", "registrations", "ftd", "cpa_ftd", "roi"].map((k) => `<tr><th>${k}</th>${r.table.map((t) => `<td class="num">${fmt(t.stats?.[k])}</td>`).join("")}</tr>`).join("")}</table></div>
    ${[["Факты", s.facts], ["Гипотезы", s.hypotheses], ["Возможные объяснения", s.possible_explanations], ["Ограничения", s.limitations]].map(([n, xs]) => `<h2>${n}</h2>${(xs || []).map((x) => `<div>• ${esc(x)}</div>`).join("") || "<span class='muted'>—</span>"}`).join("")}
    ${s.next_test ? `<h2>Следующий тест</h2><div>${esc(s.next_test)}</div>` : ""}`);
  } catch (e) { modal(errBox(e)); }
}

// ---------------- Подходы ----------------
VIEWS.approaches = async (v, id) => {
  if (id) {
    const a = await api("/approaches/" + id);
    v.innerHTML = `<h1><a href="#approaches">Approach Library</a> / ${esc(a.name)}</h1><div class="grid g2"><div class="card"><table>
    ${[["Описание", a.description], ["GEO", (a.geos || []).join(", ")], ["Форматы", (a.formats || []).join(", ")], ["Характеристики подачи", a.delivery_traits], ["Инструкции", a.instructions], ["Условия применения", a.conditions], ["Ограничения платформ", a.platform_limits], ["Референсы", (a.references || []).join(", ")]].map(([k, x]) => `<tr><th style="width:170px">${k}</th><td>${fmt(x)}</td></tr>`).join("")}</table></div>
    <div class="card"><h2>Креативы</h2>${a.creatives.map((c) => `<div><a href="#creatives/${esc(c.code)}">${esc(c.code)}</a> ${esc(c.title)}</div>`).join("") || "—"}
    <h2>Эксперименты</h2>${a.experiments.map((e) => `<div class="mono">${esc(e.code)} ${tag(e.status)} ${esc(e.conclusion)}</div>`).join("") || "—"}
    <h2>Статистика</h2>${a.statistics ? statTable({metrics: a.statistics}) : "—"}</div></div>`;
    return;
  }
  const r = await api("/approaches");
  v.innerHTML = `<h1>Подходы</h1><div class="row"><input id="aq" class="grow" placeholder="Поиск по смыслу"><button id="ago">Искать</button><button class="sec" id="anew">+ Подход</button><button class="sec" id="amerge">Объединить</button><button class="sec" id="acat">+ Категория</button></div>
  <div class="card"><table><thead><tr><th>ID</th><th>Название</th><th>Описание</th><th>GEO</th><th>Форматы</th><th>Креативов</th></tr></thead><tbody id="arows">
  ${r.results.map((a) => `<tr class="click" onclick="location.hash='approaches/${a.id}'"><td class="mono">${a.id}</td><td>${esc(a.name)}</td><td class="small">${esc((a.description || "").slice(0, 160))}</td><td>${esc((a.geos || []).join(","))}</td><td>${esc((a.formats || []).join(","))}</td><td class="num">${a.creatives ?? ""}</td></tr>`).join("")}</tbody></table></div>
  <h2>Категории</h2><div class="card">${catTree(r.categories)}</div>`;
  $("#ago").onclick = async () => { const s = await api("/approaches?q=" + encodeURIComponent($("#aq").value)); $("#arows").innerHTML = s.results.map((a) => `<tr class="click" onclick="location.hash='approaches/${a.id}'"><td>${a.id}</td><td>${esc(a.name)}</td><td>${esc(a.description)}</td><td>${esc((a.geos || []).join(","))}</td><td></td><td class="num">${fmt(a.score)}</td></tr>`).join(""); };
  $("#anew").onclick = () => approachForm(r.categories);
  $("#amerge").onclick = () => { modal(`<h1>Объединить подходы</h1><p class="muted">Креативы и эксперименты исходного подхода перейдут в целевой; история сохранится.</p><div class="row"><input id="ms" placeholder="ID исходного"><input id="mt" placeholder="ID целевого"><button id="mgo">Объединить</button></div><div id="mres"></div>`);
    $("#mgo").onclick = async () => { try { $("#mres").innerHTML = `<pre>${esc(JSON.stringify(await api("/approaches/merge", {body: {source_id: +$("#ms").value, target_id: +$("#mt").value}})))}</pre>`; } catch (e) { $("#mres").innerHTML = errBox(e); } }; };
  $("#acat").onclick = async () => { const name = prompt("Название категории"); if (name) { const parent = prompt("ID родительской категории (необязательно)"); await api("/approach-categories", {body: {name, parent_id: parent ? +parent : null}}); route(); } };
};
function catTree(nodes) { return nodes?.length ? `<ul>${nodes.map((n) => `<li>${esc(n.name)} <span class="muted mono">#${n.id}</span>${catTree(n.children)}</li>`).join("")}</ul>` : "<span class='muted'>нет</span>"; }
function approachForm(cats) {
  modal(`<h1>Новый подход</h1><form id="af" class="grid g2"><label class="f">Название<input name="name" required></label>
  <label class="f">Категория<select name="category_id"><option value="">—</option>${flatCats(cats).map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select></label>
  <label class="f" style="grid-column:1/-1">Описание<textarea name="description"></textarea></label>
  <label class="f">GEO (через запятую)<input name="geos"></label><label class="f">Форматы (через запятую)<input name="formats"></label>
  <label class="f">Характеристики подачи<textarea name="delivery_traits"></textarea></label><label class="f">Инструкции<textarea name="instructions"></textarea></label>
  <label class="f">Условия применения<textarea name="conditions"></textarea></label><label class="f">Ограничения платформ<textarea name="platform_limits"></textarea></label>
  <div><button>Создать</button></div></form><div id="ares"></div>`);
  $("#af").onsubmit = async (e) => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    const body = {...f, category_id: f.category_id ? +f.category_id : null, geos: f.geos.split(",").map((x) => x.trim()).filter(Boolean), formats: f.formats.split(",").map((x) => x.trim()).filter(Boolean)};
    const send = async (force) => { const r = await api("/approaches", {body: {...body, force}}); if (r.created) { closeModal(); route(); } else { $("#ares").innerHTML = `<div class="banner">${esc(r.note)}<br>${r.possible_duplicates.map((d) => esc(d.name) + " (" + d.similarity + ")").join(", ")}</div><button id="force">Всё равно создать</button>`; $("#force").onclick = () => send(true); } };
    try { await send(false); } catch (err) { $("#ares").innerHTML = errBox(err); }
  };
}
function flatCats(nodes, out = []) { (nodes || []).forEach((n) => { out.push(n); flatCats(n.children, out); }); return out; }

// ---------------- Лендинги ----------------
VIEWS.landings = async (v, code) => {
  if (code) return landingCard(v, code);
  const [r, mon] = await Promise.all([api("/landings"), api("/landings/monitor")]);
  const lastBy = Object.fromEntries(mon.items.map((x) => [x.code, x.last]));
  const bad = mon.items.filter((x) => x.last && x.last.alerts.length);
  const state = (l) => { const c = lastBy[l.code]; if (!l.url) return "<span class='muted small'>без адреса</span>"; if (!c) return "<span class='muted small'>ещё не проверялся</span>";
    return `${!c.ok ? tag("не работает", "t-bad") : c.alerts.length ? tag("есть проблемы: " + c.alerts.length, "t-warn") : tag("всё ок", "t-ok")} <span class="muted small">${esc(c.checked_at.slice(0, 16).replace("T", " "))}</span>`; };
  v.innerHTML = `<h1>Лендинги</h1><div class="row"><button id="lnew">+ Лендинг</button><button class="sec" id="lnewtask">Задача на новый ленд</button><button class="sec" id="lrun">Проверить все сейчас</button><button class="sec" id="lcmp">Сравнить два ленда / версии</button>
  <span class="small muted">${mon.interval_hours > 0 ? `Автопроверка лендов с адресом: раз в ${mon.interval_hours} ч (пока программа запущена)` : "Автопроверка выключена"}</span></div><div id="lrunres"></div>
  ${bad.length ? `<div class="card" style="border-color:var(--warn);margin-bottom:10px"><h2>⚠️ Требуют внимания (${bad.length})</h2>${bad.map((x) => `<div class="tlink" onclick="location.hash='landings/${esc(x.code)}'"><b>${esc(x.code)}</b> ${esc(x.name)}: ${x.last.alerts.map(esc).join("; ")}</div>`).join("")}</div>` : ""}
  <div class="card"><table><thead><tr><th>Код</th><th>Название</th><th>URL</th><th>GEO</th><th>Тип</th><th>Версий</th><th>Состояние</th></tr></thead><tbody>
  ${r.results.map((l) => `<tr class="click" onclick="location.hash='landings/${esc(l.code)}'"><td class="mono">${esc(l.code)} ${testTag(l.is_test)}</td><td>${esc(l.name)}</td><td class="small">${esc(l.url || "HTML")}</td><td>${esc(l.geo || "")}</td><td>${esc(l.page_type || "")}</td><td class="num">${l.versions}</td><td>${state(l)}</td></tr>`).join("") || "<tr><td colspan=7 class='muted'>пусто</td></tr>"}</tbody></table></div>`;
  $("#lrun").onclick = async (ev) => {
    const b = ev.target; b.disabled = true; b.textContent = "Проверяю… (по 10–30 сек на ленд)";
    try { const x = await api("/landings/monitor/run", {method: "POST"}); $("#lrunres").innerHTML = `<div class="banner">Проверено: ${x.checked}, с проблемами: ${x.with_problems}${x.skipped_without_url ? `, без адреса (пропущены): ${x.skipped_without_url}` : ""}.</div>`; setTimeout(route, 1500); }
    catch (e) { $("#lrunres").innerHTML = errBox(e); b.disabled = false; b.textContent = "Проверить все сейчас"; }
  };
  $("#lnew").onclick = () => {
    modal(`<h1>Новый лендинг</h1><p class="muted">Импорт собственного HTML или анализ разрешённого URL. Формы не отправляются.</p><form id="lf" class="grid g2">
    <label class="f">Название<input name="name" required></label><label class="f">URL<input name="url" placeholder="https://"></label>
    <label class="f">или HTML-файл<input type="file" name="html_file" accept=".html,.htm"></label><label class="f">GEO<input name="geo"></label>
    <label class="f">Язык<input name="language"></label><label class="f">Тип страницы<input name="page_type" placeholder="prelanding / landing / quiz"></label><label class="f">Оффер<input name="offer"></label>
    <div><button>Добавить и проанализировать</button></div></form><div id="lres"></div>`);
    $("#lf").onsubmit = async (e) => { e.preventDefault(); $("#lres").innerHTML = "<span class='muted'>Загрузка…</span>"; try { const r = await api("/landings", {body: new FormData(e.target)}); closeModal(); location.hash = "landings/" + r.landing.code; } catch (err) { $("#lres").innerHTML = errBox(err); } };
  };
  $("#lcmp").onclick = () => compareLandingsUI();
  $("#lnewtask").onclick = () => {
    modal(`<h1>Задача на новый лендинг</h1><p class="muted">Опиши обычными словами, что нужно. Программа подберёт похожие ленды из библиотеки, исполнителя по правилам назначения и соберёт ТЗ.</p>
    <textarea id="nlreq" placeholder="Нужен новый преленд под Бразилию в формате квиза, оффер такой-то, как LP_BR_001 но короче"></textarea><input id="nlgeo" placeholder="GEO (необязательно)" size="6"><div class="row"><button id="nlgo">Подготовить ТЗ</button></div><div id="nlres"></div>`);
    $("#nlgo").onclick = async () => { $("#nlres").innerHTML = "<span class='muted'>Готовлю…</span>"; try { const r = await api("/tasks/prepare", {body: {request: $("#nlreq").value, kind: "landing", geo: $("#nlgeo").value || null}}); showDraft(r, $("#nlres")); } catch (e) { $("#nlres").innerHTML = errBox(e); } };
  };
};
async function landingCard(v, code) {
  const l = await api("/landings/" + code);
  const last = l.history[l.history.length - 1] || {};
  const an = last.analysis || {}, s = last.structure || {}, t = last.tech || {};
  v.innerHTML = `<h1><a href="#landings">Лендинги</a> / ${esc(l.code)} ${testTag(l.is_test)}</h1>
  <div class="row">${l.url ? `<button onclick="lAnalyze('${esc(code)}',true)">Обновить по URL и проанализировать</button>` : ""}<button class="sec" onclick="lAnalyze('${esc(code)}',false)">Переанализировать</button>
  ${l.url ? `<button class="sec" onclick="lCheck('${esc(code)}')">Проверить сейчас (жив ли, скорость, битые ссылки)</button>` : ""}<button class="sec" onclick="lTask('${esc(code)}')">Поставить задачу на доработку</button>${l.history.length >= 2 ? `<button class="sec" onclick="compareLandingsUI('${esc(code)}@${l.history[l.history.length - 2].version}','${esc(code)}@${l.history[l.history.length - 1].version}')">Что поменялось с прошлой версии</button>` : ""}<button class="sec" onclick="compareLandingsUI('${esc(code)}@${last.version ?? 1}')">Сравнить с другим</button></div><div id="lchk"></div>
  <div class="grid g2"><div class="card"><h2>Версия ${last.version ?? "—"} ${tag(an.method || "—")}</h2><table>
  ${[["URL", l.url], ["GEO/язык", `${l.geo || "—"}/${l.language || "—"}`], ["Title", s.title], ["H1", (s.h1 || []).join(" | ")], ["Блоков", (s.blocks || []).length], ["CTA", (s.ctas || []).map((c) => c.text).join(" | ")], ["Формы", (s.forms || []).map((f) => f.fields.map((x) => x.name).join(",")).join(" ; ")], ["Слов", s.word_count], ["Viewport", s.has_viewport_meta ? "да" : "нет"], ["Дисклеймеры", (s.disclaimers_found || []).join(", ") || "не найдены"]].map(([k, x]) => `<tr><th style="width:120px">${k}</th><td>${fmt(x)}</td></tr>`).join("")}</table></div>
  <div class="card"><h2>Технические данные</h2>${t.status ? `<table>${[["HTTP", t.status], ["HTTPS", t.https ? "да" : "нет"], ["Редиректы", (t.redirect_chain || []).map((x) => x.status).join(" → ")], ["Загрузка HTML, с", t.load_time_sec], ["Размер, КБ", t.size_bytes ? Math.round(t.size_bytes / 1024) : null], ["Битые ресурсы", (t.resources?.broken || []).length + " из " + (t.resources?.checked ?? 0)], ["Краулер = пользователь", t.crawler_consistency?.same_content === undefined ? "—" : t.crawler_consistency.same_content ? "да" : "НЕТ"], ["LCP/CLS", t.pagespeed?.available ? `${fmt(t.pagespeed.lab.lcp_ms)} мс / ${fmt(t.pagespeed.lab.cls, 3)}` : (t.pagespeed?.note || "—")]].map(([k, x]) => `<tr><th style="width:170px">${k}</th><td>${fmt(x)}</td></tr>`).join("")}</table>` : "<span class='muted'>Импортирован HTML без URL — технический анализ недоступен</span>"}</div></div>
  <h2>Замечания</h2><div class="card"><table><tr><th>Область</th><th>Проблема</th><th>Данные</th><th>Исправление</th></tr>${(an.issues || []).map((i) => `<tr><td>${tag(i.severity, i.severity === "high" ? "t-bad" : "t-warn")} ${esc(i.area)}</td><td>${esc(i.problem)}</td><td class="small">${esc(i.evidence)}</td><td>${esc(i.fix)}</td></tr>`).join("")}</table>
  ${(an.claim_flags || []).map((f) => `<div>${tag("утверждение", "t-warn")} ${esc(f.issue)}: «${esc(f.match)}»</div>`).join("")}</div>
  ${an.ai ? `<h2>AI-анализ</h2><div class="card"><table>${Object.entries(an.ai).filter(([k]) => !["issues", "claims"].includes(k)).map(([k, x]) => `<tr><th style="width:170px">${esc(k)}</th><td>${fmt(Array.isArray(x) ? x.join(" · ") : x)}</td></tr>`).join("")}</table></div>` : ""}
  <h2>История версий</h2><div class="card">${l.history.slice().reverse().map((h, i, arr) => `<div class="row" style="margin:2px 0"><b>v${h.version}</b> <span class="muted">${esc(h.created_at.slice(0, 16).replace("T", " "))} · ${h.source === "url" ? "снято с сайта" : "загружен HTML"}</span>${i < arr.length - 1 ? ` <a href="javascript:void(0)" class="small" onclick="compareLandingsUI('${esc(code)}@${arr[i + 1].version}','${esc(code)}@${h.version}')">что поменялось</a>` : ""}</div>`).join("")}</div>
  <h2>Статистика</h2><div class="card">${l.statistics.items.length ? statTable(l.statistics.items[0]) : "<span class='muted'>нет данных</span>"}<div class="small muted">${esc(l.statistics.note)}</div></div><div id="lchecks"></div>`;
  drawChecks(code);
}
async function lAnalyze(code, refresh) { modal("<div class='muted'>Анализ…</div>"); try { await api(`/landings/${code}/analyze`, {body: {refresh}}); closeModal(); route(); } catch (e) { modal(errBox(e)); } }
async function compareLandingsUI(preA, preB) {
  const r = await api("/landings");
  const opts = r.results.flatMap((l) => Array.from({length: l.versions}, (_, i) => ({v: `${l.code}@${i + 1}`, n: `${l.code} v${i + 1} — ${l.name}`})));
  const sel = (id, pre) => `<select id="${id}">${opts.map((o) => `<option value="${esc(o.v)}" ${o.v === pre ? "selected" : ""}>${esc(o.n)}</option>`).join("")}</select>`;
  modal(`<h1>Сравнение лендингов</h1><div class="row">Было ${sel("cA", preA)} Стало ${sel("cB", preB || (opts.find((o) => o.v !== preA) || {}).v)} <button id="cGo">Сравнить</button></div><div id="cOut"></div>`);
  const go = async () => {
    $("#cOut").innerHTML = "<span class='muted'>Сравниваю…</span>";
    try {
      const x = await api("/landings/compare", {body: {a: $("#cA").value, b: $("#cB").value}});
      const list = (arr, cls) => arr.length ? arr.map((t) => `<div class="small" style="padding:2px 0">${cls === "add" ? "➕" : "➖"} ${esc(t)}</div>`).join("") : "<span class='muted small'>нет</span>";
      const st = x.stats || {};
      $("#cOut").innerHTML = `<div class="banner">${x.summary.map(esc).join(" · ")}</div>
      <div class="card"><table><tr><th></th><th>${esc(x.a_name)}</th><th>${esc(x.b_name)}</th></tr>${x.numbers.map((n) => `<tr><td>${esc(n.label)}</td><td class="num">${fmt(n.a)}</td><td class="num" style="${n.changed ? "color:var(--warn)" : ""}">${fmt(n.b)}</td></tr>`).join("")}
      <tr><td>Кнопки</td><td class="small">${esc(x.cta_a.join(" | ") || "—")}</td><td class="small">${esc(x.cta_b.join(" | ") || "—")}</td></tr>
      <tr><td>Поля формы</td><td class="small">${esc(x.form_fields_a.join(", ") || "—")}</td><td class="small">${esc(x.form_fields_b.join(", ") || "—")}</td></tr>
      <tr><td>Дисклеймеры</td><td class="small">${esc((x.disclaimers_a || []).join(", ") || "—")}</td><td class="small">${esc((x.disclaimers_b || []).join(", ") || "—")}</td></tr></table></div>
      ${x.text_changed.length ? `<h2>Изменённый текст (${x.text_changed.length})</h2><div class="card">${x.text_changed.map((c) => `<div class="small" style="margin-bottom:6px"><span style="color:var(--bad)">было:</span> ${esc(c.was)}<br><span style="color:var(--ok)">стало:</span> ${esc(c.now)}</div>`).join("")}</div>` : ""}
      <div class="grid g2"><div><h2>Добавлено (${x.text_added.length})</h2><div class="card">${list(x.text_added, "add")}</div></div><div><h2>Убрано (${x.text_removed.length})</h2><div class="card">${list(x.text_removed, "rm")}</div></div></div>
      ${Object.values(st).some(Boolean) ? `<h2>Статистика</h2><div class="small muted">${esc(x.note)}</div><div class="card">${Object.entries(st).map(([k, m]) => `<div><b>${esc(k)}</b>: ${m ? `CR клик→рега ${fmt(m.cr_click_reg)}, CPA ${fmt(m.cpa_ftd)}, депов ${fmt(m.ftd)}` : "нет данных"}</div>`).join("")}</div>` : ""}`;
    } catch (e) { $("#cOut").innerHTML = errBox(e); }
  };
  $("#cGo").onclick = go;
  if (preA && preB) go();
}
async function lCheck(code) {
  $("#lchk").innerHTML = "<span class='muted'>Проверяю…</span>";
  try { const c = await api(`/landings/${code}/check`, {method: "POST"}); $("#lchk").innerHTML = `<div class="banner">${c.alerts.length ? "Найдено: " + c.alerts.map(esc).join("; ") : "Всё ок: страница открывается, проблем не найдено."}</div>`; drawChecks(code); }
  catch (e) { $("#lchk").innerHTML = errBox(e); }
}
async function drawChecks(code) {
  const el = $("#lchecks"); if (!el) return;
  const rows = await api(`/landings/${code}/checks`);
  el.innerHTML = rows.length ? `<h2>История автопроверок</h2><div class="card"><table><tr><th>Когда</th><th>Как</th><th>HTTP</th><th>Скорость, с</th><th>Битых</th><th>Что нашли</th></tr>${rows.map((c) => `<tr><td class="muted">${esc(c.checked_at.slice(0, 16).replace("T", " "))}</td><td>${c.trigger === "schedule" ? "авто" : "вручную"}</td><td>${c.ok ? esc(c.status) : tag(c.status || "нет ответа", "t-bad")}</td><td class="num">${fmt(c.load_time_sec, 2)}</td><td class="num">${c.broken_count ?? "—"}</td><td class="small">${c.alerts.length ? c.alerts.map(esc).join("<br>") : "<span class='muted'>всё ок</span>"}</td></tr>`).join("")}</table></div>` : "";
}
async function lTask(code) { try { const r = await api("/tasks/prepare", {body: {request: "Подготовь задачу на исправление проблем лендинга " + code, kind: "landing_fix", landing_code: code}}); showDraft(r); } catch (e) { alertBox(e.message); } }

// ---------------- Аналитика ----------------
const METRIC_RU = {spend: "Расход", impressions: "Показы", link_clicks: "Клики", clicks: "Клики (все)", lpv: "Просм. ленда", leads: "Лиды", registrations: "Реги", ftd: "Депы", revenue: "Доход",
  ctr: "CTR, %", cr_click_reg: "Клик→рега, %", cr_reg_ftd: "Рега→деп, %", cpa_ftd: "Цена депа", cpa_reg: "Цена реги", cpl: "Цена лида", roi: "ROI, %", profit: "Прибыль"};
const BY_RU = {creative: "Креатив", landing: "Лендинг", combo: "Креатив + ленд", approach: "Подход", format: "Формат", geo: "GEO", account: "Аккаунт", device: "Устройство", version: "Версия креатива", source: "Источник", campaign: "Кампания"};
let STATF = {days: "30", geo: "", from: "", to: ""};
async function filterBar(el, onChange) {
  const f = await api("/stats/filters").catch(() => ({geos: []}));
  el.innerHTML = `<div class="row" style="align-items:center">Период ${[["7", "7 дн"], ["14", "14 дн"], ["30", "30 дн"], ["90", "90 дн"], ["", "всё время"]].map(([d, n]) => `<button class="${STATF.days === d && !STATF.from ? "" : "sec"}" data-d="${d}">${n}</button>`).join("")}
  или с <input type="date" id="ff" value="${esc(STATF.from)}"> по <input type="date" id="ft2" value="${esc(STATF.to)}">
  GEO <select id="fg"><option value="">все</option>${(f.geos || []).map((g) => `<option ${g === STATF.geo ? "selected" : ""}>${esc(g)}</option>`).join("")}</select>
  <span class="small muted">${f.date_min ? `данные есть с ${esc(f.date_min)} по ${esc(f.date_max)}` : "данных пока нет: загрузи отчёт"}</span></div>`;
  el.querySelectorAll("button[data-d]").forEach((b) => b.onclick = () => { STATF.days = b.dataset.d; STATF.from = STATF.to = ""; filterBar(el, onChange); onChange(); });
  $("#ff", el).onchange = $("#ft2", el).onchange = () => { STATF.from = $("#ff", el).value; STATF.to = $("#ft2", el).value; filterBar(el, onChange); onChange(); };
  $("#fg", el).onchange = () => { STATF.geo = $("#fg", el).value; onChange(); };
}
const statQS = () => `geo=${encodeURIComponent(STATF.geo)}${STATF.from || STATF.to ? `&date_from=${STATF.from}&date_to=${STATF.to}` : STATF.days ? `&days=${STATF.days}` : ""}`;
VIEWS.cranalytics = async (v) => {
  const s = await api("/stats/settings");
  v.innerHTML = `<h1>Рейтинг креативов</h1>
  <div class="row"><button id="imp">Загрузить отчёт (AIO, Meta…)</button><button class="sec" id="map">Сопоставление объявлений</button></div>
  <div id="fbar"></div>
  <div class="row small">Главная метрика <select id="pm">${Object.entries(s.primary_options).map(([k, n]) => `<option value="${k}" ${k === s.primary_metric ? "selected" : ""}>${n}</option>`).join("")}</select>
  Депы/реги брать из <select id="cs">${[["tracker", "трекера (AIO)"], ["affiliate", "партнёрки"], ["meta", "Meta"]].map(([k, n]) => `<option value="${k}" ${k === s.conversion_source ? "selected" : ""}>${n}</option>`).join("")}</select></div>
  <div id="rk"></div>`;
  const load = async () => {
    const r = await api(`/stats/ranking?${statQS()}`);
    const groups = [["confirmed", "✅ Заходят (подтверждено)", "t-ok"], ["promising", "🌱 Похоже, заходят (надо добрать данных)", "t-warn"], ["retest", "🔁 Были хороши, стоит перепроверить", "t-warn"],
      ["insufficient", "❓ Пока мало данных", ""], ["outdated", "🕰 Давно не крутились", ""], ["failed", "❌ Не зашли", "t-bad"]];
    const sc = {attention: "Внимание (CTR)", hook: "Цепляет (3 сек)", engagement: "Клики", hold: "Досматривают", conversion: "Конверсия", acquisition_cost: "Цена результата", confidence: "Уверенность", stability: "Стабильность", fatigue: "Выгорание", data_quality: "Качество данных"};
    $("#rk").innerHTML = `<div class="row">${groups.map(([k, n, c]) => { const x = r.items.filter((i) => i.category === k).length; return x ? tag(`${n}: ${x}`, c) : ""; }).join(" ")}</div>
    ${groups.map(([k, n]) => { const items = r.items.filter((i) => i.category === k); return items.length ? `<h2>${n}</h2><div class="card"><table><tr><th>Креатив</th><th>${esc(r.primary_label)}</th><th>Конверсий</th><th>Расход</th><th>Дней</th><th>Почему так</th><th></th></tr>
      ${items.map((i, n) => `<tr><td><a href="#creatives/${esc(i.creative)}">${esc(i.creative)}</a></td><td class="num">${fmt(i.primary_value)}</td><td class="num">${fmt(i.conversions)}</td><td class="num">${fmt(i.spend)}</td><td class="num">${i.days}</td><td class="small">${i.explanation.map(esc).join("<br>")}</td>
      <td><details><summary class="small">оценки</summary><div class="small">${Object.entries(sc).map(([key, label]) => `${label}: <b>${fmt(i.scores[key], 0)}</b>`).join("<br>")}</div></details></td></tr>`).join("")}</table></div>` : ""; }).join("") || "<div class='muted'>Статистики за этот период нет. Нажми «Загрузить отчёт».</div>"}
    <div class="small muted">${esc(r.method)} Оценки — от 0 до 100, сравнение с остальными твоими креативами.</div>`;
  };
  const saveAndLoad = async () => { await api("/stats/settings", {body: {primary_metric: $("#pm").value, conversion_source: $("#cs").value}}); await load(); };
  $("#pm").onchange = $("#cs").onchange = () => guard(v, saveAndLoad);
  $("#imp").onclick = csvForm; $("#map").onclick = adMapView;
  await filterBar($("#fbar"), () => guard(v, load));
  await load();
};
const catName = (c) => ({confirmed: "подтверждённый результат", promising: "перспективная гипотеза", insufficient: "недостаточно данных", failed: "неудачный тест", outdated: "устаревший результат", retest: "требуется повторная проверка"}[c] || c);
function csvForm() {
  modal(`<h1>Загрузить отчёт со статистикой</h1>
  <p>Подходит обычная выгрузка из интерфейса: <b>CSV или Excel</b>. Например, отчёт из AIO (кнопка «Экспорт/Скачать» в отчёте), из Meta Ads Manager или из партнёрки.</p>
  <p class="small muted">Колонки распознаются сами. Креатив находится по коду в названии объявления (например BR_041) или по ID объявления. Если загрузить тот же отчёт ещё раз, цифры не задвоятся, а просто обновятся. Сохраняются только цифры (расход, клики, лиды, депозиты и т.п.), а имена, телефоны и почты лидов программа не берёт.</p>
  <form id="cf" class="row"><input type="file" name="file" accept=".csv,.tsv,.txt,.xlsx" required><select name="source"><option value="tracker">Трекер (AIO)</option><option value="meta">Meta</option><option value="affiliate">Партнёрка</option></select>
  <label><input type="checkbox" name="is_test" value="true"> это тестовые данные</label><button>Загрузить</button></form><div id="cres"></div>`);
  $("#cf").onsubmit = async (e) => {
    e.preventDefault(); const btn = $("#cf button"); btn.disabled = true; btn.textContent = "Загружаю…";
    try {
      const r = await api("/stats/import", {body: new FormData(e.target)});
      const known = {day: "дата", ad_id: "ID объявления", ad_name: "название объявления", creative_code: "код креатива", landing_code: "лендинг", geo: "гео", campaign_id: "кампания", spend: "расход", clicks: "клики", leads: "лиды", registrations: "регистрации", ftd: "депозиты (FTD)", revenue: "доход", impressions: "показы"};
      $("#cres").innerHTML = `<div class="banner">Готово! Загружено строк: <b>${r.rows}</b>${r.replaced ? `, обновлено старых: <b>${r.replaced}</b>` : ""}.</div>
      <div class="small">Узнал колонки: ${Object.entries(r.mapping).map(([k, h]) => `${esc(known[k] || k)} ← «${esc(h)}»`).join(", ")}</div>
      ${r.unknown_creative_codes?.length ? `<div class="small muted">Коды креативов, которых ещё нет в библиотеке: ${esc(r.unknown_creative_codes.join(", "))}</div>` : ""}`;
    } catch (err) { $("#cres").innerHTML = errBox(err); }
    btn.disabled = false; btn.textContent = "Загрузить";
  };
}
async function adMapView() {
  const m = await api("/stats/admap");
  modal(`<h1>Сопоставление объявлений</h1><p class="muted">Ad ID → креатив/лендинг. Автосопоставление по названию объявления требует подтверждения. UTM в автозалив не требуются.</p>
  <button id="ca">Подтвердить все автоматические</button><table><tr><th>Ad ID</th><th>Креатив</th><th>Лендинг</th><th>Метод</th><th>Статус</th></tr>${m.map((x) => `<tr><td class="mono">${esc(x.ad_id)}</td><td>${esc(x.creative_code)}</td><td>${esc(x.landing_code)}</td><td>${esc(x.method)}</td><td>${x.confirmed ? tag("подтверждено", "t-ok") : tag("не подтверждено", "t-warn")}</td></tr>`).join("")}</table>`);
  $("#ca").onclick = async () => { await api("/stats/admap/confirm-all", {method: "POST"}); adMapView(); };
}
VIEWS.lanalytics = async (v) => {
  v.innerHTML = `<h1>Рейтинг лендингов</h1><div class="small muted">Какой ленд лучше превращает клики в реги и депы. Сравнивай при похожем трафике (тот же GEO и источник).</div><div id="fbar"></div><div id="lr"></div>`;
  const load = async () => {
    const r = await api(`/stats/landing-ranking?${statQS()}`);
    const vc = {"лидер": "t-ok", "на уровне лидера": "t-ok", "хуже лидера": "t-bad", "мало данных": ""};
    $("#lr").innerHTML = `<div class="card"><table><tr><th>Ленд</th><th>Вердикт</th><th>Клики</th><th>Реги</th><th>Клик→рега</th><th>Депы</th><th>Рега→деп</th><th>Цена депа</th><th>Почему</th></tr>
    ${r.items.map((i) => `<tr><td>${i.in_library ? `<a href="#landings/${esc(i.landing)}">${esc(i.landing)}</a>` : esc(i.landing)} <span class="small muted">${esc(i.name || "")}</span> ${testTag(i.has_test_data)}</td><td>${tag(i.verdict, vc[i.verdict])}</td><td class="num">${fmt(i.clicks)}</td><td class="num">${fmt(i.registrations)}</td>
    <td class="num">${i.cr_click_reg == null ? "—" : fmt(i.cr_click_reg, 2) + "%"}${i.ci95 ? `<div class="small muted">${i.ci95[0]}–${i.ci95[1]}%</div>` : ""}</td><td class="num">${fmt(i.ftd)}</td><td class="num">${i.cr_reg_ftd == null ? "—" : fmt(i.cr_reg_ftd, 2) + "%"}</td><td class="num">${fmt(i.cpa_ftd)}</td><td class="small">${i.explanation.map(esc).join("<br>")}</td></tr>`).join("") || "<tr><td colspan=9 class='muted'>Нет данных за период</td></tr>"}</table></div><div class="small muted">${esc(r.note)} Серые цифры под конверсией — диапазон, в котором она реально может быть (95%).</div>`;
  };
  await filterBar($("#fbar"), () => guard(v, load));
  await load();
};
VIEWS.funnel = async (v) => {
  v.innerHTML = `<h1>Воронка</h1><div id="fbar"></div><div id="fv"></div>
  <h2>Разбивка</h2><div class="row">по <select id="fb">${Object.entries(BY_RU).map(([k, n]) => `<option value="${k}">${n}</option>`).join("")}</select></div><div id="ft"></div>`;
  const load = async () => {
    const [f, g] = await Promise.all([api(`/stats/funnel?${statQS()}`), api(`/stats/grouped?by=${$("#fb").value}&${statQS()}`)]);
    const max = Math.max(...f.steps.map((x) => x.value), 1);
    $("#fv").innerHTML = f.steps.length ? `<div class="card">${f.steps.map((x) => `<div style="margin:6px 0"><div class="small"><b>${esc(x.name)}</b>: ${fmt(x.value)} ${x.from_prev_pct != null ? `<span class="muted">(${fmt(x.from_prev_pct, 2)}% от прошлого шага)</span>` : ""} ${x.cost_per ? `<span class="muted">· цена ${fmt(x.cost_per)}</span>` : ""} ${f.weakest_step === x.name ? tag("самое узкое место", "t-warn") : ""}</div>
      <div style="height:14px;background:var(--acc);opacity:.8;border-radius:3px;width:${Math.max(1, Math.log10(x.value + 1) / Math.log10(max + 1) * 100)}%"></div></div>`).join("")}
      <div class="small" style="margin-top:8px">Расход: <b>${fmt(f.spend)}</b> · Доход: <b>${fmt(f.revenue)}</b> · Прибыль: <b>${fmt(f.profit)}</b> · ROI: <b>${f.roi == null ? "—" : fmt(f.roi) + "%"}</b> ${f.has_test_data ? testTag(true) : ""}</div>
      <div class="small muted">${esc(f.note)} Полоски в логарифмическом масштабе, иначе мелкие шаги не видно.</div></div>` : "<div class='muted'>Нет данных за период</div>";
    $("#ft").innerHTML = groupTable(g);
  };
  $("#fb").onchange = () => guard(v, load);
  await filterBar($("#fbar"), () => guard(v, load));
  await load();
};
function groupTable(r) {
  const k = ["spend", "impressions", "link_clicks", "lpv", "leads", "registrations", "ftd", "revenue", "ctr", "cr_click_reg", "cr_reg_ftd", "cpa_ftd", "roi"];
  return `<div class="card" style="overflow:auto"><table><tr><th>${esc(BY_RU[r.by] || r.by)}</th>${k.map((x) => `<th>${METRIC_RU[x] || x}</th>`).join("")}</tr>
  ${r.items.map((i) => `<tr><td class="mono">${esc(i.key)} ${testTag(i.has_test_data)}</td>${k.map((x) => `<td class="num">${fmt(i.metrics[x])}</td>`).join("")}</tr>`).join("") || "<tr><td class='muted' colspan=14>нет данных</td></tr>"}</table></div>
  ${r.unmapped_rows_note ? `<div class="small muted">${esc(r.unmapped_rows_note)}. Открой «Сопоставление объявлений» в рейтинге креативов.</div>` : ""}`;
}
const EXP_ST = {planned: ["запланирован", ""], running: ["идёт", "t-warn"], completed: ["завершён", "t-ok"], cancelled: ["отменён", ""]};
VIEWS.experiments = async (v, tab) => {
  tab = tab || "active";
  const r = await api("/experiments");
  const pick = {active: (e) => ["planned", "running"].includes(e.status), done: (e) => e.status === "completed", all: () => true};
  const list = r.filter(pick[tab] || pick.active);
  v.innerHTML = `<h1>Эксперименты</h1><div class="small muted">Гипотеза → запуск → итог. Итоги сохраняются в базу знаний, и программа предупредит, если такое уже тестили.</div>
  <div class="row"><button id="enew">+ Новый эксперимент</button></div>
  <div class="tabs">${[["active", "В работе"], ["done", "Завершённые"], ["all", "Все"]].map(([k, n]) => `<a href="#experiments/${k}" class="${k === tab ? "on" : ""}">${n}</a>`).join("")}</div>
  <div class="card"><table><tr><th>ID</th><th>Гипотеза</th><th>GEO</th><th>Что тестим</th><th>Метрика</th><th>Статус</th><th>Вывод</th></tr>
  ${list.map((e) => `<tr class="click" onclick="openExperiment('${esc(e.code)}')"><td class="mono">${esc(e.code)} ${e.is_retest ? tag("повтор", "t-warn") : ""}</td><td>${esc(e.hypothesis)}</td><td>${esc(e.geo || "")}</td><td>${esc([e.creative_code, e.landing_code].filter(Boolean).join(" + "))}</td><td>${esc(e.primary_metric)}</td><td>${tag(...(EXP_ST[e.status] || [e.status, ""]))}</td><td class="small">${esc(e.conclusion)}</td></tr>`).join("") || "<tr><td colspan=7 class='muted'>пусто</td></tr>"}</table></div>`;
  $("#enew").onclick = () => experimentForm();
};
function experimentForm(pre = {}) {
  const f = [["geo", "GEO", "BR"], ["creative_code", "Креатив", "BR_041"], ["landing_code", "Лендинг", "LP_BR_001"], ["campaign_structure", "Структура кампании", "1 кампания, 3 адсета, ABO"], ["primary_metric", "Главная метрика", "cpa_ftd"], ["planned_sample", "Сколько данных нужно", "30 депов или $500"]];
  modal(`<h1>Новый эксперимент</h1><form id="xf" class="grid g2"><label class="f" style="grid-column:1/-1">Гипотеза (что проверяем)<textarea name="hypothesis" required>${esc(pre.hypothesis || "")}</textarea></label>
  ${f.map(([k, n, ph]) => `<label class="f">${n}<input name="${k}" placeholder="${ph}" value="${esc(pre[k] || (k === "primary_metric" ? "cpa_ftd" : ""))}"></label>`).join("")}
  <div style="grid-column:1/-1"><button type="button" id="xchk" class="sec">Проверить, не тестили ли уже</button> <button>Сохранить</button></div></form><div id="xres"></div>`);
  const body = () => Object.fromEntries([...new FormData($("#xf"))].filter(([, x]) => x !== ""));
  $("#xchk").onclick = async () => { const r = await api("/experiments", {body: body()}); $("#xres").innerHTML = r.repeat_warning ? `<div class="banner">${esc(r.repeat_warning)}</div>` : `<div class="muted">Точно таких тестов не было.${r.related_history.length ? " Похожие: " + r.related_history.map((e) => `${esc(e.code)} (${esc(e.conclusion || e.status)})`).join(", ") : ""}</div>`; };
  $("#xf").onsubmit = async (e) => { e.preventDefault(); try { const r = await api("/experiments", {body: {...body(), save: true}}); closeModal(); location.hash = "experiments/active"; route(); openExperiment(r.experiment.code); } catch (err) { $("#xres").innerHTML = errBox(err); } };
}
async function openExperiment(code) {
  const all = await api("/experiments"); const e = all.find((x) => x.code === code);
  if (!e) return;
  const ev = await api(`/experiments/${code}/evaluate`).catch(() => null);
  modal(`<h1>${esc(e.code)} ${tag(...(EXP_ST[e.status] || [e.status, ""]))} ${e.is_retest ? tag("повторная проверка", "t-warn") : ""}</h1>
  <div class="card"><b>Гипотеза:</b> ${esc(e.hypothesis)}<div class="small" style="margin-top:6px">GEO: ${esc(e.geo || "—")} · креатив: ${esc(e.creative_code || "—")} · ленд: ${esc(e.landing_code || "—")} · метрика: ${esc(e.primary_metric)} · нужно данных: ${esc(e.planned_sample || "—")}<br>
  запуск: ${esc(e.start_date || "—")} · конец: ${esc(e.end_date || "—")}</div></div>
  ${ev ? `<h2>Что говорят цифры</h2><div class="card">${tag(ev.verdict, {"лучше остальных": "t-ok", "хуже остальных": "t-bad"}[ev.verdict] || "")}<div class="small">${(ev.explanation || []).map(esc).join("<br>")}</div></div>` : ""}
  ${e.conclusion ? `<h2>Вывод</h2><div class="card">${esc(e.conclusion)}<div class="small muted">${esc(e.result)}</div></div>` : ""}
  <div class="row">${e.status === "planned" ? `<button onclick="expStatus('${esc(code)}','running')">Запустил</button>` : ""}
  ${["planned", "running"].includes(e.status) ? `<input id="xconc" class="grow" placeholder="Вывод своими словами (можно пусто, возьмётся вердикт по цифрам)"><button onclick="expComplete('${esc(code)}')">Завершить и сохранить вывод</button><button class="sec" onclick="expStatus('${esc(code)}','cancelled')">Отменить</button>` : ""}</div>`);
}
async function expStatus(code, status) { await api(`/experiments/${code}`, {method: "PATCH", body: {status}}); route(); openExperiment(code); }
async function expComplete(code) { await api(`/experiments/${code}/complete`, {body: {conclusion: $("#xconc").value}}); route(); openExperiment(code); }
const RECO_ICON = {scale: "🚀", collect: "📊", retest: "🔁", stop: "🛑", refresh: "♻️", approach: "💡", landing: "🧭", landing_fix: "🔧", funnel: "🔍", experiment: "🧪"};
function recoCard(r) {
  const a = r.action;
  const btn = !a ? "" : a.kind === "task" ? `<button onclick='recoTask(${esc(JSON.stringify(a))})'>Поставить задачу</button>` : a.kind === "experiment" ? `<button onclick='experimentForm(${esc(JSON.stringify(a))})'>Завести эксперимент</button>` : a.kind === "open_experiment" ? `<button onclick="openExperiment('${esc(a.code)}')">Открыть</button>` : "";
  return `<div class="card" style="margin-bottom:8px"><b>${RECO_ICON[r.type] || "•"} ${esc(r.title)}</b> ${tag({high: "важно", medium: "средне", low: "можно позже"}[r.priority], r.priority === "high" ? "t-bad" : r.priority === "medium" ? "t-warn" : "")} ${testTag(r.test_data)}
  <div class="small" style="margin:4px 0">${r.why.map((w) => "• " + esc(w)).join("<br>")}</div><div class="row">${btn}<button class="sec" onclick="recoDismiss('${esc(r.id)}')">Скрыть</button></div></div>`;
}
async function recoTask(a) { modal("<div class='muted'>Готовлю ТЗ…</div>"); try { showDraft(await api("/tasks/prepare", {body: {request: a.request, kind: a.task_kind || null, geo: a.geo || null, landing_code: a.landing_code || null}})); } catch (e) { modal(errBox(e)); } }
async function recoDismiss(id) { await api(`/recommendations/${id}/dismiss`, {method: "POST"}); route(); }
VIEWS.reco = async (v) => {
  v.innerHTML = `<h1>Рекомендации</h1><div class="row">За последние <select id="rd">${[7, 14, 30, 90].map((d) => `<option ${d === 30 ? "selected" : ""}>${d}</option>`).join("")}</select> дней</div><div id="rl"></div>`;
  const load = async () => { const r = await api(`/recommendations?days=${$("#rd").value}`); $("#rl").innerHTML = `<div class="small muted">${esc(r.note)}</div>` + (r.items.map(recoCard).join("") || "<div class='muted'>Пока советовать нечего: загрузи статистику.</div>"); };
  $("#rd").onchange = () => guard(v, load); await load();
};
const TZS = ["Europe/Moscow", "Europe/Kiev", "Europe/Minsk", "Asia/Almaty", "Asia/Tbilisi", "Asia/Yerevan", "Asia/Dubai", "Europe/Warsaw", "Europe/Berlin", "Europe/Lisbon", "America/Sao_Paulo", "UTC"];
const tgHtml = (t) => esc(t).replace(/&lt;(\/?)(b|i)&gt;/g, "<$1$2>").replace(/\n/g, "<br>");
VIEWS.reports = async (v) => {
  const d = await api("/digest"); const st = d.settings;
  v.innerHTML = `<h1>Утренняя сводка и Telegram</h1>
  <div class="grid g2"><div><h2>Так выглядит сводка сейчас</h2><div class="card" style="line-height:1.5">${tgHtml(d.text)}</div>
  <div class="row"><button id="dsend">Отправить сейчас</button><span id="dres" class="small muted"></span></div></div>
  <div><h2>Когда присылать</h2><div class="card"><div class="row"><label><input type="checkbox" id="den" ${st.enabled ? "checked" : ""}> каждый день в</label><input type="time" id="dtime" value="${esc(st.time)}">
  <select id="dtz">${[...new Set([st.tz, ...TZS])].map((z) => `<option ${z === st.tz ? "selected" : ""}>${esc(z)}</option>`).join("")}</select><button class="sec" id="dsave">Сохранить</button></div>
  <div class="small muted">Сводка уходит во все привязанные чаты, пока программа запущена.</div></div>
  <h2>Telegram ${d.telegram_live ? tag("бот подключён", "t-ok") : tag("тестовый режим", "t-test")}</h2>
  <div class="card">${d.telegram_live ? "" : `<div class="small">Настоящего бота пока нет: нужен токен от @BotFather (вставим в конце вместе с остальными ключами). Пока можно попробовать бота в тестовом чате ниже.</div>`}
  <div style="margin:6px 0"><b>Привязанные чаты:</b> ${d.chats.map((c) => `${esc(c.name)} <a href="javascript:void(0)" class="small" onclick="tgUnlink('${esc(c.chat_id)}')">отвязать</a>`).join(", ") || "<span class='muted'>нет</span>"}</div>
  <button class="sec" id="tglink">Привязать свой Telegram</button><div id="tgcode"></div></div>
  <h2>Тестовый чат с ботом</h2><div class="card"><div id="tglog" style="max-height:340px;overflow:auto"></div>
  <div class="row"><input id="tgin" class="grow" placeholder="/сводка, /задачи, /советы, /ленды или просто «поставь таск на 3 креатива под Бразилию»"><button id="tgsend">Отправить</button></div></div></div></div>`;
  const drawLog = (msgs) => { const el = $("#tglog"); el.innerHTML = msgs.map((m) => `<div style="margin:6px 0;${m.from === "user" ? "text-align:right" : ""}"><div style="display:inline-block;max-width:85%;text-align:left;padding:6px 10px;border-radius:8px;background:${m.from === "user" ? "var(--acc);color:#06110e" : "var(--panel2)"}">${tgHtml(m.text)}</div></div>`).join("") || "<span class='muted small'>Напиши что-нибудь боту, например /помощь</span>"; el.scrollTop = el.scrollHeight; };
  drawLog(await api("/telegram/test-chat"));
  const sendTg = async () => { const t = $("#tgin").value.trim(); if (!t) return; $("#tgin").value = ""; $("#tgsend").disabled = true; try { drawLog(await api("/telegram/test-chat", {body: {text: t}})); } catch (e) { alertBox(e.message); } $("#tgsend").disabled = false; };
  $("#tgsend").onclick = sendTg; $("#tgin").onkeydown = (e) => { if (e.key === "Enter") sendTg(); };
  $("#dsend").onclick = async () => { const r = await api("/digest/send", {method: "POST"}); $("#dres").textContent = r.test_mode ? "Отправлено в тестовый чат (ниже)" : `Отправлено в чатов: ${r.sent_to}`; drawLog(await api("/telegram/test-chat")); };
  $("#dsave").onclick = async () => { try { await api("/digest/settings", {body: {enabled: $("#den").checked, time: $("#dtime").value, tz: $("#dtz").value}}); alertBox("Сохранено"); } catch (e) { alertBox(e.message); } };
  $("#tglink").onclick = async () => { const r = await api("/telegram/link-code", {method: "POST"}); $("#tgcode").innerHTML = `<div class="banner">Открой своего бота в Telegram и отправь ему: <b class="mono">/start ${esc(r.code)}</b><br><span class="small">Код действует 15 минут.${r.live ? "" : " Бот заработает после того, как добавим его токен."}</span></div>`; };
};
async function tgUnlink(id) { await api(`/telegram/chats/${encodeURIComponent(id)}`, {method: "DELETE"}); route(); }

// ---------------- WEEEK и задачи ----------------
VIEWS.weeek = async (v, tab) => {
  tab = (tab || "tasks").replace("-hidden", "");
  const st = await api("/weeek/status");
  v.innerHTML = `<h1>WEEEK ${st.mode === "test" ? tag("ТЕСТОВЫЙ РЕЖИМ", "t-test") : st.connected ? tag("подключено", "t-ok") : tag("ошибка", "t-bad")}</h1>
  <div class="small muted">${esc(st.note || st.error || st.workspace || "")}</div>
  <div class="tabs">${[["tasks", "Задачи"], ["new", "Поставить задачу"], ["drafts", "Черновики"], ["templates", "Шаблоны"], ["rules", "Правила назначения"], ["limits", "Ограничения API"]].map(([k, n]) => `<a href="#weeek/${k}" class="${k === tab ? "on" : ""}">${n}</a>`).join("")}</div><div id="wv"></div>`;
  const w = $("#wv");
  if (tab === "tasks") {
    const showHidden = location.hash.includes("hidden");
    const t = await api(`/weeek/tasks?show_hidden=${showHidden}`);
    w.innerHTML = `<div class="row"><button id="wimp">Импортировать задачи из WEEEK</button><a class="small" href="#weeek/tasks${showHidden ? "" : "-hidden"}">${showHidden ? "Не показывать скрытые" : "Показать скрытые"}</a></div><div id="wres"></div>
    <div class="small muted">Учебные задачи WEEEK («Создайте проект» и т.п.) скрываются сами. Любую задачу можно скрыть кнопкой «скрыть»: в WEEEK она останется, просто не будет мешать здесь.</div>
    <div class="row"><input id="wq" class="grow" placeholder="Поиск по названию или исполнителю"></div><div id="wlist"></div>`;
    const draw = () => {
      const q = ($("#wq").value || "").toLowerCase();
      const f = t.filter((x) => !q || x.title.toLowerCase().includes(q) || (x.assignee_names || []).join(" ").toLowerCase().includes(q));
      $("#wlist").innerHTML = taskGroups(f);
    };
    $("#wq").oninput = draw; draw();
    $("#wimp").onclick = async (ev) => {
      const b = ev.target; b.disabled = true; b.textContent = "Импортирую… это может занять до пары минут";
      $("#wres").innerHTML = "";
      try {
        const r = await api("/weeek/import", {body: {}});
        $("#wres").innerHTML = `<div class="banner">Готово! Новых задач: <b>${r.imported}</b>, обновлено: <b>${r.updated}</b>, всего получено из WEEEK: <b>${r.total}</b>.${r.total ? "" : " WEEEK не вернул ни одной задачи: проверь, что у токена есть доступ к проектам."}</div>`;
        setTimeout(route, 2500);
      } catch (e) { $("#wres").innerHTML = errBox(e); b.disabled = false; b.textContent = "Импортировать задачи из WEEEK"; }
    };
  } else if (tab === "new") {
    w.innerHTML = `<div class="card"><p class="muted">Опишите задачу обычным языком. Агент определит GEO, язык, подход, найдёт прошлые креативы и статистику, проверит права и подготовит черновик ТЗ.</p>
    <textarea id="treq" placeholder="Поставь таск на три креатива под Бразилию в формате интервью"></textarea><div class="row"><select id="tkind"><option value="">тип: авто</option><option value="creative_video">видео</option><option value="creative_image">статика</option><option value="adaptation">адаптация</option><option value="landing">новый лендинг</option><option value="landing_fix">доработка лендинга</option></select><input id="tlp" placeholder="LP код (для лендинга)"><button id="tgo">Подготовить</button></div></div><div id="tres"></div>`;
    $("#tgo").onclick = async () => { $("#tres").innerHTML = "<span class='muted'>Подготовка…</span>"; try { showDraft(await api("/tasks/prepare", {body: {request: $("#treq").value, kind: $("#tkind").value || null, landing_code: $("#tlp").value || null}}), $("#tres")); } catch (e) { $("#tres").innerHTML = errBox(e); } };
  } else if (tab === "drafts") {
    const d = await api("/tasks/drafts");
    w.innerHTML = `<div class="card"><table><tr><th>#</th><th>Название</th><th>Тип</th><th>Статус</th><th>WEEEK</th></tr>${d.map((x) => `<tr class="click" onclick="openDraft(${x.id})"><td>${x.id}</td><td>${esc(x.title)}</td><td>${esc(x.kind)}</td><td>${tag(x.status, x.status === "created" ? "t-ok" : x.status === "failed" ? "t-bad" : "")}</td><td class="mono">${esc(x.weeek_task_id || "")} ${testTag(x.is_test && x.weeek_task_id)}</td></tr>`).join("")}</table></div>`;
  } else if (tab === "templates") {
    const t = await api("/weeek/templates");
    w.innerHTML = `<div class="row"><button id="tb">Проанализировать историю задач и предложить шаблоны</button></div>${t.map((x) => `<div class="card" style="margin-bottom:8px"><b>${esc(x.name)}</b> ${tag(x.kind)} ${tag(x.status, x.status === "approved" ? "t-ok" : "t-warn")} <span class="muted small">источников: ${x.sources}</span>
    <div class="small muted">${esc(x.notes)}</div><label class="f">Название задачи<input id="tp${x.id}" value="${esc(x.title_pattern)}"></label><label class="f">Тело шаблона<textarea id="tbd${x.id}" style="min-height:140px">${esc(x.body)}</textarea></label>
    <div class="row"><button onclick="tplSave(${x.id},'approved')">Утвердить</button><button class="sec" onclick="tplSave(${x.id},'draft')">Сохранить черновик</button><button class="sec" onclick="tplSave(${x.id},'rejected')">Отклонить</button></div></div>`).join("") || "<div class='muted'>Шаблонов нет. Импортируйте задачи и запустите анализ.</div>"}`;
    $("#tb").onclick = async () => { try { alertBox(JSON.stringify(await api("/weeek/templates/build", {method: "POST"}), null, 1)); } catch (e) { alertBox(e.message); } route(); };
  } else if (tab === "rules") {
    const [rules, tree] = await Promise.all([api("/weeek/rules"), api("/weeek/tree")]);
    const cols = tree.projects.flatMap((p) => p.boards.flatMap((b) => b.columns.map((c) => ({p, b, c}))));
    w.innerHTML = `<div class="card"><table><tr><th>Тип</th><th>GEO</th><th>Формат</th><th>Исполнитель</th><th>Колонка</th><th>Дней</th><th>Автосоздание</th><th></th></tr>${rules.map((r) => `<tr><td>${esc(r.task_kind)}</td><td>${esc(r.geo)}</td><td>${esc(r.format)}</td><td>${esc(r.assignee_name)}</td><td class="mono">${esc(r.column_id)}</td><td>${r.default_days}</td><td>${r.auto_create ? tag("да", "t-warn") : "нет"}</td><td><button class="sec" onclick="delRule(${r.id})">×</button></td></tr>`).join("")}</table></div>
    <h2>Новое правило</h2><form id="rf" class="row"><select name="task_kind"><option>*</option><option>creative_video</option><option>creative_image</option><option>adaptation</option><option>landing</option><option>landing_fix</option></select>
    <input name="geo" value="*" size="4"><input name="format" value="*" size="8"><select name="assignee">${tree.members.map((m) => `<option value="${esc(m.id)}|${esc(m.name)}">${esc(m.name)}</option>`).join("")}</select>
    <select name="col">${cols.map(({p, b, c}) => `<option value="${esc(p.id)}|${esc(b.id)}|${esc(c.id)}">${esc(p.name)} / ${esc(b.name)} / ${esc(c.name)}</option>`).join("")}</select><input name="default_days" value="3" size="3">
    <label><input type="checkbox" name="auto_create"> разрешить автосоздание</label><button>Добавить</button></form>`;
    $("#rf").onsubmit = async (e) => { e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); const [aid, an] = f.assignee.split("|"); const [pid, bid, cid] = f.col.split("|");
      await api("/weeek/rules", {body: {task_kind: f.task_kind, geo: f.geo, format: f.format, assignee_weeek_id: aid, assignee_name: an, project_id: pid, board_id: bid, column_id: cid, default_days: +f.default_days, auto_create: !!f.auto_create}}); route(); };
  } else {
    w.innerHTML = `<div class="card">${st.limitations.map((x) => `<div>• ${esc(x)}</div>`).join("")}</div>`;
  }
};
function taskTable(t, withWho = true) {
  return `<table><tr><th>ID</th><th>Название</th>${withWho ? "<th>Исполнители</th>" : ""}<th>Создана</th><th>Дедлайн</th><th>Статус</th><th></th></tr>${t.map((x) => `<tr class="click" onclick="openTask('${esc(x.id)}')" style="${x.hidden ? "opacity:.5" : ""}"><td class="mono">${esc(x.id)} ${testTag(x.is_test)}</td><td>${esc(x.title)} ${x.by_agent ? tag("агент") : ""}</td>${withWho ? `<td>${esc((x.assignee_names || x.assignees).join(", "))}</td>` : ""}<td class="muted">${esc(x.created_at ? String(x.created_at).slice(0, 10) : "")}</td><td>${esc(x.due ? String(x.due).slice(0, 10) : "")}</td><td>${x.completed ? tag("готово", "t-ok") : x.due && String(x.due).slice(0, 10) < today() ? tag("просрочена", "t-bad") : tag("активна")}</td><td><button class="sec" onclick="event.stopPropagation();hideTask('${esc(x.id)}',${!x.hidden})">${x.hidden ? "вернуть" : "скрыть"}</button></td></tr>`).join("") || `<tr><td class='muted' colspan=7>задач нет</td></tr>`}</table>`;
}
function taskGroups(t, withWho = true) {
  const d = today();
  const act = t.filter((x) => !x.completed), done = t.filter((x) => x.completed);
  const groups = [["🔴 Просрочено", act.filter((x) => x.due && String(x.due).slice(0, 10) < d), true],
    ["🟡 На сегодня", act.filter((x) => x.due && String(x.due).slice(0, 10) === d), true],
    ["🟢 В работе", act.filter((x) => !x.due || String(x.due).slice(0, 10) > d), true],
    ["✅ Закрытые", done, false]];
  return groups.filter(([, x]) => x.length).map(([n, x, open]) => `<details ${open ? "open" : ""} style="margin-bottom:10px"><summary><b>${n}</b> <span class="muted">(${x.length})</span></summary><div class="card">${taskTable(x, withWho)}</div></details>`).join("") || "<div class='muted'>Задач нет. Нажми «Импортировать задачи из WEEEK».</div>";
}
const today = () => new Date().toISOString().slice(0, 10);
async function openTask(id, refresh = false) {
  modal("<div class='muted'>Загружаю задачу…</div>");
  let t;
  try { t = await api(`/weeek/tasks/${encodeURIComponent(id)}${refresh ? "?refresh=true" : ""}`); } catch (e) { modal(errBox(e)); return; }
  const due = t.due ? String(t.due).slice(0, 10) : null;
  const status = t.completed ? tag("готово", "t-ok") : due && due < today() ? tag("просрочена", "t-bad") : tag("в работе");
  const row = (k, v) => v ? `<div class="kv"><span class="muted">${k}</span><span>${v}</span></div>` : "";
  modal(`<h1 style="margin-right:30px">${esc(t.title)} ${testTag(t.is_test)}</h1>
  ${t.note ? `<div class="banner">${esc(t.note)}</div>` : ""}
  <div class="row">${status} ${t.priority ? tag("приоритет: " + t.priority) : ""} ${(t.tags || []).map((x) => tag(x)).join(" ")}</div>
  <div class="card" style="margin:8px 0">
    ${row("Исполнители", esc((t.assignee_names || []).join(", ") || "не назначено"))}
    ${row("Дедлайн", esc(due || "без срока"))}
    ${row("Начало", esc(t.start ? String(t.start).slice(0, 10) : ""))}
    ${row("Создана", esc(t.created_at ? String(t.created_at).slice(0, 10) : ""))}
    ${row("Автор", esc(t.author || ""))}
    ${row("Номер в WEEEK", `<span class="mono">${esc(t.id)}</span>`)}
    ${t.parent ? row("Входит в задачу", `<a href="javascript:void(0)" onclick="openTask('${esc(t.parent.id)}')">${esc(t.parent.title)}</a>`) : ""}
  </div>
  <h2>ТЗ / описание</h2>
  <div class="card" style="white-space:pre-wrap;line-height:1.5">${t.description_text ? esc(t.description_text) : "<span class='muted'>Описание пустое</span>"}</div>
  ${t.subtasks.length ? `<h2>Подзадачи (${t.subtasks.length})</h2><div class="card">${t.subtasks.map((x) => `<div class="tlink" onclick="openTask('${esc(x.id)}')">${x.completed ? "✅" : "⬜"} ${esc(x.title)} <span class="muted small">${esc(x.due ? String(x.due).slice(0, 10) : "")}</span></div>`).join("")}</div>` : ""}
  ${t.attachments.length ? `<h2>Вложения</h2><div class="card">${t.attachments.map((a) => `<div>📎 ${a.url ? `<a href="${esc(safeUrl(a.url))}" target="_blank" rel="noopener">${esc(a.name || a.url)}</a>` : esc(a.name || "файл")}</div>`).join("")}</div>` : ""}
  <div class="small muted" style="margin:8px 0">${esc(t.comments_note)}</div>
  <div class="row">${t.url ? `<a class="btn" href="${esc(safeUrl(t.url))}" target="_blank" rel="noopener">Открыть в WEEEK</a>` : ""}<button class="sec" onclick="openTask('${esc(t.id)}', true)">Обновить из WEEEK</button>
  <button class="sec" onclick="hideTask('${esc(t.id)}', ${!t.hidden}).then(closeModal)">${t.hidden ? "Вернуть в список" : "Скрыть из списка"}</button></div>`);
}
async function hideTask(id, hidden) { await api(`/weeek/tasks/${encodeURIComponent(id)}/hide`, {body: {hidden}}); route(); }
VIEWS.mytasks = async (v) => {
  const me = await api("/weeek/me");
  if (!me.user_id) {
    const members = await api("/weeek/members");
    const guess = members.find((m) => /buzz/i.test(m.name));
    v.innerHTML = `<h1>Мои задачи</h1><div class="card"><p>Выбери себя из списка участников WEEEK, это нужно сделать один раз.</p>
      <div class="row"><select id="mesel">${members.map((m) => `<option value="${esc(m.id)}" ${guess && guess.id === m.id ? "selected" : ""}>${esc(m.name)}</option>`).join("")}</select><button id="mesave">Это я</button></div></div>`;
    $("#mesave").onclick = async () => { await api("/weeek/me", {body: {user_id: $("#mesel").value}}); route(); };
    return;
  }
  const t = await api("/weeek/tasks?mine=true");
  const d = today();
  const act = t.filter((x) => !x.completed), overdue = act.filter((x) => x.due && String(x.due).slice(0, 10) < d);
  v.innerHTML = `<h1>Мои задачи <span class="small muted">${esc(me.name || "")}</span></h1>
    <div class="row">${tag("в работе: " + act.length)} ${tag("просрочено: " + overdue.length, overdue.length ? "t-bad" : "t-ok")} ${tag("сделано: " + (t.length - act.length))}
    <a class="small" href="#weeek/tasks">обновить из WEEEK</a><a class="small" href="javascript:void(0)" onclick="resetMe()">это не я</a></div>
    ${taskGroups(t, false)}`;
};
async function resetMe() { await api("/weeek/me", {body: {user_id: null}}); route(); }
async function tplSave(id, status) { await api(`/weeek/templates/${id}`, {method: "PATCH", body: {status, title_pattern: $("#tp" + id).value, body: $("#tbd" + id).value}}); route(); }
async function delRule(id) { await api(`/weeek/rules/${id}`, {method: "DELETE"}); route(); }
async function openDraft(id) { const d = await api(`/tasks/drafts/${id}`); showDraft({draft_id: d.id, payload: d.payload, status: d.status, weeek_url: d.weeek_url, weeek_task_id: d.weeek_task_id}); }
function showDraft(r, target) {
  const p = r.payload;
  const html = `<h1>Черновик задачи #${r.draft_id}</h1>
  ${r.missing?.length ? `<div class="banner">Не хватает: ${esc(r.missing.join(", "))}. Укажите вручную или настройте правила назначения.</div>` : ""}
  ${(p.rights_warnings || []).map((x) => `<div class="banner">${esc(x)}</div>`).join("")}
  <div class="grid g2"><label class="f">Название<input id="dt" value="${esc(p.title)}"></label><label class="f">Дедлайн<input id="dd" value="${esc(p.due || "")}"></label>
  <label class="f">Исполнитель (WEEEK ID)<input id="da" value="${esc(p.assignee?.id || "")}"></label><label class="f">Колонка WEEEK (ID)<input id="dc" value="${esc(p.column_id || "")}"></label></div>
  <label class="f">Описание (Markdown)<textarea id="dds" style="min-height:300px">${esc(p.description)}</textarea></label>
  ${r.steps ? `<h2>Как агент готовил задачу</h2>${r.steps.map((s) => `<div class="small"><b>${esc(s.step)}:</b> ${esc(typeof s.result === "string" ? s.result : JSON.stringify(s.result))}</div>`).join("")}` : ""}
  <div class="row" style="margin-top:8px">${r.status === "created" ? `<span>Создана: <span class="mono">${esc(r.weeek_task_id)}</span> ${r.weeek_url ? `<a href="${esc(safeUrl(r.weeek_url))}" target="_blank" rel="noopener">${esc(r.weeek_url)}</a>` : ""}</span>` : `<button id="dcreate">Создать задачу в WEEEK</button>`}</div><div id="dres"></div>`;
  if (target) target.innerHTML = `<div class="card">${html}</div>`; else modal(html);
  const b = $("#dcreate");
  if (b) b.onclick = async () => {
    try {
      const out = await api(`/tasks/drafts/${r.draft_id}/create`, {body: {title: $("#dt").value, due: $("#dd").value || null, assignee_id: $("#da").value || null, column_id: $("#dc").value || null, description: $("#dds").value}});
      $("#dres").innerHTML = `<div class="banner">Задача создана: <span class="mono">${esc(out.weeek_task_id)}</span> <a href="${esc(safeUrl(out.url))}" target="_blank" rel="noopener">${esc(out.url)}</a> ${out.note ? "<br>" + esc(out.note) : ""}</div>`; b.remove();
    } catch (e) { $("#dres").innerHTML = errBox(e); }
  };
}
VIEWS.team = async (v) => {
  const wl = await api("/team/workload").catch(() => null);
  const rows = Object.entries(wl?.by_assignee || {}).sort((a, b) => b[1].overdue - a[1].overdue || b[1].active - a[1].active);
  const list = (arr, cls) => arr.map((t) => `<div class="small tlink" onclick="openTask('${esc(t.id)}')">${tag(t.due ? String(t.due).slice(0, 10) : "без срока", cls)} ${esc(t.title)}</div>`).join("");
  v.innerHTML = `<h1>Команда</h1><div class="small muted">Кто сколько задач тянет по данным WEEEK. Чтобы обновить цифры, нажми «Импортировать задачи» в разделе WEEEK. Качество работы не оценивается по рекламной конверсии: на неё влияют факторы вне контроля исполнителя.</div>
  ${rows.map(([id, x]) => `<div class="card" style="margin-bottom:8px"><b>${esc(x.name || id)}</b>
    <span class="row" style="display:inline-flex;margin:0 0 0 10px">${tag("в работе: " + x.active)} ${x.overdue ? tag("просрочено: " + x.overdue, "t-bad") : tag("просрочек нет", "t-ok")} ${tag("сделано: " + x.completed)}</span>
    ${x.overdue_tasks?.length ? `<details open><summary>Просроченные</summary>${list(x.overdue_tasks, "t-bad")}</details>` : ""}
    ${x.active_tasks?.length ? `<details><summary>В работе</summary>${list(x.active_tasks, "")}</details>` : ""}</div>`).join("") || "<div class='muted'>Пока пусто: импортируй задачи в разделе WEEEK.</div>"}`;
};
VIEWS.research = async (v) => {
  const r = await api("/research");
  v.innerHTML = `<h1>Research: новости по GEO</h1><div class="small muted">Добавь RSS-ленты новостных сайтов нужных стран. Раз в 12 часов программа сама собирает заголовки со ссылками в базу знаний. Ничего не придумывается: только реальные заголовки из лент с пометкой «не проверено». С ключом Claude добавится краткая выжимка «что это значит для рекламы в этом GEO».</div>
  <div class="card"><b>Источники</b>${r.sources.map((s) => `<div class="small">${tag(s.geo || "—")} ${esc(s.name)} <span class="muted">${esc(s.url)}</span> <a href="javascript:void(0)" onclick="resRemove('${esc(s.url)}')">убрать</a></div>`).join("") || "<div class='muted small'>пока нет</div>"}
  <form id="rsf" class="row"><input name="url" class="grow" placeholder="https://сайт/rss" required><input name="geo" placeholder="GEO" size="4"><input name="name" placeholder="название"><button>Добавить</button></form>
  <div class="row"><button class="sec" id="rsfetch">Собрать сейчас</button><span id="rsres" class="small muted"></span></div></div>
  <h2>Последние заголовки</h2><div class="card">${r.items.map((x) => `<div class="small" style="margin:3px 0">${tag(x.geo || "—")} <a href="${esc(safeUrl(x.link))}" target="_blank" rel="noopener">${esc(x.title)}</a> <span class="muted">${esc((x.added || "").slice(0, 10))}</span></div>`).join("") || "<span class='muted'>пусто</span>"}</div>`;
  $("#rsf").onsubmit = async (e) => { e.preventDefault(); try { await api("/research/sources", {body: Object.fromEntries(new FormData(e.target))}); route(); } catch (err) { alertBox(err.message); } };
  $("#rsfetch").onclick = async () => { $("#rsres").textContent = "собираю…"; const x = await api("/research/fetch", {method: "POST"}); $("#rsres").textContent = Object.values(x).map((y) => y.error ? "ошибка: " + y.error : `новых: ${y.new}`).join("; ") || "нет источников"; setTimeout(route, 1500); };
};
async function resRemove(url) { await api("/research/sources/remove", {body: {url}}); route(); }

// ---------------- Знания и память ----------------
VIEWS.knowledge = async (v) => {
  v.innerHTML = `<h1>База знаний</h1><div class="row"><input id="kq" class="grow" placeholder="Поиск (RAG)"><select id="kk"><option value="">все типы</option>${["fact", "hypothesis", "preference", "instruction", "rule", "decision", "mistake", "platform_rule", "naming", "requirement", "result"].map((k) => `<option>${k}</option>`).join("")}</select><button id="kgo">Искать</button><button class="sec" id="knew">+ Запись</button></div><div id="kl"></div>`;
  const load = async () => {
    const r = await api(`/knowledge?q=${encodeURIComponent($("#kq").value)}&kind=${$("#kk").value}`);
    $("#kl").innerHTML = r.results.map((e) => `<div class="card" style="margin-bottom:6px"><b>${esc(e.title)}</b> ${tag(e.kind)} ${tag(e.epistemic_status, e.verified ? "t-ok" : "t-warn")} <span class="small muted">источник: ${esc(e.source_type)} ${esc(e.source_ref)} · ${esc(e.created_by)}</span>
    <div style="white-space:pre-wrap">${esc(e.body)}</div><div class="row"><button class="sec" onclick="kbVerify(${e.id},${!e.verified})">${e.verified ? "Снять подтверждение" : "Подтвердить"}</button><button class="sec" onclick="kbDel(${e.id})">Удалить</button></div></div>`).join("") || "<div class='muted'>пусто</div>";
  };
  $("#kgo").onclick = () => guard(v, load);
  $("#knew").onclick = () => {
    modal(`<h1>Новая запись</h1><form id="kf" class="grid g2"><label class="f">Заголовок<input name="title" required></label><label class="f">Тип<select name="kind">${["rule", "instruction", "fact", "hypothesis", "preference", "decision", "mistake", "platform_rule", "naming", "requirement", "result"].map((k) => `<option>${k}</option>`).join("")}</select></label>
    <label class="f">Источник<select name="source_type">${["user", "creative", "experiment", "campaign", "landing", "weeek_task", "external"].map((k) => `<option>${k}</option>`).join("")}</select></label><label class="f">Ссылка/код источника<input name="source_ref"></label>
    <label class="f" style="grid-column:1/-1">Текст<textarea name="body" required></textarea></label><label><input type="checkbox" name="verified"> подтверждено</label><div><button>Сохранить</button></div></form><div id="kres"></div>`);
    $("#kf").onsubmit = async (e) => { e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); f.verified = !!f.verified; try { await api("/knowledge", {body: f}); closeModal(); route(); } catch (err) { $("#kres").innerHTML = errBox(err); } };
  };
  await load();
};
async function kbVerify(id, verified) { await api(`/knowledge/${id}`, {method: "PATCH", body: {verified}}); route(); }
async function kbDel(id) { if (confirm("Удалить запись?")) { await api(`/knowledge/${id}`, {method: "DELETE"}); route(); } }
VIEWS.memory = async (v) => {
  const r = await api("/memory");
  v.innerHTML = `<h1>Память агента</h1><div class="small muted">Подтверждённые инструкции агент использует в работе. Секретные токены и персональные данные клиентов не сохраняются.</div>
  <div class="row"><select id="mc">${Object.entries(r.categories).map(([k, n]) => `<option value="${k}">${n}</option>`).join("")}</select><input id="mt" class="grow" placeholder="Например: задачи на видео оформлять по шаблону хук / тело / CTA"><button id="madd">Сохранить</button></div>
  ${Object.entries(r.categories).map(([k, n]) => { const items = r.items.filter((i) => i.category === k); return items.length ? `<h2>${esc(n)}</h2>${items.map((i) => `<div class="card" style="margin-bottom:4px">${i.status === "pending" ? tag("ожидает подтверждения", "t-warn") : tag("подтверждено", "t-ok")} ${esc(i.content)}
    <span class="row" style="display:inline-flex;margin:0 0 0 8px">${i.status === "pending" ? `<button onclick="memDecide(${i.id},true)">Подтвердить</button><button class="sec" onclick="memDecide(${i.id},false)">Отклонить</button>` : `<button class="sec" onclick="memDel(${i.id})">Удалить</button>`}</span></div>`).join("")}` : ""; }).join("")}`;
  $("#madd").onclick = async () => { try { await api("/memory", {body: {content: $("#mt").value, category: $("#mc").value}}); route(); } catch (e) { alertBox(e.message); } };
};
async function memDecide(id, approve) { await api(`/memory/${id}/confirm`, {body: {approve}}); route(); }
async function memDel(id) { await api(`/memory/${id}`, {method: "DELETE"}); route(); }

VIEWS.aio = async (v) => {
  const st = await api("/aio/status");
  v.innerHTML = `<h1>AIO (трекер) ${st.configured ? tag("ключ вписан", "t-ok") : tag("не подключён", "t-warn")}</h1>
  <div class="small muted">Через API AIO подтягиваются кампании, лендинги, источники и офферы. Цифры (расход, клики, депы) AIO через API не отдаёт, их загружаешь отчётом: Creative Analytics → «Загрузить отчёт».
  ${st.configured ? "" : "<br><b>Чтобы подключить:</b> впиши AIO_TOKEN и AIO_TENANT_ID в файл .env и перезапусти программу."}</div>
  <div class="row"><button id="async" ${st.configured ? "" : "disabled"}>Подтянуть из AIO</button><button class="sec" id="achk" ${st.configured ? "" : "disabled"}>Проверить доступ</button>
  <span class="small muted">${st.synced_at ? "последний раз: " + esc(st.synced_at.slice(0, 16).replace("T", " ")) : ""}</span></div><div id="ares"></div><div id="alist"></div>`;
  const drawList = async () => {
    const c = await api("/aio/campaigns");
    $("#alist").innerHTML = c.length ? `<h2>Кампании (${c.length})</h2><input id="aq" class="grow" placeholder="Поиск по названию, гео, лендингу" style="width:100%;margin-bottom:6px"><div class="card" id="atab"></div>` : "";
    const draw = () => {
      const q = ($("#aq")?.value || "").toLowerCase();
      const f = c.filter((x) => !q || [x.name, x.country, (x.countries || []).join(" "), (x.landings || []).join(" "), x.owner].join(" ").toLowerCase().includes(q));
      $("#atab").innerHTML = `<table><tr><th>ID</th><th>Название</th><th>Гео</th><th>Языки</th><th>Лендинги</th><th>Владелец</th><th>Создана</th><th></th></tr>${f.map((x) => `<tr style="${x.archived ? "opacity:.5" : ""}"><td class="mono">${esc(x.id)}</td><td>${esc(x.name)}</td><td>${esc((x.countries || []).join(", ") || x.country || "")}</td><td>${esc((x.languages || []).join(", "))}</td><td class="small">${esc((x.landings || []).join(", "))}</td><td>${esc(x.owner || "")}</td><td class="muted">${esc((x.created_at || "").slice(0, 10))}</td><td>${x.archived ? tag("архив") : ""}</td></tr>`).join("")}</table>`;
    };
    if (c.length) { $("#aq").oninput = draw; draw(); }
  };
  $("#async").onclick = async (ev) => {
    const b = ev.target; b.disabled = true; b.textContent = "Тяну из AIO…";
    try {
      const r = await api("/aio/sync", {method: "POST"});
      const names = {campaigns: "кампаний", landings: "лендингов", sources: "источников", destinations: "офферов"};
      $("#ares").innerHTML = `<div class="banner">Готово: ${Object.entries(r.counts).map(([k, n]) => `${n} ${names[k] || k}`).join(", ") || "ничего"}.${Object.keys(r.errors).length ? "<br>Не получилось: " + Object.entries(r.errors).map(([k, e]) => `${esc(names[k] || k)}: ${esc(e)}`).join("; ") : ""}</div>`;
      await drawList();
    } catch (e) { $("#ares").innerHTML = errBox(e); }
    b.disabled = false; b.textContent = "Подтянуть из AIO";
  };
  $("#achk").onclick = async () => {
    $("#ares").innerHTML = "<span class='muted'>Проверяю…</span>";
    try {
      const r = await api("/aio/check", {method: "POST"});
      $("#ares").innerHTML = `<div class="card"><table><tr><th>Раздел</th><th>Доступ</th><th>Поля / ошибка</th></tr>${r.map((x) => `<tr><td>${esc(x.name)}</td><td>${x.ok ? tag("есть", "t-ok") : tag("нет", "t-bad")}</td><td class="small">${esc(x.ok ? x.fields.join(", ") : x.error)}</td></tr>`).join("")}</table></div>`;
    } catch (e) { $("#ares").innerHTML = errBox(e); }
  };
  await drawList();
};

// ---------------- Интеграции и настройки ----------------
VIEWS.integrations = async (v) => {
  const s = await api("/status"); const i = s.integrations;
  const row = (n, ok, d) => `<tr><td>${n}</td><td>${ok ? tag("подключено", "t-ok") : tag("не подключено", "t-warn")}</td><td class="small">${esc(d)}</td></tr>`;
  v.innerHTML = `<h1>Подключения</h1><div class="small muted">Ключи и токены задаются только в .env на сервере (см. .env.example и docs/INTEGRATIONS.md). Не отправляйте их в чат.</div><div class="card"><table><tr><th>Сервис</th><th>Статус</th><th>Детали</th></tr>
  ${row("Claude (Anthropic)", i.llm.connected, `сложные задачи: ${i.llm.models.complex}; простые: ${i.llm.models.cheap}`)}
  ${row("Embeddings", true, i.embeddings.provider)}
  ${row("Speech-to-Text", i.stt.provider !== "none", i.stt.provider)}
  ${row("FFmpeg", i.ffmpeg.available, "анализ видео")}
  ${row("WEEEK Public API", i.weeek.connected, i.weeek.mode === "test" ? "ТЕСТОВЫЙ РЕЖИМ — имитация" : (i.weeek.workspace || i.weeek.error || ""))}
  ${row("Meta Marketing API", i.meta.connected, i.meta.note)}
  ${row("Трекер AIO", i.tracker.connected, i.tracker.note)}
  ${row("Telegram Bot API", i.telegram.connected, i.telegram.note)}
  ${row("База данных", true, i.database.url)}</table></div>`;
};
const MODE_RU = {analyst: ["🔍 Аналитик", "Только смотрит и советует: отчёты, рейтинги, сравнения. Ничего не создаёт."],
  assistant: ["📝 Помощник", "Готовит ТЗ и черновики задач, ты сам решаешь, создавать ли их. Рекомендуемый режим."],
  operator: ["⚙️ Оператор", "Может создавать задачи в WEEEK и менять статусы, но каждый раз спрашивает подтверждение (кроме правил автосоздания)."],
  automation: ["🤖 Автоматизация", "Сам выполняет разрешённые повторяющиеся сценарии по расписанию. Включай, когда всё проверено."]};
const AUDIT_RU = (a) => ({"agent:message": "сообщение агенту", "agent:mode": "смена режима агента", "creative:upload": "загрузка креатива", "landing:create": "новый лендинг",
  "landing:monitor_run": "проверка всех лендов", "digest:send": "отправка сводки", "experiment:complete": "эксперимент завершён", "experiment:update": "эксперимент изменён",
  "weeek_hide_task": "скрытие задачи", "aio_sync": "синхронизация AIO", "ai:budget": "лимит на AI"}[a] || a.replace(/^tool:/, "инструмент: ").replace(/^confirm:/, "подтверждено: ").replace(/^reject:/, "отклонено: "));
VIEWS.settings = async (v) => {
  const [mode, usage, tools] = await Promise.all([api("/agent/mode"), api("/ai-usage"), api("/agent/tools")]);
  v.innerHTML = `<h1>Настройки</h1>
  <h2>Насколько самостоятелен агент</h2><div class="grid g4">${mode.modes.map((m) => `<label class="card" style="cursor:pointer;${m === mode.mode ? "border-color:var(--acc)" : ""}"><input type="radio" name="am" value="${m}" ${m === mode.mode ? "checked" : ""}> <b>${esc((MODE_RU[m] || [m])[0])}</b><div class="small muted" style="margin-top:4px">${esc((MODE_RU[m] || ["", ""])[1])}</div></label>`).join("")}</div>
  <div class="small muted">В любом режиме агент НЕ меняет бюджеты, не публикует рекламу, не удаляет данные и не трогает опубликованные ленды.</div>
  <div class="grid g2" style="margin-top:10px"><div class="card"><h2>Расходы на ИИ</h2>
  ${usage.llm_enabled ? "" : `<div class="banner small">Ключ Claude ещё не подключён, поэтому расходов нет. Агент работает по командам, бесплатно.</div>`}
  <div>За последние 24 часа: <b>$${fmt(usage.spent_24h_usd, 4)}</b> из лимита <input id="bud" type="number" min="0" step="1" value="${usage.daily_budget_usd}" style="width:80px"> $ в сутки <button class="sec" id="budsave">Сохранить лимит</button></div>
  <div class="small muted">Когда лимит исчерпан, агент до следующего дня переходит на бесплатный режим команд.</div>
  ${usage.items.length ? `<table><tr><th>Модель</th><th>Задача</th><th>Вызовов</th><th>Из кэша</th><th>Токены</th><th>$</th></tr>${usage.items.map((x) => `<tr><td class="mono small">${esc(x.model)}</td><td>${esc(x.purpose)}</td><td class="num">${x.calls}</td><td class="num">${x.local_cache_hits}</td><td class="num">${fmt(x.input_tokens)}/${fmt(x.output_tokens)}</td><td class="num">${fmt(x.cost_usd, 4)}</td></tr>`).join("")}</table>` : ""}</div>
  <div class="card"><h2>Пользователи</h2><div id="users"></div></div></div>
  <h2>Журнал действий <span class="small muted">что делали люди и агент</span></h2><div class="row"><select id="aud_actor"><option value="">все</option><option value="user">люди</option><option value="agent">агент</option></select></div><div class="card" id="audit"></div>
  <details><summary class="small">Инструменты агента (${tools.length})</summary><div class="card"><table><tr><th>Инструмент</th><th>Что делает</th><th>Класс</th><th>Роль</th></tr>${tools.map((t) => `<tr><td class="mono small">${esc(t.name)}</td><td class="small">${esc(t.description)}</td><td>${tag({read: "смотрит", prepare: "готовит", operate: "делает", sensitive: "особое"}[t.class] || t.class)}</td><td>${esc(t.min_role)}</td></tr>`).join("")}</table></div></details>`;
  v.querySelectorAll("input[name=am]").forEach((r) => r.onchange = async () => { try { await api("/agent/mode", {body: {mode: r.value}}); route(); } catch (e) { alertBox(e.message); } });
  $("#budsave").onclick = async () => { try { await api("/ai-usage/budget", {body: {daily_budget_usd: +$("#bud").value}}); alertBox("Лимит сохранён"); } catch (e) { alertBox(e.message); } };
  const loadAudit = async () => {
    const a = await api(`/audit?limit=150&actor=${$("#aud_actor").value}`);
    $("#audit").innerHTML = `<table><tr><th>Когда</th><th>Кто</th><th>Что</th><th>Итог</th><th>Детали</th></tr>${a.map((x) => `<tr><td class="small muted">${esc(x.ts.slice(0, 16).replace("T", " "))}</td><td>${x.actor === "agent" ? "🤖 агент" : x.actor === "scheduler" ? "⏰ расписание" : "👤 #" + esc(x.user_id ?? "")}</td><td>${esc(AUDIT_RU(x.action))}</td><td>${x.status === "ok" ? "" : tag(x.status === "denied" ? "запрещено" : x.status, "t-warn")}</td><td class="small muted">${esc(x.detail || JSON.stringify(x.params).slice(0, 140))}</td></tr>`).join("")}</table>`;
  };
  $("#aud_actor").onchange = loadAudit;
  try {
    const users = await api("/users");
    $("#users").innerHTML = `<table><tr><th>Имя</th><th>Роль</th><th>WEEEK ID</th></tr>${users.map((u) => `<tr><td>${esc(u.name)}</td><td>${esc(u.role)}</td><td class="small">${esc(u.weeek_user_id || "")}</td></tr>`).join("")}</table>
    <div class="small muted">Роли: viewer — только смотрит; creative — загружает креативы; buyer — ставит задачи и ведёт эксперименты; admin — всё, включая настройки.</div>
    <form id="uf2" class="row"><input name="name" placeholder="Имя" required><select name="role"><option>viewer</option><option>creative</option><option>buyer</option><option>admin</option></select><input name="weeek_user_id" placeholder="WEEEK ID (необязательно)"><button>Добавить и выдать вход</button></form>`;
    $("#uf2").onsubmit = async (e) => { e.preventDefault(); const r = await api("/users", {body: Object.fromEntries(new FormData(e.target))}); alertBox(`Ссылка для входа (покажется один раз, перешли человеку лично):\n${location.origin}/?token=${r.token}`); };
    await loadAudit();
  } catch { $("#users").innerHTML = "<span class='muted'>Доступно администратору</span>"; $("#audit").innerHTML = "<span class='muted'>Доступно администратору</span>"; }
};

// ---------------- Старт ----------------
$("#loginBtn").onclick = async () => { TOKEN = $("#token").value.trim(); localStorage.setItem("mbb_token", TOKEN); $("#loginErr").textContent = ""; try { await api("/me"); boot(); } catch (e) { $("#loginErr").textContent = "Неверный токен"; } };
$("#token").onkeydown = (e) => e.key === "Enter" && $("#loginBtn").click();
if (TOKEN) boot(); else $("#login").classList.remove("hidden");
