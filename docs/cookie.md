# Inloggen met een sessiecookie (geavanceerd)

**De aanbevolen manier is inloggen met je gebruikersnaam en wachtwoord** voor het
Balans-dashboard: dan logt BEVCC zelf in, en opnieuw als de sessie verloopt (zie
[Installatie](../README.md#installatie)). Deze pagina is voor wie zijn wachtwoord liever
niet in Home Assistant zet. BEVCC gebruikt dan de cookie van een sessie waarin jij zelf
bent ingelogd, en logt nooit zelf in.

> **Behandel de cookie als je wachtwoord.** Met de cookie kan iedereen in je
> Balans-account. Vul hem alleen in BEVCC in je eigen Home Assistant in, en plak hem
> nergens anders (ook niet in een issue, forum of chat). Home Assistant bewaart hem in
> zijn eigen configuratie; deel geen back-up van Home Assistant met anderen.

## Stappen (Chrome, Edge of Firefox op een computer)

1. Log in op [dashboard.balansenergie.nl](https://dashboard.balansenergie.nl).
2. Open in hetzelfde tabblad
   `https://dashboard.balansenergie.nl/customer/current-prices/api/`.
   Je ziet nu tekst die begint met `{"prices":[...`. Krijg je een inlogpagina, log dan
   eerst opnieuw in.
3. Open de ontwikkelhulpmiddelen: **F12**, of op een Mac **Cmd + Option + I**.
4. Ga naar het tabblad **Netwerk** (*Network*) en vernieuw de pagina (**F5**).
5. Klik in de lijst op het verzoek **`api/`**.
6. Zoek bij **Headers** → **Verzoekheaders** (*Request Headers*) de regel **`Cookie`**.
   Klik er met de rechtermuisknop op en kies **Waarde kopiëren** (*Copy value*), of
   selecteer de hele waarde achter `Cookie:`.
7. Kies bij het instellen van BEVCC (Instellingen → Apparaten en diensten → Integratie
   toevoegen → BEVCC) voor **Sessiecookie (geavanceerd)** en plak de waarde in het veld
   **Balans-cookie**. BEVCC test de cookie meteen.
8. Sluit het tabblad, maar **log niet uit**: uitloggen maakt de sessie meestal
   ongeldig, en daarmee ook de cookie in Home Assistant.
9. Controleer na een minuut dat `binary_sensor.bevcc_afrr_importsessie` *aan* of *uit*
   is, en niet *niet beschikbaar*.

## Als de cookie verloopt

Hoe lang een sessie geldig blijft bepaalt Balans. Geeft de API 10 minuten lang geen
gegevens maar een inlogpagina, dan vraagt Home Assistant om opnieuw in te loggen (de
melding bij Instellingen). Kies dan voor gebruikersnaam en wachtwoord, dan heb je er
voortaan geen omkijken meer naar, of herhaal de stappen hierboven en plak de nieuwe
cookie. Een andere cookie kun je ook zelf invullen via BEVCC → ⋮ → *Opnieuw
configureren* → **Sessiecookie (geavanceerd)**.

Zolang de cookie niet werkt:

- ziet BEVCC geen aFRR-importsessies of dynamische import, en rekent het met de
  onbalansprijs *Afnemen* (tijdens een sessie te hoog, dus BEVCC pauzeert eerder en boost
  minder);
- boost BEVCC bij import alleen nog als **Boost bij** op *aFRR + dynamisch + onbalans* staat;
- blijft de pauze bij prijspieken gewoon werken op de live TenneT-prijs.

## Hoe vaak vraagt BEVCC gegevens op?

Eén keer per minuut. Dat is genoeg: Balans werkt de prijs van het lopende kwartier maar
één keer bij, een paar minuten na de start. Zet het interval niet lager; bij te veel
verzoeken antwoordt de API met een foutmelding (HTTP 429).
