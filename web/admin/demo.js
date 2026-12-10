// Testpagina met mock-reservaties (alleen TST): src/hotel_checkin/processes/demo.py
// De monitor (admin.js, zelfde pagina) bouwt het menu, de hotelkeuze, de bovenbalk en de taalkeuze; bij elk (ander)
// hotel roept hij demoLoad op. Eigen bereik: admin.js heeft ook $ en esc.
// Twee weergaven: de lijst van testreservaties (met het formulier voor een nieuwe) en het detail van één
// testreservatie (#mock-...), met de tijdlijn. Alle teksten in de taal van de gebruiker (NL/EN); de server stuurt codes.
"use strict";
(() => {
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const DT = {
  nl: {
    title: "Testpagina", sub: "Maak testreservaties en volg de hele flow van de gast, stap voor stap.",
    delall: "Alle testreservaties verwijderen", unavail: "De testpagina bestaat niet in deze omgeving (alleen op TST).",
    note: "Alleen op TST. Testreservaties staan <b>niet in Lighthouse</b>: de Lighthouse-robot raakt ze niet aan. Ze staan wel in de reservatielijst (badge TEST), en de robot voert elke stap <b>zelf uit op het geplande tijdstip</b>, net als bij een echte reservatie. Met <b>Nu uitvoeren</b> ga je sneller: de gesimuleerde klok springt dan naar het moment van die stap, ook in de gast-app. Berichten gaan echt naar het e-mailadres en gsm-nummer van de testreservatie (met [DEMO] in het onderwerp). Salto is nog niet gekoppeld: de pincode is een voorbeeldcode. Betalen gaat via een demo-betaalpagina (er wordt niets aangerekend).",
    list_h: "Testreservaties", new: "Nieuwe testreservatie", channel: "Kanaal", first: "Voornaam", last: "Naam *", email: "E-mailadres", email_ph: "naam@voorbeeld.be",
    phone: "Gsm (WhatsApp)", glang: "Taal van de gast", arr: "Aankomst", dep: "Vertrek", room: "Kamer", rtype: "Kamertype",
    persons: "Personen", price: "Prijs per nacht (€)", pay: "Betaling", pay_room: "Kamer betaald, toeristenbelasting open",
    pay_none: "Nog niets betaald", pay_all: "Alles betaald", pay_inv: "Factuur achteraf (zoals een firma)", nfr: "Niet annuleerbaar (NRF)", consent_hint: "Zoals in het echt: WhatsApp en sms pas nadat de gast zijn gsm-nummer in het check-in-formulier invulde (toestemming). Tot dan alleen mail.", create: "Testreservatie maken",
    busy: "Bezig", none: "Nog geen testreservaties. Maak er hierboven een.", sure: "Klik nogmaals om te bevestigen",
    col_guest: "Gast", col_stay: "Verblijf", col_res: "Reservatie", col_room: "Kamer", col_channel: "Kanaal",
    until_n: (d, n) => `tot ${d} · ${n} n.`, made_at: d => `aangemaakt ${d}`, pay_inv_short: "Factuur achteraf",
    del_row_q: (n, b) => `Testreservatie ${n} (#${b}) verwijderen? De berichten, het formulier en de tijdlijn gaan mee weg.`, col_next: "Volgende stap", col_made: "Aangemaakt",
    open_btn: "Openen", back: "Alle testreservaties", not_found_list: "Deze testreservatie bestaat niet meer.",
    del_all_q: n => `Alle ${n} testreservaties verwijderen?`, del_all_ok: n => `${n} testreservaties verwijderd. Echte reservaties en gasten zijn niet aangeraakt.`,
    restart_q: "Opnieuw beginnen?", del_q: "Verwijderen?", sent: "verstuurd", failed: "mislukt", to: "naar", room_x: r => `kamer ${r}`,
    reply_info: "Info-bericht (antwoorden gaan naar het team)",
    sim_done: d => `Gesimuleerd moment: ${d}`, sim_skip: d => `Overgeslagen, gesimuleerd moment: ${d}`,
    real_by_robot: d => `Werkelijk uitgevoerd op ${d} door de robot`, real_by_user: (d, u) => `Werkelijk uitgevoerd op ${d} met de knop (${u})`,
    real_created: (d, u) => `Aangemaakt op ${d} door ${u}`,
    planned: d => `Gepland: ${d}`, robot_will: "De robot voert deze stap dan zelf uit.", robot_soon: "Het tijdstip is bereikt: de robot voert deze stap binnen enkele minuten uit.",
    run: "Nu uitvoeren", jump: d => `De gesimuleerde klok springt naar ${d}`,
    blocked: (why, d, who) => `Wacht: ${why} (laatst geprobeerd op ${d} ${who})`, by_robot: "door de robot", by_user: u => `met de knop (${u})`,
    flow: f => `flow ${f}`, rate_nfr: "NRF", rate_std: "standaardtarief", until: "tot", room_l: "Kamer", pers: n => `${n} pers.`,
    no_email: "geen e-mail", no_phone: "geen gsm", wa_ok: "(WhatsApp ok)", wa_later: "(WhatsApp pas na formulier)", lang: "Taal",
    clock: "Gesimuleerde tijd", all_done: "Alle stappen uitgevoerd", auto: "Vernieuwt vanzelf elke 30 seconden",
    app_h: "Gast-app (check-in-formulier)", form_done: d => `Ingevuld op ${d}`, form_not: "Nog niet ingevuld. De gast kan dit op elk moment doen via de link in de mail of hier.",
    app_open: "Open de gast-app", app_hint: "Volgt de gesimuleerde tijd: na de code-mail toont de app de pincode (als het formulier ingevuld is).", refresh: "Vernieuwen",
    pay_h: "Betaling", invoice: "Betaalt op factuur achteraf: geen online betaling, de pincode komt zonder betaling. De gast leest dat er achteraf een factuur volgt. In het echt zet je dit bij de gast (tabblad Gasten).", total: t => `Totaal ${t}.`, paid_all: "Alles betaald.", open: a => `Nog open: <b>${a}</b>`, tax: "(toeristenbelasting)", room_unpaid: "(kamer niet betaald)",
    pay_sim: "Betaling simuleren", pay_hint: "Of de gast betaalt via de betaalknop in de mail of de gast-app (demo-betaalpagina).",
    pin_h: "Pincode (DEMO)", pin_hint: "Voorbeeldcode; Salto volgt volgende week.", mgmt: "Beheer", restart: "Opnieuw beginnen", del: "Verwijderen",
    made_by: u => `Gemaakt door ${u}. Staat ook in de reservatielijst van de monitor (badge TEST).`,
  },
  en: {
    title: "Test page", sub: "Create test reservations and follow the guest's whole flow, step by step.",
    delall: "Delete all test reservations", unavail: "The test page does not exist in this environment (TST only).",
    note: "TST only. Test reservations are <b>not in Lighthouse</b>: the Lighthouse robot never touches them. They do show in the reservation list (badge TEST), and the robot <b>runs every step by itself at the planned time</b>, just like for a real reservation. <b>Run now</b> goes faster: the simulated clock then jumps to the moment of that step, also in the guest app. Messages really go to the email address and mobile number of the test reservation (with [DEMO] in the subject). Salto is not connected yet: the PIN code is an example. Payment goes through a demo payment page (nothing is charged).",
    list_h: "Test reservations", new: "New test reservation", channel: "Channel", first: "First name", last: "Last name *", email: "Email address", email_ph: "name@example.com",
    phone: "Mobile (WhatsApp)", glang: "Guest language", arr: "Arrival", dep: "Departure", room: "Room", rtype: "Room type",
    persons: "Persons", price: "Price per night (€)", pay: "Payment", pay_room: "Room paid, city tax open",
    pay_none: "Nothing paid yet", pay_all: "Fully paid", pay_inv: "Invoice afterwards (like a company)", nfr: "Non-refundable (NRF)", consent_hint: "As for real: WhatsApp and SMS only after the guest entered their mobile number in the check-in form (consent). Until then, mail only.", create: "Create test reservation",
    busy: "Working", none: "No test reservations yet. Create one above.", sure: "Click again to confirm",
    col_guest: "Guest", col_stay: "Stay", col_res: "Reservation", col_room: "Room", col_channel: "Channel",
    until_n: (d, n) => `to ${d} · ${n} n.`, made_at: d => `created ${d}`, pay_inv_short: "Invoice afterwards",
    del_row_q: (n, b) => `Delete test reservation ${n} (#${b})? Its messages, form and timeline go too.`, col_next: "Next step", col_made: "Created",
    open_btn: "Open", back: "All test reservations", not_found_list: "This test reservation no longer exists.",
    del_all_q: n => `Delete all ${n} test reservations?`, del_all_ok: n => `${n} test reservations deleted. Real reservations and guests were not touched.`,
    restart_q: "Start over?", del_q: "Delete?", sent: "sent", failed: "failed", to: "to", room_x: r => `room ${r}`,
    reply_info: "Info message (replies go to the team)",
    sim_done: d => `Simulated moment: ${d}`, sim_skip: d => `Skipped, simulated moment: ${d}`,
    real_by_robot: d => `Actually run on ${d} by the robot`, real_by_user: (d, u) => `Actually run on ${d} with the button (${u})`,
    real_created: (d, u) => `Created on ${d} by ${u}`,
    planned: d => `Planned: ${d}`, robot_will: "The robot then runs this step by itself.", robot_soon: "The time has come: the robot runs this step within a few minutes.",
    run: "Run now", jump: d => `The simulated clock jumps to ${d}`,
    blocked: (why, d, who) => `Waiting: ${why} (last tried on ${d} ${who})`, by_robot: "by the robot", by_user: u => `with the button (${u})`,
    flow: f => `flow ${f}`, rate_nfr: "NRF", rate_std: "standard rate", until: "to", room_l: "Room", pers: n => `${n} pers.`,
    no_email: "no email", no_phone: "no mobile", wa_ok: "(WhatsApp ok)", wa_later: "(WhatsApp only after the form)", lang: "Language",
    clock: "Simulated time", all_done: "All steps done", auto: "Refreshes by itself every 30 seconds",
    app_h: "Guest app (check-in form)", form_done: d => `Filled in on ${d}`, form_not: "Not filled in yet. The guest can do this at any time via the link in the mail or here.",
    app_open: "Open the guest app", app_hint: "Follows the simulated time: after the code mail the app shows the PIN code (if the form is filled in).", refresh: "Refresh",
    pay_h: "Payment", invoice: "Pays by invoice afterwards: no online payment, the PIN code comes without payment. The guest reads that an invoice follows afterwards. For real you set this on the guest (Guests tab).", total: t => `Total ${t}.`, paid_all: "Fully paid.", open: a => `Still open: <b>${a}</b>`, tax: "(city tax)", room_unpaid: "(room not paid)",
    pay_sim: "Simulate payment", pay_hint: "Or the guest pays with the pay button in the mail or the guest app (demo payment page).",
    pin_h: "PIN code (DEMO)", pin_hint: "Example code; Salto follows next week.", mgmt: "Manage", restart: "Start over", del: "Delete",
    made_by: u => `Created by ${u}. Also in the monitor's reservation list (badge TEST).`,
  },
};

// Stappen: titel
const STEP_T = {
  nl: {
    booked: "Reservatie binnengekomen", confirmation: "Bevestigingsmail met link naar het check-in-formulier",
    reminder: "Herinnering: check-in-formulier invullen", pay_request: "Betaalverzoek: betaallink voor wat nog openstaat",
    salto_pin: "Pincode aanmaken bij Salto", pms_sync: "Pincode in Lighthouse, kamer klaar om in te checken",
    access_code: "Code-mail en WhatsApp: pincode en praktische info", arrival: "Aankomst en verblijf", departure: "Vertrek",
    thank_you: "Bedankmail na het verblijf",
  },
  en: {
    booked: "Reservation received", confirmation: "Confirmation mail with link to the check-in form",
    reminder: "Reminder: fill in the check-in form", pay_request: "Payment request: pay link for what is still open",
    salto_pin: "Create PIN code at Salto", pms_sync: "PIN code in Lighthouse, room ready for check-in",
    access_code: "Code mail and WhatsApp: PIN code and practical info", arrival: "Arrival and stay", departure: "Departure",
    thank_you: "Thank-you mail after the stay",
  },
};
// Voorwaarden: positief (uitleg "alleen als ...") en als reden om over te slaan
const COND = {
  nl: {
    pos: { form_completed: "het check-in-formulier ingevuld is", form_not_completed: "het check-in-formulier nog niet ingevuld is",
      paid: "alles betaald is", not_paid: "nog niet alles betaald is", room_paid: "de kamer betaald is", checked_in: "de gast ingecheckt is",
      has_email: "er een e-mailadres is", has_phone: "er een gsm-nummer is" },
    fail: { form_not_completed: "de gast vulde het check-in-formulier al in, dus geen herinnering nodig",
      form_completed: "de gast vulde het check-in-formulier nog niet in", not_cancelled: "de reservatie is geannuleerd",
      room_paid: "de kamer is nog niet betaald", paid: "nog niet volledig betaald", not_paid: "al betaald", checked_in: "de gast is niet ingecheckt",
      has_email: "geen e-mailadres", has_phone: "geen gsm-nummer" },
  },
  en: {
    pos: { form_completed: "the check-in form is filled in", form_not_completed: "the check-in form is not filled in yet",
      paid: "everything is paid", not_paid: "not everything is paid yet", room_paid: "the room is paid", checked_in: "the guest is checked in",
      has_email: "there is an email address", has_phone: "there is a mobile number" },
    fail: { form_not_completed: "the guest already filled in the check-in form, so no reminder needed",
      form_completed: "the guest has not filled in the check-in form yet", not_cancelled: "the reservation is cancelled",
      room_paid: "the room is not paid yet", paid: "not fully paid yet", not_paid: "already paid", checked_in: "the guest is not checked in",
      has_email: "no email address", has_phone: "no mobile number" },
  },
};
const chName = (c, l) => c === "email" ? "mail" : (l === "en" ? "WhatsApp (SMS as fallback)" : "WhatsApp (sms als terugval)");
const condList = (cs, kind) => (cs || []).map(c => COND[L()][kind][c] || c);

// Gebeurtenissen, uitleg en fouten van de server: code + parameters
const EV = {
  nl: {
    booked: p => `Testreservatie ${p.booking} via ${p.source} (niet in Lighthouse; in het echt leest de robot ze uit Lighthouse)`,
    created: () => "Testreservatie aangemaakt",
    skipped_off: () => "Overgeslagen: staat uit in de workflow voor deze flow en dit tarief",
    skipped_cond: p => "Overgeslagen: " + condList(p.conds, "fail").join("; "),
    skipped_nothing_open: () => "Overgeslagen: er staat niets meer open",
    skipped_invoice: () => "Overgeslagen: de gast betaalt op factuur achteraf (geen online betaling)",
    departure_invoice: () => "Geen betaalknop in de bedankmail: de factuur volgt achteraf",
    nothing_sent: () => "Niets verstuurd: geen e-mailadres of gsm-nummer met toestemming voor dit kanaal",
    no_phone_consent: () => "Geen WhatsApp of sms: geen gsm-nummer met toestemming (die komt uit het check-in-formulier)",
    pay_ready: p => `Betaallink klaar voor ${p.amount} (${p.what === "tax" ? "toeristenbelasting" : "kamer en toeristenbelasting"}). Geen bericht aan de gast bij deze stap (ook niet in het echt): de betaalknop staat in de code-mail (stap 7), in de gast-app en eventueel in de bedankmail. Mock: demo-betaalpagina in plaats van het betaalverzoek in Lighthouse`,
    pin_granted: p => `Code ${p.pin} toegekend door het Salto-systeem voor kamer ${p.room}, geldig van ${fmt(p.start)} tot ${fmt(p.end)}`,
    pin_demo: () => "DEMO: Salto is nog niet gekoppeld (gegevens volgende week); dit is een voorbeeldcode die geen deur opent",
    pms_real: p => `In het echt: de robot zet 'Deur Pin code: ${(p.pins || []).map(x => `kamer ${x.room}: ${x.pin}`).join(", ")}' bovenaan de opmerking in Lighthouse en de kamer op KLAAR OM IN TE CHECKEN`,
    pms_mock: () => "Mock: niets in Lighthouse geschreven",
    arrival_in: () => "De gast komt aan en gaat binnen met de pincode (of de knop in de gast-app, zodra Salto gekoppeld is)",
    arrival_no_form: () => "Let op: de gast vulde het check-in-formulier niet in; de gast-app toont de pincode pas na het formulier (de code-mail had ze wel)",
    departure_co: p => `Check-out tot ${p.until}; de kamerdeur werkt tot ${p.room_until}, de voordeur tot ${p.door_until} (bagage)`,
    departure_cleanup: () => "In het echt ruimt de robot de code bij Salto op na het verblijf",
    departure_open: p => `Er staat nog ${p.amount} open: de bedankmail krijgt een betaalknop`,
    paid: p => `Betaling ontvangen: ${p.amount} (${p.via === "page" ? "demo-betaalpagina, door de gast" : `knop op de testpagina, ${p.user}`}; gesimuleerd, geen echte betaling)`,
    msg_off: () => "Staat uit in de workflow voor deze flow en dit tarief",
    msg_via: p => `Via ${(p.channels || []).map(c => chName(c, "nl")).join(" en ")}` + ((p.conds || []).length ? `; alleen als ${condList(p.conds, "pos").join(" en ")}` : ""),
    info_booked: () => "Lighthouse meldt de boeking (mail van Cubilis), de robot leest ze en bewaart ze",
    info_pay_request: () => "Intern, geen bericht aan de gast: de robot maakt een betaalverzoek in Lighthouse en haalt de betaallink (Saferpay) uit de mail. De gast krijgt de betaalknop in de code-mail en de gast-app",
    info_salto_pin: () => "Alleen als de kamer betaald is. Salto is nog niet gekoppeld: voorbeeldcode (DEMO)",
    info_pms_sync: () => "De robot zet de pincode bovenaan de opmerking in Lighthouse en de kamer op KLAAR OM IN TE CHECKEN",
    info_arrival: () => "De gast-app toont de pincode; deuren openen via de app volgt zodra Salto gekoppeld is",
    info_departure: () => "Check-out; de code van de voordeur werkt nog tot het einde van de dag (bagage)",
  },
  en: {
    booked: p => `Test reservation ${p.booking} via ${p.source} (not in Lighthouse; for real the robot reads it from Lighthouse)`,
    created: () => "Test reservation created",
    skipped_off: () => "Skipped: turned off in the workflow for this flow and rate",
    skipped_cond: p => "Skipped: " + condList(p.conds, "fail").join("; "),
    skipped_nothing_open: () => "Skipped: nothing is open anymore",
    skipped_invoice: () => "Skipped: the guest pays by invoice afterwards (no online payment)",
    departure_invoice: () => "No pay button in the thank-you mail: the invoice follows afterwards",
    nothing_sent: () => "Nothing sent: no email address or mobile number with consent for this channel",
    no_phone_consent: () => "No WhatsApp or SMS: no mobile number with consent (that comes from the check-in form)",
    pay_ready: p => `Pay link ready for ${p.amount} (${p.what === "tax" ? "city tax" : "room and city tax"}). No message to the guest at this step (not for real either): the pay button is in the code mail (step 7), in the guest app and possibly in the thank-you mail. Mock: demo payment page instead of the payment request in Lighthouse`,
    pin_granted: p => `Code ${p.pin} granted by the Salto system for room ${p.room}, valid from ${fmt(p.start)} to ${fmt(p.end)}`,
    pin_demo: () => "DEMO: Salto is not connected yet (details next week); this is an example code that opens no door",
    pms_real: p => `For real: the robot puts 'Deur Pin code: ${(p.pins || []).map(x => `kamer ${x.room}: ${x.pin}`).join(", ")}' at the top of the remark in Lighthouse and sets the room to READY FOR CHECK-IN`,
    pms_mock: () => "Mock: nothing written in Lighthouse",
    arrival_in: () => "The guest arrives and gets in with the PIN code (or the button in the guest app, once Salto is connected)",
    arrival_no_form: () => "Note: the guest did not fill in the check-in form; the guest app only shows the PIN code after the form (the code mail did have it)",
    departure_co: p => `Check-out until ${p.until}; the room door works until ${p.room_until}, the front door until ${p.door_until} (luggage)`,
    departure_cleanup: () => "For real, the robot removes the code at Salto after the stay",
    departure_open: p => `${p.amount} is still open: the thank-you mail gets a pay button`,
    paid: p => `Payment received: ${p.amount} (${p.via === "page" ? "demo payment page, by the guest" : `button on the test page, ${p.user}`}; simulated, no real payment)`,
    msg_off: () => "Turned off in the workflow for this flow and rate",
    msg_via: p => `Via ${(p.channels || []).map(c => chName(c, "en")).join(" and ")}` + ((p.conds || []).length ? `; only if ${condList(p.conds, "pos").join(" and ")}` : ""),
    info_booked: () => "Lighthouse reports the booking (Cubilis mail), the robot reads and stores it",
    info_pay_request: () => "Internal, no message to the guest: the robot creates a payment request in Lighthouse and takes the pay link (Saferpay) from the mail. The guest gets the pay button in the code mail and the guest app",
    info_salto_pin: () => "Only if the room is paid. Salto is not connected yet: example code (DEMO)",
    info_pms_sync: () => "The robot puts the PIN code at the top of the remark in Lighthouse and sets the room to READY FOR CHECK-IN",
    info_arrival: () => "The guest app shows the PIN code; opening doors via the app follows once Salto is connected",
    info_departure: () => "Check-out; the front door code keeps working until the end of the day (luggage)",
  },
};
const ER = {
  nl: {
    not_prd: "De testpagina bestaat niet in PRD", bad_source: "Kies website, Booking.com of Expedia", no_name: "Geef een naam in",
    bad_date: "Ongeldige datum", dep_before_arr: "Vertrek moet na aankomst liggen", bad_email: "Ongeldig e-mailadres",
    bad_phone: "Ongeldig gsm-nummer (met landcode, bv. +32...)", need_contact: "Geef minstens een e-mailadres of gsm-nummer in",
    not_found: "Testreservatie niet gevonden", only_mock: "Alleen testreservaties", all_done: "Alle stappen zijn al uitgevoerd",
    next_first: p => `Eerst de volgende stap: ${stepTitle(p.step)}`, busy: "Deze stap wordt net uitgevoerd (door de robot of een andere gebruiker). Even geduld.",
    nothing_open: "Er staat niets meer open",
    unpaid_code: "de kamer is nog niet betaald: geen pincode en geen code-mail. Laat de gast betalen via de betaalknop, of klik op Betaling simuleren.",
    unpaid_pin: "de kamer is nog niet betaald: Salto maakt pas een code als de kamer betaald is (de toeristenbelasting mag openstaan). Laat de gast betalen via de betaalknop, of klik op Betaling simuleren.",
    send_failed: p => `versturen mislukt (${p.detail})`,
  },
  en: {
    not_prd: "The test page does not exist in PRD", bad_source: "Choose website, Booking.com or Expedia", no_name: "Enter a name",
    bad_date: "Invalid date", dep_before_arr: "Departure must be after arrival", bad_email: "Invalid email address",
    bad_phone: "Invalid mobile number (with country code, e.g. +32...)", need_contact: "Enter at least an email address or a mobile number",
    not_found: "Test reservation not found", only_mock: "Test reservations only", all_done: "All steps are already done",
    next_first: p => `First the next step: ${stepTitle(p.step)}`, busy: "This step is running right now (by the robot or another user). Please wait.",
    nothing_open: "Nothing is open anymore",
    unpaid_code: "the room is not paid yet: no PIN code and no code mail. Let the guest pay with the pay button, or click Simulate payment.",
    unpaid_pin: "the room is not paid yet: Salto only creates a code once the room is paid (the city tax may stay open). Let the guest pay with the pay button, or click Simulate payment.",
    send_failed: p => `sending failed (${p.detail})`,
  },
};

const SOURCE_LABEL = { website: "Website", booking: "Booking.com", expedia: "Expedia" };
const CH = { email: "Mail", whatsapp: "WhatsApp", sms: "Sms", salto: "Salto", form: "Formulier" };
const BACK = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>';
let hotel = "", opts = null, items = [], busy = "", errs = {}, loadedOnce = false, timer = null;

const L = () => { try { return localStorage.getItem("lang") === "en" ? "en" : "nl"; } catch (e) { return "nl"; } };
const tt = (k, ...a) => { const v = DT[L()][k] ?? DT.nl[k]; return typeof v === "function" ? v(...a) : v; };
const locale = () => L() === "en" ? "en-GB" : "nl-BE";
const fmt = iso => iso ? new Date(iso).toLocaleString(locale(), { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Brussels" }) : "";
const fday = iso => iso ? new Date(iso + "T12:00:00").toLocaleDateString(locale(), { weekday: "short", day: "numeric", month: "short", year: "numeric" }) : "";
const stepTitle = k => STEP_T[L()][k] || STEP_T.nl[k] || k;
// Gebeurtenis van de server: {k, p} (oudere testreservaties: gewone tekst)
const ev = e => { if (!e) return ""; if (typeof e === "string") return e; const f = EV[L()][e.k] || EV.nl[e.k]; return f ? f(e.p || {}) : e.k; };
const er = e => { const v = e && e.code && (ER[L()][e.code] ?? ER.nl[e.code]); return v ? (typeof v === "function" ? v(e.p || {}) : v) : (e && (e.message || e.text)) || ""; };
const cap = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const who = by => by === "robot" ? tt("by_robot") : tt("by_user", by || "?");
const currentId = () => location.hash.startsWith("#mock-") ? location.hash.slice(1) : "";

function applyTexts() {
  document.querySelectorAll("[data-dt]").forEach(e => { e.textContent = tt(e.dataset.dt); });
  document.querySelectorAll("[data-dh]").forEach(e => { e.innerHTML = tt(e.dataset.dh); });
  document.querySelectorAll("[data-dp]").forEach(e => { e.placeholder = tt(e.dataset.dp); });
}
// Taalkeuze van de monitor (NL/EN onderaan het menu): ook deze pagina opnieuw tonen
document.addEventListener("click", e => { if (e.target.closest("[data-lang]")) setTimeout(() => { applyTexts(); if (opts) render(); }, 0); });
window.addEventListener("hashchange", () => { if (opts) { render(); window.scrollTo(0, 0); } });
applyTexts();

window.demoLoad = h => {
  hotel = h; const first = !loadedOnce; loadedOnce = true; applyTexts(); load(first);
  // De robot voert stappen zelf uit (elke 2 minuten): de pagina volgt dat vanzelf
  if (!timer) timer = setInterval(() => { if (!busy && document.visibilityState === "visible") load(); }, 30000);
};

async function api(method, action, body) {
  const url = `/api/monitor/${encodeURIComponent(hotel)}/demo` + (action ? `?action=${action}` : "");
  const res = await fetch(url, { method, headers: { "content-type": "application/json", "X-Monitor": "1" },
    body: body ? JSON.stringify(body) : undefined, credentials: "same-origin" });
  if (res.status === 401) { location.href = "/.auth/login/aad?post_login_redirect_uri=/monitor/demo.html"; throw new Error("login"); }
  let data = {};
  try { data = await res.json(); } catch (e) { /* leeg */ }
  if (!res.ok) { const err = new Error(data.error || `Fout ${res.status}`); err.code = data.code; err.p = data.p; throw err; }
  return data;
}

async function load(first) {
  let data;
  try { data = await api("GET"); } catch (e) {
    if (!first) return;  // vanzelf vernieuwen mislukt: de vorige toestand blijft staan
    $("#unavail").hidden = false; if (e.message !== "not_found") $("#unavail").textContent = er(e);
    $("#listview").hidden = true; return;
  }
  opts = data.options; items = data.items;
  if (first || !$("#sources").children.length) fillForm();
  render();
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
    body.nfr = f.has("nfr");
    $("#newerr").hidden = true; $("#newbtn").disabled = true; $("#newbtn").innerHTML = `<span class="sp"></span> ${esc(tt("busy"))}`;
    try {
      const v = await api("POST", "create", body);
      items.unshift(v);
      location.hash = v.id;  // naar het detail
    } catch (err) { $("#newerr").textContent = er(err); $("#newerr").hidden = false; }
    $("#newbtn").disabled = false; $("#newbtn").textContent = tt("create");
  };
}

function render() {
  const id = currentId();
  $("#listview").hidden = !!id; $("#detail").hidden = !id;
  $("#delall").style.display = !id && items.length ? "" : "none";
  if (id) return renderDetail(id);
  $("#delall").onclick = async () => {
    if (!confirmInline($("#delall"), tt("del_all_q", items.length))) return;
    try {
      const res = await api("POST", "delete_all");
      items = []; render();
      $("#delall-msg").textContent = tt("del_all_ok", res.deleted);
    } catch (e) { $("#delall-msg").textContent = er(e); }
    $("#delall-msg").hidden = false;
  };
  $("#list").innerHTML = items.length ? `<div class="tbox d-only"><table><thead><tr>
      <th>${esc(tt("col_stay"))}</th><th>${esc(tt("col_res"))}</th><th>${esc(tt("col_guest"))}</th><th>${esc(tt("col_room"))}</th>
      <th>${esc(tt("col_channel"))}</th><th>${esc(tt("col_next"))}</th><th></th></tr></thead>
      <tbody>${items.map(row).join("")}</tbody></table></div>
      <div class="m-only" style="display:flex;flex-direction:column;gap:12px">${items.map(mcard).join("")}</div>`
    : `<div class="muted">${esc(tt("none"))}</div>`;
  // Hele rij klikbaar (zoals de reservatielijst), behalve het vuilbakje
  $("#list").querySelectorAll("[data-mock]").forEach(el => el.onclick = e => {
    if (e.target.closest("[data-rowdel]")) return;
    e.preventDefault(); location.hash = el.dataset.mock;
  });
  $("#list").querySelectorAll("[data-rowdel]").forEach(b => b.onclick = async e => {
    e.preventDefault(); e.stopPropagation();
    const v = items.find(x => x.id === b.dataset.rowdel);
    const q = tt("del_row_q", `${v.first_name} ${v.last_name}`.trim(), v.booking_number);
    const ok = typeof ask === "function" ? await ask(q, { ok: tt("del"), danger: true }) : confirmInline(b, q);  // ask: dialoog van de monitor (admin.js)
    if (!ok) return;
    try { await api("POST", "delete", { id: v.id }); items = items.filter(x => x.id !== v.id); render(); }
    catch (err) { $("#delall-msg").textContent = er(err); $("#delall-msg").hidden = false; }
  });
}

const CHEV = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>';
const TRASH = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M5 7l1 12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2l1-12M9 7V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v3"/></svg>';
const nightsOf = v => Math.round((new Date(v.departure) - new Date(v.arrival)) / 864e5);
function nextLine(v) {
  const nxt = v.steps.find(s => s.key === v.next);
  if (!v.next) return `<span class="tag t-on">${esc(tt("all_done"))}</span>`;
  const blocked = v.blocked && v.blocked.step === v.next;
  return `<div class="small"><b>${esc(stepTitle(v.next))}</b></div>` + (blocked
    ? `<div class="small" style="color:#8B2E2E">${esc(cap(er(v.blocked).split(":")[0]))}</div>`
    : `<div class="small muted">${esc(tt("planned", fmt(nxt && nxt.planned)))}</div>`);
}
function mcard(v) {
  return `<a href="#${esc(v.id)}" class="mcard" data-mock="${esc(v.id)}" style="text-decoration:none;color:#2B2F38">
    <div class="mrow"><b style="font-size:16px">${esc(`${v.first_name} ${v.last_name}`.trim())} <span class="tag t-test">TEST</span></b>
      <span class="row" style="gap:6px"><button type="button" class="rowdel" data-rowdel="${esc(v.id)}" aria-label="${esc(tt("del"))}">${TRASH}</button>${CHEV}</span></div>
    <div class="small muted">${esc(`${fday(v.arrival)} ${tt("until")} ${fday(v.departure)} · ${tt("room_x", v.rooms.join(", "))}`)}</div>
    <div class="small muted">${esc(["#" + v.booking_number, v.source].join(" · "))}</div>${nextLine(v)}</a>`;
}

function row(v) {
  return `<tr data-mock="${esc(v.id)}">
    <td class="mono"><b>${esc(fday(v.arrival))}</b><div class="small muted">${esc(tt("until_n", fday(v.departure), nightsOf(v)))}</div></td>
    <td><b>#${esc(v.booking_number)}</b><div class="small muted">${esc(tt("made_at", fmt(v.created_at)))}</div></td>
    <td><a class="nm" href="#${esc(v.id)}">${esc(`${v.first_name} ${v.last_name}`.trim())}</a><div class="row" style="gap:4px;margin-top:4px"><span class="tag t-test">TEST</span>${v.invoice_later ? `<span class="tag t-st">${esc(tt("pay_inv_short"))}</span>` : ""}</div></td>
    <td><b>${esc(tt("room_l"))} ${esc(v.rooms.join(", "))}</b> <span class="small muted">${esc(tt("pers", v.persons))}</span></td>
    <td>${esc(v.source)}<div class="small muted">${esc(tt("flow", SOURCE_LABEL[v.flow] || v.flow))}</div></td>
    <td>${nextLine(v)}</td>
    <td style="white-space:nowrap;text-align:right"><button type="button" class="rowdel" data-rowdel="${esc(v.id)}" title="${esc(tt("del"))}" aria-label="${esc(tt("del"))}">${TRASH}</button>
      <a class="btn3" href="#${esc(v.id)}" aria-label="${esc(tt("open_btn"))}">${CHEV}</a></td></tr>`;
}

function renderDetail(id) {
  const v = items.find(x => x.id === id);
  $("#detail").innerHTML = `<a class="btn3" href="#" id="d-back" style="padding:0;align-self:flex-start">${BACK}${esc(tt("back"))}</a>`
    + (v ? card(v) : `<div class="err-box">${esc(tt("not_found_list"))}</div>`);
  $("#d-back").onclick = e => { e.preventDefault(); toList(); };
  if (!v) return;
  const d = $("#detail");
  d.querySelectorAll("[data-run]").forEach(b => b.onclick = () => act(b.dataset.id, "step", { step: b.dataset.run }));
  d.querySelectorAll("[data-pay]").forEach(b => b.onclick = () => act(b.dataset.pay, "pay"));
  d.querySelectorAll("[data-restart]").forEach(b => b.onclick = () => { if (confirmInline(b, tt("restart_q"))) act(b.dataset.restart, "restart"); });
  d.querySelectorAll("[data-del]").forEach(b => b.onclick = () => { if (confirmInline(b, tt("del_q"))) act(b.dataset.del, "delete"); });
  d.querySelectorAll("[data-refresh]").forEach(b => b.onclick = () => load());
}

function toList() { history.pushState(null, "", location.pathname + location.search); render(); window.scrollTo(0, 0); }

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
    busy = "";
    if (action === "delete") { items = items.filter(x => x.id !== id); toList(); return; }
    if (action === "restart") { items = items.filter(x => x.id !== id); items.unshift(v); location.hash = v.id; return; }
    items = items.map(x => x.id === id ? v : x);
  } catch (e) {
    errs[id] = cap(er(e));
    if (action === "step") { try { items = (await api("GET")).items; } catch (x) { /* laten */ } }
  }
  busy = ""; render();
}

function msgLine(m) {
  const st = m.ok ? (m.status && m.status !== "sent" ? m.status : tt("sent")) : tt("failed");
  return `<div class="${m.ok ? "ok" : "err"}">${m.type === "reply_info" ? esc(tt("reply_info")) + ": " : ""}${esc(CH[m.channel] || m.channel)}${m.room ? " (" + esc(tt("room_x", m.room)) + ")" : ""} ${esc(tt("to"))} ${esc(m.to)}: ${esc(st)}${m.error && !m.ok ? " (" + esc(m.error.length > 220 ? m.error.slice(0, 220) + "..." : m.error) + ")" : ""}</div>`;
}

function step(v, s, i) {
  const running = busy === v.id + ":step" && s.state === "next";
  const label = { done: "✓", skipped: "–", next: String(i + 1), waiting: String(i + 1) }[s.state];
  let when;
  if (s.state === "done" || s.state === "skipped") {
    const real = !s.real_at ? "" : s.key === "booked" ? tt("real_created", fmt(s.real_at), s.by || "?")
      : s.by === "robot" ? tt("real_by_robot", fmt(s.real_at)) : tt("real_by_user", fmt(s.real_at), s.by || "?");
    when = `<div class="w">${esc(tt(s.state === "skipped" ? "sim_skip" : "sim_done", fmt(s.at)))}</div>`
      + (real ? `<div class="w real">${esc(real)}</div>` : "");
  } else {
    when = `<div class="w">${esc(tt("planned", fmt(s.planned)))}${s.state === "next" ? " · " + esc(tt(v.robot_due ? "robot_soon" : "robot_will")) : ""}</div>`;
  }
  const blocked = s.state === "next" && v.blocked && v.blocked.step === s.key
    ? `<div class="err-box small" style="margin-top:6px">${esc(tt("blocked", er(v.blocked), fmt(v.blocked.at), who(v.blocked.by)))}</div>` : "";
  const events = (s.events || []).map(e => `<div>${esc(ev(e))}</div>`).join("");
  const msgs = (s.messages || []).filter(m => m.channel !== "salto").map(msgLine).join("");
  const jumpTo = v.sim_now && new Date(v.sim_now) > new Date(s.planned) ? v.sim_now : s.planned;
  return `<li class="${s.state}"><span class="dot">${label}</span>
    <div class="t">${esc(stepTitle(s.key))}</div>${when}
    ${s.state === "next" || s.state === "waiting" ? `<div class="info">${esc(ev(s.info))}</div>` : ""}
    ${blocked}
    ${events || msgs ? `<div class="ev">${events}${msgs}</div>` : ""}
    ${s.state === "next" ? `<div class="run"><button class="btn" data-run="${esc(s.key)}" data-id="${esc(v.id)}" ${busy ? "disabled" : ""}>${running ? `<span class="sp"></span> ${esc(tt("busy"))}` : esc(tt("run"))}</button>
      <span class="small muted">${esc(tt("jump", fmt(jumpTo)))}</span></div>` : ""}
  </li>`;
}

function card(v) {
  const guest = (v.guest || []).map(g => `<div class="small">${esc(fmt(g.at))}: ${esc(g.k ? ev(g) : g.text)}</div>`).join("");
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
      <div><ol class="tl2">${v.steps.map((s, i) => step(v, s, i)).join("")}</ol>
        <div class="small muted">${esc(tt("auto"))}</div></div>
      <div class="gact">
        <div class="box"><h3>${esc(tt("app_h"))}</h3>
          <div class="small ${v.form_completed ? "" : "muted"}">${esc(v.form_completed ? tt("form_done", fmt(v.form_completed)) : tt("form_not"))}</div>
          <a class="btn2" style="margin-top:8px" href="${esc(v.app_link)}" target="_blank" rel="noopener">${esc(tt("app_open"))}</a>
          <div class="small muted" style="margin-top:6px">${esc(tt("app_hint"))}</div>
          <button class="btn3 small" data-refresh="1" style="padding:0;margin-top:6px">${esc(tt("refresh"))}</button></div>
        <div class="box"><h3>${esc(tt("pay_h"))}</h3>
          ${v.invoice_later ? `<div class="small">${esc(tt("total", v.total))} ${esc(tt("invoice"))}</div>` : `<div class="small">${esc(tt("total", v.total))} ${v.paid ? esc(tt("paid_all")) : `${tt("open", esc(v.open_amount))} ${esc(tt(v.room_paid ? "tax" : "room_unpaid"))}`}</div>`}
          ${v.paid || v.invoice_later ? "" : `<button class="btn2" style="margin-top:8px" data-pay="${esc(v.id)}" ${dis}>${esc(tt("pay_sim"))}</button>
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
