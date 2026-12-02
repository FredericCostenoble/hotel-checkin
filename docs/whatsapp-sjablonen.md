# WhatsApp-sjablonen (Twilio Content Templates, goed te keuren door Meta)

Berichten die het hotel als eerste stuurt, moeten een goedgekeurd sjabloon gebruiken, categorie **Utility**.

## Beheer in de monitor (instellingen, WhatsApp)

De teksten worden gewijzigd en ingediend in de monitor, niet meer met de hand in de Content Template Builder
(`processes/whatsapp_templates.py`, bouwblok `messaging/content_templates.py`):

- Standaardteksten per hotel: `config/whatsapp/<hotel_id>.toml`. Wat in de monitor gewijzigd wordt, staat in de
  database (document `whatsapp_templates`), per omgeving apart.
- Indienen maakt een nieuw sjabloon bij Twilio (naam `<hotel>_<omgeving>_<bericht>_<taal>_v<n>`) en dient het in bij
  Meta. Een ingediend sjabloon kan niet meer gewijzigd worden: elke nieuwe tekst is een nieuwe versie.
- Tot Meta een nieuwe versie goedkeurt, blijft de vorige goedgekeurde versie verstuurd worden. Zonder goedgekeurde
  versie: de SID uit `[whatsapp] template_<bericht>_<taal>` in de instellingen, anders Engels, anders per sms.
- Wacht er al een versie op Meta, dan kan toch een nieuwe ingediend worden: die vervangt de wachtende (die wordt bij
  Twilio verwijderd).
- De status wordt alleen gevraagd voor versies die nog wachten: elke 15 minuten (timer oversight) en bij het openen
  van het tabblad (hoogstens een keer per minuut). Goedgekeurd of afgekeurd wordt niet meer opgevraagd.
- Het icoontje naast de naam opent de Content Template Builder in Twilio (zoeken op de naam).
- Knoptekst hoogstens 20 tekens (Twilio), voettekst hoogstens 60, titel hoogstens 60.
- Titel (vet bovenaan): Twilio-type whatsapp/card. Niet bij de lijsten: daar staat de pdf bovenaan en dat kan niet samen.

Welke gegevens in welke plaats staan: `WHATSAPP_VARIABLES` in `processes/send_messages.py` (gasten) en
`_send_phone` in `processes/daily_lists.py` (personeel).

Regels van Meta: een sjabloon begint en eindigt niet met een variabele, een variabele bevat geen nieuwe regel, en er
moet genoeg vaste tekst zijn voor het aantal variabelen. Knoptekst hoogstens 25 tekens.

## Toestemming

WhatsApp en sms gaan alleen naar gsm-nummers die de gast zelf in het check-in-formulier invulde (zin onder het
gsm-veld: met het nummer kan het hotel hem contacteren en ook via WhatsApp of sms berichten sturen). Een nummer dat
alleen van Booking.com of Expedia komt, krijgt nooit WhatsApp of sms (`Guest.phone_consent`,
`send_messages.recipients`). Daardoor gaan in de praktijk alleen de code-mail en de kamerwissel ook per WhatsApp:
de herinnering gaat alleen naar wie het formulier nog niet invulde.

## Knop naar het check-in-formulier

De knop heeft een vast begin en een variabel einde: `https://checkin.hotellucca.be/?r={{n}}`. De variabele is het
token met de taal (`abc123&lang=nl`, `templates.checkin_suffix`). Het formulier toont ook de betaalknop zodra
Lighthouse een betaallink maakte en er iets openstaat (`checkin/service.py`, `pay_info`).

TST heeft een ander formulieradres (`CHECKIN_FORM_URL`) en een andere Function App: in TST eigen sjablonen (alleen NL
volstaat), met het TST-adres als vast begin.

## TST gebruikt de sjablonen van PRD

In TST wordt niets ingediend. TST vraagt bij Twilio (zelfde account) de nieuwste goedgekeurde versie van elk
`<hotel>_prd_...`-sjabloon op (elke 15 minuten en bij het openen van het tabblad) en verstuurt die. Het tabblad
WhatsApp is er alleen-lezen. De knop van een PRD-sjabloon opent het PRD-formulier: in TST zet het systeem `&env=tst`
achter de link, en het formulier stuurt de gast dan door naar hetzelfde adres met `-tst` achter het eerste deel
(checkin.hotellucca.be naar checkin-tst.hotellucca.be; web/checkin/app.js).

## Gasten

De teksten staan in `config/whatsapp/<hotel_id>.toml` en worden gewijzigd in de monitor. Plaatsen:
confirmation en reminder {{1}} voornaam, {{2}} formulierlink vanaf het token (knop); access_code {{1}} kamer,
{{2}} pincode, {{3}} formulierlink vanaf het token (knop); room_change {{1}} kamer, {{2}} formulierlink vanaf het
token (knop).

De pincode in WhatsApp: Meta keurt zo'n sjabloon eerst automatisch af ("Category mismatch", moet Verificatie zijn,
21/11/2026). Na bezwaar in WhatsApp Manager werd het testsjabloon lucca_test_access_nl_v1 met de pincode wel
goedgekeurd (25/11/2026). Daarom staat de pincode alleen in access_code, met het woord "code" (niet "PIN": "PIN code"
werd in FR, EN en DE afgewezen). Werkwijze: indienen in de monitor, bij een afwijzing per taal bezwaar aantekenen
in WhatsApp Manager. Tot de nieuwe versie goedgekeurd is, blijft de vorige (zonder pincode, met de knop) in gebruik.

Nieuwe plaatsen komen altijd achteraan. Elke versie bewaart welke plaatsen ze heeft (bij TST: het aantal plaatsen
van het PRD-sjabloon bij Twilio), zodat een oudere goedgekeurde versie juist ingevuld wordt.
De sms (terugval) bevat de pincode wel.

Niet als sjabloon: de bedankmail na vertrek (alleen per mail) en het automatische antwoord op een bericht van de gast
(vrije tekst mag binnen 24 uur na zijn bericht, texts/<taal>.toml `[incoming]`).

## Personeel (alleen en, zoals de lijsten zelf)

Type **Media**: de pdf als document bovenaan. Media-URL: `https://<function app>/api/lists/{{3}}` (de pdf, met
handtekening, 24 uur geldig; `processes/daily_lists.py`, `pdf_path`). Meta haalt bij het goedkeuren het voorbeeld op:
dat is een echte lege lijst (`sample_pdf_path`, zonder gastgegevens). In TST het adres van de TST-Function App.

| Sjabloon | Tekst |
|---|---|
| breakfast_list | Breakfast list for {{1}}: {{2}}. Open the PDF for the full list to print. |
| cleaning_list | Cleaning list for {{1}}: {{2}}. Open the PDF for the full list with the remarks. |

{{1}} de dag ("Friday 13/11/2026"), {{2}} kort wat erop staat ("12 persons in 6 rooms, 1 to check" of
"3 leave, 5 stay, 2 check in").

## Antwoorden op het nummer

**Verplicht, op TWEE plaatsen in de Twilio Console** (HTTP POST, adres = `[twilio] webhook` in het hotelbestand,
voor Lucca `https://monitor.hotellucca.be/api/twilio/incoming?h=lucca`):

1. Phone Numbers, het nummer, Messaging, "A message comes in" (sms).
2. WhatsApp senders, het nummer, Configuration details, "Webhook URL for incoming messages" (WhatsApp).
   Dit is een aparte instelling: de WhatsApp-afzender neemt die van het nummer niet over. Ontbrak bij Lucca tot
   02/12/2026: WhatsApp-berichten van gasten kwamen wel bij Twilio binnen, maar nooit bij ons.

Het nummer mag niet in een Messaging Service zitten (anders gaat het bericht naar de service in plaats van naar het
adres). De bewaking (`processes/oversight.py`, `webhook_problems`) kijkt in PRD om de 6 uur beide na en toont anders
een rode balk in de monitor en stuurt een waarschuwingsmail. Het bericht gaat per mail naar `[twilio] doorsturen`,
de afzender krijgt één keer per 12 uur een automatisch antwoord: zijn bericht is doorgestuurd, een collega antwoordt
persoonlijk vanaf `[twilio] contact_whatsapp` (met wa.me-link), waar hij het gesprek verder zet
(`processes/incoming.py`, per WhatsApp het sjabloon `incoming_reply` met de knop "Chat met de receptie", anders texts `[incoming] antwoord`). Alleen de gsm van het hotel zelf krijgt geen automatisch antwoord; andere nummers van het personeel wel.

Het bericht gaat eerst per WhatsApp naar de gsm van het hotel (`[twilio] doorsturen_whatsapp`), met het sjabloon
`incoming_forward` (Engels, voor het personeel): "New SMS/WhatsApp from <naam, kamer, data (nummer)> on the automatic
number: <tekst>", met de knop "Reply to guest" naar `.../chat.html?n={{4}}` (nummer van de gast en een begroeting in zijn
taal). Een sjabloon is nodig: het hotel schreef de robot niet zelf aan, dus er is geen open 24-uursvenster. Kost per
doorgestuurd bericht ongeveer $0.022 (Meta utility + Twilio). Spam (PR 3) wordt niet doorgestuurd. Het nummer van het
hotel geldt als personeel: antwoordt het op de robot, dan geen automatisch antwoord en geen lus.
Zonder goedgekeurd sjabloon, of als Twilio het meteen weigert: per mail zoals hieronder.

De mail heeft een groene knop "Antwoorden via WhatsApp": op de gsm van het hotel opent die WhatsApp (de Business-app)
naar het nummer van de gast, met een begroeting in zijn taal (`[incoming] personeel_begin`) die het personeel nog
aanpast. Zo loopt het gesprek verder op het hotelnummer.

## Apart bericht: antwoorden via het hotel (reply_info)

Eén keer per reservatie en gsm-nummer, meteen na het eerste automatische bericht op dat nummer, een apart bericht:
dit nummer verstuurt alleen automatische berichten, antwoorden gaan naar het team, dat persoonlijk antwoordt vanaf
`[twilio] contact_whatsapp` (`send_messages.send_reply_info`). De andere sjablonen blijven ongewijzigd.

- Via hetzelfde kanaal als dat eerste bericht: WhatsApp-sjabloon `reply_info` (tekst in
  `config/whatsapp/<hotel_id>.toml`) met de knop "Chat with reception", of een aparte sms (texts `[incoming] info_sms`).
- Meta weigert wa.me in een knop ("Direct links to WhatsApp aren't allowed for buttons", 02/12/2026). De knop wijst
  daarom naar `https://<formulierdomein>/chat.html?n=<nummer>&t=...` (web/checkin/chat.html), die meteen WhatsApp opent.
  In sms en vrije tekst blijft de gewone wa.me-link.
- Knop en link openen meteen een WhatsApp-gesprek met het hotel: `.../chat.html?n=<contact_whatsapp>&t={{1}}`, met
  {{1}} de begintekst met naam en reservatienummer (texts `[incoming] gast_begin`, url-gecodeerd), zodat het
  personeel weet wie schrijft. Ook het automatische antwoord heeft die link.
- In het berichtenlog van de reservatie als type `reply_info`, kanaal whatsapp of sms (monitor: "Info: antwoorden via
  WhatsApp van het hotel"). Eens gelukt op een nummer: nooit meer. Hoogstens 2 pogingen per nummer (bv. WhatsApp
  mislukt later, dan nog eens per sms met de terugval-sms).
- Zonder goedgekeurd sjabloon `reply_info` gaat er per WhatsApp nog niets: dan bij het volgende bericht.
- Kost per gast: een extra utility-sjabloon (Meta ongeveer $0.017 + Twilio $0.005) of een extra sms.

## Oproepen op het nummer

"A call comes in" = `https://<function app>/api/twilio/voice?h=lucca` (POST): overdag naar `[hotel] telefoon`,
van `[doorschakelen] avond_van` tot `avond_tot` naar `[nood] nummer` (`processes/call_forward.py`).
"Primary handler fails" = de TwiML Bin "Forward to hotel" (vast naar de gsm van het hotel), als vangnet.
