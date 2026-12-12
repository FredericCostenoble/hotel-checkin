# Salto KS: van developer kit naar productie

Draaiboek voor de koppeling met Salto KS (KS Connect API) voor Hotel Lucca. De code staat klaar
(`access/salto.py` praat met Salto, `processes/grant_access.py` maakt de codes, `processes/guest_unlock.py`
opent op afstand). Wat nog ontbreekt, zijn de gegevens van Salto en de koppeling van de deuren.

## 1. Voor de onboarding (developer kit)

- IQ aan de stroom en met een netwerkkabel aan het internet. Goed verbonden: de led brandt paars.
- Naar Salto (Qiang Zheng) sturen: de activatiecode (ACT code) van de IQ en het device ID van elk slot
  (bij een slot met schild: MAC-adres op de RF-module achter het binnenschild; Torx-sleutel zit in de doos).
- Klaarleggen voor de sessie: de maintenance card en de construction card (en een tag).
- IQ en slot dicht bij elkaar zetten.
- Salto zet de firmware van de IQ op accept. Daarna een factory reset: resetknop ingedrukt houden en de stroom
  aan- en uitzetten, de knop 60 seconden ingedrukt houden na het aanzetten (witte led), dan opnieuw aan en uit.
- Eigen account op app-accept.saltoks.com (accept). De gewone Salto KS-app werkt alleen met productie; voor
  accept is er een aparte testapp (TestFlight / Android), daar onder "Change service" Accept kiezen.

## 2. Wat we van Salto krijgen en waar het komt

| Gegeven | Waar |
|---|---|
| client ID en client secret (accept) | Key Vault `lucca-salto-client-id`, `lucca-salto-client-secret` |
| systeemgebruiker (rol site_admin) en wachtwoord | Key Vault `lucca-salto-username`, `lucca-salto-password` |
| site id | `[salto] site_id` in `config/hotels/lucca.toml` of Key Vault `lucca-salto-site-id` |
| omgeving | `[salto] omgeving = "accept"` (standaard) |

In de codespace mag het ook met omgevingsvariabelen (`LUCCA_SALTO_CLIENT_ID`, `LUCCA_SALTO_CLIENT_SECRET`,
`LUCCA_SALTO_USERNAME`, `LUCCA_SALTO_PASSWORD`, `LUCCA_SALTO_SITE_ID`). Nooit in de repo.

## 3. Nakijken in accept

```
python -m hotel_checkin.processes.salto_acceptance lucca
```

Toont de omgeving en adressen, meldt aan, toont de sites (met het site id), de IQ's, de deuren (id, naam,
device id als Salto het meegeeft) en de rollen, en zegt of de deuren uit `[salto.rooms]` en `common_lock_ids`
bestaan. Daarna de deuren koppelen in `lucca.toml`:

```
[salto]
common_lock_ids = ["<id voordeur>"]

[salto.rooms]
"12" = "<id slot developer kit>"
```

Proefcode zoals de robot ze maakt (gebruiker, twee access groups met periode, pincode), voor een testgast van
vandaag tot morgen, daarna alles weer weg:

```
python -m hotel_checkin.processes.salto_acceptance lucca --proef 12
python -m hotel_checkin.processes.salto_acceptance lucca --proef 12 --houden      # code blijft om aan het slot te testen
python -m hotel_checkin.processes.salto_acceptance lucca --opruimen USER,GROUP,GROUP
python -m hotel_checkin.processes.salto_acceptance lucca --proef 12 --open --otp 123456   # ook op afstand openen
```

In accept vraagt op afstand openen een eenmalige code (OTP) van de IQ (Salto-document "How to enable the One
Time Password (OTP) functionality with ConnectAPI"). De naam van het veld staat in `[salto] otp_veld` (nu `otp`).

Het script weigert proefcodes als de omgeving productie is, tenzij met `--productie`. Het schrijft niets in
Lighthouse en stuurt geen berichten.

## 4. Testen met Salto (checklist sessie)

- [ ] Aanmelden lukt (stap 2 van het script).
- [ ] Deur(en) en gastenrol zichtbaar, `lucca.toml` ingevuld, script zegt "Alles in orde".
- [ ] Proefcode met `--houden`: pincode + pijltoets opent het slot binnen de periode.
- [ ] Eigen code van 4 cijfers (`pin_lengte = 4`, PUT .../pin/custom) wordt aanvaard.
- [ ] Kamerwissel (andere deur in dezelfde access group): code blijft werken.
- [ ] Op afstand openen (met OTP in accept).
- [ ] Opruimen: gebruiker en access groups weg.
- [ ] Daarna de TST-omgeving in Azure met de accept-gegevens laten draaien op een testreservatie (Seppe Meersseman).

## 5. Vragen voor Salto

1. Juiste API-adres voor accept: `clp-accept-user.my-clay.com` (Swagger) of `clp-accept-user.saltoks.com` (gids)?
   En het productieadres (identity `identity.eu.my-clay.com`)?
2. Eigen pincode van 4 cijfers: is Custom Pin (KS Pro) actief, en is de veldnaam in PUT .../pin/custom `pin`?
3. OTP bij op afstand openen: veldnaam in de body, en is OTP ook nodig met de IQ's van Lucca in productie?
4. Tellen verwijderde gebruikers nog mee voor het maximum van het abonnement (150)?
5. Openingslog van een deur lezen (Entries) om de kamer op INGECHECKT te zetten: welke rechten en welke oproep?
6. Hoe lang is een token geldig en is er een limiet op het aantal oproepen?

## 6. Naar productie

Andere omgeving, andere gegevens; de code blijft dezelfde:

- `[salto] omgeving = "productie"` (of Key Vault `lucca-salto-omgeving`) en, zolang Salto het adres niet
  bevestigd heeft, `api_url` invullen.
- Key Vault van PRD: client ID en secret van productie, systeemgebruiker van de site van het hotel, site id.
- Deuren van het hotel koppelen in `[salto.rooms]` en `common_lock_ids` (script zonder `--proef`).
- Eén proefcode met `--productie --proef <kamer>` op een vrije kamer, dan pas de robot laten maken.
