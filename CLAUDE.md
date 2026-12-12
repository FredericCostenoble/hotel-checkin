# Afspraken voor deze repo

- Kleine, losse bouwblokken: elk blok doet één ding en praat met één systeem.
  Processen (`src/hotel_checkin/processes/`) combineren de blokken en bevatten geen
  technische details van Lighthouse, Salto of Twilio.
- Multi-hotel: elke reservatie, elk bericht en elke instelling hoort bij een `hotel_id`.
  Nooit iets hotel-specifieks hardcoderen; het hoort in `config/hotels/<hotel_id>.toml`.
- Omgevingen TST en PRD. Buiten PRD mag geen bericht naar een echte gast (zie `core/safety.py`).
  Uitzondering: de testpagina (monitor, demo.html, `processes/demo.py`, alleen buiten PRD) met mock-reservaties
  (id `mock-...`, eigen tabel MockReservations, nooit in Lighthouse, niet zichtbaar voor de robot): hun berichten gaan
  naar het ingegeven adres en nummer (`safety.direct_delivery`).
- Trigger is altijd Lighthouse (nieuwe of gewijzigde reservatie).
- De workflow (welke stappen wanneer, onder welke voorwaarden, via welke kanalen) is configuratie
  per hotel (`[[workflow]]` in `config/hotels/<hotel_id>.toml`, zie `core/workflow.py`).
  Bouwblokken nemen geen beslissingen; alleen processen lezen de workflow.
- Technische namen (paden, bronnen, variabelen, berichttypes) in het Engels; teksten voor gasten
  en gebruikers in hun eigen taal.
- Lighthouse: browserautomatisatie (Playwright) met een eigen robotgebruiker per hotel. Lighthouse verplicht MFA (sinds 11/12/2026): de robot vult de authenticator-code in uit Key Vault `<hotel>-lighthouse-totp-secret` (pms/lighthouse_browser.py).
  Alleen lezen, behalve in PRD: de pincode bovenaan de opmerking zetten en de kamers op KLAAR OM IN TE CHECKEN
  (processes/pms_sync.py), de overschrijving van Booking.com registreren (processes/booking_payout.py),
  betaalverzoeken maken, het label ONTBIJT zetten en een regel achteraan de interne memo zetten als de gast moeilijk
  ter been is, met het label NIET VERPLAATSEN als hij al op een lage verdieping ligt (processes/stairs_memo.py).
  Vanaf het eigen planbord (processes/planboard_mirror.py): labels zetten/weghalen en een kamer van een reservatie
  naar een andere kamer voor dezelfde periode (zoals verslepen + Opslaan op het planbord). Elke soort apart aan of uit
  in [naar_lighthouse] (core/pms_copy.py), met hoofdschakelaar alles. Naar de Channel Manager: [naar_channel_manager]. Bestaande tekst in Lighthouse nooit overschrijven, alleen aanvullen. Buiten PRD alleen schrijven op reservaties van een
  testgast ([test] guest_names, Lucca: Seppe Meersseman; core/safety.py, may_write_pms).
  Pagina's altijd volledig laten laden (folio/transacties laden asynchroon), en niet met vaste wachttijden
  maar door na te gaan of wat nodig is er staat. Nooit klikken op Bevestigen, Annuleren of Nieuwe reservering.
- Salto: rechtstreeks via KS Connect API. De code wordt daarna door het Lighthouse-blok
  in Lighthouse weggeschreven.
- Hosting op Azure, zo goedkoop mogelijk (klein hotel). Secrets alleen in Key Vault.
- Kern van de eigen Reservation Manager in Azure SQL Basic (db/, beslist 12/12/2026): planbord (rm/store.py) nu,
  later reservaties, gasten, folio's, facturen. Aanmelden met managed identity, geen wachtwoorden. Schema alleen via
  nieuwe versies in db/migrate.py (draait bij de uitrol). Logboeken/robotstatus/bewijs blijven in Table Storage.
- Code wordt nooit naar het bellende nummer gestuurd, alleen naar het nummer uit de reservatie.
- Claude commit en pusht zelf, zonder eerst te vragen (alleen in dit project).
- Documentatie en commentaar in het Nederlands, code-identifiers in het Engels.
  Geen lange liggende streepjes in teksten.
