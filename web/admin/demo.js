// Testpagina met mock-reservaties (alleen TST): src/hotel_checkin/processes/demo.py
// De monitor (admin.js, zelfde pagina) bouwt het menu, de hotelkeuze, de bovenbalk en de taalkeuze; bij elk (ander)
// hotel roept hij demoLoad op. Eigen bereik: admin.js heeft ook $ en esc.
"use strict";
(() => {
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const DT = {
  nl: {
    title: "Testpagina", sub: "Maak een testreservatie en speel de hele flow van de gast na, stap voor stap.",
    delall: "Alle testreservaties verwijderen", unavail: "De testpagina bestaat niet in deze omgeving (alleen op TST).",
    note: "Alleen op TST. Testreservaties staan <b>niet in Lighthouse</b> en de robot doet er niets mee. Berichten gaan wél echt naar het e-mailadres en gsm-nummer dat je hieronder ingeeft (met [DEMO] in het onderwerp). Salto is nog niet gekoppeld: de pincode is een voorbeeldcode. Betalen gaat via een demo-betaalpagina (er wordt niets aangerekend). Elke stap zet de <b>gesimuleerde klok</b> vooruit naar het moment waarop die stap in het echt gebeurt; de gast-app van de testreservatie volgt die klok.",
    new: "Nieuwe testreservatie", channel: "Kanaal", first: "Voornaam", last: "Naam *", email: "E-mailadres", email_ph: "naam@voorbeeld.be",
    phone: "Gsm (WhatsApp)", glang: "Taal van de gast", arr: "Aankomst", dep: "Vertrek", room: "Kamer", rtype: "Kamertype",
    persons: "Personen", price: "Prijs per nacht (€)", pay: "Betaling", pay_room: "Kamer betaald, toeristenbelasting open",
    pay_none: "Nog niets betaald", pay_all: "Alles betaald", nfr: "Niet annuleerbaar (NRF)", consent: "WhatsApp/sms meteen toegelaten",
    consent_hint: "(in het echt pas nadat de gast zijn gsm-nummer in het check-in-formulier invulde)", create: "Testreservatie maken",
    busy: "Bezig", none: "Nog geen testreservaties. Maak er hierboven een.", sure: "Klik nogmaals om te bevestigen",
    del_all_q: n => `Alle ${n} testreservaties verwijderen?`, del_all_ok: n => `${n} testreservaties verwijderd. Echte reservaties en gasten zijn niet aangeraakt.`,
    restart_q: "Opnieuw beginnen?", del_q: "Verwijderen?", sent: "verstuurd", failed: "mislukt", to: "naar", room_x: r => `kamer ${r}`,
    reply_info: "Info-bericht (antwoorden gaan naar het team)", skipped_at: d => `Overgeslagen op ${d}`, done_at: d => `Uitgevoerd op ${d}`,
    sim: "(gesimuleerd)", real: d => `In het echt: ${d}`, run: "Nu uitvoeren", jump: d => `De klok springt naar ${d}`,
    flow: f => `flow ${f}`, rate_nfr: "NRF", rate_std: "standaardtarief", until: "tot", room_l: "Kamer", pers: n => `${n} pers.`,
    no_email: "geen e-mail", no_phone: "geen gsm", wa_ok: "(WhatsApp ok)", wa_later: "(WhatsApp pas na formulier)", lang: "Taal",
    clock: "Gesimuleerde tijd", all_done: "Alle stappen uitgevoerd",
    app_h: "Gast-app (check-in-formulier)", form_done: d => `Ingevuld op ${d}`, form_not: "Nog niet ingevuld. De gast kan dit op elk moment doen via de link in de mail of hier.",
    app_open: "Open de gast-app", app_hint: "Volgt de gesimuleerde tijd: na de code-mail toont de app de pincode (als het formulier ingevuld is).", refresh: "Vernieuwen",
    pay_h: "Betaling", total: t => `Totaal ${t}.`, paid_all: "Alles betaald.", open: a => `Nog open: <b>${a}</b>`, tax: "(toeristenbelasting)", room_unpaid: "(kamer niet betaald)",
    pay_sim: "Betaling simuleren", pay_hint: "Of de gast betaalt via de betaalknop in de mail of de gast-app (demo-betaalpagina).",
    pin_h: "Pincode (DEMO)", pin_hint: "Voorbeeldcode; Salto volgt volgende week.", mgmt: "Beheer", restart: "Opnieuw beginnen", del: "Verwijderen",
    made_by: u => `Gemaakt door ${u}. Staat ook in de reservatielijst van de monitor (badge TEST).`,
  },
  en: {
    title: "Test page", sub: "Create a test reservation and play through the guest's whole flow, step by step.",
    delall: "Delete all test reservations", unavail: "The test page does not exist in this environment (TST only).",
    note: "TST only. Test reservations are <b>not in Lighthouse</b> and the robot ignores them. Messages really go to the email address and mobile number you enter below (with [DEMO] in the subject). Salto is not connected yet: the PIN code is an example. Payment goes through a demo payment page (nothing is charged). Each step moves the <b>simulated clock</b> forward to the moment that step happens for real; the guest app of the test reservation follows that clock.",
    new: "New test reservation", channel: "Channel", first: "First name", last: "Last name *", email: "Email address", email_ph: "name@example.com",
    phone: "Mobile (WhatsApp)", glang: "Guest language", arr: "Arrival", dep: "Departure", room: "Room", rtype: "Room type",
    persons: "Persons", price: "Price per night (€)", pay: "Payment", pay_room: "Room paid, city tax open",
    pay_none: "Nothing paid yet", pay_all: "Fully paid", nfr: "Non-refundable (NRF)", consent: "WhatsApp/SMS allowed right away",
    consent_hint: "(for real only after the guest entered their mobile number in the check-in form)", create: "Create test reservation",
    busy: "Working", none: "No test reservations yet. Create one above.", sure: "Click again to confirm",
    del_all_q: n => `Delete all ${n} test reservations?`, del_all_ok: n => `${n} test reservations deleted. Real reservations and guests were not touched.`,
    restart_q: "Start over?", del_q: "Delete?", sent: "sent", failed: "failed", to: "to", room_x: r => `room ${r}`,
    reply_info: "Info message (replies go to the team)", skipped_at: d => `Skipped on ${d}`, done_at: d => `Done on ${d}`,
    sim: "(simulated)", real: d => `For real: ${d}`, run: "Run now", jump: d => `The clock jumps to ${d}`,
    flow: f => `flow ${f}`, rate_nfr: "NRF", rate_std: "standard rate", until: "to", room_l: "Room", pers: n => `${n} pers.`,
    no_email: "no email", no_phone: "no mobile", wa_ok: "(WhatsApp ok)", wa_later: "(WhatsApp only after the form)", lang: "Language",
    clock: "Simulated time", all_done: "All steps done",
    app_h: "Guest app (check-in form)", form_done: d => `Filled in on ${d}`, form_not: "Not filled in yet. The guest can do this at any time via the link in the mail or here.",
    app_open: "Open the guest app", app_hint: "Follows the simulated time: after the code mail the app shows the PIN code (if the form is filled in).", refresh: "Refresh",
    pay_h: "Payment", total: t => `Total ${t}.`, paid_all: "Fully paid.", open: a => `Still open: <b>${a}</b>`, tax: "(city tax)", room_unpaid: "(room not paid)",
    pay_sim: "Simulate payment", pay_hint: "Or the guest pays with the pay button in the mail or the guest app (demo payment page).",
    pin_h: "PIN code (DEMO)", pin_hint: "Example code; Salto follows next week.", mgmt: "Manage", restart: "Start over", del: "Delete",
    made_by: u => `Created by ${u}. Also in the monitor's reservation list (badge TEST).`,
  },
};
// Titels en uitleg per stap in het Engels (in het Nederlands komen ze van de server)
const STEP_EN = {
  booked: ["Reservation received", "Lighthouse reports the booking (Cubilis mail), the robot reads and stores it"],
  confirmation: ["Confirmation mail with link to the check-in form", ""],
  reminder: ["Reminder: fill in the check-in form", ""],
  pay_request: ["Payment request: pay link for what is still open", "The robot creates a payment request in Lighthouse and takes the pay link (Saferpay) from the mail"],
  salto_pin: ["Create PIN code at Salto", "Only if the room is paid. Salto is not connected yet: example code (DEMO)"],
  pms_sync: ["PIN code in Lighthouse, room ready for check-in", "The robot puts the PIN code at the top of the remark in Lighthouse and sets the room to READY FOR CHECK-IN"],
  access_code: ["Code mail and WhatsApp: PIN code and practical info", ""],
  arrival: ["Arrival and stay", "The guest app shows the PIN code; opening doors via the app follows once Salto is connected"],
  departure: ["Departure", "Check-out; the front door code keeps working until the end of the day (luggage)"],
  thank_you: ["Thank-you mail after the stay", ""],
};
const SOURCE_LABEL = { website: "Website", booking: "Booking.com", expedia: "Expedia" };
const CH = { email: "Mail", whatsapp: "WhatsApp", sms: "Sms", salto: "Salto", form: "Formulier" };
const START_HASH = location.hash;  // #mock-...: die testreservatie tonen (link uit de reservatielijst)
let hotel = "", opts = null, items = [], busy = "", errs = {}, loadedOnce = false;

const L = () => { try { return localStorage.getItem("lang") === "en" ? "en" : "nl"; } catch (e) { return "nl"; } };
const tt = (k, ...a) => { const v = DT[L()][k] ?? DT.nl[k]; return typeof v === "function" ? v(...a) : v; };
const locale = () => L() === "en" ? "en-GB" : "nl-BE";
const fmt = iso => iso ? new Date(iso).toLocaleString(locale(), { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Brussels" }) : "";
const fday = iso => iso ? new Date(iso + "T12:00:00").toLocaleDateString(locale(), { weekday: "short", day: "numeric", month: "short", year: "numeric" }) : "";

function applyTexts() {
  document.querySelectorAll("[data-dt]").forEach(e => { e.textContent = tt(e.dataset.dt); });
  document.querySelectorAll("[data-dh]").forEach(e => { e.innerHTML = tt(e.dataset.dh); });
  document.querySelectorAll("[data-dp]").forEach(e => { e.placeholder = tt(e.dataset.dp); });
}
// Taalkeuze van de monitor (NL/EN onderaan het menu): ook deze pagina opnieuw tonen
document.addEventListener("click", e => { if (e.target.closest("[data-lang]")) setTimeout(() => { applyTexts(); if (opts) render(); }, 0); });
applyTexts();

window.demoLoad = h => { hotel = h; const first = !loadedOnce; loadedOnce = true; applyTexts(); load(first); };

async function api(method, action, body) {
  const url = `/api/monitor/${encodeURIComponent(hotel)}/demo` + (action ? `?action=${action}` : "");
  const res = await fetch(url, { method, headers: { "content-type": "application/json", "X-Monitor": "1" },
    body: body ? JSON.stringify(body) : undefined, credentials: "same-origin" });
  if (res.status === 401) { location.href = "/.auth/login/aad?post_login_redirect_uri=/monitor/demo.html"; throw new Error("login"); }
  let data = {};
  try { data = await res.json(); } catch (e) { /* leeg */ }
  if (!res.ok) throw new Error(data.error || `Fout ${res.status}`);
  return data;
}

async function load(first) {
  let data;
  try { data = await api("GET"); } catch (e) {
    $("#unavail").hidden = false; if (e.message !== "not_found") $("#unavail").textContent = e.message;
    $("#newcard").hidden = true; return;
  }
  opts = data.options; items = data.items;
  if (first || !$("#sources").children.length) fillForm();
  render();
  if (first && START_HASH.length > 1) {
    const el = document.getElementById("m-" + START_HASH.slice(1));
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
    $("#newerr").hidden = true; $("#newbtn").disabled = true; $("#newbtn").innerHTML = `<span class="sp"></span> ${esc(tt("busy"))}`;
    try {
      const v = await api("POST", "create", body);
      items.unshift(v); render();
      const el = document.getElementById("m-" + v.id); if (el) el.scrollIntoView({ behavior: "smooth" });
      history.replaceState(null, "", "#" + v.id);
    } catch (err) { $("#newerr").textContent = err.message; $("#newerr").hidden = false; }
    $("#newbtn").disabled = false; $("#newbtn").textContent = tt("create");
  };
}

function render() {
  $("#delall").style.display = items.length ? "" : "none";
  $("#delall").onclick = async () => {
    if (!confirmInline($("#delall"), tt("del_all_q", items.length))) return;
    try {
      const res = await api("POST", "delete_all");
      items = []; render();
      $("#delall-msg").textContent = tt("del_all_ok", res.deleted);
    } catch (e) { $("#delall-msg").textContent = e.message; }
    $("#delall-msg").hidden = false;
  };
  $("#list").innerHTML = items.length ? items.map(card).join("") : `<div class="muted">${esc(tt("none"))}</div>`;
  $("#list").querySelectorAll("[data-run]").forEach(b => b.onclick = () => act(b.dataset.id, "step", { step: b.dataset.run }));
  $("#list").querySelectorAll("[data-pay]").forEach(b => b.onclick = () => act(b.dataset.pay, "pay"));
  $("#list").querySelectorAll("[data-restart]").forEach(b => b.onclick = () => { if (confirmInline(b, tt("restart_q"))) act(b.dataset.restart, "restart"); });
  $("#list").querySelectorAll("[data-del]").forEach(b => b.onclick = () => { if (confirmInline(b, tt("del_q"))) act(b.dataset.del, "delete"); });
  $("#list").querySelectorAll("[data-refresh]").forEach(b => b.onclick = () => load());
}

// Tweede klik bevestigt (geen popup)
function confirmInline(b, text) {
  if (b.dataset.sure) return true;
  b.dataset.sure = "1"; const old = b.textContent; b.textContent = `${text} ${tt("sure")}`;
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
  const st = m.ok ? (m.status && m.status !== "sent" ? m.status : tt("sent")) : tt("failed");
  return `<div class="${m.ok ? "ok" : "err"}">${m.type === "reply_info" ? esc(tt("reply_info")) + ": " : ""}${esc(CH[m.channel] || m.channel)}${m.room ? " (" + esc(tt("room_x", m.room)) + ")" : ""} ${esc(tt("to"))} ${esc(m.to)}: ${esc(st)}${m.error && !m.ok ? " (" + esc(m.error) + ")" : ""}</div>`;
}

function step(v, s, i) {
  const en = L() === "en" && STEP_EN[s.key];
  const title = en ? en[0] : s.title, info = en && en[1] ? en[1] : s.info;
  const running = busy === v.id + ":step" && s.state === "next";
  const label = { done: "✓", skipped: "–", next: String(i + 1), waiting: String(i + 1) }[s.state];
  const when = s.state === "done" || s.state === "skipped"
    ? `${esc(tt(s.state === "skipped" ? "skipped_at" : "done_at", fmt(s.at)))} <span class="muted">${esc(tt("sim"))}</span>`
    : esc(tt("real", fmt(s.planned)));
  const events = (s.events || []).map(e => `<div>${esc(e)}</div>`).join("");
  const msgs = (s.messages || []).filter(m => m.channel !== "salto").map(msgLine).join("");
  return `<li class="${s.state}"><span class="dot">${label}</span>
    <div class="t">${esc(title)}</div><div class="w">${when}</div>
    ${s.state === "next" || s.state === "waiting" ? `<div class="info">${esc(info)}</div>` : ""}
    ${events || msgs ? `<div class="ev">${events}${msgs}</div>` : ""}
    ${s.state === "next" ? `<div class="run"><button class="btn" data-run="${esc(s.key)}" data-id="${esc(v.id)}" ${busy ? "disabled" : ""}>${running ? `<span class="sp"></span> ${esc(tt("busy"))}` : esc(tt("run"))}</button>
      <span class="small muted">${esc(tt("jump", fmt(s.planned)))}</span></div>` : ""}
  </li>`;
}

function card(v) {
  const guest = (v.guest || []).map(g => `<div class="small">${esc(fmt(g.at))}: ${esc(g.text)}</div>`).join("");
  const dis = busy ? "disabled" : "";
  return `<section class="card mock" id="m-${esc(v.id)}"><div class="cb" style="padding-top:16px;gap:14px">
    <div class="mhead2"><div>
      <h2>${esc(`${v.first_name} ${v.last_name}`.trim())} <span class="tag t-test" style="font-size:12px;vertical-align:middle">TEST</span></h2>
      <div class="facts"><span>#${esc(v.booking_number)}</span><span>${esc(v.source)} (${esc(tt("flow", SOURCE_LABEL[v.flow] || v.flow))}, ${esc(tt(v.rate === "nfr" ? "rate_nfr" : "rate_std"))})</span>
        <span>${esc(fday(v.arrival))} ${esc(tt("until"))} ${esc(fday(v.departure))}</span><span>${esc(tt("room_l"))} ${esc(v.rooms.join(", "))}, ${esc(v.room_type)}, ${esc(tt("pers", v.persons))}</span>
        <span>${esc(v.email || tt("no_email"))}</span><span>${esc(v.phone || tt("no_phone"))}${v.phone ? " " + esc(tt(v.phone_consent ? "wa_ok" : "wa_later")) : ""}</span><span>${esc(tt("lang"))} ${esc(v.language.toUpperCase())}</span></div>
    </div>
    <div class="clockbox"><div class="l">${esc(tt("clock"))}</div><div class="v">${esc(fmt(v.sim_now))}</div>${v.next ? "" : `<div class="small" style="color:#B4BCCC">${esc(tt("all_done"))}</div>`}</div></div>
    ${errs[v.id] ? `<div class="err-box">${esc(errs[v.id])}</div>` : ""}
    <div class="cols2">
      <ol class="tl2">${v.steps.map((s, i) => step(v, s, i)).join("")}</ol>
      <div class="gact">
        <div class="box"><h3>${esc(tt("app_h"))}</h3>
          <div class="small ${v.form_completed ? "" : "muted"}">${esc(v.form_completed ? tt("form_done", fmt(v.form_completed)) : tt("form_not"))}</div>
          <a class="btn2" style="margin-top:8px" href="${esc(v.app_link)}" target="_blank" rel="noopener">${esc(tt("app_open"))}</a>
          <div class="small muted" style="margin-top:6px">${esc(tt("app_hint"))}</div>
          <button class="btn3 small" data-refresh="1" style="padding:0;margin-top:6px">${esc(tt("refresh"))}</button></div>
        <div class="box"><h3>${esc(tt("pay_h"))}</h3>
          <div class="small">${esc(tt("total", v.total))} ${v.paid ? esc(tt("paid_all")) : `${tt("open", esc(v.open_amount))} ${esc(tt(v.room_paid ? "tax" : "room_unpaid"))}`}</div>
          ${v.paid ? "" : `<button class="btn2" style="margin-top:8px" data-pay="${esc(v.id)}" ${dis}>${esc(tt("pay_sim"))}</button>
          <div class="small muted" style="margin-top:6px">${esc(tt("pay_hint"))}</div>`}
          ${guest ? `<div style="margin-top:8px">${guest}</div>` : ""}</div>
        ${v.pins.length ? `<div class="box"><h3>${esc(tt("pin_h"))}</h3><div class="pinbig">${v.pins.map(esc).join(" · ")}</div><div class="small muted">${esc(tt("pin_hint"))}</div></div>` : ""}
        <div class="box"><h3>${esc(tt("mgmt"))}</h3><div class="row" style="gap:8px;flex-wrap:wrap">
          <button class="btn2" data-restart="${esc(v.id)}" ${dis}>${esc(tt("restart"))}</button>
          <button class="btn2" data-del="${esc(v.id)}" ${dis}>${esc(tt("del"))}</button></div>
          <div class="small muted" style="margin-top:6px">${esc(tt("made_by", v.created_by || "?"))}</div></div>
      </div>
    </div>
  </div></section>`;
}
})();
