// Gast-app: één pagina per reservatie (link met een geheim token: ?r=<token>).
// Haalt alles op via GET /api/checkin/<token> en toont het volgens de fase van het verblijf:
//   nog niet ingecheckt: uitleg + formulier (eerst de gegevens, dan de rest);
//   before / code: te doen (betalen), toegang (code zodra die er is), gegevens, verblijf, praktisch;
//   stay: toegang met schuifknoppen bovenaan; after: bedankt, review, eventueel betalen.
// POST /api/checkin/<token> bewaart de gegevens, /unlock opent een deur, /pay meldt dat de gast op Betalen klikte.
// API: zelfde site (lokaal) of de Function App in Azure, ingesteld in config.js bij de uitrol.
const API = window.CHECKIN_API || "";
(function () {
  const params = new URLSearchParams(location.search);
  // Link uit een WhatsApp-bericht van TST: TST gebruikt de WhatsApp-sjablonen van PRD, waarvan de knop naar dit
  // (PRD-)formulier wijst. Door naar het formulier van TST: zelfde adres met "-tst" achter het eerste deel
  // (checkin.hotellucca.be -> checkin-tst.hotellucca.be). Nooit naar een ander domein.
  if (params.get("env") === "tst" && !location.hostname.split(".")[0].endsWith("-tst") && location.hostname.includes(".")) {
    const host = location.hostname.split(".");
    host[0] += "-tst";
    params.delete("env");
    location.replace("https://" + host.join(".") + "/?" + params.toString());
    return;
  }
  params.delete("env");
  // Vanaf het beginscherm (Android) opent de app zonder ?r=: dan de laatst geopende verblijfspagina
  const token = params.get("r") || (() => { try { return localStorage.getItem("gastapp:last") || ""; } catch (e) { return ""; } })();
  let lang = (params.get("lang") || (navigator.language || "en").slice(0, 2)).toLowerCase();
  if (!I18N[lang]) lang = "en";
  let langChosenByGuest = !!params.get("lang");
  let data = null;
  let offline = false;
  let editing = false;
  let formFilled = false;  // het formulier één keer vullen, niet overschrijven terwijl de gast typt
  const doorState = {};  // deur -> ready, busy, done, fail
  let doorStatus = {};  // deur -> {online, locked} volgens Salto (alleen tijdens het verblijf)
  let doorStatusAt = null;  // wanneer die toestand gelezen werd
  const CACHE_KEY = "gastapp:" + token;
  const PAY_KEY = "gastapp-pay:" + token;
  const PAY_PENDING_MS = 30 * 60 * 1000;

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function fill(s) {
    return s.replace("{voornaam}", data ? data.first_name : "").replace("{hotel}", data && data.hotel ? data.hotel.name : "");
  }
  function t(key, ...args) {
    const v = I18N[lang][key] !== undefined ? I18N[lang][key] : I18N.en[key];
    if (typeof v === "function") return v(...args);
    return fill(v || "");
  }
  function store(key, value) { try { value === null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch (e) { /* privé-modus */ } }
  function stored(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }

  // ------------------------------------------------------------ iconen (lijntekeningen)
  const svg = (d, size = 20, w = 2) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const I = {
    cal: (s) => svg('<rect x="3.5" y="5" width="17" height="15" rx="2"></rect><path d="M3.5 10h17M8 3v4M16 3v4"></path>', s),
    bed: (s) => svg('<path d="M3 18V7"></path><path d="M21 18v-5a3 3 0 0 0-3-3h-8v6"></path><path d="M3 15h18"></path><circle cx="6.5" cy="11" r="1.5"></circle>', s),
    person: (s) => svg('<circle cx="12" cy="8" r="4"></circle><path d="M4 21a8 8 0 0 1 16 0"></path>', s),
    door: (s) => svg('<path d="M5 21V4a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v17"></path><path d="M3 21h18"></path><circle cx="15" cy="12" r="1"></circle>', s),
    key: (s) => svg('<circle cx="8" cy="15" r="4"></circle><path d="M11 12l9-9"></path><path d="M17 6l3 3"></path>', s),
    clock: (s) => svg('<circle cx="12" cy="12" r="9"></circle><path d="M12 7v5l3 2"></path>', s),
    check: (s) => svg('<path d="M5 12.5l4.5 4.5L19 7.5"></path>', s || 16, 2.4),
    chev: (s) => svg('<path d="M9 6l6 6-6 6"></path>', s || 16, 2.4),
    card: (s) => svg('<rect x="3" y="5.5" width="18" height="13" rx="2"></rect><path d="M3 10h18"></path><path d="M7 15h4"></path>', s || 22),
    pin: (s) => svg('<path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"></path><circle cx="12" cy="9.5" r="2.5"></circle>', s),
    wifi: (s) => svg('<path d="M2 8.5a15 15 0 0 1 20 0"></path><path d="M5 12a10 10 0 0 1 14 0"></path><path d="M8.5 15.5a5 5 0 0 1 7 0"></path><circle cx="12" cy="19" r="1"></circle>', s),
    desk: (s) => svg('<path d="M3 10h18"></path><path d="M5 10v10M19 10v10"></path><path d="M8 10V6a4 4 0 0 1 8 0v4"></path>', s),
    phone: (s) => svg('<path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z"></path>', s),
    chat: (s) => svg('<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-5A8 8 0 1 1 21 12z"></path>', s),
    mail: (s) => svg('<rect x="3" y="5" width="18" height="14" rx="2"></rect><path d="M3 7l9 6 9-6"></path>', s),
    share: (s) => svg('<path d="M12 3v12"></path><path d="M8 7l4-4 4 4"></path><path d="M6 11H5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-1"></path>', s),
    plus: (s) => svg('<rect x="4" y="4" width="16" height="16" rx="3"></rect><path d="M12 8v8M8 12h8"></path>', s),
    dots: (s) => svg('<circle cx="12" cy="5" r="1.3"></circle><circle cx="12" cy="12" r="1.3"></circle><circle cx="12" cy="19" r="1.3"></circle>', s),
    lock: (s) => svg('<rect x="5" y="11" width="14" height="10" rx="2"></rect><path d="M8 11V7a4 4 0 0 1 8 0v4"></path>', s || 24),
    arrow: () => svg('<path d="M5 12h14"></path><path d="M13 6l6 6-6 6"></path>', 26, 2.6),
    cup: (s) => svg('<path d="M4 9h13v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5z"></path><path d="M17 10h1.5a2.5 2.5 0 0 1 0 5H17"></path><path d="M8 3v3M12 3v3"></path>', s),
    key2: (s) => svg('<circle cx="8" cy="15" r="4"></circle><path d="M11 12l9-9M16 7l3 3M14 9l2 2"></path>', s),
    euro: (s) => svg('<path d="M17 6.5A7 7 0 1 0 17 17.5"></path><path d="M4 10h9M4 14h9"></path>', s || 22),
    home: () => svg('<path d="M3 11l9-7 9 7"></path><path d="M5 10v10h14V10"></path>', 22),
    warn: () => svg('<path d="M12 3l9.5 17h-19z"></path><path d="M12 10v4M12 17h.01"></path>', 20),
    info: () => svg('<circle cx="12" cy="12" r="9"></circle><path d="M12 11v5M12 8h.01"></path>', 20),
    bag: (s) => svg('<rect x="4" y="8" width="16" height="12" rx="2"></rect><path d="M9 8V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v3"></path>', s),
    star: () => svg('<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.8-5.2-2.8-5.2 2.8 1-5.8-4.3-4.1 5.9-.8z"></path>', 22),
    alert: () => svg('<circle cx="12" cy="12" r="9"></circle><path d="M12 7.5v5.5"></path><circle cx="12" cy="16.5" r="0.6"></circle>', 22),
    nonet: () => svg('<path d="M3 3l18 18"></path><path d="M8.5 15.5a5 5 0 0 1 7 0"></path><path d="M5 12a10 10 0 0 1 4.5-2.6"></path><path d="M14.5 9.4A10 10 0 0 1 19 12"></path><circle cx="12" cy="19" r="1"></circle>', 24),
    spin: () => '<svg class="spin" width="26" height="26" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="9" stroke="#D5D8E0" stroke-width="3"></circle><path d="M12 3a9 9 0 0 1 9 9" stroke="currentColor" stroke-width="3" stroke-linecap="round"></path></svg>',
  };

  // ------------------------------------------------------------ datums
  const locale = () => lang + "-BE";
  function day(iso) { const [y, m, d] = iso.slice(0, 10).split("-").map(Number); return new Date(y, m - 1, d); }
  const fmt = (date, opts) => new Intl.DateTimeFormat(locale(), opts).format(date);
  const fmtDay = (iso) => fmt(day(iso), { weekday: "short", day: "numeric", month: "short" });
  const fmtDayYear = (iso) => fmt(day(iso), { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  const fmtMoment = (iso) => {
    const d = new Date(iso);
    return fmt(d, { weekday: "short", day: "numeric", month: "short" }) + " " + fmt(d, { hour: "2-digit", minute: "2-digit" });
  };
  const todayIso = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

  // ------------------------------------------------------------ bouwstenen
  const badge = (cls, icon, text) => `<span class="badge ${cls}">${icon}${esc(text)}</span>`;
  const row = (icon, label, value, extra = "") => `<div class="row"><span class="ri">${icon}</span><div>${label ? `<div class="rl">${esc(label)}</div>` : ""}<div class="rv">${value}</div>${extra}</div></div>`;
  const note = (icon, html) => `<div class="note">${icon}<span>${html}</span></div>`;
  const codeHtml = (pin) => `<div class="code" aria-label="${esc(pin.split("").join(" "))} ↵">${esc(pin)}<span class="enter">↵</span></div>`;
  const rooms = () => (data.rooms || []);
  const roomCode = (room) => ((data.access && data.access.codes) || []).find((c) => c.room === room);
  function roomSub(r) {
    const name = r.name && (r.name[lang] || r.name.en);
    if (name) return name.charAt(0).toUpperCase() + name.slice(1);
    return r.floor ? t("floor_n", r.floor) : "";
  }
  function payPending() {
    const at = Number(stored(PAY_KEY) || 0);
    return at && Date.now() - at < PAY_PENDING_MS && data.pay && !data.pay.paid;
  }
  function payOpen() { return data.pay && !data.pay.paid && data.pay.kind !== "invoice" && data.pay.open > 0.004; }
  const invoiceLater = () => !!(data.pay && data.pay.kind === "invoice");  // factuur achteraf: niets online betalen

  // ------------------------------------------------------------ opbouw volgens het ontwerp (Claude Design, fases A tot E)
  // Elke pagina: kop met de gast, stappenbalk (alleen voor aankomst), de kaart Nu (open, kopband in de accentkleur),
  // de bewaarbalk (A tot D), dan de groepen Info, Straks en Klaar: elk onderdeel is één ingeklapte regel die de gast
  // kan openklappen. Wat de gast open- of dichtklapt, blijft zo tot de fase wijzigt.
  const roomPaid = () => invoiceLater() || !!(data.access && data.access.room_paid) || !!(data.pay && data.pay.paid);
  const hasCodes = () => ((data.access && data.access.codes) || []).length > 0;
  const lowerNoun = (x) => lang === "de" ? x : x.toLowerCase();  // Duits: zelfstandige naamwoorden met hoofdletter
  function guestHtml() {
    const rs = rooms();
    const roomLine = rs.length > 1
      ? rs.map((r) => t("room_n", r.room)).join(` ${t("and")} `).replace(/^(.)/, (c) => c.toUpperCase())
      : [rs.length ? t("room_n", rs[0].room) : "", data.room_type, rs.length ? roomSub(rs[0]) : ""].filter(Boolean).join(" · ");
    const dates = data.phase === "stay" ? t("checkout_on", fmtDay(data.departure), data.times.checkout_until)
      : data.phase === "after" ? t("left_on", fmtDay(data.departure))
      : t("range", fmtDay(data.arrival), fmtDay(data.departure)) + " · " + t("nights", data.nights);
    return `<h1>${esc(data.first_name)} ${esc(data.last_name)}</h1>
      <div class="meta">${I.cal()}<span>${esc(dates)}</span></div>
      ${roomLine ? `<div class="meta">${I.bed()}<span>${esc(roomLine)}</span></div>` : ""}`;
  }

  // Stappenbalk: [stand, label, waar de stap op de pagina staat, icoon, wanneer]; stand done, now of "" (later).
  // Ontwerp: geen nummers, wel een icoon per stap (vinkje als klaar) en eronder wanneer (nu, vóór aankomst, een datum).
  function stepStates() {
    const a = data.access || {};
    const s1 = data.completed ? "done" : "now";
    const s2 = !data.completed ? "" : roomPaid() ? "done" : "now";
    const s3 = data.phase === "stay" ? "done" : data.completed && s2 === "done" ? "now" : "";
    const s4 = data.phase === "stay" ? "now" : "";
    const codeDay = a.code_date && a.code_date > todayIso() ? fmtDay(a.code_date) : "";
    const w1 = s1 === "done" ? t("w_done") : t("w_now_minute");
    const w2 = s2 === "done" ? t("w_done") : s2 === "now" && data.pay && data.pay.url ? t("w_now") : t("w_before");
    const w3 = s3 === "done" ? t("w_done") : s3 === "now" && hasCodes() ? t("w_now") : codeDay || t("w_soon");
    const w4 = s4 === "now" ? t("w_now") : hasCodes() && a.unlock && a.unlock.front ? fmtMoment(a.unlock.front.from) : fmtDay(data.arrival);
    return [[s1, t("s_details"), "details", I.person, w1], [s2, t("s_pay"), "pay", I.euro, w2],
      [s3, t("s_code"), "code", I.key2, w3], [s4, t("s_doors"), "doors", I.door, w4]];
  }
  function stepsHtml() {
    return stepStates().map(([st, label, target, icon, when]) => {
      const dot = st === "done" ? svg('<path d="M5 12.5l4.5 4.5L19 7.5"></path>', 16, 3) : icon(16).replace('stroke-width="2"', 'stroke-width="2.2"');
      const state = st === "done" ? t("st_done") : st === "now" ? t("st_todo") : t("st_later");
      return `<a class="step ${st}" href="#" data-step="${target}" aria-label="${esc(t("step_aria", label, state, when))}"><span class="dot">${dot}</span><span class="lbl">${esc(label)}</span><span class="when">${esc(when)}</span></a>`;
    }).join("");
  }

  // Kaart Nu: kopband in de accentkleur met titel en badge
  const nowCard = (title, badgeText, body) => `<section class="card now" id="now-card"><div class="cardh"><h2 class="ct"><span>${esc(title)}</span></h2>${badgeText ? `<span class="badge b-now">${esc(badgeText)}</span>` : ""}</div><div class="nowb">${body}</div></section>`;

  function payBody(withLead) {
    const p = data.pay;
    const a = data.access || {};
    const kind = p.kind === "city_tax" ? t("pay_kind_tax") : p.with_tax ? t("pay_kind_balance") : "";
    let html = `<div class="amount"><span class="big-amount">${esc(p.amount)}</span>${kind ? `<span class="muted">${esc(kind)}</span>` : ""}</div>`;
    if (p.tax) html += `<div class="muted">${esc(t("pay_tax_line", p.tax.persons, p.tax.nights, p.tax.rate))}</div>`;
    if (p.kind === "city_tax") html += `<div class="muted">${esc(t("pay_tax_optional"))}</div>`;
    if (withLead && !a.room_paid) {
      html += a.code_date && a.code_date > todayIso()
        ? `<p class="lead" style="margin:0">${esc(t("lead_pay_code", fmtDay(a.code_date))).replace(esc(fmtDay(a.code_date)), `<b>${esc(fmtDay(a.code_date))}</b>`)}</p>`
        : `<p class="lead" style="margin:0">${esc(t("lead_pay_soon"))}</p>`;
    }
    if (payPending()) return html + note(I.clock(), esc(t("pay_pending")));
    return html + (p.url
      ? `<a class="${withLead ? "btn" : "btn2"}" id="pay-btn" href="${esc(p.url)}" target="_blank" rel="noopener">${I.euro()}${esc(t("pay_button"))}</a>`
      : note(I.clock(), esc(t("pay_soon"))));
  }

  function tileHtml(kind, r) {
    const a = data.access;
    const codes = a.codes || [];
    const isFront = kind === "front";
    const title = isFront ? t("front_door") : r ? t("room_n", r.room) : t("room");
    const icon = isFront ? I.door(24) : r && r.own_entrance ? I.key(24) : I.bed(24);
    let sub = isFront ? (data.hotel.address || "").split(",")[0] : r ? roomSub(r) : "";
    const accessText = !isFront && r && r.own_entrance ? (r.access[lang] || r.access.en || "") : "";
    const door = isFront ? "front" : r ? "room:" + r.room : "";
    let pin = null;
    let label = t("code_label");
    if (isFront) {
      const viaFront = codes.filter((c) => { const rr = rooms().find((x) => x.room === c.room); return !rr || !rr.own_entrance; });
      if (viaFront.length) pin = viaFront[0].pin;
      if (viaFront.length > 1) label = t("code_label_multi");
    } else if (r) {
      const c = roomCode(r.room);
      pin = c ? c.pin : null;
      if (!r.own_entrance) label = t("code_label_room");  // kamerslot: eerst het witte bolletje, dan licht het klavier op
    }
    let state = "";
    let body = "";
    if (pin) {
      body = sliderHtml(door, isFront ? t("door_front") : t("door_room", r ? r.room : "")) + codeBlockHtml(door, pin, label);
      if (data.phase === "stay") {
        const ds = doorStatus[door];
        if (ds && ds.online === false) {
          body = `<div class="lockstate off">${I.nonet()}<span>${esc(t("lock_offline"))}</span></div>` + codeBlockHtml(door, pin, label);
        } else if (ds && ds.locked !== null && ds.locked !== undefined) {
          state = ds.locked ? badge("b-wait", I.lock(16), t("lock_badge_locked")) : badge("b-ok", I.check(), t("lock_badge_open"));
          if (doorStatusAt) sub = [sub, t("status_at", fmt(doorStatusAt, { hour: "2-digit", minute: "2-digit" }))].filter(Boolean).join(" · ");
        } else {
          state = badge("b-ok", I.check(), t("badge_open"));
        }
      }
    } else if (!roomPaid()) {
      state = badge("b-wait", I.clock(16), t("badge_no_code"));
      body = `<div class="codebox lock">${I.lock(26)}<b>${esc(t("pay_for_code"))}</b></div>`;
    } else {
      state = badge("b-wait", I.clock(16), t("badge_not_yet"));
      body = note(I.clock(), esc(t("code_soon")));
    }
    return `<div class="tile${pin ? "" : " later"}"><div class="tile-h"><div class="tile-t">${icon}<span>${esc(title)}</span></div>${state}</div>
      ${sub ? `<div class="tile-s">${esc(sub)}</div>` : ""}
      ${accessText ? note(I.pin(), esc(accessText)) : ""}${body}</div>`;
  }
  function tilesHtml() {
    const rs = rooms();
    return (data.access.front_door ? tileHtml("front") : "") + (rs.length ? rs.map((r) => tileHtml("room", r)).join("") : tileHtml("room", null));
  }
  const howtoHtml = () => `<div class="howto"><div class="keypad" aria-hidden="true"><span class="wake"><i></i></span>${[1, 2, 3, 4, 5, 6, 7, 8, 9, "", 0].map((k) => `<span>${k}</span>`).join("")}<span class="go">↵</span></div><div style="font-size:15px"><b>${esc(t("howto_title"))}</b><br>${esc(t("howto_text"))}</div></div>`;
  const shareWarn = () => `<div class="warn">${I.warn()}<span>${esc(t("share_warn"))}</span></div>`;

  function sliderHtml(door, label) {
    const a = data.access;
    const win = a.unlock && a.unlock[door];
    if (!win) return "";
    const now = new Date();
    if (now > new Date(win.until)) return "";
    if (now < new Date(win.from)) {
      return `<button type="button" class="slide s-off" disabled aria-label="${esc(t("slide_from", fmtMoment(win.from)))}"><span class="knob">${I.lock()}</span><span>${esc(t("slide_from", fmtMoment(win.from)))}</span></button>`;
    }
    if (offline || !navigator.onLine) {
      return `<button type="button" class="slide s-nonet" disabled><span class="knob">${I.nonet()}</span><span>${esc(t("slide_nonet"))}</span></button>`;
    }
    const st = doorState[door] || "ready";
    if (st === "busy") return `<button type="button" class="slide end" aria-live="polite" disabled><span>${esc(t("slide_busy"))}</span><span class="knob">${I.spin()}</span></button>`;
    if (st === "done") return `<button type="button" class="slide end s-open" aria-live="polite" disabled><span>${esc(t("slide_done"))}</span><span class="knob">${svg('<path d="M5 12.5l4.5 4.5L19 7.5"></path>', 28, 3)}</span></button>`;
    if (st === "fail") return "";
    const text = t("slide_open", label);
    return `<button type="button" class="slide" data-door="${esc(door)}" aria-label="${esc(text)}"><span class="knob">${I.arrow()}</span><span>${esc(text)}</span></button>`;
  }

  function codeBlockHtml(door, pin, label) {
    if (doorState[door] === "fail") {
      return `<div class="fail" role="alert"><div class="fail-t">${I.alert()}<span>${esc(t("fail_title"))}</span></div>${codeHtml(pin)}<div class="muted" style="color:var(--text)">${esc(t("fail_text", pin))}</div></div>`;
    }
    return `<div class="codebox">${codeHtml(pin)}<div class="codelbl">${esc(label)}</div></div>`;
  }

  function contactButtons() {
    const h = data.hotel;
    return (h.whatsapp ? `<a class="btn2" href="${esc(h.whatsapp)}" target="_blank" rel="noopener">${I.chat(22)}${esc(t("whatsapp"))}</a>` : "")
      + `<a class="btn2" href="tel:${esc(h.phone.replace(/\s/g, ""))}">${I.phone(22)}${esc(t("call"))}</a>`;
  }
  const btnRow = () => `<div class="btnrow">${contactButtons()}</div>`;

  // ------------------------------------------------------------ inhoud van de ingeklapte onderdelen
  function stayRows() {
    const tm = data.times;
    const rs = rooms();
    const roomVal = rs.length
      ? rs.map((r) => esc([t("room_n", r.room), rs.length === 1 ? data.room_type : ""].filter(Boolean).join(", ")) + (roomSub(r) ? "<br>" + esc(roomSub(r)) : "")).join("<br>")
      : esc(data.room_type);
    return `<div class="rows">
      ${row(I.cal(), t("arrival"), esc(fmtDayYear(data.arrival) + (tm.checkin_from ? ", " + t("from_time", tm.checkin_from) : "")))}
      ${row(I.cal(), t("departure"), esc(fmtDayYear(data.departure) + (tm.checkout_until ? ", " + t("until_time", tm.checkout_until) : "")),
        `<div class="muted">${esc(t("luggage"))}${data.access && data.access.front_door && tm.front_door_until ? " " + esc(t("front_until", tm.front_door_until)) : ""}</div>`)}
      ${roomVal ? row(I.bed(), rs.length > 1 ? t("rooms") : t("room"), roomVal) : ""}
      ${data.guest_count ? row(I.person(), t("guests"), esc(t("persons", data.guest_count) + ", " + t("nights", data.nights))) : ""}
      ${tm.breakfast_from ? row(I.cup(), t("breakfast"), esc(t("range", tm.breakfast_from, tm.breakfast_until))) : ""}
    </div>`;
  }
  const addressRow = () => row(I.pin(), t("address"), esc(data.hotel.address), data.hotel.map_url ? `<a class="lnk" href="${esc(data.hotel.map_url)}" target="_blank" rel="noopener">${esc(t("open_map"))}</a>` : "");
  const contactRow = () => row(I.phone(), t("contact"), `<a href="tel:${esc(data.hotel.phone.replace(/\s/g, ""))}">${esc(data.hotel.phone)}</a><br><a href="mailto:${esc(data.hotel.email)}">${esc(data.hotel.email)}</a>`);
  const wifiRow = () => data.wifi ? row(I.wifi(), t("wifi"), esc(data.wifi.per_room ? t("wifi_room") : t("wifi_shared", data.wifi.name, data.wifi.password))) : "";
  const receptionRow = () => data.times.reception_from ? row(I.desk(), t("reception"), esc(t("range", data.times.reception_from, data.times.reception_until))) : "";
  function practicalRows() {
    return `<div class="rows">${addressRow()}${wifiRow()}${receptionRow()}${contactRow()}</div>`;
  }
  // Tijdens het verblijf: wat de gast nu nodig heeft (wifi, ontbijt, check-out, receptie) en de knoppen
  function practicalStay() {
    const tm = data.times;
    const co = t("range_day_until", fmtDay(data.departure), tm.checkout_until) + ". " + t("checkout_note")
      + (data.access && data.access.front_door && tm.front_door_until ? ", " + t("front_until_short", tm.front_door_until) : ".");
    return `<div class="rows">${wifiRow()}
      ${tm.breakfast_from ? row(I.cup(), t("breakfast"), esc(t("range", tm.breakfast_from, tm.breakfast_until))) : ""}
      ${tm.checkout_until ? row(I.bag(), t("checkout"), esc(co)) : ""}
      ${receptionRow()}</div>${btnRow()}`;
  }
  function paidSummary() {
    if (invoiceLater()) return [t("st_invoice"), t("sum_invoice"), `<p class="muted">${esc(t("pay_invoice_text"))}</p>`];
    if (payOpen()) return [t("card_room_paid"), t("sum_room_paid"), `<p class="muted">${esc(t("sum_room_paid_text"))}</p>`];
    return [t("pay_paid"), t("sum_paid"), `<p class="muted">${esc(t("pay_paid_text"))}</p>`];
  }

  // Een onderdeel: [id, soort (info, later, done), icoon, titel, kernregel, inhoud]
  const F = (id, kind, icon, title, sum, body) => ({ id, kind, icon, title, sum, body });
  function foldsFor() {
    const a = data.access || {};
    const ph = data.phase;
    const info = [];
    const later = [];
    const done = [];
    const stayLine = t("range", fmtDay(data.arrival), fmtDay(data.departure)) + " · " + (rooms().length ? rooms().map((r) => lowerNoun(t("room_n", r.room))).join(", ") : "");
    const codeDay = a.code_date && a.code_date > todayIso() ? fmtDay(a.code_date) : "";
    const doorsFrom = a.unlock && a.unlock.front ? fmtMoment(a.unlock.front.from) : fmtDay(data.arrival) + (data.times.checkin_from ? " " + data.times.checkin_from : "");
    const taxFold = () => F("tax", "later", I.euro(20), data.pay.kind === "city_tax" ? t("pay_city_tax") : t("pay_balance"),
      data.pay.amount + " · " + t(ph === "stay" ? "sum_tax_stay" : "sum_tax"), payBody(false));
    const codeFold = () => F("code", "later", I.key2(20), t("s_code_title"),
      roomPaid() ? (codeDay ? t("sum_code_on", codeDay) : t("sum_code_soon")) : (codeDay ? t("sum_code_on_pay", codeDay) : t("sum_code_pay")),
      note(I.clock(), esc(roomPaid() ? (codeDay ? t("code_on", codeDay) : t("code_soon")) : t("pay_room_first"))));
    const doorsFold = () => F("doors", "later", I.door(20), t("step_doors"), t("st_from", doorsFrom), `<p class="muted">${esc(t("doors_later", doorsFrom))}</p>`);
    const detailsFold = (sum) => F("details", "done", I.check(20), t("card_details"), sum, null);
    if (ph === "after") {
      info.push(F("stay", "info", I.cal(20), t("card_stay"), stayLine, stayRows()));
      info.push(F("contact", "info", I.phone(20), t("contact"), t("sum_contact"), `<div class="rows">${addressRow()}${contactRow()}</div>`));
      return { info, later, done };
    }
    if (ph === "stay") {
      info.push(F("practical", "info", I.pin(20), t("card_practical"), t("sum_practical_stay"), practicalStay()));
      info.push(F("stay", "info", I.cal(20), t("card_stay"), t("range", fmtDay(data.arrival), fmtDay(data.departure)) + (data.guest_count ? " · " + t("persons", data.guest_count) : ""), stayRows()));
      info.push(F("address", "info", I.pin(20), t("card_address"), (data.hotel.address || "").split(",")[0] + " · " + data.hotel.phone, `<div class="rows">${addressRow()}${contactRow()}</div>`));
      if (hasCodes()) info.push(F("howto", "info", I.info(), t("howto_title"), t("sum_howto"), howtoHtml() + shareWarn()));
      if (payOpen() || payPending()) later.push(taxFold());
      done.push(detailsFold(t("details_done")));
      const [pt, ps, pb] = paidSummary();
      if (data.pay && (data.pay.paid || invoiceLater() || payOpen())) done.push(F("paid", "done", I.check(20), pt, ps, pb));
      return { info, later, done };
    }
    info.push(F("stay", "info", I.cal(20), t("card_stay"), hasCodes() ? t("sum_arrival", fmtDay(data.arrival), data.times.checkin_from) + " · " + rooms().map((r) => lowerNoun(t("room_n", r.room))).join(", ") : stayLine, stayRows()));
    info.push(F("practical", "info", I.pin(20), t("card_practical"), t("sum_practical"), practicalRows()));
    if (!data.completed) {
      if (payOpen()) later.push(F("pay", "later", I.euro(20), t("s_pay"), t("sum_pay_later", data.pay.amount), payBody(false)));
      later.push(codeFold());
      later.push(doorsFold());
      return { info, later, done };
    }
    if (!roomPaid()) {
      later.push(codeFold());
      later.push(doorsFold());
    } else {
      if (payOpen() || payPending()) later.push(taxFold());
      if (!hasCodes()) later.push(doorsFold());
    }
    done.push(detailsFold(t("sum_details", data.email || "")));
    if (roomPaid()) { const [pt, ps, pb] = paidSummary(); done.push(F("paid", "done", I.check(20), pt, ps, pb)); }
    return { info, later, done };
  }

  // ------------------------------------------------------------ open of dicht
  let foldOpen = {};
  let foldPhase = "";
  function defaultOpen(id) { return data.phase === "stay" && id === "practical"; }
  const isOpen = (id) => (id === "details" && editing) || (id in foldOpen ? foldOpen[id] : defaultOpen(id));
  const chevDown = () => svg('<path d="M6 9l6 6 6-6"></path>', 22);
  const chevUp = () => svg('<path d="M6 15l6-6 6 6"></path>', 22);
  const closeBtn = (id) => `<button type="button" class="btn3" data-fold="${id}" aria-expanded="true" aria-label="${esc(t("collapse"))}">${chevUp()}</button>`;
  function foldHtml(f) {
    if (isOpen(f.id)) {
      if (f.id === "details") return `<div id="details-slot"></div>`;
      return `<section class="card" id="f-${f.id}"><div class="cardh"><h2 class="ct" style="color: var(--accd)"><span>${esc(f.title)}</span></h2>${closeBtn(f.id)}</div>${f.body}</section>`;
    }
    return `<button type="button" class="fold ${f.kind}" id="f-${f.id}" data-fold="${f.id}" aria-expanded="false"><span class="fi">${f.icon}</span><span class="ft"><span class="fh">${esc(f.title)}</span><span class="fs">${esc(f.sum)}</span></span><span class="chev">${chevDown()}</span></button>`;
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest("[data-fold]");
    if (!b) return;
    const id = b.dataset.fold;
    foldOpen[id] = !isOpen(id);
    if (id === "details" && !foldOpen[id]) editing = false;
    renderCards();
    if (foldOpen[id]) { const el = $(id === "details" ? "details-card" : "f-" + id); if (el) el.scrollIntoView({ behavior: "smooth", block: "nearest" }); }
  });
  // Tik op een stap: naar de kaart Nu, of dat onderdeel openklappen
  document.addEventListener("click", (e) => {
    const a = e.target.closest && e.target.closest("a.step");
    if (!a) return;
    e.preventDefault();
    const target = a.dataset.step;
    const map = { details: ["details"], pay: ["pay", "tax", "paid"], code: ["code"], doors: ["doors"] }[target] || [];
    const nowStep = stepStates().find((s) => s[0] === "now");
    let el = null;
    if (nowStep && nowStep[2] === target && $("now-card")) el = $("now-card");
    else if (target === "details" && !data.completed) el = $("details-card");
    else {
      const id = map.find((x) => $("f-" + x) || (x === "details" && $("details-card") && !$("park").contains($("details-card"))));
      if (id) { foldOpen[id] = true; renderCards(); el = $(id === "details" ? "details-card" : "f-" + id); }
      else if ($("now-card")) el = $("now-card");
    }
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  // ------------------------------------------------------------ op het beginscherm zetten
  // Android (Chrome, Edge, Samsung): de knop vraagt het toestel om de app te installeren. iPhone en iPad: Apple laat
  // dat niet toe vanuit een pagina, dus tonen we de drie tikken in Safari. Al op het beginscherm: geen balk.
  let installPrompt = null;
  let homeHelp = false;
  let favHelp = false;
  const ua = navigator.userAgent || "";
  const isIos = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const iosSafari = +((ua.match(/Version\/(\d+)/) || [])[1] || 0);  // Safari-versie = iOS-versie (26 voor iOS 26)
  const isMac = /Mac/i.test(navigator.platform || "") && !isIos;
  const standalone = () => window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installPrompt = e; if (data) renderCards(); });
  window.addEventListener("appinstalled", () => { installPrompt = null; store("gastapp:home", "1"); if (data) renderCards(); });
  const mobile = () => /Android|iPhone|iPad|iPod|Mobi/i.test(navigator.userAgent)
    || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);  // iPad die zich als Mac voordoet

  // "home" (gsm, nog niet op het beginscherm), "fav" (laptop) of "" (geen balk)
  function keepMode() {
    if (!data || data.state !== "open" || data.phase === "after" || standalone()) return "";
    if (!mobile()) return "fav";
    return data.demo || !stored("gastapp:home") ? "home" : "";  // voorbeeld: altijd tonen
  }
  function saveBarHtml() {
    const mode = keepMode();
    if (!mode) return "";
    const bar = `<div class="savebar"><span class="si">${I.home()}</span><span class="st">${esc(t(mode === "home" ? "save_home" : "save_fav"))}</span><button type="button" id="${mode === "home" ? "home-btn" : "fav-btn"}">${esc(t(mode === "home" ? "save_home_btn" : "save_fav_btn"))}</button></div>`;
    let help = "";
    if (mode === "home" && homeHelp) {
      const steps = isIos && iosSafari >= 26  // iOS 26: het deelicoon zit achter het menu naast het adres
        ? [[I.dots(20), t("home_ios26_1")], [I.share(20), t("home_ios26_2")], [I.plus(20), t("home_ios_2")], [I.check(20), t("home_ios_3")]]
        : isIos
        ? [[I.share(20), t("home_ios_1")], [I.plus(20), t("home_ios_2")], [I.check(20), t("home_ios_3")]]
        : [[I.dots(20), t("home_other_1")], [I.plus(20), t("home_other_2")]];
      help = `<section class="card"><ol class="home-steps">${steps.map(([ic, s]) => `<li><span class="home-step-ic">${ic}</span><span>${esc(s)}</span></li>`).join("")}</ol>
        <button class="linkbtn" type="button" id="home-done">${esc(t("home_done"))}</button></section>`;
    } else if (mode === "fav" && favHelp) {
      help = `<section class="card"><div class="fav-keys">${esc(t("fav_keys_before"))} <kbd>${isMac ? "⌘" : "Ctrl"}</kbd> + <kbd>D</kbd></div>
        <button class="linkbtn" type="button" id="fav-done">${esc(t("home_done"))}</button></section>`;
    }
    return bar + help;
  }
  function wireHome() {
    const b = $("home-btn");
    if (b) b.addEventListener("click", async () => {
      if (installPrompt) {
        installPrompt.prompt();
        const choice = await installPrompt.userChoice.catch(() => null);
        installPrompt = null;
        if (choice && choice.outcome === "accepted") store("gastapp:home", "1");
      } else {
        homeHelp = !homeHelp;
      }
      renderCards();
    });
    const d = $("home-done");
    if (d) d.addEventListener("click", () => { homeHelp = false; renderCards(); });
    const f = $("fav-btn");
    if (f) f.addEventListener("click", () => { favHelp = !favHelp; renderCards(); });
    const fd = $("fav-done");
    if (fd) fd.addEventListener("click", () => { favHelp = false; renderCards(); });
  }

  function applyApp(h) {
    // Icoon en naam op het beginscherm. Het manifest alleen voor Android: zonder manifest bewaart een iPhone de
    // volledige link (met ?r=), en die is nodig omdat de app op een iPhone haar eigen opslag krijgt.
    if (h.app_icon) $("touch-icon").href = h.app_icon;
    $("app-title").content = h.name;
    if (h.app_manifest && !isIos && !document.querySelector('link[rel="manifest"]')) {
      const l = document.createElement("link");
      l.rel = "manifest";
      l.href = h.app_manifest;
      document.head.appendChild(l);
    }
  }

  function showMessage(kind) {
    $("loading").hidden = true;
    $("guest").hidden = true;
    $("steps").hidden = true;
    $("message-title").textContent = t(kind + "_title");
    $("message-text").textContent = t(kind + "_text");
    $("message-card").hidden = false;
    $("park").appendChild($("details-card"));
    $("flow").innerHTML = "";
  }

  // ------------------------------------------------------------ de pagina opbouwen
  let savedAt = 0;
  function nowHtml() {
    const ph = data.phase;
    const a = data.access || {};
    if (!data.completed && ph !== "after") return `<div id="details-slot"></div>`;
    if (ph === "after") {
      const h = data.hotel;
      return nowCard(t("card_bye"), "", `<p class="thanks">${esc(t("after_title"))}</p><p class="lead" style="margin:0">${esc(t("after_text"))}${h.review_url ? " " + esc(t("review_ask")) : ""}</p>`
        + (h.review_url ? `<div class="stars" aria-hidden="true">${I.star().repeat(5)}</div><a class="btn" href="${esc(h.review_url)}" target="_blank" rel="noopener">${I.star()}${esc(t("review_button"))}</a>` : ""));
    }
    if (ph === "stay") return nowCard(t("step_doors"), t("st_todo"), tilesHtml());
    if (!roomPaid() && data.pay && !data.pay.paid) {
      return nowCard(t("s_pay"), t("st_todo"), data.pay.amount ? payBody(true) : note(I.clock(), esc(t("pay_soon"))));
    }
    if (hasCodes()) return nowCard(t("s_code_title"), t("st_todo"), `<p class="lead">${esc(t(rooms().length > 1 ? "lead_code_rooms" : "lead_code"))}</p>${tilesHtml()}${howtoHtml()}${shareWarn()}`);
    const day = a.code_date && a.code_date > todayIso() ? fmtDay(a.code_date) : "";
    return nowCard(t("s_code_title"), t("st_todo"), `<div class="ok-note">${I.check(22)}<span>${day ? esc(t("ok_code_on", day)).replace(esc(day), `<b>${esc(day)}</b>`) : esc(t("ok_code_soon"))}</span></div>`);
  }

  function renderCards() {
    if (!data) return;
    if (data.state !== "open") return showMessage(data.state);
    $("loading").hidden = true;
    $("message-card").hidden = true;
    $("offline").hidden = !(offline || !navigator.onLine);
    const phaseKey = data.phase + (data.completed ? "+" : "-");
    if (phaseKey !== foldPhase) { foldPhase = phaseKey; foldOpen = {}; homeHelp = false; favHelp = false; }
    $("guest").hidden = false;
    $("guest").innerHTML = guestHtml();
    const showSteps = data.phase !== "stay" && data.phase !== "after";
    $("steps").hidden = !showSteps;
    if (showSteps) { $("steps").innerHTML = stepsHtml(); $("steps").setAttribute("aria-label", t("steps_label")); }
    const { info, later, done } = foldsFor();
    const group = (key, list) => list.length ? `<div class="group">${esc(t(key))}</div>` + list.map(foldHtml).join("") : "";
    let html = "";
    if (Date.now() - savedAt < 6000) html += `<p class="toast">${esc(t("saved"))}</p>`;
    html += nowHtml();
    html += saveBarHtml();
    if (data.phase === "after" && payOpen()) {
      html += `<section class="card"><div class="cardh"><h2 class="ct" style="color: var(--accd)"><span>${esc(t("pay_balance"))}</span></h2></div>${payBody(false)}</section>`;
    }
    html += group("g_info", info) + group("g_later", later) + group("g_done", done);
    const practicalOpenInStay = data.phase === "stay" && isOpen("practical");
    if (!practicalOpenInStay) html += btnRow();
    // Het formulier is een vaste kaart: eerst parkeren, dan op haar plaats zetten (behoudt wat de gast typte)
    $("park").appendChild($("details-card"));
    $("flow").innerHTML = html;
    const slot = $("details-slot");
    if (slot) slot.replaceWith($("details-card"));
    renderDetails();
    wireDynamic();
    wireHome();
  }

  function renderDetails() {
    if (!data || data.state !== "open") return;
    const card = $("details-card");
    const isNow = !data.completed;
    const open = !data.completed || editing;
    card.classList.toggle("now", isNow);
    // Nog in te vullen: titel "Fast-track check-in" (spoort gasten aan); ingevuld: "Uw gegevens"
    $("details-title").textContent = t(isNow ? "card_fasttrack" : "card_details");
    $("form").hidden = !open;
    $("details-summary").hidden = open;
    $("details-head").innerHTML = isNow ? `<span class="badge b-now">${esc(t("w_minute"))}</span>` : closeBtn("details");
    $("form-intro").textContent = data.completed ? t("form_intro_again") : t("lead_form");
    if (!$("submit").disabled) $("submit").textContent = t(isNow ? "submit_now" : "submit");
    $("details-rows").innerHTML = row(I.mail(), t("email"), esc(data.email)) + (data.phone ? row(I.phone(), t("phone"), esc(data.phone)) : "");
    const st = data.stairs && (data.stairs[lang] || data.stairs.en);
    $("stairs-box").hidden = !st;
    if (st) { $("stairs-q").textContent = st.q; $("stairs-text").textContent = st.text; $("stairs-why").hidden = !st.text; }
    const h = data.hotel;
    $("privacy-link").href = (h.privacy_urls && h.privacy_urls[lang]) || h.privacy_url;
  }

  function render() {
    document.documentElement.lang = lang;
    document.querySelectorAll("[data-t]").forEach((el) => (el.textContent = t(el.dataset.t)));
    document.querySelectorAll(".lang button").forEach((b) => b.classList.toggle("on", b.dataset.lang === lang));
    ["phone_cc", "backup_phone_cc"].forEach((id) => { wireCountrySelect($(id)); fillCountrySelect($(id), lang, $(id).value || defaultCountry()); });
    if (data) document.title = data.hotel.name;
    renderCards();
  }

  // ------------------------------------------------------------ schuifknop en betaalknop
  function wireDynamic() {
    document.querySelectorAll(".slide[data-door]").forEach(wireSlider);
    const pay = $("pay-btn");
    if (pay) pay.addEventListener("click", () => {
      store(PAY_KEY, String(Date.now()));
      fetch(API + "/api/checkin/" + encodeURIComponent(token) + "/pay", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => {});
      setTimeout(renderCards, 500);  // na het openen van de betaalpagina: "wordt verwerkt"
    });
  }

  function wireSlider(btn) {
    const knob = btn.querySelector(".knob");
    let startX = null;
    let max = 0;
    let dx = 0;
    btn.addEventListener("pointerdown", (e) => {
      startX = e.clientX; dx = 0; max = btn.clientWidth - knob.offsetWidth - 12;
      btn.classList.add("dragging");
      btn.setPointerCapture(e.pointerId);
    });
    btn.addEventListener("pointermove", (e) => {
      if (startX === null) return;
      dx = Math.max(0, Math.min(max, e.clientX - startX));
      knob.style.transform = `translateX(${dx}px)`;
    });
    const end = () => {
      if (startX === null) return;
      startX = null;
      btn.classList.remove("dragging");
      if (dx >= max * 0.85) { knob.style.transform = `translateX(${max}px)`; unlock(btn.dataset.door); }
      else knob.style.transform = "";
    };
    btn.addEventListener("pointerup", end);
    btn.addEventListener("pointercancel", end);
    // Met het toetsenbord (Enter of spatie) is het een bewuste keuze: dan meteen openen
    btn.addEventListener("click", (e) => { if (e.detail === 0) unlock(btn.dataset.door); });
  }

  async function loadDoors() {
    if (!data || data.phase !== "stay" || !data.access || !data.access.unlock || offline || !navigator.onLine) return;
    try {
      const res = await fetch(API + "/api/checkin/" + encodeURIComponent(token) + "/doors", { cache: "no-store" });
      if (!res.ok) return;
      const body = await res.json();
      doorStatus = body.doors || {};
      doorStatusAt = new Date();
      renderCards();
    } catch (e) { /* toestand onbekend: niets tonen */ }
  }

  async function unlock(door) {
    doorState[door] = "busy";
    renderCards();
    let ok = false;
    try {
      const res = await fetch(API + "/api/checkin/" + encodeURIComponent(token) + "/unlock", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ door }),
      });
      const body = await res.json().catch(() => ({}));
      ok = res.ok && body.ok;
    } catch (e) { ok = false; }
    doorState[door] = ok ? "done" : "fail";
    renderCards();
    if (ok) [2500, 9000].forEach((ms) => setTimeout(loadDoors, ms));  // slot gaat open en weer dicht
    setTimeout(() => { doorState[door] = "ready"; renderCards(); }, ok ? 6000 : 30000);
  }

  // ------------------------------------------------------------ formulier
  const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/;
  function showFieldError(id, bad) { $("err-" + id).hidden = !bad; $(id).classList.toggle("invalid", bad); }
  ["email", "backup_email"].forEach((id) => {
    $(id).addEventListener("blur", () => { const v = $(id).value.trim(); showFieldError(id, id === "email" ? !EMAIL_RE.test(v) : !!v && !EMAIL_RE.test(v)); });
    $(id).addEventListener("input", () => showFieldError(id, false));
  });
  ["phone", "backup_phone"].forEach((id) => {
    const sel = $(id + "_cc");
    $(id).addEventListener("input", () => { cleanPhoneInput(sel, $(id)); showFieldError(id, false); });
    $(id).addEventListener("blur", () => showFieldError(id, !phoneLooksValid(sel, $(id))));
    sel.addEventListener("change", () => { if ($(id).value) showFieldError(id, !phoneLooksValid(sel, $(id))); });
  });
  function defaultCountry() { return (data && data.country && DIAL[data.country]) ? data.country : "BE"; }
  function setPhone(prefix, e164) {
    const parts = splitPhone(e164, defaultCountry());
    fillCountrySelect($(prefix + "_cc"), lang, parts.iso);
    $(prefix).value = parts.national;
  }
  function fillForm() {
    $("email").value = data.email;
    $("backup_email").value = data.backup_email;
    setPhone("phone", data.phone);
    setPhone("backup_phone", data.backup_phone);
    $("backup-box").open = !!(data.backup_email || data.backup_phone);
    $("language").value = langChosenByGuest || !I18N[data.language] ? lang : data.language;
    $("no_marketing").checked = data.no_marketing;
    $("stairs_yes").checked = !!data.stairs_help;
    $("stairs_no").checked = data.completed && !data.stairs_help;
  }
  $("details-edit").addEventListener("click", () => { editing = true; foldOpen.details = true; fillForm(); renderDetails(); $("email").focus(); });

  async function postWithRetry(url, opts, tries = 3) {
    for (let i = 1; ; i++) {
      try {
        const res = await fetch(url, opts);
        if (res.status < 500 || i >= tries) return res;
      } catch (e) { if (i >= tries) throw e; }
      await new Promise((r) => setTimeout(r, 1500 * i));
    }
  }

  $("form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    ["err-email", "err-phone", "err-backup_email", "err-backup_phone", "err-general"].forEach((id) => ($(id).hidden = true));
    const btn = $("submit");
    btn.disabled = true;
    btn.textContent = t("saving");
    const form = {
      email: $("email").value,
      phone: composePhone($("phone_cc").value, $("phone").value),
      backup_email: $("backup_email").value,
      backup_phone: composePhone($("backup_phone_cc").value, $("backup_phone").value),
      language: $("language").value,
      no_marketing: $("no_marketing").checked,
      stairs_help: !!data.stairs && $("stairs_yes").checked,
    };
    try {
      const res = await postWithRetry(API + "/api/checkin/" + encodeURIComponent(token), {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(form),
      });
      const body = await res.json().catch(() => ({}));
      if (res.ok && body.ok) {
        lang = form.language; langChosenByGuest = true;
        editing = false;
        if (data.demo) Object.assign(data, { completed: true, email: form.email.trim().toLowerCase(), phone: form.phone || "", stairs_help: form.stairs_help });
        else { formFilled = false; await load(true); }
        savedAt = Date.now();
        render();
        setTimeout(renderCards, 6100);
        window.scrollTo({ top: 0, behavior: "smooth" });
        return;
      }
      const errors = body.errors || {};
      ["email", "phone", "backup_email", "backup_phone"].forEach((k) => { if (errors[k]) showFieldError(k, true); });
      if (errors.backup_email || errors.backup_phone) $("backup-box").open = true;
      if (errors.state) return showMessage(errors.state);
      if (errors.token) return showMessage("notfound");
      if (!["email", "phone", "backup_email", "backup_phone"].some((k) => errors[k])) {
        $("err-general").textContent = t("err_general");
        $("err-general").hidden = false;
      }
    } catch (e) {
      $("err-general").textContent = t("err_general");
      $("err-general").hidden = false;
    } finally {
      btn.disabled = false;
      btn.textContent = t(data && !data.completed ? "submit_now" : "submit");
    }
  });

  // ------------------------------------------------------------ laden
  function applyHotel(h) {
    const root = document.documentElement.style;
    root.setProperty("--acc", h.colors.accent);
    root.setProperty("--accd", h.colors.accent_donker);
    root.setProperty("--text", h.colors.tekst);
    root.setProperty("--bg", h.colors.achtergrond);
    $("logo").src = h.logo_url;
    if (h.favicon_url) {  // icoon van het hotel, zoals op zijn website
      $("favicon").removeAttribute("type");
      $("favicon").href = h.favicon_url;
      $("touch-icon").href = h.favicon_url;
    }
    $("logo").alt = h.name;
    $("logo-link").href = h.website;
    $("f-name").textContent = h.name;
    $("f-address").textContent = h.address;
    $("f-phone").textContent = h.phone;
    $("f-phone").href = "tel:" + h.phone.replace(/\s/g, "");
    $("f-email").textContent = h.email;
    $("f-email").href = "mailto:" + h.email;
  }

  // visit: de gast opent de pagina (of keert terug naar de app); niet bij het automatisch verversen
  async function load(quiet, visit) {
    if (!token) return showMessage("notfound");
    let res = null;
    try {
      res = await fetch(API + "/api/checkin/" + encodeURIComponent(token) + (visit ? "?v=1" : ""), { cache: "no-store" });
    } catch (e) { res = null; }
    if (res && res.status === 404) { store(CACHE_KEY, null); data = null; return showMessage("notfound"); }
    if (res && res.ok) {
      data = await res.json();
      offline = false;
      if (!data.demo) { store(CACHE_KEY, JSON.stringify(data)); store("gastapp:last", token); }  // ook zonder netwerk
    } else {
      const cached = stored(CACHE_KEY);
      if (!cached) { if (!data && !quiet) showMessage("notfound"); return; }
      data = JSON.parse(cached);
      offline = true;
    }
    if (data.pay && data.pay.paid && stored(PAY_KEY) && Date.now() - Number(stored(PAY_KEY)) > PAY_PENDING_MS) store(PAY_KEY, null);
    applyHotel(data.hotel);
    applyApp(data.hotel);
    if (!langChosenByGuest && I18N[data.language]) lang = data.language;
    if (!formFilled) { fillForm(); formFilled = true; }
  }

  document.querySelectorAll(".lang button").forEach((b) => b.addEventListener("click", () => {
    lang = b.dataset.lang; langChosenByGuest = true;
    if (!$("form").hidden && !data?.completed) $("language").value = lang;  // nog niet ingecheckt: zelfde taal voor de berichten
    render();
  }));
  window.addEventListener("online", () => { offline = false; load(true).then(render); });
  window.addEventListener("offline", renderCards);
  // Nieuwe gegevens (fase, code, betaling) zonder herladen: elke 5 minuten, elke minuut als een betaling bezig is
  let ticks = 0;
  setInterval(() => {
    ticks += 1;
    if (document.hidden || editing || !data) return;
    if (payPending() || ticks % 5 === 0) load(true).then(renderCards).then(loadDoors);
    else { renderCards(); loadDoors(); }  // tijden van de schuifknoppen, toestand van de sloten
  }, 60 * 1000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && data && !editing) load(true, true).then(renderCards); });

  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
    navigator.serviceWorker.register("sw.js").catch(() => {});
  }

  render();
  load(false, true).then(render).then(loadDoors);
})();
