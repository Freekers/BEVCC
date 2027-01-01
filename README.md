# BEVCC: Balans Energie EVCC Companion

[![Openen in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Freekers&repository=BEVCC&category=integration)

Een Home Assistant-integratie die [EVCC](https://evcc.io) laat meebewegen met de
onbalansprijs en de aFRR-sessies van je thuisbatterij bij Balans Energie:

- **Pauze** bij een prijspiek: laadt de auto en is de prijs te hoog, dan zet BEVCC
  EVCC op *Uit*.
- **Boost** bij goedkope import: laadt het Balans-EMS je thuisbatterij goedkoop uit
  het net, dan zet BEVCC EVCC op *Snel*, zodat de auto meelaadt.
- **Boost bij export** (optioneel): verkoopt het EMS stroom uit je thuisbatterij voor een
  lage prijs, dan zet BEVCC EVCC op *Snel*, zodat je die stroom zelf gebruikt.
- **Prijsgrenzen vast of t.o.v. de EPEX-dag**: een vaste prijs per kWh, of een plek tussen
  de goedkoopste en de duurste day-aheadprijs (EPEX) van vandaag, bijvoorbeeld 'boost alleen
  zo goedkoop als in de goedkoopste kwartieren van vandaag'.
- **Laadstroom bij boost**: op vol vermogen, geregeld op de import of export (de auto neemt
  niet meer dan de goedkope stroom levert), of op een vaste laadstroom.
- **Terugzetten**: daarna krijgt EVCC de modus (en de maximale laadstroom) terug die er
  stond.

EVCC blijft de baas over je laadpunt en de vermogensbegrenzing. BEVCC wisselt alleen de
modus, en alleen om prijsredenen; met *Laadstroom bij boost* ook de maximale laadstroom,
alleen tijdens een boost.

> [!IMPORTANT]
> **BEVCC houdt geen rekening met een vertrektijd of een gewenste laadtoestand (SoC) van
> je auto.** Een pauze bij een prijspiek gaat ook door als er in EVCC een laadplan loopt;
> de auto kan dan op het geplande moment minder vol zijn dan je wilde. Moet je er
> absoluut zeker van zijn dat je auto op een bepaald moment een bepaalde laadtoestand
> heeft, dan is BEVCC misschien niets voor jou. Wil je dat maar af en toe, zet dan
> `switch.bevcc_actief` zolang uit.

> [!NOTE]
> **Gebruik je nog versie 1 (het YAML-package)?** Volg dan
> [Overstappen van versie 1](#overstappen-van-versie-1-yaml-package). Installeer de
> integratie niet naast het package.

## Inhoud

- [Wat BEVCC doet](#wat-bevcc-doet)
- [Hoe BEVCC de prijs bepaalt](#hoe-bevcc-de-prijs-bepaalt)
- [Prijsgrenzen: vast of t.o.v. de EPEX-dag](#prijsgrenzen-vast-of-tov-de-epex-dag)
- [Laadstroom bij boost](#laadstroom-bij-boost)
- [Vereisten](#vereisten)
- [Installatie](#installatie)
- [Overstappen van versie 1 (YAML-package)](#overstappen-van-versie-1-yaml-package)
- [Instellingen](#instellingen)
- [Updaten](#updaten)
- [Ontwerpkeuzes](#ontwerpkeuzes)
- [Entiteiten](#entiteiten)
- [Probleemoplossing](#probleemoplossing)
- [Bekende beperkingen](#bekende-beperkingen)
- [Ontwikkelen en testen](#ontwikkelen-en-testen)
- [Dankwoord](#dankwoord)
- [Licentie](#licentie)
- [Disclaimer](#disclaimer)

## Wat BEVCC doet

| Situatie | Voorwaarden | EVCC-modus | Daarna |
|---|---|---|---|
| **Pauze** | auto laadt, all-in afnameprijs boven de **pauzegrens** (standaard € 0,35/kWh) | Smart of Snel → **Uit** | terug naar Smart of Snel als de prijs 2 minuten lang onder de pauzegrens − € 0,02 ligt |
| **Boost** | het EMS laadt de thuisaccu uit het net, all-in prijs onder de **boostgrens** (standaard € 0,20/kWh), thuisaccu op of boven de *ondergrens* (standaard 50 %) | Smart → **Snel** | terug naar Smart als de goedkope import voorbij is |
| **Boost bij export** (standaard uit) | het EMS levert stroom uit de thuisaccu terug voor een exportprijs op of onder de **exportgrens** (standaard € 0,15/kWh), thuisaccu op of boven de *ondergrens* (of: ondergrens genegeerd) | Smart → **Snel** | terug naar Smart als de goedkope teruglevering voorbij is |
| **Rust** | geen van beide | ongewijzigd | – |

De grenzen zijn een vaste prijs of volgen de EPEX-prijzen van vandaag (zie [Prijsgrenzen](#prijsgrenzen-vast-of-tov-de-epex-dag)).
De grenzen die op dit moment gelden staan in `sensor.bevcc_pauzegrens`,
`sensor.bevcc_boostgrens` en `sensor.bevcc_exportgrens`.

- Een prijspiek gaat altijd voor een boost.
- Pauzeren gebeurt vanuit Smart en Snel, boosten alleen vanuit Smart. Staat EVCC op
  *Uit*, dan blijft dat zo. Na een pauze of boost zet BEVCC de modus terug die er stond.
- Gebruik je EVCC ouder dan 0.316, dan heet Smart daar nog *PV*, en *Min+PV* is wat nu
  Smart met de optie altijd laden (*always charge*) is. BEVCC behandelt allebei als Smart.
- Kies je zelf een andere modus tijdens een pauze of boost, dan stapt BEVCC opzij
  (status *handmatig*) tot die pauze of boost voorbij is.
- Zet je `switch.bevcc_actief` uit tijdens een pauze of boost, dan zet BEVCC EVCC meteen
  terug en doet het daarna niets meer tot je hem weer aanzet.
- Alles wat BEVCC doet komt met de reden en de prijs in het logboek (bij
  `select.bevcc_evcc_modus`), en is te volgen op de dashboardkaart.

### Wanneer stopt een boost?

Een boost stopt (2 minuten vertraging tegen korte dips) zodra:

- de prijs op of boven de boostgrens + € 0,02 komt, of
- de netafname (met de auto) onder *Boost min. EMS-vermogen* − 1 kW zakt (standaard
  2 − 1 = 1 kW): het EMS importeert (bijna) niet meer en vooral de thuisaccu voedt de
  auto, of
- de thuisaccu onder de *ondergrens* − 2 % zakt, of
- bij *Boost bij* = *alleen aFRR*: de aFRR-importsessie eindigt; bij *aFRR + dynamisch*: de
  aFRR-sessie en de dynamische import allebei voorbij zijn, of
- bij *Laadstroom bij boost* = *regelen op import/export*: de thuisaccu toch meer dan 1 kW
  ontlaadt (dan dekt de import de auto niet meer, ook niet op de laagste laadstroom).

Een boost bij export stopt (ook na 2 minuten) zodra de exportprijs boven de exportgrens
+ € 0,02 komt, het net (met de auto) minder dan 0,2 kW terugkrijgt, of de thuisaccu onder
de *ondergrens* − 2 % zakt (tenzij je de ondergrens voor export negeert).

Na een boost wacht BEVCC 5 minuten voordat een nieuwe boost kan starten. De boost
verandert zelf de vermogens die BEVCC meet (het EMS reageert op de auto); zonder die rust
kan een boost steeds aan- en uitgaan.

## Hoe BEVCC de prijs bepaalt

Alle beslissingen gebruiken de **all-in afnameprijs per kWh**:

```text
all-in = kale prijs × 1,21 + leverkosten + energiebelasting
       = kale prijs × 1,21 + € 0,02     + € 0,10650        (2027, standaardwaarden)
```

De kale prijs komt per minuut uit deze bronnen, in deze volgorde:

| Situatie | Kale prijs | Bron in Home Assistant |
|---|---|---|
| aFRR-importsessie van jouw EMS | live onbalansprijs **Invoeden** (de afregelprijs) | `sensor.bevcc_tennet_onbalans`, attribuut `invoeden` |
| aFRR-importsessie, live prijs niet beschikbaar | aFRR-importprijs van Balans | `sensor.bevcc_balans_afrr_importprijs` |
| geen sessie | live onbalansprijs **Afnemen** | `sensor.bevcc_tennet_onbalans` |
| live prijs niet beschikbaar | all-in kwartierprijs van Balans, alleen tijdens een aFRR-sessie of dynamische import (zie hieronder) | `sensor.bevcc_balans_kwartierprijs` |

Dat is de **afnameprijs** (`sensor.bevcc_afnameprijs`): de prijs voor een pauze en op het
dashboard. Voor een **boost** geldt de **boostprijs** (`sensor.bevcc_boostprijs`): dezelfde
prijs, behalve in een kwartier met dynamische (day-ahead) import van Balans zonder
aFRR-sessie. Dan is het de dynamische prijs, die een dag vooraf vastligt (zie
[Dynamische (day-ahead) import](#dynamische-day-ahead-import)).

Of er een aFRR-importsessie of dynamische import loopt, weet alleen Balans: dat leest BEVCC
uit de Balans-API (`binary_sensor.bevcc_afrr_importsessie`,
`binary_sensor.bevcc_dynamische_import`). De live onbalansprijzen per minuut en de
EPEX-prijs per kwartier komen van de openbare pagina met actuele onbalansprijzen van
[Tenergy Services](https://services.tenergy.nl/public.aspx/actualimbalanceprices), op
basis van TenneT-gegevens. Voor de prijsgrenzen t.o.v. de EPEX-dag vult BEVCC de
EPEX-prijzen van vandaag zo nodig aan met die van [energy-charts](https://energy-charts.info)
(zie [Prijsgrenzen](#prijsgrenzen-vast-of-tov-de-epex-dag)).

**Voorbeeld.** *Afnemen* is 214,90 €/MWh = € 0,2149/kWh kaal. All-in:
0,2149 × 1,21 + 0,02 + 0,10650 = **€ 0,387/kWh**: boven € 0,35, dus pauze als de auto
laadt. Omgekeerd ligt de grens van € 0,35 all-in bij ongeveer 185 €/MWh kaal, en
€ 0,20 bij ongeveer 61 €/MWh. De dashboardkaart rekent dit voor je om.

Vaste kosten per dag of jaar (vastrecht, netbeheer, heffingskorting) tellen niet mee:
die betaal je ook als de auto niet laadt, dus ze veranderen de beslissing niet.

### Exportprijs (boost bij export)

Voor een boost bij export telt wat het EMS voor teruggeleverde stroom krijgt: de
**exportprijs** (`sensor.bevcc_exportprijs`). Sinds 1 januari 2027 kun je niet meer salderen
en is dat de kale prijs min de leverkosten, zonder energiebelasting en btw:

```text
exportprijs = kale prijs − leverkosten / 1,21
            = kale prijs − € 0,0165                 (standaardwaarden)
```

Tot en met versie 2.2 rekende BEVCC de exportprijs om met de formule van de afnameprijs (zie
[Boost bij export](#boost-bij-export)). De kale prijs staat in het attribuut `kaal` en komt uit:

| Situatie | Kale exportprijs | Bron in Home Assistant |
|---|---|---|
| aFRR-exportsessie van jouw EMS | live onbalansprijs **Afnemen** (de opregelprijs) | `sensor.bevcc_tennet_onbalans`, attribuut `afnemen` |
| andere teruglevering | live onbalansprijs **Invoeden** | `sensor.bevcc_tennet_onbalans`, attribuut `invoeden` |
| live prijs niet beschikbaar | exportprijs van Balans, alleen tijdens een aFRR-exportsessie (als Balans hem meldt) | `sensor.bevcc_balans_exportprijs` |
| dynamisch (day-ahead) exportplan | onbekend: geen boost bij export | `binary_sensor.bevcc_dynamische_export` |

Een aFRR-exportsessie is het spiegelbeeld van een importsessie: TenneT moet **opregelen**,
jouw EMS levert extra terug, en dat wordt afgerekend tegen de opregelprijs. Die staat in
de kolom *Afnemen*. In de bekeken gegevens van Balans was de aFRR-exportprijs van elk
sessiekwartier gelijk aan de onbalansprijs voor afnemen van dat kwartier.

## Prijsgrenzen: vast of t.o.v. de EPEX-dag

Met **Prijsgrenzen** (`select.bevcc_prijsgrenzen`) kies je hoe BEVCC de pauzegrens, de
boostgrens en de exportgrens bepaalt:

- **vaste prijzen** (standaard, zoals in versie 1): *Pauze boven*, *Boost onder* en
  *Boost bij export onder*, in € per kWh. De eerste twee zijn all-in; die voor export is wat
  je voor teruggeleverde stroom krijgt (zie [Exportprijs](#exportprijs-boost-bij-export)).
- **t.o.v. EPEX-dag**: een plek tussen de **goedkoopste** (0 %) en de **duurste** (100 %)
  all-in EPEX-kwartierprijs van vandaag: *Boost onder (EPEX-dag)* (standaard 10 %), *Boost
  bij export onder (EPEX-dag)* (standaard 20 %) en *Pauze boven (EPEX-dag)* (standaard 80 %).

De EPEX-prijs is de day-aheadprijs van de Nederlandse stroombeurs, per kwartier. Hij staat
een dag vooraf vast en is dus voorspelbaar; de onbalansprijs is dat niet. Met grenzen t.o.v.
de EPEX-dag boost BEVCC alleen als de prijs zo laag is als in de goedkoopste kwartieren van
vandaag, en pauzeert het alleen als hij zo hoog is als in de duurste. Op een dure dag liggen
de grenzen hoger dan op een goedkope dag, maar binnen een dag blijven ze gelijk.

```text
verschil = duurste kwartier − goedkoopste kwartier      (all-in, vandaag)
grens    = goedkoopste kwartier + verschil × percentage
```

**Voorbeeld.** Op 3 december 2026 kostte EPEX tussen 206 en 930 €/MWh kaal, all-in
(met de tarieven van 2027: kaal × 1,21 + 0,02 + 0,10650) **€ 0,375** tot **€ 1,251**: een
verschil van € 0,876. Met de standaardwaarden:

| Grens | Percentage | Kale prijs | Grens |
|---|---|---|---|
| Boostgrens | 10 % | 278 €/MWh | € 0,463 all-in |
| Exportgrens | 20 % | 350 €/MWh | € 0,334 exportprijs |
| Pauzegrens | 80 % | 785 €/MWh | € 1,076 all-in |

- **Waarom de hele dag, en niet het lopende kwartier?** Tot en met versie 2.1 was het een
  percentage t.o.v. de EPEX-prijs van het lopende kwartier. Zo'n grens beweegt met de prijs
  mee: op 3 december lag de boostgrens om 18:00 dan rond € 1,00, terwijl de nacht € 0,40
  kostte. BEVCC boostte dan bij een prijs die 'goedkoper dan nu' was, maar duur voor die
  dag. T.o.v. de dag blijft de boostgrens bij de goedkoopste kwartieren.
- **Vandaag** is van 00:00 tot 24:00 Nederlandse tijd. Om middernacht gaan de grenzen naar de
  prijzen van de nieuwe dag.
- **Waar komen de prijzen van vandaag vandaan?** Van de pagina van Tenergy, net als de
  EPEX-prijs van het lopende kwartier. Die toont alleen tot ongeveer 11 uur vooruit: de
  hele dag staat er pas vanaf het begin van de middag op. Tot dan haalt BEVCC de prijzen
  van vandaag op bij [energy-charts](https://energy-charts.info) (Fraunhofer ISE; gegevens
  Bundesnetzagentur | SMARD.de, CC BY 4.0): in de praktijk één keer per dag, kort na
  middernacht, en alleen met *Prijsgrenzen* = *t.o.v. EPEX-dag*. BEVCC vraagt alleen de
  prijzen van een datum op; zoals bij elke website ziet energy-charts daarbij wel je
  IP-adres. Mislukt het, dan probeert BEVCC het na een kwartier opnieuw.
- **Dynamische import.** In een kwartier met dynamische import is de boostprijs de
  EPEX-prijs van dat kwartier. BEVCC boost dan alleen in de goedkoopste kwartieren van de dag.
- **Onder 0 % of boven 100 %** kan ook (van −50 tot 150 %): bijvoorbeeld *Pauze boven* op
  110 % pauzeert pas boven het duurste kwartier van vandaag.
- **Een vlakke dag.** Liggen de prijzen van vandaag dicht bij elkaar, dan liggen de grenzen
  dat ook, en pauzeert BEVCC al bij een kleine uitschieter van de onbalansprijs. Wil je dat
  niet, zet *Pauze boven (EPEX-dag)* boven 100 %, of gebruik vaste grenzen.
- **De pauzegrens zakt nooit onder de boostgrens**, en **nooit onder € 0,00**: BEVCC
  pauzeert nooit terwijl je betaald krijgt om af te nemen. Negatieve EPEX-prijzen werken
  verder gewoon: de grenzen liggen dan tussen dezelfde goedkoopste en duurste prijs.
- **All-in of kaal** maakt voor het percentage niet uit: de plek tussen de goedkoopste en de
  duurste prijs is hetzelfde. De boost- en pauzegrens zijn all-in; de exportgrens is berekend
  met de formule van de [exportprijs](#exportprijs-boost-bij-export), zonder energiebelasting
  en btw.
- **Geen EPEX-prijzen?** Kent BEVCC (via Tenergy en energy-charts samen) minder dan 90 % van
  de kwartierprijzen van vandaag, dan
  gelden de vaste grenzen. Het attribuut `bron` van de grenssensoren zegt dan `vast (EPEX
  onbekend)`, en de dashboardkaart toont een oranje balk.
- De afnameprijs, boostprijs en exportprijs zelf veranderen niet: alleen de grens waarmee
  ze vergeleken worden. De marge van € 0,02 tegen heen-en-weer schakelen blijft gelijk.

De EPEX-prijs van het lopende kwartier staat in `sensor.bevcc_epex_prijs` (all-in,
attribuut `kaal`), met de goedkoopste en de duurste van vandaag in de attributen
`laagste_vandaag` en `hoogste_vandaag` (all-in).

## Laadstroom bij boost

Met **Laadstroom bij boost** (`select.bevcc_laadstroom_bij_boost`) kies je wat BEVCC tijdens
een boost met de maximale laadstroom van EVCC doet:

| Keuze | Wat BEVCC doet |
|---|---|
| **vol vermogen** (standaard) | Niets: de auto laadt in Snel op de maximale stroom die in EVCC staat. |
| **regelen op import/export** | De stroom volgt wat er meer is aan goedkope import of teruglevering (zie [Laadstroom regelen](#laadstroom-regelen)). Zo laadt een auto van 10 kW de thuisaccu niet leeg tijdens een import van 5 kW. |
| **vaste laadstroom** | De stroom uit *Vaste laadstroom* (`number.bevcc_vaste_laadstroom`, standaard 10 A), begrensd tussen de minimale stroom van EVCC en de maximale stroom die er voor de boost stond. |

Bij *regelen* en *vast* zet BEVCC na de boost de oorspronkelijke maximale stroom terug, met
controle. Een vaste stroom is eenvoudiger en voorspelbaar, maar houdt geen rekening met
hoeveel goedkope stroom er echt is: is die minder dan wat de auto op de vaste stroom neemt,
dan vult de thuisaccu (of het net) het verschil aan.

## Vereisten

- Een **Balans Energie**-contract met dynamische (onbalans)prijzen en een thuisbatterij
  die door het Balans-EMS wordt aangestuurd (aFRR), en je gebruikersnaam en wachtwoord
  voor het [Balans-dashboard](https://dashboard.balansenergie.nl). Zonder thuisbatterij
  werkt de pauze ook, maar dan heeft boost geen zin.
- **EVCC** met een laadpunt (0.316 of nieuwer aanbevolen; oudere versies met *PV* en
  *Min+PV* werken ook), gekoppeld aan Home Assistant via de HACS-integratie
  [ha-evcc van marq24](https://github.com/marq24/ha-evcc). BEVCC gebruikt van het
  laadpunt `select.<prefix>_<laadpunt>_mode`, `binary_sensor.<prefix>_<laadpunt>_connected`,
  `binary_sensor.<prefix>_<laadpunt>_charging` en `sensor.<prefix>_<laadpunt>_charge_power`,
  en van de site `sensor.<prefix>_grid_power`, `sensor.<prefix>_battery_power` en
  `sensor.<prefix>_battery_soc`. Voor *Laadstroom bij boost* (regelen of vast) daarnaast
  `select.<prefix>_<laadpunt>_max_current` en (als ze er zijn)
  `select.<prefix>_<laadpunt>_min_current`, `sensor.<prefix>_<laadpunt>_phases_active` en
  `select.<prefix>_<laadpunt>_phases`.
- **Home Assistant 2025.1 of nieuwer**, met [HACS](https://hacs.xyz) (of installeer
  handmatig, zie hieronder).
- Home Assistant moet `dashboard.balansenergie.nl` en `services.tenergy.nl` kunnen
  bereiken, en met *Prijsgrenzen* = *t.o.v. EPEX-dag* ook `api.energy-charts.info`.
- Aanbevolen: een **circuit met maximale stroom** (hoofdzekering) in EVCC. In de modus
  Snel laadt de auto op vol vermogen terwijl de thuisaccu ook laadt; EVCC's
  vermogensbegrenzing blijft daarbij gewoon gelden. *Laadstroom bij boost* verlaagt alleen
  de maximale stroom van het laadpunt en vervangt die begrenzing niet.

## Installatie

> [!WARNING]
> Gebruik je nog het YAML-package van versie 1? Volg dan eerst
> [Overstappen van versie 1](#overstappen-van-versie-1-yaml-package).

1. **Prijsgrenzen in EVCC uitzetten.** Zet in EVCC alle tarief- en prijsgrenzen uit,
   zoals de prijs- of kostenlimiet voor slim laden bij je laadpunt of voertuig, en een
   prijsgrens voor het laden van de thuisbatterij uit het net. Anders beslissen EVCC en
   BEVCC allebei om prijsredenen over hetzelfde laden, elk met een andere prijs en
   vertraging, en wordt het gedrag onvoorspelbaar (zie
   [ontwerpkeuzes](#modus-wisselen-in-plaats-van-evccs-kostenlimiet)). Je thuisbatterij
   wordt al door het Balans-EMS aangestuurd.

2. **Installeren via HACS.** Klik op de knop *Openen in HACS* bovenaan, of in HACS:
   ⋮ (rechtsboven) → *Aangepaste repositories* → repository
   `https://github.com/Freekers/BEVCC`, type *Integratie* → *Toevoegen*. Zoek daarna
   **BEVCC** in HACS en klik op *Downloaden*.

   *Zonder HACS:* download de nieuwste [release](https://github.com/Freekers/BEVCC/releases)
   en zet de map `custom_components/bevcc` in `/config/custom_components/bevcc`
   (bijvoorbeeld met de add-on *File editor* of *Studio Code Server*, of via Samba).

3. **Home Assistant herstarten.**

4. **BEVCC toevoegen.** Instellingen → Apparaten en diensten → *Integratie toevoegen* →
   **BEVCC**. Kies **Inloggen met gebruikersnaam en wachtwoord (aanbevolen)** en vul in:

   | Veld | Wat |
   |---|---|
   | Gebruikersnaam | Je gebruikersnaam voor het Balans-dashboard, zoals op `dashboard.balansenergie.nl`. |
   | Wachtwoord | Je wachtwoord voor het Balans-dashboard. |
   | EVCC-laadpunt | Het laadpunt dat BEVCC stuurt, uit de lijst met laadpunten die BEVCC in Home Assistant vond. Heb je één laadpunt, dan staat het al gekozen. |

   BEVCC herkent een laadpunt aan de EVCC-modus, `select.<prefix>_<laadpunt>_mode` met de
   modi van EVCC als keuzes, samen met een entiteit van de EVCC-site met hetzelfde prefix,
   zoals `sensor.<prefix>_grid_power`. Vindt BEVCC geen laadpunt (draait de EVCC-integratie
   wel?), dan vul je zelf in:

   | Veld | Wat |
   |---|---|
   | EVCC-prefix | Het eerste deel van de EVCC-entiteiten, zoals `evcc` in `sensor.evcc_grid_power`. |
   | EVCC-laadpunt | Het middelste deel van `select.<prefix>_<laadpunt>_mode`, zoals `alfen` in `select.evcc_alfen_mode`. |

   Prefix en laadpunt lees je af aan de entiteit-ID van de EVCC-modus (Instellingen →
   Apparaten en diensten → Entiteiten, zoek op `_mode`).

   BEVCC controleert bij het opslaan of het inloggen lukt en of het laadpunt bestaat. Daarna
   logt BEVCC zelf opnieuw in als de sessie bij Balans verloopt (zie
   [Inloggen bij Balans](#inloggen-bij-balans)).

   Wil je je wachtwoord niet in Home Assistant zetten, kies dan **Sessiecookie
   (geavanceerd)** en volg [docs/cookie.md](docs/cookie.md).

5. **Dashboard (optioneel).** BEVCC werkt ook zonder dashboardkaart: alle instellingen
   staan ook op de pagina van het apparaat BEVCC (Instellingen → Apparaten en diensten →
   BEVCC). De kaart zet de belangrijkste instellingen bovenaan en laat zien wat BEVCC doet,
   met de grenzen die nu gelden en meldingen als er iets mis is. Bewerk een dashboard →
   *Kaart toevoegen* → *Handmatig* en plak de inhoud van
   [`dashboard/bevcc_dashboard.yaml`](dashboard/bevcc_dashboard.yaml). In een weergave met
   secties kun je ook de YAML van een hele sectie door deze inhoud vervangen.

6. **Controleren.** Op de kaart hoort een prijs te staan, en geen rode balken. Zonder kaart:
   `sensor.bevcc_afnameprijs` heeft een prijs. Na een minuut is
   `binary_sensor.bevcc_afrr_importsessie` *aan* of *uit*, niet *niet beschikbaar*.

Het inloggen of het laadpunt wijzigen gaat via Instellingen → Apparaten en diensten →
BEVCC → ⋮ → *Opnieuw configureren*.

### Van een cookie naar gebruikersnaam en wachtwoord (vanaf 2.0)

Heb je BEVCC 2.0 ingesteld met een sessiecookie? Die blijft werken tot hij verloopt. Stap
over via BEVCC → ⋮ → *Opnieuw configureren* → **Inloggen met gebruikersnaam en
wachtwoord**; het laadpunt staat al gekozen. Verloopt de cookie eerder, dan vraagt
Home Assistant om opnieuw in te loggen, en kun je daar dezelfde keuze maken.

## Overstappen van versie 1 (YAML-package)

Versie 2 is een integratie in plaats van een YAML-package. Je instellingen gaan mee en de
meeste entiteit-ID's blijven gelijk, maar het package moet eerst weg: twee keer BEVCC
zou om hetzelfde laadpunt vechten. Het instellen van de integratie weigert daarom zolang
het package nog draait.

1. **Wacht tot BEVCC rust.** Kijk op de oude dashboardkaart of de status *rust* is (of
   `input_select.bevcc_status` = `rust`). Loopt er een pauze of boost, wacht dan tot die
   voorbij is, of zet de automatisering *BEVCC prijssturing* uit en zet de EVCC-modus (en
   met *Laadstroom regelen* de maximale laadstroom) zelf terug. Het makkelijkst: stap over
   als de auto niet aangesloten is.

2. **Noteer je instellingen.** Maak een schermafbeelding van de instellingen op de oude
   dashboardkaart. BEVCC neemt ze vanzelf over (stap 7), maar zo kun je het controleren.
   Zorg dat je je gebruikersnaam en wachtwoord voor het Balans-dashboard bij de hand hebt:
   die heb je bij stap 6 nodig. De cookie uit `secrets.yaml` is niet meer nodig.

3. **Installeer de integratie via HACS**, zoals in [Installatie](#installatie), stap 2.
   Voeg BEVCC nog **niet** toe.

4. **Verwijder het package.**
   - Verwijder `/config/packages/bevcc.yaml`.
   - Verwijder de regels `bevcc_balans_cookie`, `bevcc_evcc_prefix` en
     `bevcc_evcc_laadpunt` uit `/config/secrets.yaml`.
   - Gebruik je verder geen packages, dan mag ook `packages: !include_dir_named packages`
     uit `configuration.yaml` (laat staan als je andere packages hebt).

5. **Herstart Home Assistant.** Eén herstart is genoeg voor de nieuwe integratie en het
   verwijderde package.

6. **Voeg BEVCC toe** zoals in [Installatie](#installatie), stap 4, met je gebruikersnaam
   en wachtwoord voor het Balans-dashboard, en hetzelfde laadpunt als in `secrets.yaml`
   (prefix en laadpunt). Het instellen ruimt de entiteiten op die het
   package in Home Assistant achterliet (*'wordt niet meer geleverd'*), zodat de
   integratie dezelfde entiteit-ID's krijgt, zoals `sensor.bevcc_afnameprijs` en niet
   `sensor.bevcc_afnameprijs_2`. Entiteiten met dezelfde ID houden hun geschiedenis.

7. **Controleer je instellingen.** BEVCC neemt je instellingen over uit versie 1: *Pauze
   boven*, *Boost onder*, *Boost bij export onder*, *Boost min. EMS-vermogen*,
   *Accu-ondergrens*, *Energiebelasting*, *Leverkosten*, *Boost bij*, de schakelaars voor
   boost bij import en export, *Export negeert accu-ondergrens*, en *Laadstroom regelen*
   (aan wordt *regelen op import/export*, uit wordt *vol vermogen*). Dat lukt zolang Home
   Assistant de oude waarden nog kent: **tot 7 dagen** na het verwijderen van het package.
   Duurt de overstap langer, vul ze dan zelf in met je schermafbeelding. Nieuwe
   instellingen krijgen een standaardwaarde: *Prijsgrenzen* = *vaste prijzen* (hetzelfde
   gedrag als versie 1) en *Actief* = aan.

8. **Vervang de dashboardkaart** door de nieuwe
   [`dashboard/bevcc_dashboard.yaml`](dashboard/bevcc_dashboard.yaml), of verwijder hem: de
   kaart is optioneel. De oude kaart gebruikt `input_…`-entiteiten die niet meer bestaan.

9. **Pas je eigen automatiseringen, scripts en kaarten aan** die BEVCC-entiteiten gebruiken,
   met de tabel hieronder. Zoek bijvoorbeeld in Instellingen → Automatiseringen op
   `bevcc`.

### Oude en nieuwe entiteiten

Deze entiteiten **blijven gelijk**: `sensor.bevcc_afnameprijs`, `sensor.bevcc_boostprijs`,
`sensor.bevcc_exportprijs`, `sensor.bevcc_prijsbron`, `sensor.bevcc_tennet_onbalans`,
`sensor.bevcc_balans_kwartierprijs`, `sensor.bevcc_balans_afrr_importprijs`,
`sensor.bevcc_balans_exportprijs`, `sensor.bevcc_doel`, `sensor.bevcc_laadstroom_doel`,
`sensor.bevcc_net_vermogen`, `sensor.bevcc_thuisaccu_vermogen`, `sensor.bevcc_laadvermogen`,
`sensor.bevcc_thuisaccu_soc`, `sensor.bevcc_min_laadstroom`, `sensor.bevcc_laadfasen`,
`binary_sensor.bevcc_afrr_importsessie`, `binary_sensor.bevcc_afrr_exportsessie`,
`binary_sensor.bevcc_dynamische_export`, `binary_sensor.bevcc_prijspiek`,
`binary_sensor.bevcc_ems_import`, `binary_sensor.bevcc_ems_export`,
`binary_sensor.bevcc_goedkope_import`, `binary_sensor.bevcc_goedkope_export`,
`binary_sensor.bevcc_auto_aangesloten`, `binary_sensor.bevcc_auto_laadt`,
`select.bevcc_evcc_modus` en `select.bevcc_evcc_max_laadstroom`.

Deze **veranderen**:

| Versie 1 | Versie 2 |
|---|---|
| `input_number.bevcc_pauze_boven` | `number.bevcc_pauze_boven` |
| `input_number.bevcc_boost_onder` | `number.bevcc_boost_onder` |
| `input_number.bevcc_boost_export_onder` | `number.bevcc_boost_bij_export_onder` |
| `input_number.bevcc_boost_min_import` | `number.bevcc_boost_min_ems_vermogen` |
| `input_number.bevcc_accu_ondergrens` | `number.bevcc_accu_ondergrens` |
| `input_number.bevcc_energiebelasting` | `number.bevcc_energiebelasting` |
| `input_number.bevcc_leverkosten` | `number.bevcc_leverkosten` |
| `input_select.bevcc_boost_bij` | `select.bevcc_boost_bij` |
| `input_boolean.bevcc_boost_import` | `switch.bevcc_boost_bij_goedkope_import` |
| `input_boolean.bevcc_boost_export` | `switch.bevcc_boost_bij_goedkope_export` |
| `input_boolean.bevcc_boost_export_negeer_ondergrens` | `switch.bevcc_export_negeert_accu_ondergrens` |
| `input_boolean.bevcc_laadstroom_regelen` (aan/uit) | `select.bevcc_laadstroom_bij_boost` (*regelen op import/export* / *vol vermogen*) |
| `automation.bevcc_prijssturing` aan/uit | `switch.bevcc_actief` |
| `input_select.bevcc_status` | `sensor.bevcc_status` (zelfde waarden) |
| `input_text.bevcc_te_herstellen_modus` | `sensor.bevcc_status`, attribuut `te_herstellen_modus` |
| `input_text.bevcc_te_herstellen_stroom`, `input_text.bevcc_ingestelde_stroom` | `sensor.bevcc_status`, attributen `te_herstellen_stroom` en `ingestelde_stroom` |
| `sensor.bevcc_balans_dynamisch_prijs` | `sensor.bevcc_dynamische_prijs` (nu ook uit EPEX, attribuut `bron`) |
| `secrets.yaml` (cookie, prefix, laadpunt), `input_text.bevcc_evcc_prefix`, `input_text.bevcc_evcc_laadpunt` | de integratie: ⋮ → *Opnieuw configureren* (inloggen met gebruikersnaam en wachtwoord) |
| `input_boolean.bevcc_standaardwaarden`, `input_text.bevcc_instellingen_versie` | vervallen: nieuwe instellingen krijgen vanzelf een standaardwaarde |
| `sensor.bevcc_versie`, `sensor.bevcc_laatste_versie`, `binary_sensor.bevcc_update_beschikbaar` | vervallen: HACS meldt updates |
| de automatiseringen *BEVCC laadstroomregeling*, *standaardwaarden*, *Balans-API bewaking* en *update-melding* | vervallen: zit in de integratie; BEVCC logt zelf opnieuw in bij Balans |

**Nieuw** in versie 2: `binary_sensor.bevcc_dynamische_import`, `sensor.bevcc_epex_prijs`,
`sensor.bevcc_pauzegrens`, `sensor.bevcc_boostgrens`, `sensor.bevcc_exportgrens`,
`select.bevcc_prijsgrenzen`, de drie percentages t.o.v. de EPEX-dag en
`number.bevcc_vaste_laadstroom`.

### Terug naar versie 1

Verwijder BEVCC bij Apparaten en diensten (BEVCC zet EVCC dan eerst terug als er een pauze
of boost loopt), verwijder de integratie in HACS, zet het package van
[versie 1.4.1](https://github.com/Freekers/BEVCC/releases/tag/v1.4.1) en de regels in
`secrets.yaml` terug en herstart. Let op: versie 1.4.1 herkent dynamische import sinds
20 november 2026 niet meer (zie de [CHANGELOG](CHANGELOG.md)).

## Instellingen

Alle instellingen staan op de pagina van het apparaat BEVCC (Instellingen → Apparaten en
diensten → BEVCC) onder *Configuratie*, en op de dashboardkaart als je die gebruikt. Ze
blijven bewaard bij herstarts en updates. Op de pagina van het apparaat zet Home Assistant
ze op alfabetische volgorde; op de dashboardkaart en hieronder staan *Boost bij* en
*Prijsgrenzen* bovenaan.

| Instelling | Entiteit | Standaard | Betekenis |
|---|---|---|---|
| Actief | `switch.bevcc_actief` | aan | Uit: BEVCC zet EVCC terug en doet niets meer. |
| Boost bij | `select.bevcc_boost_bij` | alleen aFRR | *alleen aFRR*: alleen tijdens een aFRR-importsessie. *aFRR + dynamisch*: ook tijdens dynamische (day-ahead) import. *aFRR + dynamisch + onbalans*: bij alle EMS-import. Zie [ontwerpkeuzes](#boost-bij-afrr-dynamisch-of-onbalans). |
| Prijsgrenzen | `select.bevcc_prijsgrenzen` | vaste prijzen | *vaste prijzen* of *t.o.v. EPEX-dag*. Zie [Prijsgrenzen](#prijsgrenzen-vast-of-tov-de-epex-dag). |
| Pauze boven | `number.bevcc_pauze_boven` | € 0,35 | All-in prijs waarboven het laden pauzeert (vaste prijzen). |
| Pauze boven (EPEX-dag) | `number.bevcc_pauze_boven_epex_dag` | 80 % | Pauze boven deze plek tussen de goedkoopste (0 %) en de duurste (100 %) EPEX-kwartierprijs van vandaag (t.o.v. EPEX-dag). Nooit onder de boostgrens of € 0,00. |
| Boost bij goedkope import | `switch.bevcc_boost_bij_goedkope_import` | aan | Boost bij goedkope EMS-import aan of uit. |
| Boost onder | `number.bevcc_boost_onder` | € 0,20 | All-in prijs waaronder een boost mag (vaste prijzen). Mag negatief zijn, tot − € 2,00: dan alleen als je betaald krijgt om af te nemen (zie [Negatieve prijzen](#negatieve-prijzen)). |
| Boost onder (EPEX-dag) | `number.bevcc_boost_onder_epex_dag` | 10 % | Boost onder deze plek tussen de goedkoopste en de duurste EPEX-kwartierprijs van vandaag (t.o.v. EPEX-dag). |
| Boost min. EMS-vermogen | `number.bevcc_boost_min_ems_vermogen` | 2 kW | Netafname (zonder de auto) die nodig is om een boost te starten. Een boost stopt als de netafname (met de auto) 1 kW onder deze waarde zakt. Een boost bij export start pas als het net (met de auto) minstens deze waarde terugkrijgt. |
| Accu-ondergrens | `number.bevcc_accu_ondergrens` | 50 % | Geen boost onder deze laadtoestand; een lopende boost stopt 2 % eronder. |
| Boost bij goedkope export | `switch.bevcc_boost_bij_goedkope_export` | uit | Boost bij export aan of uit. Zie [Boost bij export](#boost-bij-export). |
| Boost bij export onder | `number.bevcc_boost_bij_export_onder` | € 0,15 | Exportprijs (wat je voor teruggeleverde stroom krijgt, zonder btw) waarop of waaronder je die stroom liever zelf gebruikt (vaste prijzen). Mag negatief zijn, tot − € 2,00. |
| Boost bij export onder (EPEX-dag) | `number.bevcc_boost_bij_export_onder_epex_dag` | 20 % | Hetzelfde voor boost bij export (t.o.v. EPEX-dag). |
| Export negeert accu-ondergrens | `switch.bevcc_export_negeert_accu_ondergrens` | uit | Aan: een boost bij export kijkt niet naar de *Accu-ondergrens*. De auto mag de thuisaccu dan leeg laden zolang het EMS terug levert. |
| Laadstroom bij boost | `select.bevcc_laadstroom_bij_boost` | vol vermogen | *vol vermogen*, *regelen op import/export* of *vaste laadstroom*. Zie [Laadstroom bij boost](#laadstroom-bij-boost). |
| Vaste laadstroom | `number.bevcc_vaste_laadstroom` | 10 A | Maximale laadstroom tijdens een boost bij *vaste laadstroom*. |
| Energiebelasting | `number.bevcc_energiebelasting` | € 0,10650 | Per kWh incl. btw, 2027, eerste schijf (€ 0,08802 zonder btw). Staat hier nog de standaard van 2026 (€ 0,11085), dan maakt BEVCC er bij de update € 0,10650 van; een eigen bedrag blijft staan. **Elk jaar per 1 januari controleren.** |
| Leverkosten | `number.bevcc_leverkosten` | € 0,02 | Opslag van Balans per kWh incl. btw, in 2027 gelijk gebleven. Geldt bij afname en bij teruglevering. |

Op de dashboardkaart staan de vaste grenzen en de percentages allebei. De kop toont de
grenzen die nu gelden, met hun bron (vast of EPEX) en omgerekend naar de kale prijs.

## Updaten

1. HACS meldt een nieuwe versie zelf (ook bij Instellingen → *Updates*). Wil je ook een
   bericht van GitHub, klik dan op **Watch → Custom → Releases**.
2. Lees bij de release (of in de [CHANGELOG](CHANGELOG.md)) wat er verandert. Een nieuwe
   hoofdversie vraagt soms een aanpassing, bijvoorbeeld van de dashboardkaart; dat staat er
   dan bij.
3. Klik op *Bijwerken* en herstart Home Assistant. Vervang zo nodig ook de dashboardkaart.

Je instellingen blijven staan: ze zitten in Home Assistant, niet in de bestanden van de
integratie.

## Ontwerpkeuzes

### Een integratie, geen app

Versie 1 was een YAML-package: leesbaar, maar met honderden regels templates, een eigen
updatecontrole en handwerk bij elke update. BEVCC is nu een integratie, via HACS:

- **Overal te gebruiken.** Een integratie werkt op elke installatie van Home Assistant
  (OS, Container, Core). Een app (voorheen add-on) werkt alleen op Home Assistant OS
  en Supervised, en zou via een token en MQTT of de REST-API eigen entiteiten moeten
  nabootsen.
- **Instellen in de gebruikersinterface**, met controle van het inloggen en het laadpunt.
  BEVCC logt zelf in bij Balans en opnieuw als de sessie verloopt.
- **Updates via HACS**, met één klik.
- **Testbaar.** De beslissingen zijn gewone Python-functies zonder Home Assistant, met
  dezelfde testsituaties en getallen als versie 1; de koppeling met Home Assistant wordt
  apart getest in een echte Home Assistant.

### Inloggen bij Balans

Balans heeft geen openbare API met een sleutel. BEVCC leest daarom je eigen
Balans-dashboard, en logt daarvoor in zoals je browser dat doet:

- BEVCC opent de inlogpagina van `dashboard.balansenergie.nl`, vult je gebruikersnaam en
  wachtwoord in het formulier in (met het beveiligingstoken van die pagina) en krijgt een
  sessie terug. Verloopt die sessie, dan krijgt de API de inlogpagina in plaats van
  gegevens; BEVCC logt dan één keer opnieuw in.
- **Je wachtwoord** staat in de configuratie van Home Assistant, net als bij andere
  integraties met een wachtwoord, en gaat alleen naar `dashboard.balansenergie.nl`. Het
  staat niet in de diagnose en niet in het log. Wie bij de bestanden of back-ups van je
  Home Assistant kan, kan het wel lezen: deel die dus niet.
- **Een eigen verbinding.** De cookies van Balans blijven bij BEVCC en komen niet in de
  verbinding die Home Assistant met andere integraties deelt.
- **Geen geblokkeerd account.** Weigert Balans het wachtwoord, dan probeert BEVCC het niet
  opnieuw maar vraagt Home Assistant om het juiste. Mislukt inloggen om een andere reden
  (storing, te veel verzoeken), dan wacht BEVCC 5 minuten voor een nieuwe poging.
- **Liever geen wachtwoord in Home Assistant?** Kies dan bij het instellen de
  sessiecookie (geavanceerd, zie [docs/cookie.md](docs/cookie.md)). Dan logt BEVCC nooit
  zelf in, en vraagt Home Assistant om een nieuwe cookie als de sessie verloopt.

### Modus wisselen in plaats van EVCC's kostenlimiet

EVCC heeft een eigen prijsgrens voor slim laden, maar die reageert met enkele minuten
vertraging en kent alleen één tariefreeks. EVCC weet niet of jouw EMS op dit moment een
aFRR-sessie heeft, en welke prijs daar dan voor geldt. Bij onbalansprijzen, die binnen
een kwartier van een paar cent naar enkele euro's kunnen springen, is snel en op de
juiste prijs reageren juist de kern. BEVCC zet daarom zelf de modus en laat de
vermogensbegrenzing aan EVCC.

Zet EVCC's eigen prijsgrenzen uit ([Installatie](#installatie), stap 1). Laten
EVCC en BEVCC allebei het laden starten en stoppen om prijsredenen, dan zitten ze elkaar
in de weg: BEVCC pauzeert bijvoorbeeld alleen terwijl de auto laadt, en een boost start
alleen vanuit Smart.

Laadplannen in EVCC blijven werken zolang BEVCC niet pauzeert of boost, maar BEVCC houdt
er geen rekening mee: een pauze gaat ook door als het plan daardoor niet gehaald wordt.

### Negatieve prijzen

Stroomprijzen kunnen negatief worden, en bij Balans gebeurt dat vaker en dieper dan bij een
gewoon dynamisch contract:

- **Day-ahead**: in 2026 was de kale day-aheadprijs tot half november zo'n 400 uur negatief
  (in 2025 bijna 600 uur), met als laagste waarde ongeveer de marktgrens van −500 €/MWh.
- **Onbalans**: Balans rekent af tegen de onbalansprijs. Tijdens afregelen (een overschot
  op het net, en precies wanneer het EMS goedkoop importeert) zakt die vaak veel verder,
  tot honderden en soms duizenden euro's per MWh onder nul.

De **all-in** prijs komt pas onder nul als de kale prijs onder ongeveer −105 €/MWh zakt
(met de standaardwaarden: (0 − 0,02 − 0,10650) / 1,21). Energiebelasting en leverkosten
betaal je ook bij een negatieve prijs. Op de day-aheadmarkt gebeurde dat in 2026 maar zo'n
12 uur; bij onbalansprijzen veel vaker.

Wat BEVCC daarmee doet:

- **Alle prijzen mogen negatief zijn.** De bronnen (Balans-API, Tenergy) en de berekening
  van de all-in prijs werken met negatieve getallen. De tabel van Tenergy wordt ook gelezen
  als een negatieve prijs met een typografisch minteken (−) staat.
- **Boostgrenzen mogen negatief zijn**, tot − € 2,00 (bij import ongeveer −1.760 €/MWh kaal).
  Zet je *Boost onder* op bijvoorbeeld − € 0,05, dan boost BEVCC alleen als je echt
  betaald krijgt om af te nemen. Met een positieve grens boost BEVCC natuurlijk ook bij
  elke negatieve prijs.
- **Aan en uit met een schakelaar.** Omdat elke grens een geldige prijs is, ook nul of
  negatief, hebben beide boosts een eigen schakelaar (*Boost bij goedkope import* en
  *Boost bij goedkope export*), in plaats van een speciale waarde die 'uit' betekent.
- **Pauze**: *Pauze boven* blijft positief (minimaal € 0,10), en t.o.v. de EPEX-dag zakt de
  pauzegrens niet onder € 0,00; bij een negatieve prijs pauzeert BEVCC nooit.

### Live minuutprijs in plaats van de kwartierprijs

Balans werkt de prijs van het lopende kwartier maar één keer bij, een paar minuten na
de start. Wie daarop wacht, loopt altijd achter: een prijspiek is dan al minuten bezig.
De onbalansprijs per minuut (met ongeveer 2 minuten vertraging gepubliceerd) is veel
eerder. De kwartierprijs van Balans is daarom alleen terugval en vergelijking.

Sinds 18 november 2026 geeft de Balans-API alleen nog de prijzen die specifiek voor jouw
EMS gelden. De gewone onbalansprijs (*Afnemen* en *Invoeden*) staat er niet meer in, en
sinds 20 november ook de dynamische prijs niet meer (zie
[Dynamische (day-ahead) import](#dynamische-day-ahead-import)). BEVCC haalt de
onbalansprijs toch al live van TenneT; alleen de terugval verandert. Valt die bron weg
buiten een aFRR-sessie of dynamische import, dan heeft BEVCC geen prijs en pauzeert of
boost het niet (een lopende pauze blijft nog 15 minuten staan).

Een TenneT-prijs die **verouderd** is, telt als niet beschikbaar: is de nieuwste minuut op
de pagina meer dan 10 minuten oud (normaal loopt hij ongeveer 2 minuten achter), dan
rekent BEVCC er niet meer mee. Zo beslist BEVCC niet op een prijs van een kwartier geleden
als de pagina blijft hangen.

Een **onmogelijke** prijs telt ook niet. Op 7 december 2026 gaf Tenergy even een onzinnig hoog
getal door; BEVCC zou daarop pauzeren. Een prijs boven 15.000 €/MWh (of onder −15.000), de
Europese prijsgrens voor balanceringsenergie, slaat BEVCC daarom over: dan geldt de laatste
gewone minuut, zolang die niet verouderd is.

BEVCC leest de pagina van Tenergy op twee manieren. Eerst de grafiekdata die op de pagina
staat: minuutwaarden voor *Afnemen* en *Invoeden* met een echt tijdstip, ongeveer anderhalve
dag terug, en de EPEX-prijs per kwartier. Daarmee is ook de leeftijd van de prijs exact,
los van de tijdzone van Home Assistant. Lukt dat niet (andere opmaak), dan de tabel, met
alleen een tijd (HH:MM, Nederlandse tijd). Het attribuut `bron` van
`sensor.bevcc_tennet_onbalans` zegt welke van de twee gebruikt is. De EPEX-prijs staat
alleen in de grafiekdata.

### De aFRR-sessie uit de Balans-API, niet uit het prijsverschil

Je zou een aFRR-sessie kunnen afleiden uit een groot verschil tussen de import- en
exportprijs in het Balans-dashboard. Dat gaat vaak mis: in een steekproef van 342
kwartieren klopte die vuistregel 144 keer niet. BEVCC leest daarom de richting van de
sessie die Balans zelf meldt (`afrrDiscovery`, met de richtingen `import` en `export`).
Een **import**sessie telt voor de afnameprijs en een gewone boost: dan neemt het EMS extra
stroom af. Een **export**sessie telt alleen voor de exportprijs bij een boost bij export.

### Tijdens een aFRR-importsessie: de kolom *Invoeden*

De namen zijn verwarrend. Een aFRR-importsessie is voor TenneT **afregelen**: jouw EMS
neemt extra stroom af om een overschot op het net op te vangen. Die import wordt
afgerekend tegen de **afregelprijs**, en die staat in de onbalanstabel in de kolom
*Invoeden*, niet in *Afnemen*. In de bekeken gegevens van Balans was de aFRR-importprijs
van elk sessiekwartier gelijk aan de onbalansprijs voor invoeden van dat kwartier.

### Overloop bij de start van een kwartier

Balans meldt een nieuw kwartier pas na een paar minuten. Om een lopende sessie niet bij
elke kwartierwissel te onderbreken, telt in de eerste 5 minuten van een kwartier, zolang
Balans het nieuwe kwartier nog niet gemeld heeft, een importsessie in het vorige kwartier
ook.

### Dynamische (day-ahead) import

Het EMS koopt soms een dag vooraf (day-ahead) stroom in voor de thuisaccu. Het
Balans-dashboard noemt dat *Dynamisch*. Per kwartier staat dan vast hoeveel er wordt
afgenomen (bijvoorbeeld 9,8 kW). Tijdens zo'n kwartier houdt het EMS de netafname op het
plan: verbruikt het huis meer, dan laadt de thuisaccu minder. Gaat de auto laden, dan
krijgt hij dus de stroom die anders de thuisaccu in ging.

**Sinds 20 november 2026** geeft de Balans-API in een ingepland dynamisch kwartier geen
prijs meer (`day_ahead_import: null`). BEVCC herkent dynamische import daarom aan het plan
zelf (`dayAheadPlans`, richting `import`; `binary_sensor.bevcc_dynamische_import`, met het
geplande vermogen in het attribuut `vermogen` van `sensor.bevcc_dynamische_prijs`). De
prijs is de **EPEX-prijs** van het kwartier: dynamische import wordt een dag vooraf op de
day-aheadmarkt ingekocht. Geeft Balans toch een prijs, dan gebruikt BEVCC die. Het
attribuut `bron` van `sensor.bevcc_dynamische_prijs` zegt welke (`Balans` of `EPEX`).

BEVCC gebruikt de dynamische prijs **alleen voor een boost**, en alleen in een kwartier met
dynamische import zonder aFRR-sessie, bij *Boost bij* = *aFRR + dynamisch* of *aFRR +
dynamisch + onbalans*:

- **Geen pauze op de dynamische prijs.** Het dynamische volume is al ingekocht. Een pauze
  bespaart daar niets op; er gaat alleen meer naar de thuisaccu. Een pauze blijft dus de
  afnameprijs gebruiken (aFRR of *Afnemen*).
- **Dynamisch + aFRR: de aFRR-prijs.** Een kwartier kan tegelijk dynamisch zijn en een
  aFRR-importsessie hebben: bovenop het plan neemt het EMS dan extra af voor TenneT. Het
  Balans-dashboard toont daarvoor *Dynamisch + aFRR* met een gewoon gemiddelde van beide
  prijzen. BEVCC beslist in zo'n kwartier op de aFRR-prijs, net als zonder dynamische
  import: de aFRR-sessie is de goedkope import waar een boost om draait.

Balans meldt een dynamisch kwartier pas een paar minuten na de start. In de eerste 5
minuten van een kwartier, zolang Balans het nieuwe kwartier nog niet gemeld heeft, geldt de
dynamische import van het vorige kwartier, als dat ook dynamisch was: dynamische import
loopt vaak meerdere kwartieren achter elkaar.

### Boost bij: aFRR, dynamisch of onbalans?

Met **Boost bij** kies je welke EMS-import een boost mag starten:

- **alleen aFRR** (standaard): alleen tijdens een aFRR-importsessie. De prijs is dan de
  afregelprijs van het kwartier: de laagste prijs van de afregelbiedingen die TenneT
  inzet. Worden er later in het kwartier meer biedingen ingezet, dan kan die prijs
  alleen nog **dalen**. Wat BEVCC tijdens het kwartier ziet is dus een bovengrens: is
  het goedkoop genoeg, dan blijft het dat.
- **aFRR + dynamisch**: ook tijdens dynamische import, op de dynamische prijs. Die staat
  een dag vooraf vast, dus nog betrouwbaarder dan aFRR. Wel krijgt de auto stroom die het
  EMS voor de thuisaccu had ingekocht; de ondergrens van de thuisaccu blijft gelden.
- **aFRR + dynamisch + onbalans**: bij alle EMS-import, ook als het EMS om een andere reden
  importeert. Dynamische import is ook EMS-import, dus een keuze 'aFRR + onbalans' zonder
  dynamisch bestaat niet (tot en met versie 2.1 heette deze keuze wel zo, met hetzelfde
  gedrag). De overige import wordt afgerekend tegen de onbalansprijs *Afnemen*
  van het kwartier, en die staat pas aan het eind vast. Een goedkope minuut kan alsnog een
  duur kwartier worden, bijvoorbeeld als TenneT later in het kwartier ook moet opregelen
  (regeltoestand 2): dan geldt voor afname de hoogste prijs. Daarom wacht BEVCC zonder
  aFRR-sessie of dynamische import eerst 90 seconden of de import aanhoudt.

### Pauze alleen terwijl de auto laadt

Een aangesloten auto die niet laadt (vol, of wachtend op zonne-energie of een laadplan)
kost niets. BEVCC laat EVCC dan met rust, zodat de modus niet onnodig wisselt. Een lopende
pauze blijft wel staan zolang de prijspiek duurt: een gepauzeerde auto laadt immers niet.

### Boost alleen vanuit Smart

*Uit* betekent dat je niet wilt laden; dat negeert BEVCC niet. In *Snel* laadt de auto al
op vol vermogen. Boosten heeft dus alleen zin vanuit Smart, en na de boost gaat EVCC
terug naar Smart. Bij EVCC ouder dan 0.316 boost BEVCC vanuit *PV* en *Min+PV*, en zet het
daarna dezelfde modus terug.

### Ondergrens voor de thuisaccu

Tijdens een EMS-import houdt het EMS vaak het netvermogen vast. Gaat de auto laden, dan
kan de thuisaccu (deels) de auto voeden in plaats van het net. EVCC's eigen instellingen
voor de thuisbatterij (voorrang, buffer) gelden alleen bij laden op zonne-energie, niet
in Snel. Daarom start een boost alleen als de thuisaccu op of boven de ondergrens zit, en
stopt hij 2 % eronder. Daarnaast stopt een boost als de netafname onder *Boost min.
EMS-vermogen* − 1 kW zakt: dan dekt vooral de thuisaccu het verbruik van huis en auto, en is
de goedkope import (grotendeels) voorbij.

Wil je dat de import de auto helemaal dekt, kies dan bij *Laadstroom bij boost* voor
*regelen op import/export* (zie hieronder), of zet *Boost min. EMS-vermogen* dicht bij het
laadvermogen van je auto.

### EMS-import herkennen

BEVCC ziet een EMS-import als de thuisaccu met meer dan 500 W laadt en de netafname
zonder de auto boven *Boost min. EMS-vermogen* ligt. Laden op zonne-energie valt daarmee af:
dan is de netafname laag of negatief.

Starten en doorgaan meten bewust iets anders. Bij de start telt de auto niet mee: de
import moet echt van het EMS komen. Tijdens de boost telt de auto wel mee: het EMS houdt
tijdens een import vaak het netvermogen vast en laadt de thuisaccu minder (of ontlaadt
hem) zodra de auto start. De netafname zonder de auto kan dan tot onder nul zakken terwijl
de goedkope import gewoon doorloopt. Daarom blijft een boost lopen zolang het net meer
levert dan *Boost min. EMS-vermogen* − 1 kW. Die 1 kW marge werkt net als de € 0,02 bij de
prijs: korte schommelingen in het importvermogen beëindigen de boost niet.

### Laadstroom regelen

Balans meldt wel óf er een aFRR-sessie is, maar niet hoeveel vermogen: dat verandert binnen
het kwartier van seconde tot seconde. Alleen bij dynamische import staat het geplande
vermogen in de API. BEVCC regelt daarom niet op een getal uit de API, maar op wat het meet:
tijdens een import houdt het EMS de netafname vast, dus alles wat de auto meer neemt, gaat
van de thuisaccu af.

Met *Laadstroom bij boost* = **regelen op import/export** doet BEVCC tijdens een boost het
volgende:

- **Import**: de auto mag hebben wat hij nu laadt, plus wat er nu naar de thuisaccu gaat,
  min 300 W marge. Laadt de thuisaccu met 4,5 kW (import 5 kW, huis 0,5 kW), dan wordt dat
  (4.500 − 300) / (3 × 230 V) = 6 A. De thuisaccu laadt daarna nog net, in plaats van de
  auto te voeden.
- **Export**: de auto mag hebben wat hij nu laadt, plus wat er nog naar het net gaat, min
  300 W marge. Zolang de omvormer van de thuisaccu niet vol is, geeft dit gewoon de volle
  stroom. Is hij vol, dan neemt de auto de teruglevering over, op 300 W na (zie [Boost bij
  export](#boost-bij-export)), en neemt hij geen stroom van het net.
- Afgerond naar beneden op hele ampère, met 230 V per fase en het aantal fasen waarop de
  auto laadt (`sensor.bevcc_laadfasen`). Nooit onder de minimale stroom van EVCC (meestal
  6 A) en nooit boven de maximale stroom die er voor de boost stond.
- Omlaag gaat direct, omhoog pas bij 300 W extra ruimte. Zo springt de stroom niet heen en
  weer als de meting rond een ampèregrens schommelt.

Voor *regelen* en *vaste laadstroom* geldt:

- BEVCC zet de nieuwe waarde direct bij de start van de boost, en daarna als het doel
  20 seconden stabiel anders is. Zo hebben EVCC, de auto en het EMS tijd om te reageren.
- Na de boost (of als je weer *vol vermogen* kiest) komt de oorspronkelijke maximale stroom
  terug, met controle. Lukt dat niet binnen een minuut, dan volgt een melding en probeert
  BEVCC het elke 5 minuten opnieuw.
- **Handmatig gaat voor.** Staat de maximale stroom tijdens de boost op een andere waarde
  dan BEVCC zette (door jou, of EVCC nam de waarde niet over), dan stopt BEVCC met regelen
  tot de boost voorbij is en laat het die waarde staan.

Bij *regelen* verandert de boost zelf ook een beetje:

- Een boost bij import start alleen als de auto minstens op zijn minimale stroom kan laden
  met wat er naar de thuisaccu gaat. Bij 3 fasen en 6 A is dat 4,14 kW (+ 300 W marge);
  daaronder zou de thuisaccu ook op de laagste stroom ontladen.
- Een boost stopt als de thuisaccu toch 2 minuten lang meer dan 1 kW ontlaadt: de import
  dekt de auto dan niet meer, ook niet op de laagste stroom.

EVCC bewaart de maximale stroom van een laadpunt: BEVCC wijzigt hem dus echt, niet alleen
voor de huidige sessie. Tijdens een boost is dat de bedoeling; daarna zet BEVCC hem terug.
Wil je in die tijd zelf de maximale stroom veranderen, doe dat dan na de boost.

### Boost bij export

Het Balans-EMS verkoopt soms stroom uit de thuisaccu voor een lage prijs. Dat kan BEVCC
niet tegenhouden: het EMS is van Balans. BEVCC kan wel de auto laten laden zodra het EMS
goedkoop terug levert, zodat je die stroom zelf gebruikt. Zet daarvoor **Boost bij export
onder** op de prijs waarop of waaronder je dat wilt (of het percentage t.o.v. de EPEX-dag).

De grens is **wat je voor een teruggeleverde kWh krijgt**: sinds 1 januari 2027 de kale prijs
min € 0,0165 leverkosten. Het salderen is gestopt, dus energiebelasting en btw tellen niet meer
mee (tot en met versie 2.2 wel, met dezelfde formule als de afnameprijs). Een kWh die je later
afneemt kost die belasting wel: zelf gebruiken loont daarom al bij een hogere exportprijs dan
in 2026.

**Kom je van versie 2.2 of ouder?** Je ingestelde grens blijft staan, maar betekent nu iets
anders. € 0,30 was ongeveer 140 €/MWh kaal en is nu ongeveer 317 €/MWh. Wil je dezelfde kale
prijs als eerst, zet de grens dan lager:

| Grens tot en met 2.2 | Kaal | Zelfde kale prijs vanaf 2.3 |
|---|---|---|
| € 0,20 | 57 €/MWh | € 0,04 |
| € 0,30 | 140 €/MWh | € 0,12 |
| € 0,40 | 222 €/MWh | € 0,21 |

*Boost bij export onder (EPEX-dag)* hoef je niet aan te passen: dat is een plek in de dag, en
die blijft hetzelfde.

**Voorbeeld.** Wil je de auto laten laden zodra het EMS teruglevert voor € 0,20 of minder, zet
*Boost bij export onder* dan op € 0,20 (≈ 217 €/MWh kaal). Afnemen kost bij diezelfde kale prijs
€ 0,389 all-in. Zet *Pauze boven* dus op minstens € 0,39, anders gaat de pauze voor (zie
hieronder).

**Teruggave van energiebelasting.** Over stroom uit het net die via de thuisaccu weer wordt
teruggeleverd, geeft Balans de energiebelasting terug (beoogd vanaf 1 januari 2027, zie
[balansenergie.nl](https://balansenergie.nl)). Zo'n kWh levert dan ongeveer € 0,11 meer op dan
de exportprijs van BEVCC. BEVCC ziet niet of de stroom in de accu van het net of van je
zonnepanelen kwam, en telt dit niet mee. Laadt je accu vooral uit het net, zet de grens dan
ongeveer € 0,11 lager.

Een boost bij export start als het net minstens *Boost min. EMS-vermogen* terugkrijgt uit de
thuisaccu (de thuisaccu ontlaadt met meer dan 500 W), bij een aFRR-exportsessie direct
en anders na 90 seconden, en de thuisaccu op of boven de ondergrens zit. Met **Export
negeert accu-ondergrens** aan geldt die ondergrens niet: de auto laadt dan door tot het EMS
stopt met terugleveren (bijvoorbeeld op zijn eigen minimum van de thuisaccu).

Wat er gebeurt als de auto start:

- De thuisaccu dekt het verbruik van huis en auto, tot het maximale vermogen van de
  omvormer. Wat daarboven nodig is, komt van het net.
- Naar verwachting houdt het EMS de teruglevering vast, zoals het bij import de netafname
  vasthoudt (nog niet gemeten). Zolang de omvormer niet vol is, laadt de auto dus extra uit
  de thuisaccu en loopt de verkoop door; de thuisaccu loopt sneller leeg.
- Is de omvormer vol, dan gaat de auto ten koste van de teruglevering. Bij een omvormer van
  12 kW, een auto van 10 kW en 0,5 kW huisverbruik blijft er hooguit 1,5 kW teruglevering
  over.

Een boost bij export loopt door zolang het net nog **meer dan 0,2 kW** terugkrijgt. Dat
kleine restje is nodig: buiten de handel dekt het EMS de auto ook uit de thuisaccu, maar
levert het niets terug. Neemt de auto (met het huis) de hele omvormer, dan is op de meters
niet meer te zien of het EMS nog wil terugleveren of alleen de auto dekt. Zakt de
teruglevering 2 minuten onder 0,2 kW, dan stopt de boost, zodat de auto de thuisaccu niet
leeg laadt als de verkoop al voorbij is. Met *regelen op import/export* houdt BEVCC daarom
minstens 0,3 kW teruglevering over; zonder regeling kan een hoog huisverbruik de boost
laten stoppen.

Om dezelfde reden telt de auto mee bij de start: laadt de auto al (bijvoorbeeld in Smart)
en dekt het EMS hem uit de thuisaccu, dan krijgt het net niets en start er geen boost.

Het logboek noemt bij elke boost het net, de thuisaccu en de auto, zodat je kunt zien wat
jouw EMS doet.

Let op:

- Een prijspiek gaat ook hier voor: ligt de afnameprijs boven de pauzegrens, dan start er geen
  boost, en laadt de auto, dan pauzeert BEVCC. Bij dezelfde kale prijs is de afnameprijs
  ongeveer de exportprijs × 1,21 + € 0,15. Met *Pauze boven* op € 0,35 boost BEVCC dus tot een
  exportprijs van ongeveer € 0,17, ook als de exportgrens hoger staat. De dashboardkaart
  waarschuwt daarvoor.
- Tijdens een aFRR-exportsessie kan de opregelprijs binnen het kwartier alleen nog
  **stijgen**. Een lage minuutprijs kan dus aan het eind van het kwartier hoger uitvallen,
  en dan heeft de auto stroom gebruikt die meer waard was.
- Een dynamisch (day-ahead) exportplan heeft in de API geen eigen prijs. In zo'n kwartier
  boost BEVCC daarom niet bij export.

### Robuust schakelen

- **De EVCC-modus is de waarheid.** BEVCC onthoudt alleen wat het zelf deed (status) en
  welke modus terug moet, ook over een herstart heen. Een minuut na een pauze of boost
  controleert BEVCC of EVCC de modus echt heeft overgenomen, en meldt het als dat niet zo
  is.
- **Handmatig gaat voor.** Wijzigt iemand de modus tijdens een pauze of boost, dan stapt
  BEVCC opzij tot die situatie voorbij is.
- **Terugzetten met controle.** Bij het terugzetten wacht BEVCC tot de modus echt
  verandert, probeert het tot 3 keer, en meldt het als het niet lukt. Staat de modus
  intussen ergens anders op (door jou), dan blijft die staan.
- **Herstart of storing.** Komt EVCC terug na een herstart met een andere modus dan
  BEVCC verwacht, dan zet BEVCC de modus opnieuw. Valt de prijs weg tijdens een pauze,
  dan blijft de pauze nog 15 minuten staan en geeft BEVCC daarna EVCC weer vrij.
- **Hysterese.** Een pauze eindigt pas als de prijs 2 minuten onder de pauzegrens −
  € 0,02 ligt; een boost heeft dezelfde marge op de prijs, 1 kW marge op het
  importvermogen, en daarna 5 minuten rust. Zo wisselt EVCC niet bij elke minuutprijs of
  schommeling in het vermogen van modus.
- **Snel = `now`.** EVCC toont *Snel*, maar de waarde in de API is `now`. BEVCC leest de
  beschikbare waarden van de modus-entiteit en gebruikt de juiste.
- **Verwijderen.** Verwijder je BEVCC tijdens een pauze of boost, dan zet BEVCC de modus en
  de maximale laadstroom eerst terug.

### Eén plek voor de EVCC-koppeling

Alle EVCC-entiteiten volgen uit het prefix en het laadpunt die bij het instellen gekozen
of ingevuld zijn.
Op het dashboard gebruik je de eigen BEVCC-entiteiten (zoals `select.bevcc_evcc_modus`, dat
de modus doorgeeft aan EVCC), zodat de kaart bij iedereen werkt. Watt of kilowatt maakt
niet uit: BEVCC rekent om.

## Entiteiten

Alle entiteiten horen bij het apparaat **BEVCC**. Hun ID's beginnen altijd met `bevcc_`,
ook als je het apparaat aan een ruimte toewijst; de dashboardkaart rekent daarop.

| Entiteit | Wat |
|---|---|
| `sensor.bevcc_afnameprijs` | All-in afnameprijs voor een pauze en op het dashboard (attributen `kaal`: kale prijs in €/kWh, en `bron`) |
| `sensor.bevcc_boostprijs` | All-in prijs voor een boost: de afnameprijs, of in een kwartier met alleen dynamische import de dynamische prijs (attribuut `bron`) |
| `sensor.bevcc_exportprijs` | Wat een teruggeleverde kWh oplevert: kaal min leverkosten, zonder energiebelasting en btw (attributen `kaal` en `bron`) |
| `sensor.bevcc_prijsbron` | Welke bron de afnameprijs nu levert |
| `sensor.bevcc_epex_prijs` | All-in EPEX-prijs (day-ahead) van het lopende kwartier (attributen `kaal`, en `laagste_vandaag` en `hoogste_vandaag`: de goedkoopste en de duurste all-in kwartierprijs van vandaag) |
| `sensor.bevcc_pauzegrens`, `sensor.bevcc_boostgrens`, `sensor.bevcc_exportgrens` | De grenzen die nu gelden; pauze- en boostgrens all-in, exportgrens zoals de exportprijs (attribuut `bron`: `vast`, `EPEX-dag` of `vast (EPEX onbekend)`) |
| `sensor.bevcc_tennet_onbalans` | Live onbalansprijs *Afnemen* (€/MWh); attributen `afnemen`, `invoeden`, `tijdstip` (ms sinds 1970), `tijd` (HH:MM) en `bron` (`grafiek` of `tabel`) |
| `binary_sensor.bevcc_afrr_importsessie` | Balans meldt een aFRR-importsessie voor jouw EMS |
| `binary_sensor.bevcc_afrr_exportsessie` | Balans meldt een aFRR-exportsessie voor jouw EMS |
| `binary_sensor.bevcc_dynamische_import` | Balans meldt een dynamisch (day-ahead) importplan voor dit kwartier |
| `binary_sensor.bevcc_dynamische_export` | Balans meldt een dynamisch (day-ahead) exportplan voor dit kwartier |
| `sensor.bevcc_balans_kwartierprijs` | All-in kwartierprijs zoals het Balans-dashboard hem toont: aFRR, *Dynamisch* of *Dynamisch + aFRR*; daarbuiten niet beschikbaar |
| `sensor.bevcc_balans_afrr_importprijs` | Kale aFRR-importprijs van het lopende kwartier |
| `sensor.bevcc_dynamische_prijs` | Kale dynamische (day-ahead) prijs; alleen in kwartieren met dynamische import (attributen `bron`: `Balans` of `EPEX`, en `vermogen`: het geplande vermogen) |
| `sensor.bevcc_balans_exportprijs` | Kale exportprijs van Balans voor het lopende kwartier |
| `binary_sensor.bevcc_prijspiek` | Afnameprijs boven de pauzegrens |
| `binary_sensor.bevcc_ems_import`, `binary_sensor.bevcc_ems_export` | Het EMS importeert of levert al 90 seconden terug uit de thuisaccu |
| `binary_sensor.bevcc_goedkope_import`, `binary_sensor.bevcc_goedkope_export` | Voorwaarden voor een boost (bij export); attribuut `voorwaarden_nu` toont de voorwaarden zonder vertraging |
| `sensor.bevcc_doel` | Wat BEVCC nu wil: `geen`, `pauze` of `boost` (attribuut `reden`: `import` of `export`) |
| `sensor.bevcc_status` | Wat BEVCC gedaan heeft: `rust`, `pauze`, `boost` of `handmatig`; attributen `te_herstellen_modus`, `te_herstellen_stroom` en `ingestelde_stroom` |
| `sensor.bevcc_laadstroom_doel` | Maximale laadstroom (A) die BEVCC nu wil; alleen tijdens een boost met *regelen* of *vaste laadstroom* |
| `select.bevcc_evcc_modus` | Doorgeefluik naar de EVCC-modus van je laadpunt; hier staat ook het logboek van BEVCC |
| `select.bevcc_evcc_max_laadstroom` | Doorgeefluik naar de maximale laadstroom van je laadpunt in EVCC |
| `sensor.bevcc_net_vermogen`, `sensor.bevcc_thuisaccu_vermogen`, `sensor.bevcc_laadvermogen`, `sensor.bevcc_thuisaccu_soc`, `binary_sensor.bevcc_auto_aangesloten`, `binary_sensor.bevcc_auto_laadt` | EVCC-waarden in watt, met vaste tekens (net + = afname, thuisaccu + = ontladen) |
| `sensor.bevcc_min_laadstroom`, `sensor.bevcc_laadfasen` | Minimale laadstroom en aantal fasen van het laadpunt |
| `switch.bevcc_actief` en de instellingen | Zie [Instellingen](#instellingen) |

## Probleemoplossing

**Het instellen weigert: "Het YAML-package van BEVCC 1.x draait nog".** Verwijder
`packages/bevcc.yaml` en herstart Home Assistant (zie
[Overstappen van versie 1](#overstappen-van-versie-1-yaml-package)).

**Home Assistant vraagt om opnieuw in te loggen bij Balans** (melding bij Instellingen).
Met gebruikersnaam en wachtwoord: Balans weigert het wachtwoord, bijvoorbeeld omdat je het
op het dashboard hebt veranderd. Vul het nieuwe in. Met een sessiecookie: de cookie werkt
al 10 minuten niet, meestal omdat de sessie verlopen is. Kies dan voortaan voor
gebruikersnaam en wachtwoord, of leg een nieuwe cookie vast ([docs/cookie.md](docs/cookie.md)).

**Rode balk "Balans-API niet bereikbaar".** BEVCC krijgt geen gegevens van Balans: een
storing, geen internet, of Balans heeft het inloggen veranderd. BEVCC probeert het elke
minuut opnieuw (na een mislukte inlogpoging elke 5 minuten). Blijft het zo terwijl het
dashboard in je browser wel werkt, meld het dan als
[issue](https://github.com/Freekers/BEVCC/issues).

**Rode balk "EVCC-laadpunt niet gevonden".** De entiteit `select.<prefix>_<laadpunt>_mode`
bestaat niet (meer) of is onbereikbaar. Controleer de EVCC-integratie, of pas prefix en
laadpunt aan via BEVCC → ⋮ → *Opnieuw configureren*. Heb je EVCC-entiteiten hernoemd, dan
moeten ook de andere namen uit [Vereisten](#vereisten) kloppen.

**De dashboardkaart vindt de entiteiten niet, nadat je BEVCC aan een ruimte toewees.**
Tot en met versie 2.1 zette Home Assistant dan de naam van de ruimte voor de entiteit-ID's,
zoals `sensor.garage_bevcc_afnameprijs`. Vanaf 2.2.0 gebeurt dat niet meer, maar ID's die al
veranderd zijn, blijven zo. Laat Home Assistant ze na de update opnieuw maken: Instellingen
→ Apparaten en diensten → Entiteiten, selecteer de entiteiten van BEVCC en kies in het menu
⋮ voor het opnieuw maken van de entiteit-ID's. Ze worden dan weer `bevcc_…`, ook met het
apparaat in de ruimte. Pas eigen automatiseringen die de ID met de ruimte gebruiken aan.

**"Configuratiefout: Unknown type encountered: vertical-stack" op het dashboard.** De
dashboardkaart van versie 2.3.0 en ouder staat dan op de plek van een sectie, en daar kent Home
Assistant `vertical-stack` niet. Plak de kaart van versie 2.3.1 of nieuwer op dezelfde plek: die
werkt als kaart en als sectie. Als badge werkt de kaart niet.

**Entiteiten met `_2` aan het eind** (zoals `sensor.bevcc_afnameprijs_2`). Dan bestond de
oude entiteit nog toen je BEVCC toevoegde. Verwijder de oude (Instellingen → Apparaten en
diensten → Entiteiten, status *niet meer geleverd*) en geef de nieuwe de ID zonder `_2`, of
verwijder BEVCC en voeg het opnieuw toe.

**Er komt geen boost.** Kijk op de kaart naar *Doel* en in de geschiedenis naar *Goedkope
import*; het attribuut `voorwaarden_nu` van `binary_sensor.bevcc_goedkope_import` toont de
voorwaarden zonder vertraging. Veelvoorkomende oorzaken: de thuisaccu zit onder de
ondergrens, *Boost bij goedkope import* staat uit, *Boost bij* staat op *alleen aFRR* en er
is geen aFRR-sessie (dynamische import telt dan niet mee), de import is kleiner dan *Boost
min. EMS-vermogen*, de prijs ligt net boven de boostgrens, de vorige boost is minder dan 5
minuten geleden, of EVCC staat niet op Smart.

**Er komt geen boost bij export.** Kijk in de geschiedenis naar *Goedkope export* en naar
de exportprijs en de bron. Veelvoorkomende oorzaken: *Boost bij goedkope export* staat uit,
de prijs ligt boven de exportgrens, de pauze gaat voor (de afnameprijs ligt boven de
pauzegrens), de teruglevering is kleiner dan *Boost min. EMS-vermogen* of komt van
zonnepanelen (de thuisaccu ontlaadt dan niet), de thuisaccu zit onder de ondergrens, het
is een dynamisch exportplan, of EVCC staat niet op Smart.

**De laadstroom verandert niet tijdens een boost.** *Laadstroom bij boost* staat op *vol
vermogen*, of de entiteit `select.<prefix>_<laadpunt>_max_current` van ha-evcc ontbreekt of
is uitgeschakeld. Zet hem aan bij de entiteiten van het laadpunt. Zonder die entiteit
boost BEVCC op vol vermogen.

**Melding "maximale laadstroom niet teruggezet".** EVCC nam de oorspronkelijke waarde
niet over. BEVCC probeert het elke 5 minuten opnieuw; je kunt hem ook zelf in EVCC
terugzetten.

**Er komt geen pauze.** Een pauze komt alleen als de auto echt laadt. Staat de auto
aangesloten maar laadt hij niet, dan laat BEVCC EVCC met rust. Staat *Prijsgrenzen* op
*t.o.v. EPEX-dag*, kijk dan naar `sensor.bevcc_pauzegrens`: die ligt bij de duurste
kwartieren van vandaag.

**Melding "modus niet overgenomen" of "terugzetten mislukt".** EVCC of de integratie
reageerde niet. Controleer of je de modus in EVCC zelf kunt wijzigen vanuit Home
Assistant.

**Oranje balk "Live TenneT-prijs niet beschikbaar of verouderd".** De onbalanspagina is
tijdelijk onbereikbaar, veranderd, of de nieuwste minuut is meer dan 10 minuten oud. Staat
de balk er altijd, controleer dan of de klok van Home Assistant goed staat. Tijdens een
aFRR-sessie of dynamische import rekent BEVCC dan met de prijs van Balans; daarbuiten heeft
BEVCC geen prijs en doet het niets. Blijft het zo, meld het dan als
[issue](https://github.com/Freekers/BEVCC/issues).

**Oranje balk "Niet alle EPEX-prijzen van vandaag zijn bekend".** Met *Prijsgrenzen* =
*t.o.v. EPEX-dag* gebruikt BEVCC dan de vaste grenzen. De EPEX-prijzen komen van Tenergy
en, zolang die de dag nog niet compleet heeft, van energy-charts. Kan Home Assistant
`api.energy-charts.info` bereiken? Onder *Diagnose downloaden* staat bij `energy_charts`
de laatste fout. Blijft het zo, meld het dan als
[issue](https://github.com/Freekers/BEVCC/issues).

**Wat deed BEVCC precies?** Het logboek (op de kaart, of bij `select.bevcc_evcc_modus`)
toont elke pauze, boost en vrijgave met prijs, bron, netvermogen en thuisaccu. Voor een
probleemmelding: Instellingen → Apparaten en diensten → BEVCC → ⋮ → *Diagnose downloaden*
(zonder gebruikersnaam, wachtwoord of cookie). Meer detail in het log van Home Assistant
krijg je met:

```yaml
logger:
  logs:
    custom_components.bevcc: debug
```

## Bekende beperkingen

- BEVCC houdt geen rekening met een vertrektijd of gewenste laadtoestand (SoC). Een pauze
  gaat ook door als een laadplan in EVCC daardoor niet gehaald wordt. Moet je auto
  gegarandeerd op tijd een bepaalde laadtoestand hebben, dan is BEVCC misschien niets
  voor jou.
- BEVCC werkt alleen goed als de prijsgrenzen in EVCC uit staan
  ([Installatie](#installatie), stap 1).
- De Balans-API is niet openbaar: Balans kan hem, of het inloggen, zonder aankondiging
  veranderen of afsluiten. Met een sessiecookie moet je die af en toe vernieuwen.
- De onbalanspagina van Tenergy wordt uitgelezen (*scraping*); een andere opmaak kan de
  live prijs en de EPEX-prijs laten wegvallen. Balans geeft alleen tijdens een aFRR-sessie
  een eigen prijs; daarbuiten heeft BEVCC zonder Tenergy geen prijs.
- Voor de prijsgrenzen t.o.v. de EPEX-dag hangt BEVCC 's ochtends ook af van energy-charts.
  Is die onbereikbaar, dan gelden tot het begin van de middag de vaste grenzen.
- De minuutprijs is een voorlopige waarde. De afrekening van Balans gebruikt de definitieve
  kwartierprijs; die kan anders uitvallen (zie [Boost bij: aFRR, dynamisch of
  onbalans?](#boost-bij-afrr-dynamisch-of-onbalans)).
- Voor dynamische import gebruikt BEVCC de EPEX-prijs, omdat Balans de prijs niet meer
  geeft. Hoe Balans dynamische import precies afrekent (en een kwartier met *Dynamisch +
  aFRR*), staat niet in de API.
- BEVCC stuurt één laadpunt.
- *Regelen op import/export* rekent met 230 V per fase en reageert in stappen van ongeveer
  een halve minuut tot een minuut (BEVCC, EVCC en de auto). Korte pieken in het
  huisverbruik kan de thuisaccu dus nog even opvangen. BEVCC wisselt geen fasen.
- Een boost bij export ziet alleen de teruglevering die overblijft naast huis en auto. Neemt
  de auto de hele omvormer, dan stopt de boost na 2 minuten (zie [Boost bij
  export](#boost-bij-export)). Een dynamisch exportplan heeft in de API geen prijs; BEVCC
  boost dan niet bij export.
- De energiebelasting is die van de eerste schijf (tot 10.000 kWh per jaar). Zonder salderen
  telt alle afname mee, ook die voor de handel met de thuisaccu. Kom je daarboven, dan betaal je
  over de rest minder: in 2027 € 0,08206 per kWh incl. btw. Vul dat dan zelf in bij
  *Energiebelasting*.
- De teruggave van energiebelasting over stroom die via de thuisaccu weer wordt teruggeleverd,
  zit niet in de exportprijs (zie [Boost bij export](#boost-bij-export)).
- Je instellingen uit versie 1 gaan alleen vanzelf mee als je BEVCC binnen 7 dagen na het
  verwijderen van het package toevoegt.
- Getest met één opstelling: EVCC met een Alfen-laadpaal en een thuisbatterij met het
  Balans-EMS. Werkt het bij jou anders, [meld het](https://github.com/Freekers/BEVCC/issues).

## Ontwikkelen en testen

De integratie staat in [`custom_components/bevcc`](custom_components/bevcc). De bronnen
(`bronnen.py`: Balans-API en Tenergy) en de beslissingen (`logica.py`) zijn gewone Python
zonder Home Assistant; de rest koppelt ze aan Home Assistant.

```bash
pip install -r requirements-dev.txt
yamllint --strict .
pytest
```

De tests draaien tegen synthetische testgegevens in [`tests/fixtures`](tests/fixtures)
(geen echte accountgegevens): de bronnen en beslissingen los, en de integratie in een
echte Home Assistant via `pytest-homeassistant-custom-component` (Python 3.14). Zonder dat
pakket worden alleen de integratietests overgeslagen. Bij elke push draaien GitHub Actions
daarnaast *hassfest* (de controle van Home Assistant) en de controle van HACS.

Het icoon staat in [`custom_components/bevcc/brand`](custom_components/bevcc/brand)
(`icon.png` van 256 en `icon@2x.png` van 512 pixels; Home Assistant 2026.3 en nieuwer
toont het). De bron is [`docs/icoon.svg`](docs/icoon.svg).

Bijdragen zijn welkom via issues en pull requests. Plak daarbij nooit je wachtwoord, je
cookie of ruwe API-antwoorden met accountgegevens.

Een nieuw jaar: zet de nieuwe energiebelasting in `Instellingen`
([`logica.py`](custom_components/bevcc/logica.py)) en voeg de oude standaardwaarde toe aan
`verlopen` ([`number.py`](custom_components/bevcc/number.py)), zodat bestaande installaties
vanzelf meegaan. Pas ook de terugvalwaarde op de dashboardkaart en de voorbeelden in deze README
aan.

Een nieuwe versie uitbrengen: verhoog de versie in
[`manifest.json`](custom_components/bevcc/manifest.json) en `VERSIE` in
[`const.py`](custom_components/bevcc/const.py), zet de wijzigingen bovenaan de
[CHANGELOG](CHANGELOG.md) en maak op GitHub een release met tag `vX.Y.Z`. HACS vergelijkt
de tag met de versie in `manifest.json`; de workflow *Release-controle* controleert dat ze
gelijk zijn.

## Dankwoord

- De Tweakers-community rond Balans Energie, voor de uitleg over de prijsberekening en het
  uitzoeken van de API-wijzigingen.
- [EVCC](https://evcc.io) en [ha-evcc van marq24](https://github.com/marq24/ha-evcc).
- [energy-charts](https://energy-charts.info) van Fraunhofer ISE, voor de EPEX-prijzen van
  de hele dag (gegevens Bundesnetzagentur | SMARD.de, CC BY 4.0).

## Licentie

[MIT](LICENSE). Je mag BEVCC vrij gebruiken, aanpassen en delen, zolang de licentietekst
erbij blijft. Er is geen garantie.

## Disclaimer

BEVCC is een onafhankelijk fanproject. Het is niet officieel en niet gemaakt,
gecontroleerd, goedgekeurd of ondersteund door Balans Energie, en is op geen enkele manier
gelieerd aan Balans Energie. *Balans Energie* is een handelsmerk van Balans Energie; de
naam wordt alleen gebruikt om aan te geven met welke dienst BEVCC samenwerkt. Hetzelfde
geldt voor de namen van TenneT, Tenergy, EPEX, energy-charts, EVCC en andere genoemde
partijen.

BEVCC gebruikt een niet-openbare API van het Balans-dashboard, een openbare webpagina met
onbalans- en EPEX-prijzen en, met de prijsgrenzen t.o.v. de EPEX-dag, de openbare API van
energy-charts. Ze kunnen alle drie zonder aankondiging veranderen of verdwijnen.
BEVCC stuurt je laadpunt aan en kan daardoor laden pauzeren of op vol vermogen zetten.

**Gebruik op eigen risico.** De makers zijn niet aansprakelijk voor schade, hogere
energiekosten, een niet geladen auto of andere gevolgen van het gebruik van BEVCC.
Controleer zelf je instellingen, laadsessies en facturen. Voor vragen over je contract,
prijzen of factuur kun je alleen bij Balans Energie terecht.
