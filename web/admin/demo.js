// Testpagina met mock-reservaties (alleen TST): src/hotel_checkin/processes/demo.py
"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const SOURCE_LABEL = { website: "Website", booking: "Booking.com", expedia: "Expedia" };
const FLOW_LABEL = { website: "website", booking: "Booking.com", expedia: "Expedia" };
const CH = { email: "Mail", whatsapp: "WhatsApp", sms: "Sms", salto: "Salto", form: "Formulier" };
let hotel = "", opts = null, items = [], busy = "", errs = {};

const fmt = iso => {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleString("nl-BE", { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Brussels" });
};
const fday = iso => iso ? new Date(iso + "T12:00:00").toLocaleDateString("nl-BE", { weekday: "short", day: "numeric", month: "short", year: "numeric" }) : "";

async function api(method, action, body) {
  const url = `/api/monitor/${encodeURIComponent(hotel)}/demo` + (action ? `?action=${action}` : "");
  const res = await fetch(url, { method, headers: { "content-type": "application/json", "x-monitor": "1" },
    body: body ? JSON.stringify(body) : undefined, credentials: "same-origin" });
  if (res.status === 401) { location.href = "/.auth/login/aad?post_login_redirect_uri=/monitor/demo.html"; throw new Error("login"); }
  let data = {};
  try { data = await res.json(); } catch (e) { /* leeg */ }
  if (!res.ok) throw new Error(data.error || `Fout ${res.status}`);
  return data;
}

async function init() {
  const hres = await fetch("/api/monitor/hotels", { credentials: "same-origin" });
  if (hres.status === 401) { location.href = "/.auth/login/aad?post_login_redirect_uri=/monitor/demo.html"; return; }
  const hotels = await hres.json();
  $("#hotel").innerHTML = hotels.map(h => `<option value="${esc(h.id)}">${esc(h.name)}</option>`).join("");
  hotel = (localStorage.getItem("hotel") || "") && hotels.some(h => h.id === (localStorage.getItem("hotel") || "")) ? (localStorage.getItem("hotel") || "") : (hotels[0] || {}).id;
  $("#hotel").value = hotel;
  $("#hotel").onchange = () => { hotel = $("#hotel").value; try { localStorage.setItem("hotel", hotel); } catch (e) { /* geen opslag */ } load(); };
  await load(true);
}

async function load(first) {
  let data;
  try { data = await api("GET"); } catch (e) {
    $("#unavail").hidden = false; $("#unavail").textContent = e.message === "not_found" ? "De testpagina bestaat niet in deze omgeving (alleen op TST)." : e.message;
    $("#newcard").hidden = true; return;
  }
  opts = data.options; items = data.items;
  if (first || !$("#sources").children.length) fillForm();
  render();
  if (first && location.hash.length > 1) {
    const el = document.getElementById("m-" + location.hash.slice(1));
    if (el) { el.scrollIntoView({ behavior: "smooth" }); el.classList.add("hl"); setTimeout(() => el.classList.remove("hl"), 2500); }
  }
}

function fillForm() {
  $("#sources").innerHTML = Object.keys(opts.sources).map((k, i) =>
    `<label class="chip${i === 0 ? " on" : ""}"><input type="radio" name="source" value="${k}" ${i === 0 ? "checked" : ""}>${esc(SOURCE_LABEL[k] || k)}</label>`).join("");
  $("#sources").querySelectorAll("input").forEach(i => i.onchange = () =>
    $("#sources").querySelectorAll(".chip").forEach(c => c.classList.toggle("on", c.querySelector("input").checked)));
  $("#f-lang").innerHTML = opts.languages.map(l => `<option value="${l}">${l.toUpperCase()}</option>`).join("");
  $("#f-room").innerHTML = opts.rooms.map(r => `<option value="${esc(r)}">${esc(r)}</option>`).join("");
  if (opts.rooms.includes("16")) $("#f-room").value = "16";
  $("#f-arr").value = opts.default_arrival; $("#f-dep").value = opts.default_departure;
  $("#f-arr").onchange = () => { if ($("#f-dep").value <= $("#f-arr").value) { const d = new Date($("#f-arr").value); d.setDate(d.getDate() + 2); $("#f-dep").value = d.toISOString().slice(0, 10); } };
  $("#newform").onsubmit = async e => {
    e.preventDefault();
    const f = new FormData($("#newform")), body = Object.fromEntries(f.entries());
    body.nfr = f.has("nfr"); body.phone_consent = f.has("phone_consent");
    $("#newerr").hidden = true; $("#newbtn").disabled = true; $("#newbtn").innerHTML = `<span class="sp"></span> Bezig`;
    try {
      const v = await api("POST", "create", body);
      items.unshift(v); render();
      const el = document.getElementById("m-" + v.id); if (el) el.scrollIntoView({ behavior: "smooth" });
      history.replaceState(null, "", "#" + v.id);
    } catch (err) { $("#newerr").textContent = err.message; $("#newerr").hidden = false; }
    $("#newbtn").disabled = false; $("#newbtn").textContent = "Mock-reservatie maken";
  };
}

function render() {
  $("#delall").style.display = items.length ? "" : "none";
  $("#delall").onclick = async () => {
    if (!confirmInline($("#delall"), `Alle ${items.length} testreservaties verwijderen (met berichtenlog en tijdlijn)?`)) return;
    try {
      const res = await api("POST", "delete_all");
      items = []; render();
      $("#delall-msg").textContent = `${res.deleted} testreservaties verwijderd. Echte reservaties en gasten zijn niet aangeraakt.`;
      $("#delall-msg").hidden = false;
    } catch (e) { $("#delall-msg").textContent = e.message; $("#delall-msg").hidden = false; }
  };
  $("#list").innerHTML = items.length ? items.map(card).join("") :
    `<div class="muted">Nog geen mock-reservaties. Maak er hierboven een.</div>`;
  $("#list").querySelectorAll("[data-run]").forEach(b => b.onclick = () => act(b.dataset.id, "step", { step: b.dataset.run }));
  $("#list").querySelectorAll("[data-pay]").forEach(b => b.onclick = () => act(b.dataset.pay, "pay"));
  $("#list").querySelectorAll("[data-restart]").forEach(b => b.onclick = () => {
    if (confirmInline(b, "Opnieuw beginnen? (nieuwe mock-reservatie met dezelfde gegevens, berichten opnieuw)")) act(b.dataset.restart, "restart");
  });
  $("#list").querySelectorAll("[data-del]").forEach(b => b.onclick = () => {
    if (confirmInline(b, "Verwijderen?")) act(b.dataset.del, "delete");
  });
  $("#list").querySelectorAll("[data-refresh]").forEach(b => b.onclick = () => load());
}

// Tweede klik bevestigt (geen popup die je per ongeluk wegklikt)
function confirmInline(b, text) {
  if (b.dataset.sure) return true;
  b.dataset.sure = "1"; const old = b.textContent; b.textContent = text + " Klik nogmaals om te bevestigen";
  setTimeout(() => { delete b.dataset.sure; b.textContent = old; }, 4000);
  return false;
}

async function act(id, action, extra) {
  busy = id + ":" + action; errs[id] = ""; render();
  try {
    const v = await api("POST", action, { id, ...(extra || {}) });
    if (action === "delete") items = items.filter(x => x.id !== id);
    else if (action === "restart") { items = items.filter(x => x.id !== id); items.unshift(v); history.replaceState(null, "", "#" + v.id); }
    else items = items.map(x => x.id === id ? v : x);
  } catch (e) { errs[id] = e.message; }
  busy = ""; render();
}

function msgLine(m) {
  const st = m.ok ? (m.status && m.status !== "sent" ? m.status : "verstuurd") : "mislukt";
  return `<div class="${m.ok ? "ok" : "err"}">${m.type === "reply_info" ? "Info-bericht (antwoorden gaan naar het team): " : ""}${esc(CH[m.channel] || m.channel)}${m.room ? " (kamer " + esc(m.room) + ")" : ""} naar ${esc(m.to)}: ${esc(st)}${m.error && !m.ok ? " (" + esc(m.error) + ")" : ""}</div>`;
}

function step(v, s, i) {
  const running = busy === v.id + ":step" && s.state === "next";
  const label = { done: "✓", skipped: "–", next: String(i + 1), waiting: String(i + 1) }[s.state];
  const when = s.state === "done" || s.state === "skipped"
    ? `${s.state === "skipped" ? "Overgeslagen" : "Uitgevoerd"} op ${fmt(s.at)} <span class="muted">(gesimuleerd)</span>`
    : `In het echt: ${fmt(s.planned)}`;
  const events = (s.events || []).map(e => `<div>${esc(e)}</div>`).join("");
  const msgs = (s.messages || []).filter(m => m.channel !== "salto").map(msgLine).join("");
  return `<li class="${s.state}"><span class="dot">${label}</span>
    <div class="t">${esc(s.title)}</div><div class="w">${when}</div>
    ${s.state === "next" || s.state === "waiting" ? `<div class="info">${esc(s.info)}</div>` : ""}
    ${events || msgs ? `<div class="ev">${events}${msgs}</div>` : ""}
    ${s.state === "next" ? `<div class="run"><button class="btn" data-run="${esc(s.key)}" data-id="${esc(v.id)}" ${busy ? "disabled" : ""}>${running ? `<span class="sp"></span> Bezig` : "Nu uitvoeren"}</button>
      <span class="small muted">De klok springt naar ${esc(fmt(s.planned))}</span></div>` : ""}
  </li>`;
}

function card(v) {
  const done = !v.next;
  const guest = (v.guest || []).map(g => `<div class="small">${esc(fmt(g.at))}: ${esc(g.text)}</div>`).join("");
  return `<section class="card mock" id="m-${esc(v.id)}"><div class="cb" style="padding-top:16px;gap:14px">
    <div class="mhead2"><div>
      <h2>${esc(`${v.first_name} ${v.last_name}`.trim())} <span class="tag t-test" style="font-size:12px;vertical-align:middle">TEST</span></h2>
      <div class="facts"><span>#${esc(v.booking_number)}</span><span>${esc(v.source)} (flow ${esc(FLOW_LABEL[v.flow] || v.flow)}, ${v.rate === "nfr" ? "NRF" : "standaardtarief"})</span>
        <span>${esc(fday(v.arrival))} tot ${esc(fday(v.departure))}</span><span>Kamer ${esc(v.rooms.join(", "))}, ${esc(v.room_type)}, ${esc(v.persons)} pers.</span>
        <span>${esc(v.email || "geen e-mail")}</span><span>${esc(v.phone || "geen gsm")}${v.phone ? (v.phone_consent ? " (WhatsApp ok)" : " (WhatsApp pas na formulier)") : ""}</span><span>Taal ${esc(v.language.toUpperCase())}</span></div>
    </div>
    <div class="clockbox"><div class="l">Gesimuleerde tijd</div><div class="v">${esc(fmt(v.sim_now))}</div>${done ? `<div class="small" style="color:#B4BCCC">Alle stappen uitgevoerd</div>` : ""}</div></div>
    ${errs[v.id] ? `<div class="err-box">${esc(errs[v.id])}</div>` : ""}
    <div class="cols2">
      <ol class="tl2">${v.steps.map((s, i) => step(v, s, i)).join("")}</ol>
      <div class="gact">
        <div class="box"><h3>Gast-app (check-in-formulier)</h3>
          <div class="small ${v.form_completed ? "" : "muted"}">${v.form_completed ? "Ingevuld op " + esc(fmt(v.form_completed)) : "Nog niet ingevuld. De gast kan dit op elk moment doen via de link in de mail of hier."}</div>
          <a class="btn2" style="margin-top:8px" href="${esc(v.app_link)}" target="_blank" rel="noopener">Open de gast-app</a>
          <div class="small muted" style="margin-top:6px">Volgt de gesimuleerde tijd: na de code-mail toont de app de pincode (als het formulier ingevuld is).</div>
          <button class="btn3 small" data-refresh="1" style="padding:0;margin-top:6px">Vernieuwen</button></div>
        <div class="box"><h3>Betaling</h3>
          <div class="small">Totaal ${esc(v.total)}. ${v.paid ? "Alles betaald." : `Nog open: <b>${esc(v.open_amount)}</b>${v.room_paid ? " (toeristenbelasting)" : " (kamer niet betaald)"}.`}</div>
          ${v.paid ? "" : `<button class="btn2" style="margin-top:8px" data-pay="${esc(v.id)}" ${busy ? "disabled" : ""}>Betaling simuleren</button>
          <div class="small muted" style="margin-top:6px">Of de gast betaalt via de betaalknop in de mail of de gast-app (demo-betaalpagina).</div>`}
          ${guest ? `<div style="margin-top:8px">${guest}</div>` : ""}</div>
        ${v.pins.length ? `<div class="box"><h3>Pincode (DEMO)</h3><div class="pinbig">${v.pins.map(esc).join(" · ")}</div><div class="small muted">Voorbeeldcode; Salto volgt volgende week.</div></div>` : ""}
        <div class="box"><h3>Beheer</h3><div class="row" style="gap:8px;flex-wrap:wrap">
          <button class="btn2" data-restart="${esc(v.id)}" ${busy ? "disabled" : ""}>Opnieuw beginnen</button>
          <button class="btn2" data-del="${esc(v.id)}" ${busy ? "disabled" : ""}>Verwijderen</button></div>
          <div class="small muted" style="margin-top:6px">Gemaakt door ${esc(v.created_by || "?")}. Staat ook in de reservatielijst van de monitor (badge TEST).</div></div>
      </div>
    </div>
  </div></section>`;
}

init();
