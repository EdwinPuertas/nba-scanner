"use strict";
const $ = (s, el = document) => el.querySelector(s);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const pct = (x, d = 0) => x == null || isNaN(x) ? "—" : (x * 100).toFixed(d).replace(".", ",") + " %";
const num = (x, d = 1) => x == null || isNaN(x) ? "—" : Number(x).toFixed(d).replace(".", ",");
const VTAG = {FUERTE: "tag tag-solid", VALOR: "tag tag-accent", NEUTRO: "tag tag-outline", EVITAR: "tag tag-neutral",
  "FAVORITO CLARO": "tag tag-solid", FAVORITO: "tag tag-accent", PAREJO: "tag tag-outline"};
const RANK = {FUERTE: 3, VALOR: 2, NEUTRO: 1, EVITAR: 0};
const MODELS = [["bayes", "Bayes", "B"], ["markov", "Markov", "M"], ["arboles", "Árboles", "Á"], ["transformer", "Transformer", "T"], ["mercado", "Casa (mercado)", "C"]];
const AGENT_KIND = {ingesta: "Obligatorio", features: "Obligatorio", proyeccion: "Obligatorio", mercado: "Obligatorio", reglas: "Obligatorio",
  lesiones: "Opcional", historial: "Opcional", evaluacion: "Opcional", cuotas: "Opcional", modelos: "Modelo", logica: "Opcional", backtest: "Opcional"};
const AGENT_NAME = {ingesta: "Ingesta ESPN", lesiones: "Lesiones", features: "Features", proyeccion: "Proyección", mercado: "Líneas de props",
  reglas: "Reglas de props", historial: "Historial", evaluacion: "Evaluación", cuotas: "Cuotas", modelos: "Modelos", logica: "Lógica FOL", backtest: "Backtest"};
const NAV = [["↑", "Resumen", "#top"], ["00", "Calendario", "#calendario"], ["01", "Victoria", "#victoria"], ["02", "Equipos", "#equipos"],
  ["02B", "Histórico", "#historico"], ["03", "Jugadores", "#jugadores"], ["04", "Props", "#props"], ["05", "Agentes", "#agentes"],
  ["06", "Reglas", "#reglas"], ["07", "Backtest", "#backtest"]];
const S = {status: null, verdicts: [], winprob: null, schedule: null, teams: [], players: [], ghist: null, track: null, backtest: null, events: []};
const UI = {q: "", pf: "TODOS", propAll: false, propOpen: new Set(), day: null, sel: null, pq: "", pteam: "", pAll: false,
  h: {season: "", team: "", type: "", from: "", to: "", all: false, init: false}};
const live = {ok: false, games: {}};

async function getJSON(n) {
  try { const r = await fetch(`data/${n}?t=${Date.now()}`, {cache: "no-store"}); return r.ok ? await r.json() : null; } catch { return null; }
}
function tname(t) {
  const n = (S.schedule && S.schedule.team_names) || (S.winprob && S.winprob.team_names) || (S.ghist && S.ghist.team_names) || {};
  return n[t] || t;
}
function nick(t) { const n = tname(t); return n === t ? t : n.split(" ").slice(-1)[0] === "Blazers" ? "Trail Blazers" : n.split(" ").slice(-1)[0]; }
function bogTime(iso) { if (!iso) return "—"; try { return new Date(iso).toLocaleTimeString("es-CO", {timeZone: "America/Bogota", hour: "numeric", minute: "2-digit"}); } catch { return "—"; } }
function bogDate(iso) { if (!iso) return "—"; try { return new Date(iso).toLocaleString("es-CO", {timeZone: "America/Bogota", day: "numeric", month: "short", hour: "numeric", minute: "2-digit"}); } catch { return iso; } }
function dayLabel(d) { try { return new Date(d + "T12:00:00").toLocaleDateString("es-CO", {weekday: "short", day: "numeric", month: "short"}); } catch { return d; } }
function ago(iso) { if (!iso) return "—"; const m = Math.round((Date.now() - new Date(iso)) / 60000); return m < 1 ? "hace segundos" : m < 60 ? `hace ${m} min` : m < 2880 ? `hace ${Math.round(m / 60)} h` : `hace ${Math.round(m / 1440)} d`; }

/* ─────────────── sidebar ─────────────── */
function renderNav() {
  $("#nav").innerHTML = NAV.map(([n, l, h]) => `<a href="${h}"><span>${n}</span><span>${l}</span></a>`).join("");
}
function gameState(g) { const lv = live.games[g.game_id] || {}; return {st: lv.status || g.status, hp: lv.home_pts ?? g.home_pts, ap: lv.away_pts ?? g.away_pts, clock: lv.clock || ""}; }
function renderSidebar() {
  const s = S.status, sc = S.schedule;
  const games = (sc && sc.games) || [];
  const liveG = games.find(g => gameState(g).st === 2);
  const next = games.find(g => g.date >= (sc ? sc.today : "") && gameState(g).st === 1);
  const dot = $("#liveDot");
  if (liveG) { const x = gameState(liveG); dot.classList.remove("off"); $("#liveTxt").textContent = `En vivo · ${liveG.away} ${x.ap ?? 0}–${x.hp ?? 0} ${liveG.home}`; }
  else if (next) { dot.classList.add("off"); $("#liveTxt").textContent = `Próximo · ${next.away} @ ${next.home} ${bogTime(next.time_utc)}`; }
  else { dot.classList.add("off"); $("#liveTxt").textContent = "Sin partidos en curso"; }
  $("#runTxt").textContent = s ? `Corrida ${bogDate(s.generated_at)} · ${ago(s.generated_at)}` : "esperando datos…";
  const rl = $("#runLink"); if (s && s.run_url) { rl.href = s.run_url; rl.hidden = false; } else rl.hidden = true;
}

/* ─────────────── resumen ─────────────── */
function renderNotices() {
  const s = S.status, out = [];
  if (!s) out.push(["Sin datos", "No se encontró data/status.json."]);
  else {
    if (s.data_source === "synthetic") out.push(["Datos sintéticos", "Ninguna fuente real respondió; jugadores y resultados simulados."]);
    if (s.line_kind === "proxy") out.push(["Props con línea proxy", "Promedio de 10 partidos + 0,5 a −110: muestran el flujo, no miden rentabilidad."]);
    if ((s.agents || []).some(a => a.status === "error")) out.push(["Error en la corrida", (s.agents.find(a => a.status === "error") || {}).error || ""]);
  }
  $("#notices").innerHTML = out.map(([b, t]) => `<div class="notice" role="status"><b>${esc(b)}</b><span>${esc(t)}</span></div>`).join("");
}
function scaleR(score) { return Math.min((100 - score) * 1.55 / 100, 0.95); }
function renderSummary() {
  const v = S.verdicts;
  $("#counts").innerHTML = ["FUERTE", "VALOR", "NEUTRO", "EVITAR"].map(k =>
    `<div class="kcell"><span class="k">${k}</span><span class="v num">${v.filter(x => x.verdict === k).length}</span></div>`).join("");
  $("#radarCap").textContent = `${v.length} props · cada punto un jugador`;
  const bands = ((S.status && S.status.rules && S.status.rules.verdicts) || [[75], [60], [45]]).map(b => b[0]).filter(t => t > 0);
  let html = `<div class="ring" style="inset:0"></div>`;
  bands.slice().sort((a, b) => a - b).forEach(t => {
    const r = scaleR(t), inset = (1 - r) * 50;
    html += `<div class="ring${t === Math.max(...bands) ? " core" : ""}" style="inset:${inset}%"></div>`;
  });
  html += `<div class="ax" style="left:50%;top:0;bottom:0;width:1px"></div><div class="ax" style="top:50%;left:0;right:0;height:1px"></div>`;
  bands.forEach(t => { html += `<span class="rl" style="top:${50 - scaleR(t) * 50}%">${t}</span>`; });
  const ql = UI.q.trim().toLowerCase();
  const sorted = v.slice().sort((a, b) => b.score - a.score);
  sorted.forEach((p, i) => {
    const a = i * 2.39996323 - Math.PI / 2, r = scaleR(p.score) * 50;   // ángulo áureo: reparte los puntos sin formar espiral
    const x = 50 + Math.cos(a) * r, y = 50 + Math.sin(a) * r, k = p.verdict;
    const hit = ql && String(p.player).toLowerCase().includes(ql);
    const bg = k === "FUERTE" ? "var(--color-accent)" : k === "VALOR" ? "var(--color-accent-300)" : "var(--color-bg)";
    const bd = k === "EVITAR" ? "1.5px dashed var(--color-neutral-600)" : "1.5px solid var(--color-accent)";
    html += `<div class="pt" title="${esc(p.player)} · ${esc(p.stat)} ${esc(p.side)} ${esc(p.line)} · ${p.score}" style="left:${x}%;top:${y}%;background:${bg};border:${bd};box-shadow:${hit ? "0 0 0 4px var(--color-accent-200)" : "none"};opacity:${ql && !hit ? .3 : 1};z-index:${hit ? 2 : 1}"></div>`;
  });
  $("#radar").innerHTML = html;
}
function renderPipe() {
  const s = S.status; const ag = {}; ((s && s.agents) || []).forEach(a => ag[a.name] = a);
  const w = S.winprob, c = w && w.card;
  const cls = n => { const st = (ag[n] || {}).status; return st === "error" ? "err" : st === "warn" ? "warn" : (!st || st === "idle" || st === "skipped") ? "idle" : ""; };
  const cells = [
    ["01", "Ingesta", ag.ingesta ? `${(s.data_source || "").toUpperCase()} · ${((ag.historial || {}).records || ag.ingesta.records || 0).toLocaleString("es-CO")} registros` : "—", "ingesta"],
    ["02", "Features", ag.features ? `${(ag.features.records || 0).toLocaleString("es-CO")} jugadores · sin fuga` : "—", "features"],
    ["03", "Proyección", c ? `${Object.keys(c.models || {}).length} votantes en paralelo` : "—", "modelos"],
    ["04", "Mercado", c && c.market_coverage ? `cuotas en ${pct(c.market_coverage.all, 0)} del historial` : (ag.cuotas || {}).detail || "—", "cuotas"],
    ["05", "Reglas", w ? `${(w.rules || []).length} reglas FOL · ${(w.rules || []).reduce((a, r) => a + r.fired, 0)} disparos` : "—", "logica"],
    ["06", "Veredicto", `${S.verdicts.length} props · ${((w && w.games) || []).length} partidos`, "reglas"]];
  $("#pipe").innerHTML = cells.map(([n, l, d, k]) => `<div title="${esc((ag[k] || {}).detail || "")}"><b>${n} · ${l}</b><span>${esc(d)}</span><div class="pb ${cls(k)}"></div></div>`).join("");
}

/* ─────────────── calendario ─────────────── */
const STATE = {1: ["Programado", "tag tag-outline"], 2: ["En vivo", "tag tag-solid"], 3: ["Final", "tag tag-neutral"]};
function wpGame(id) { return ((S.winprob && S.winprob.games) || []).find(g => g.game_id === id); }
function renderCalendar() {
  const sc = S.schedule;
  if (!sc || !(sc.games || []).length) { $("#days").innerHTML = ""; $("#calBody").innerHTML = '<tr><td colspan="8" class="empty">Sin partidos en el calendario.</td></tr>'; return; }
  const dates = [...new Set(sc.games.map(g => g.date))].sort();
  if (!UI.day || !dates.includes(UI.day)) UI.day = dates.includes(sc.today) ? sc.today : (dates.find(d => d >= sc.today) || dates[0]);
  $("#days").innerHTML = dates.map(d => {
    const n = sc.games.filter(g => g.date === d).length, tag = d === sc.today ? "Hoy" : d < sc.today ? "Ayer" : dayLabel(d);
    return `<button type="button" aria-pressed="${d === UI.day}" data-d="${esc(d)}">${esc(tag)}<small>${n} partidos</small></button>`;
  }).join("");
  const rows = sc.games.filter(g => g.date === UI.day);
  if (!UI.sel || !sc.games.some(g => g.game_id === UI.sel)) {
    const lv = sc.games.find(g => gameState(g).st === 2 && wpGame(g.game_id));
    const up = sc.games.find(g => g.date >= sc.today && wpGame(g.game_id));
    UI.sel = (lv || up || rows[0] || {}).game_id;
  }
  $("#calSub").textContent = `${dayLabel(UI.day)} · ${rows.length} partidos · hora de Bogotá${live.ok ? " · marcador en vivo desde ESPN" : ""} · clic en un partido para ver los votos`;
  $("#calBody").innerHTML = rows.map(g => {
    const x = gameState(g), [stTxt, stCls] = STATE[x.st] || ["—", "tag tag-outline"];
    const ph = g.p_home, home = ph >= 0.5, p = ph == null ? null : home ? ph : 1 - ph;
    const hw = x.st === 3 && x.hp != null ? x.hp > x.ap : null;
    const ok = hw != null && ph != null ? (home === hw) : null;
    const wg = wpGame(g.game_id);
    const votes = wg ? MODELS.filter(([k]) => wg.models[k] != null).map(([k, name, l]) => {
      const vp = wg.models[k], agree = (vp >= 0.5) === home;
      return `<span class="${agree ? "on" : ""}" title="${esc(name)}: ${esc(home ? g.home : g.away)} ${pct(home ? vp : 1 - vp)}">${l}</span>`;
    }).join("") : (g.votes ? `<span class="mut num" style="border:0;width:auto">${g.votes[0]}–${g.votes[1]}</span>` : "—");
    const mp = g.market_p, mside = mp == null ? null : mp >= 0.5 ? g.home : g.away, mprob = mp == null ? null : Math.max(mp, 1 - mp);
    return `<tr class="click${g.game_id === UI.sel ? " sel" : ""}" data-id="${esc(g.game_id)}">
      <td class="num">${esc(bogTime(g.time_utc))}</td>
      <td><button type="button" class="rowbtn" data-sel="${esc(g.game_id)}" aria-pressed="${g.game_id === UI.sel}"><span style="font-weight:500">${esc(nick(g.away))} @ ${esc(nick(g.home))}</span><small>${esc(g.away)} @ ${esc(g.home)}</small><span class="sr"> · ver votos del partido</span></button></td>
      <td><span class="${stCls}">${stTxt}${x.st === 2 && x.clock ? " · " + esc(x.clock) : ""}</span></td>
      <td class="num" style="font-weight:500">${x.hp != null ? `${x.ap}–${x.hp}` : "—"}</td>
      <td>${p != null ? `<div class="pick"><b>${esc(home ? g.home : g.away)}</b><div class="bar"><i style="width:${p * 100}%"></i></div><span class="num" style="font-size:12px">${pct(p)}</span>${ok != null ? (ok ? ' <span class="ok" title="acertó">✓</span>' : ' <span class="ko" title="falló">✗</span>') : ""}</div>` : '<span class="mut">sin predicción</span>'}</td>
      <td><div class="votes">${votes}</div></td>
      <td class="num" title="${mp != null ? `${esc(g.provider || "casa")}: ${esc(mside)} ${pct(mprob, 1)} sin margen` : ""}">${mp != null ? `${esc(mside)} ${num(1 / mprob, 2)}` : "—"}</td>
      <td>${g.verdict ? `<span class="${VTAG[g.verdict] || "tag tag-outline"}">${esc(g.verdict)}</span>` : '<span class="mut">—</span>'}</td></tr>`;
  }).join("");
}
$("#days").addEventListener("click", e => { const b = e.target.closest("[data-d]"); if (b) { UI.day = b.dataset.d; keepFocus(renderCalendar); } });
function selectRow(tr) { UI.sel = tr.dataset.id; keepFocus(() => { renderCalendar(); renderVictory(); }); }
$("#calBody").addEventListener("click", e => { const tr = e.target.closest("tr[data-id]"); if (tr) selectRow(tr); });

async function refreshLive() {
  const sc = S.schedule; if (!sc || !sc.games.some(g => g.date === sc.today)) return;
  try {
    const r = await fetch(`https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates=${sc.today.replaceAll("-", "")}`, {cache: "no-store"});
    if (!r.ok) throw 0;
    const d = await r.json();
    for (const ev of d.events || []) {
      const c = (ev.competitions || [{}])[0], t = (ev.status || {}).type || {}, side = {};
      for (const x of c.competitors || []) side[x.homeAway] = x;
      live.games[String(ev.id)] = {status: t.completed ? 3 : t.state === "in" ? 2 : 1,
        home_pts: t.state !== "pre" && side.home ? Number(side.home.score) : null,
        away_pts: t.state !== "pre" && side.away ? Number(side.away.score) : null,
        clock: t.state === "in" ? (t.shortDetail || "") : ""};
    }
    live.ok = true;
  } catch { live.ok = false; }
  renderSidebar(); keepFocus(renderCalendar);
}

/* ─────────────── victoria ─────────────── */
function ruleBody(text) { const t = String(text || ""); const i = t.indexOf(":", t.indexOf("regla") + 6); return (i >= 0 ? t.slice(i + 1) : t).replace(/\s+/g, " ").trim(); }
function renderVictory() {
  const w = S.winprob, sc = S.schedule;
  const g = wpGame(UI.sel), sg = sc && sc.games.find(x => x.game_id === UI.sel);
  const card = $("#selCard"), corners = '<i class="corner tl"></i><i class="corner tr"></i><i class="corner bl"></i><i class="corner br"></i>';
  if (!w || !g) {
    card.innerHTML = corners + `<span class="mut" style="font-size:13px">${sg ? `${esc(sg.away)} @ ${esc(sg.home)} · ${esc(dayLabel(sg.date))}` : "Sin partido seleccionado"}</span><span style="font-family:var(--font-heading);font-size:28px">Sin desglose de modelos</span><span class="mut" style="font-size:13px">El desglose existe para los partidos de los próximos 3 días.</span>`;
    $("#mrows").innerHTML = ""; $("#fired").innerHTML = '<div><span>—</span></div>'; renderValStrip(); return;
  }
  const home = g.p_home >= 0.5, p = home ? g.p_home : 1 - g.p_home, ctx = g.context || {};
  const mk = ctx.has_market ? (home ? ctx.market_p : 1 - ctx.market_p) : null;
  card.innerHTML = corners + `<span class="mut" style="font-size:12px">${esc(nick(g.away))} @ ${esc(nick(g.home))} · ${esc(dayLabel(g.date))}${sg ? " · " + esc(bogTime(sg.time_utc)) : ""}</span>
    <div style="display:flex;align-items:baseline;gap:12px;flex-wrap:wrap"><span class="big num">${pct(p)}</span><span style="font-family:var(--font-heading);font-weight:600;font-size:24px">${esc(tname(home ? g.home : g.away))}</span></div>
    <span class="mut" style="font-size:13px">Ensamble final tras reglas${mk != null ? ` · casa implica ${pct(mk)}` : " · sin cuota de la casa"}${g.verdict ? ` · <span class="${VTAG[g.verdict]}">${esc(g.verdict)}</span>` : ""}</span>
    ${(g.flags || []).length ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px">${g.flags.map(f => `<span class="tag tag-neutral">${esc(f)}</span>`).join("")}</div>` : ""}`;
  const weights = w.weights || {};
  const rows = MODELS.filter(([k]) => g.models[k] != null).map(([k, name]) => [name, g.models[k], `peso ${num(weights[k], 2)}`, k === "mercado" ? "var(--color-neutral-500)" : "var(--color-accent-400)", false]);
  rows.push(["Ensamble", g.p_home_models ?? g.p_home, "antes de reglas", "var(--color-accent-500)", false]);
  rows.push(["Final", g.p_home, "tras reglas FOL", "var(--color-accent)", true]);
  $("#mrows").innerHTML = rows.map(([name, v, wt, col, strong]) => { const q = home ? v : 1 - v;
    return `<div class="mrow${strong ? " strong" : ""}"><span>${esc(name)}</span><div class="track"><i style="width:${q * 100}%;background:${col}"></i></div><span class="num" style="font-weight:500;text-align:right">${pct(q)}</span><span class="mut" style="font-size:12px">${esc(wt)}</span></div>`; }).join("")
    + `<p class="mut" style="margin:8px 0 0;font-size:12px">Probabilidad de que gane ${esc(home ? g.home : g.away)} · línea vertical = 50 % · votos ${g.votes_home}–${g.votes_away} (local–visitante) · desacuerdo ${pct(g.disagreement)}</p>`;
  const texts = Object.fromEntries((w.rules || []).map(r => [r.name, r.text]));
  const adj = g.adjustments || [];
  const lines = (g.fired || []).map(f => {
    const name = f.replace(/\(.*\)$/, ""), team = (f.match(/\((.*)\)$/) || [])[1];
    const a = adj.find(x => x.rule === name && (!team || x.team === team));
    let eff = a ? `${a.delta > 0 ? "+" : "−"}${num(Math.abs(a.delta) * 100, 0)} pp ${a.team}` : g.verdict_rule === name ? `veredicto «${g.verdict}»` : "bandera";
    return `<div><span><span class="name">${esc(name)}${team ? "(" + esc(team) + ")" : ""}</span><br>${esc(ruleBody(texts[name]))}</span><em>${esc(eff)}</em></div>`;
  });
  $("#fired").innerHTML = lines.join("") || '<div><span>Ninguna regla disparó en este partido.</span></div>';
  renderValStrip();
}
function renderValStrip() {
  const c = S.winprob && S.winprob.card; if (!c) { $("#valStrip").innerHTML = ""; return; }
  const e = c.ensamble || {}, m = (c.models || {}).mercado || {}, el = (c.baselines || {}).elo || {};
  $("#valStrip").innerHTML = `<div class="kcell"><span class="k">Ensamble</span><span class="v num" style="color:var(--color-accent)">${pct(e.accuracy, 1)}</span><span class="d">log-loss ${num(e.logloss, 3)}</span></div>
    <div class="kcell"><span class="k">Casa</span><span class="v num">${pct(m.accuracy, 1)}</span><span class="d">log-loss ${num(m.logloss, 3)}</span></div>
    <div class="kcell"><span class="k">Solo Elo</span><span class="v num">${pct(el.accuracy, 1)}</span><span class="d">log-loss ${num(el.logloss, 3)}</span></div>`;
}
function renderTrack() {
  const t = S.track, el = $("#track");
  if (!t || !t.dia) { el.innerHTML = `<span class="colhead">En producción · predicciones previas vs resultado</span><p class="mut" style="margin:0;font-size:14px">Aún no hay partidos predichos y terminados. El job diario de las 4:07 a. m. los compara con los resultados reales.</p>`; return; }
  const d = t.dia, a = t.acumulado, hits = Math.round(d.sistema.accuracy * d.n);
  el.innerHTML = `<span class="colhead">En producción · predicciones previas vs resultado</span>
    <div class="kgrid" style="grid-template-columns:repeat(auto-fit,minmax(180px,1fr))">
      <div class="kcell"><span class="k">${esc(dayLabel(t.day))}</span><span class="v num" style="color:var(--color-accent)">${hits}/${d.n}</span><span class="d">${pct(d.sistema.accuracy)} · log-loss ${num(d.sistema.logloss, 3)}</span></div>
      ${d.mercado ? `<div class="kcell"><span class="k">Casa ese día</span><span class="v num">${pct(d.mercado.accuracy)}</span><span class="d">log-loss ${num(d.mercado.logloss, 3)}</span></div>` : ""}
      <div class="kcell"><span class="k">Acumulado</span><span class="v num">${pct(a.sistema.accuracy, 1)}</span><span class="d">${a.n} partidos desde ${esc(t.desde)}${a.mercado ? ` · casa ${pct(a.mercado.accuracy, 1)}` : ""}</span></div>
    </div>`;
}

/* ─────────────── equipos ─────────────── */
function renderTeams() {
  $("#tBody").innerHTML = (S.teams || []).map(t => {
    const f = (t.form10 || "").padStart(10, "·").slice(-10);
    const l10 = f.split("").map(c => `<i class="${c === "W" ? "w" : ""}" style="${c === "·" ? "opacity:.3" : ""}" title="${c === "W" ? "victoria" : c === "L" ? "derrota" : ""}"></i>`).join("");
    const n = t.next || {};
    const streak = t.streak > 0 ? `G${t.streak}` : t.streak < 0 ? `P${-t.streak}` : "—";
    return `<tr><td class="rank">${esc(t.rank)}</td><td style="font-weight:500">${esc(t.name)} <span class="mut" style="font-size:12px">${esc(t.team)}</span></td>
      <td class="num">${t.wins != null ? `${t.wins}–${t.losses}` : "—"}</td><td class="num" style="font-weight:500">${num(t.elo, 0)}</td>
      <td><div class="l10" aria-label="últimos 10: ${esc(t.form10 || "")}">${l10}</div></td><td>${streak}</td>
      <td style="font-size:13px">${n.opp ? `${n.home ? "vs" : "@"} ${esc(n.opp)} · ${esc(n.date === (S.schedule || {}).today ? "hoy" : dayLabel(n.date))}` : "—"}</td>
      <td class="num">${n.p_win != null ? pct(n.p_win) : "—"}</td></tr>`;
  }).join("") || '<tr><td colspan="8" class="empty">Sin equipos.</td></tr>';
}

/* ─────────────── histórico ─────────────── */
function histRows() {
  const h = S.ghist; if (!h) return [];
  const ix = Object.fromEntries(h.columns.map((c, i) => [c, i]));
  return h.games.map(r => ({date: r[ix.date], season: r[ix.season], type: r[ix.season_type], home: r[ix.home], away: r[ix.away], hp: r[ix.home_pts], ap: r[ix.away_pts], m: r[ix.market_p], p: r[ix.p_home]}));
}
function renderHistory() {
  const all = histRows(), H = UI.h;
  if (!all.length) { $("#hBody").innerHTML = '<tr><td colspan="7" class="empty">Sin historial.</td></tr>'; return; }
  if (!H.init) {
    const seasons = [...new Set(all.map(r => r.season))].filter(Boolean).sort().reverse(); H.season = seasons[0] || "";
    $("#hSeason").innerHTML = '<option value="">Todas</option>' + seasons.map(x => `<option ${x === H.season ? "selected" : ""}>${esc(x)}</option>`).join("");
    const teams = [...new Set(all.flatMap(r => [r.home, r.away]))].sort();
    $("#hTeam").innerHTML = '<option value="">Todos</option>' + teams.map(t => `<option value="${esc(t)}">${esc(t)} · ${esc(tname(t))}</option>`).join("");
    H.init = true;
  }
  let rows = all.filter(r => (!H.season || r.season === H.season) && (!H.team || r.home === H.team || r.away === H.team) && (!H.type || String(r.type) === H.type) && (!H.from || r.date >= H.from) && (!H.to || r.date <= H.to));
  const n = rows.length, hw = rows.filter(r => r.hp > r.ap).length;
  const wm = rows.filter(r => r.m != null), mOk = wm.filter(r => (r.m >= .5) === (r.hp > r.ap)).length;
  const wp = rows.filter(r => r.p != null), pOk = wp.filter(r => (r.p >= .5) === (r.hp > r.ap)).length;
  let team = ""; if (H.team) { const w = rows.filter(r => (r.home === H.team) === (r.hp > r.ap)).length; team = `<div class="kcell"><span class="k">${esc(H.team)}</span><span class="v num">${w}–${n - w}</span><span class="d">récord en el filtro</span></div>`; }
  $("#hSum").innerHTML = `<div class="kcell"><span class="k">Partidos</span><span class="v num">${n}</span><span class="d">en el filtro</span></div>
    <div class="kcell"><span class="k">Gana el local</span><span class="v num">${n ? pct(hw / n, 1) : "—"}</span><span class="d">${hw} de ${n}</span></div>
    <div class="kcell"><span class="k">La casa acertó</span><span class="v num">${wm.length ? pct(mOk / wm.length, 1) : "—"}</span><span class="d">${mOk} de ${wm.length} con cuota</span></div>
    <div class="kcell"><span class="k">El sistema acertó</span><span class="v num" style="color:var(--color-accent)">${wp.length ? pct(pOk / wp.length, 1) : "—"}</span><span class="d">${wp.length ? `${pOk} de ${wp.length} predichos` : "sin predicciones evaluadas aún"}</span></div>${team}`;
  const LIM = 60, mb = $("#hMore"); mb.hidden = n <= LIM; mb.textContent = H.all ? "Mostrar menos" : `Mostrar los ${n} partidos`;
  if (!H.all) rows = rows.slice(0, LIM);
  const mark = (p, r) => p == null ? '<span class="mut">—</span>' : `${esc(p >= .5 ? r.home : r.away)} ${pct(Math.max(p, 1 - p))} ${(p >= .5) === (r.hp > r.ap) ? '<span class="ok">✓</span>' : '<span class="ko">✗</span>'}`;
  $("#hBody").innerHTML = rows.map(r => `<tr><td class="num">${esc(r.date)}</td><td class="mut">${esc(r.season)}${r.type === 3 ? " · PO" : ""}</td>
    <td>${r.ap > r.hp ? `<b>${esc(r.away)}</b>` : esc(r.away)} @ ${r.hp > r.ap ? `<b>${esc(r.home)}</b>` : esc(r.home)}</td>
    <td class="num" style="font-weight:500">${r.ap}–${r.hp}</td><td style="font-weight:500">${esc(r.hp > r.ap ? r.home : r.away)}</td><td class="num">${mark(r.m, r)}</td><td class="num">${mark(r.p, r)}</td></tr>`).join("")
    || '<tr><td colspan="7" class="empty">Ningún partido coincide con el filtro.</td></tr>';
  $("#hSub").textContent = `${all.length.toLocaleString("es-CO")} partidos terminados · cuota de cierre de DraftKings / ESPN BET vía ESPN · predicción guardada antes de cada partido.`;
}
[["#hSeason", "season"], ["#hTeam", "team"], ["#hType", "type"], ["#hFrom", "from"], ["#hTo", "to"]].forEach(([s, k]) =>
  $(s).addEventListener("change", e => { UI.h[k] = e.target.value; UI.h.all = false; renderHistory(); }));
$("#hMore").addEventListener("click", () => { UI.h.all = !UI.h.all; renderHistory(); });

/* ─────────────── jugadores ─────────────── */
function renderPlayers() {
  const all = S.players || [];
  const sel = $("#pteam"), teams = [...new Set(all.map(p => p.team))].sort();
  if (sel.options.length !== teams.length + 1) sel.innerHTML = '<option value="">Todos</option>' + teams.map(t => `<option value="${esc(t)}">${esc(t)} · ${esc(tname(t))}</option>`).join("");
  sel.value = UI.pteam;
  let rows = all.filter(p => (!UI.pteam || p.team === UI.pteam) && (!UI.pq || p.name.toLowerCase().includes(UI.pq)));
  const n = rows.length, LIM = 50, mb = $("#pMore"); mb.hidden = n <= LIM; mb.textContent = UI.pAll ? "Mostrar menos" : `Mostrar los ${n} jugadores`;
  if (!UI.pAll) rows = rows.slice(0, LIM);
  $("#plSub").textContent = `${all.length} jugadores con minutos esta temporada · promedios por partido · prop evaluado si su equipo juega en la jornada.`;
  $("#pBody").innerHTML = rows.map(p => `<tr><td><div class="teamcell"><span style="font-weight:500">${esc(p.name)}</span><small>${esc(p.team)}</small></div></td>
    <td class="num">${p.gp}</td><td class="num">${num(p.min)}</td><td class="num" style="font-weight:500">${num(p.pts)}</td>
    <td class="num" style="color:${p.pts_l5 >= p.pts ? "var(--color-accent-700)" : "var(--color-neutral-700)"}">${num(p.pts_l5)}</td>
    <td class="num">${num(p.reb)}</td><td class="num">${num(p.ast)}</td><td class="num">${num(p.fg3m)}</td>
    <td>${p.prop ? `<span class="num">${p.prop.side === "OVER" ? "Más" : "Menos"} ${esc(p.prop.line)}</span> <span class="${VTAG[p.prop.verdict]}">${esc(p.prop.verdict)}</span>` : '<span class="mut">—</span>'}</td></tr>`).join("")
    || '<tr><td colspan="9" class="empty">Sin jugadores.</td></tr>';
}
$("#pq").addEventListener("input", e => { UI.pq = e.target.value.trim().toLowerCase(); renderPlayers(); });
$("#pteam").addEventListener("change", e => { UI.pteam = e.target.value; renderPlayers(); });
$("#pMore").addEventListener("click", () => { UI.pAll = !UI.pAll; renderPlayers(); });

/* ─────────────── props ─────────────── */
function renderProps() {
  const v = S.verdicts, ql = UI.q.trim().toLowerCase();
  $("#propFilters").innerHTML = ["TODOS", "FUERTE", "VALOR", "NEUTRO", "EVITAR"].map(k =>
    `<button aria-pressed="${UI.pf === k}" data-f="${k}">${k}<small>${k === "TODOS" ? v.length : v.filter(x => x.verdict === k).length}</small></button>`).join("");
  let rows = v.filter(p => (UI.pf === "TODOS" || p.verdict === UI.pf) && (!ql || String(p.player).toLowerCase().includes(ql))).sort((a, b) => b.score - a.score);
  const n = rows.length, LIM = 40, mb = $("#propMore"); mb.hidden = n <= LIM; mb.textContent = UI.propAll ? "Mostrar menos" : `Mostrar los ${n} props`;
  if (!UI.propAll) rows = rows.slice(0, LIM);
  $("#propBody").innerHTML = rows.map(p => {
    const id = `${p.player}|${p.stat}|${p.line}`, proj = (p.projection || {}).mean, sign = p.side === "OVER" ? 1 : -1;
    const edge = proj != null && p.line ? sign * (proj - p.line) / p.line * 100 : null;
    const main = `<tr class="click" data-id="${esc(id)}">
      <td><button type="button" class="rowbtn" data-prop="${esc(id)}" aria-expanded="${UI.propOpen.has(id)}"OVER" ? "más" : "menos"} de ${esc(p.line)}"><span style="font-weight:500">${esc(p.player)}</span><small>${esc(p.team || "")}${p.opp ? " vs " + esc(p.opp) : ""}</small><span class="sr"> · desglose del puntaje</span></button></td>
      <td>${esc(p.stat)} · ${p.side === "OVER" ? "más" : "menos"}</td><td class="num">${num(p.line)}</td><td class="num" style="font-weight:500">${num(proj)}</td>
      <td class="num">${pct(p.p_model)}</td>
      <td class="num" style="font-weight:500;color:${edge > 0 ? "var(--color-accent-700)" : "var(--color-neutral-700)"}">${edge == null ? "—" : (edge > 0 ? "+" : "") + num(edge) + " %"}</td>
      <td><div style="display:flex;align-items:center;gap:6px"><div class="bar" style="width:56px"><i style="width:${p.score}%"></i></div><span class="num" style="font-size:12px">${p.score}</span></div></td>
      <td><span class="${VTAG[p.verdict]}">${esc(p.verdict)}</span></td>
      <td><div style="display:flex;gap:4px;flex-wrap:wrap">${(p.flags || []).map(f => `<span class="tag tag-neutral">${esc(f.replaceAll("_", " ").toLowerCase())}</span>`).join("")}</div></td></tr>`;
    if (!UI.propOpen.has(id)) return main;
    const brk = (p.checks || []).map(c => `<div><div class="t"><b>${esc(c.check)}</b><span class="num">${num(c.points)} / ${c.max}</span></div><div class="bar"><i style="width:${c.max ? 100 * c.points / c.max : 0}%"></i></div><small>${esc(c.detail)}</small></div>`).join("");
    return main + `<tr class="detail"><td colspan="9"><div class="brk">${brk}</div><p class="mut" style="margin:10px 0 0;font-size:12px">Modelo ${pct(p.p_model, 1)} vs equilibrio ${pct(p.p_breakeven, 1)} (${num(p.edge_pp)} pp) · línea ${esc(p.line_source)} · Kelly 1/4 (referencia académica) ${num(p.kelly_quarter_pct, 2)} %</p></td></tr>`;
  }).join("");
  if (!n) $("#propBody").innerHTML = '<tr><td colspan="9" class="empty">Sin props con estos filtros.</td></tr>';
}
$("#propFilters").addEventListener("click", e => { const b = e.target.closest("[data-f]"); if (b) { UI.pf = b.dataset.f; UI.propAll = false; keepFocus(renderProps); } });
$("#propMore").addEventListener("click", () => { UI.propAll = !UI.propAll; renderProps(); });
function toggleProp(tr) { const id = tr.dataset.id; UI.propOpen.has(id) ? UI.propOpen.delete(id) : UI.propOpen.add(id); keepFocus(renderProps); }
$("#propBody").addEventListener("click", e => { const tr = e.target.closest("tr[data-id]"); if (tr) toggleProp(tr); });
$("#q").addEventListener("input", e => { UI.q = e.target.value; renderSummary(); renderProps(); });

/* ─────────────── agentes ─────────────── */
const AST = {ok: ["OK", "tag tag-accent"], warn: ["Aviso", "tag tag-outline"], error: ["Error", "tag tag-solid"], idle: ["Inactivo", "tag tag-neutral"], skipped: ["Omitido", "tag tag-neutral"], running: ["En curso", "tag tag-solid"]};
function fmtDur(s) { if (s == null) return "—"; s = Math.round(s); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }
function renderAgents() {
  const ag = (S.status && S.status.agents) || [];
  $("#agents").innerHTML = ag.map((a, i) => { const [st, cls] = AST[a.status] || [a.status, "tag tag-neutral"];
    return `<div class="card blueprint"><i class="corner tl"></i><i class="corner tr"></i><i class="corner bl"></i><i class="corner br"></i>
      <div style="display:flex;justify-content:space-between;align-items:center"><span class="n">${String(i + 1).padStart(2, "0")}</span><span class="${cls}">${esc(st)}</span></div>
      <span class="card-title">${esc(AGENT_NAME[a.name] || a.name)}</span>
      <span style="font-size:13px;color:var(--color-neutral-700);flex:1">${esc(a.role || "")}${a.detail ? `<br><span style="color:var(--color-neutral-800)">${esc(a.detail)}</span>` : ""}</span>
      ${a.error ? `<span class="err">${esc(a.error)}</span>` : ""}
      <div class="card-meta" style="justify-content:space-between"><span>${esc(AGENT_KIND[a.name] || "Opcional")}${a.records != null ? ` · ${Number(a.records).toLocaleString("es-CO")} reg.` : ""}</span><span class="num">${fmtDur(a.duration_s)}</span></div></div>`;
  }).join("") || '<p class="mut">Sin agentes registrados.</p>';
  const cs = (S.status && S.status.connectors) || [];
  $("#conns").innerHTML = cs.map(c => `<tr><td style="font-weight:500">${esc(c.name)} ${c.active ? '<span class="tag tag-solid">Activo</span>' : ""}</td><td class="mut">${esc(c.kind)}</td>
    <td>${c.ok ? '<span class="tag tag-accent">Listo</span>' : '<span class="tag tag-neutral">No disponible</span>'}</td><td class="mut" style="font-size:13px">${esc(c.detail)} · ${esc(c.description || "")}</td></tr>`).join("");
}

/* ─────────────── reglas ─────────────── */
function renderRules() {
  const r = S.status && S.status.rules;
  if (!r) { ["#checks", "#bands", "#flagRules"].forEach(s => $(s).innerHTML = '<p class="mut">Sin reglas publicadas.</p>'); return; }
  const max = Math.max(...r.checks.map(c => c.weight), 1);
  $("#checks").innerHTML = r.checks.map(c => `<div class="crow"><span>${esc(c.name)}${c.enabled ? "" : ' <span class="tag tag-off">inactivo</span>'}<small>${esc(c.description)}</small></span><div class="bar"><i style="width:${c.weight / max * 100}%"></i></div><span class="num" style="text-align:right">${c.weight}</span></div>`).join("");
  const vs = r.verdicts || [];
  $("#bands").innerHTML = vs.map(([t, n], i) => {
    const range = i === 0 ? `≥ ${t}` : t === 0 ? `< ${vs[i - 1][0]}` : `${t} – ${vs[i - 1][0] - 1}`;
    return `<div class="brow"><span class="${VTAG[n]}">${esc(n)}</span><span class="num" style="font-size:14px">${range}</span></div>`; }).join("");
  const fc = (S.status && S.status.flag_counts) || {};
  $("#flagRules").innerHTML = r.flags.map(f => `<div class="frow"><b>${esc(f.name.replaceAll("_", " ").toLowerCase().replace(/^./, c => c.toUpperCase()))}</b><span>${f.action === "force" ? "Fuerza" : "Limita a"} ${esc(f.verdict)} · ${esc(f.description)}${fc[f.name] ? ` · ${fc[f.name]} hoy` : ""}</span></div>`).join("");
  const rules = (S.winprob && S.winprob.rules) || [];
  $("#folAll").innerHTML = rules.map(x => `<div><span><span class="name">${esc(x.name)}</span><br>${esc(ruleBody(x.text))}</span><em>${x.fired} disparo${x.fired === 1 ? "" : "s"}</em></div>`).join("") || "<div><span>Sin reglas FOL publicadas.</span></div>";
}

/* ─────────────── backtest ─────────────── */
function renderBacktest() {
  const c = S.winprob && S.winprob.card;
  const mon = (c && c.monthly) || [];
  const e = (c && c.ensamble) || {}, m = (c && c.models && c.models.mercado) || {};
  $("#btKpis").innerHTML = `<div class="kcell"><span class="k">Acierto sistema</span><span class="v num" style="color:var(--color-accent)">${pct(e.accuracy, 1)}</span></div>
    <div class="kcell"><span class="k">Acierto casa</span><span class="v num">${pct(m.accuracy, 1)}</span></div>`;
  if (c) $("#btLead").textContent = `Validación temporal con ${c.n_val} partidos desde ${c.val_from}; el entrenamiento usa solo partidos anteriores. Reentrenado ${bogDate(c.trained_at)}.`;
  const models = c ? MODELS.filter(([k]) => c.models[k]).map(([k, name]) => [name, c.models[k]]) : [];
  $("#btModels").innerHTML = models.length ? `<span class="colhead">Por modelo · log-loss (menor es mejor)</span>` + models.map(([name, x]) =>
    `<div class="hbar"><span>${esc(name)}</span><div class="bar"><i style="width:${Math.max(0, Math.min(1, (0.70 - x.logloss) / 0.2)) * 100}%"></i></div><span class="num" style="text-align:right">${num(x.logloss, 3)}</span></div>`).join("")
    + `<div class="hbar" style="font-weight:700"><span>Ensamble</span><div class="bar"><i style="width:${Math.max(0, Math.min(1, (0.70 - e.logloss) / 0.2)) * 100}%"></i></div><span class="num" style="text-align:right">${num(e.logloss, 3)}</span></div>` : "";
  const h = v => v == null ? 0 : Math.max(0, Math.min(1, (v - .5) / .3)) * 100;
  const cols = mon.length ? `repeat(${mon.length},minmax(0,1fr))` : "1fr";
  $("#cols").style.gridTemplateColumns = cols; $("#colsX").style.gridTemplateColumns = cols;
  $("#cols").innerHTML = mon.map(b => `<div title="${esc(b.month)} · ${b.n} partidos"><span class="sv num">${pct(b.ens_acc)}</span><div class="sb" style="height:${h(b.ens_acc)}%"></div>${b.market_acc != null ? `<div class="bk" style="bottom:${h(b.market_acc)}%" title="casa ${pct(b.market_acc)}"></div>` : ""}</div>`).join("")
    || '<div class="empty">Sin desglose mensual todavía (llega con la próxima corrida).</div>';
  const MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
  $("#colsX").innerHTML = mon.map(b => `<span>${esc(MES[Number(b.month.slice(5, 7)) - 1])} ${esc(b.month.slice(2, 4))}</span>`).join("");
  const b = S.backtest;
  $("#propsBt").innerHTML = b ? `<span class="colhead">Props · error de proyección (MAE, puntos)</span>
    ${[["Modelo", b.mae_model, true], ["Promedio 10", b.mae_baseline_l10], ["Promedio temporada", b.mae_baseline_season]].map(([n, v, s]) =>
      `<div class="hbar" style="${s ? "font-weight:700" : ""}"><span>${n}</span><div class="bar"><i style="width:${v / Math.max(b.mae_model, b.mae_baseline_l10, b.mae_baseline_season) * 100}%;${s ? "" : "background:var(--color-neutral-500)"}"></i></div><span class="num" style="text-align:right">${num(v, 2)}</span></div>`).join("")}
    <span class="mut" style="font-size:12px">${b.n_games.toLocaleString("es-CO")} partidos · Brier ${num(b.brier, 3)} (moneda 0,250)${b.line_kind === "proxy" ? " · con línea proxy el ROI no mide rentabilidad" : ""}</span>` : "";
}

/* ─────────────── wiring ─────────────── */
function renderAll() {
  renderSidebar(); renderNotices(); renderSummary(); renderPipe(); renderCalendar(); renderVictory(); renderTrack();
  renderTeams(); renderHistory(); renderPlayers(); renderProps(); renderAgents(); renderRules(); renderBacktest();
  const s = S.status; $("#foot").textContent = s ? `Reglas v${s.rules_version || "—"} · datos ${bogDate(s.generated_at)} · fuente ${s.data_source}` : "sin datos";
}
/* Conserva el foco del teclado cuando una sección se vuelve a dibujar. */
function focusKey(el) {
  if (!el || el === document.body) return null;
  for (const a of ["sel", "prop", "d", "f"]) if (el.dataset && el.dataset[a] != null) return `[data-${a}="${CSS.escape(el.dataset[a])}"]`;
  return el.id ? "#" + CSS.escape(el.id) : null;
}
function keepFocus(fn) {
  const k = focusKey(document.activeElement); fn();
  if (k) { const el = document.querySelector(k); if (el && el !== document.activeElement) el.focus({preventScroll: true}); }
}
let lastRun = null;
async function load() {
  const names = ["status", "verdicts", "winprob", "schedule", "teams", "players", "games_history", "track_record", "backtest", "events"];
  const res = await Promise.all(names.map(n => getJSON(n + ".json")));
  const [status, verdicts, winprob, schedule, teams, players, ghist, track, backtest, events] = res;
  Object.assign(S, {status, verdicts: Array.isArray(verdicts) ? verdicts : [], winprob, schedule, teams: Array.isArray(teams) ? teams : [],
    players: Array.isArray(players) ? players : [], ghist, track, backtest, events: Array.isArray(events) ? events : []});
  const run = status && status.generated_at;
  if (run && run === lastRun) { renderSidebar(); return; }   // sin datos nuevos: no se redibuja nada
  lastRun = run;
  keepFocus(renderAll);
}
renderNav();
const obs = new IntersectionObserver(es => es.forEach(en => { if (en.isIntersecting) document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.getAttribute("href") === "#" + en.target.id)); }), {rootMargin: "-35% 0px -60% 0px"});
document.querySelectorAll("main section[id]").forEach(s => obs.observe(s));
load().then(refreshLive);
setInterval(load, 60000);
setInterval(refreshLive, 30000);
setInterval(renderSidebar, 30000);
