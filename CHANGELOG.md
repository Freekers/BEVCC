# Wijzigingen

Alle noemenswaardige wijzigingen in BEVCC. Versies volgen
[Semantic Versioning](https://semver.org/lang/nl/): een nieuwe hoofdversie
(2.0.0) betekent dat je iets moet aanpassen (bijvoorbeeld je installatie of je
dashboard); dat staat dan bij die versie.

## [2.3.1] - 2027-01-01

### Opgelost

- **Dashboardkaart: "Configuratiefout: Unknown type encountered: vertical-stack".** De kaart
  werkte alleen als kaart, niet als je er de YAML van een hele sectie mee verving. Nu werkt
  dezelfde inhoud op beide plekken. Zag je deze melding, plak de kaart dan opnieuw. Werkt je
  kaart van 2.3.0 al, dan hoef je niets te doen.

## [2.3.0] - 2027-01-01

De tarieven en regels van 2027. **Gebruik je *Boost bij goedkope export* met vaste prijzen,
controleer dan je grens:** hij betekent nu iets anders (zie hieronder).

### Gewijzigd

- **Energiebelasting 2027: € 0,10650** per kWh incl. btw (€ 0,08802 zonder btw, eerste schijf;
  was € 0,11085). Dit gaat vanzelf: staat er nog de standaardwaarde van 2026, dan wordt die
  bijgewerkt. Heb je zelf een ander bedrag ingevuld, dan blijft dat staan.
- **Leverkosten: blijven € 0,02** per kWh incl. btw. Balans noemt dat bedrag nog steeds.
- **Exportprijs zonder energiebelasting en btw.** Het salderen is op 1 januari 2027 gestopt. De
  exportprijs (`sensor.bevcc_exportprijs`) is nu wat je voor een teruggeleverde kWh krijgt: de
  kale prijs min € 0,0165 leverkosten (was: dezelfde formule als de afnameprijs).
  - *Boost bij export onder* vergelijkt met die nieuwe prijs. Je ingestelde grens blijft staan,
    maar ligt daardoor bij een hogere kale prijs: € 0,30 was ongeveer 140 €/MWh en is nu
    ongeveer 317 €/MWh. Zie de omrekentabel bij
    [Boost bij export](README.md#boost-bij-export).
  - De standaardwaarde voor nieuwe installaties is € 0,15 (was € 0,30).
  - Met *t.o.v. EPEX-dag* verandert er niets: de exportgrens rekent met dezelfde formule mee en
    blijft op dezelfde plek in de dag.
- Dashboardkaart: rekent de exportgrens om met de nieuwe formule, en waarschuwt vanaf welke
  exportprijs de pauze voorgaat. Plak de kaart opnieuw; de oude toont een verkeerde kale prijs
  bij de exportgrens.

### Opgelost

- **Onmogelijke onbalansprijzen tellen niet.** Op 7 december 2026 gaf Tenergy even een onzinnig
  hoog getal door; BEVCC zou daarop pauzeren. Een prijs boven 15.000 €/MWh (of onder −15.000),
  de Europese prijsgrens, slaat BEVCC nu over. Met dank aan
  [BEdashboard](https://github.com/DonDerOp/BEdashboard), dat dit als eerste oploste.
- Tijdens een prijspiek start er geen boost meer. Voorheen kon BEVCC een boost starten en meteen
  weer pauzeren zodra de auto laadde, bijvoorbeeld bij goedkope dynamische import terwijl de
  onbalansprijs hoog was.
- Tests: `habluetooth` vastgezet op de versie van Home Assistant; met een nieuwere startte geen
  enkele test.

## [2.2.1] - 2026-12-06

### Opgelost

- **EVCC ouder dan 0.316.** Tot versie 0.316 (september 2026) had EVCC de modi *PV* en
  *Min+PV* in plaats van *Smart*. BEVCC kende alleen *Smart*: met een oudere EVCC pauzeerde
  het alleen vanuit *Snel* en boostte het nooit, zonder melding. BEVCC behandelt *PV* en
  *Min+PV* nu als *Smart*: het pauzeert en boost ook vanuit die modi, en zet daarna de
  modus terug die er stond. Met EVCC 0.316 of nieuwer verandert er niets.
- Dashboardkaart: tijdens een boost staat er naar welke modus EVCC daarna teruggaat, in
  plaats van altijd *smart*. Plak de kaart opnieuw als je dat wilt zien.

## [2.2.0] - 2026-12-06

### Toegevoegd

- **Laadpunt kiezen bij het instellen.** BEVCC zoekt de EVCC-laadpunten zelf op in Home
  Assistant en toont ze in een keuzelijst; met één laadpunt staat dat al gekozen. Het
  EVCC-prefix en het laadpunt zelf invullen hoeft alleen nog als BEVCC geen laadpunt vindt.
  Dat geldt ook voor *Opnieuw configureren*.

### Gewijzigd

- **Prijsgrenzen t.o.v. de EPEX-dag** in plaats van t.o.v. het lopende EPEX-kwartier. Een
  grens is nu een plek tussen de goedkoopste (0 %) en de duurste (100 %) EPEX-kwartierprijs
  van vandaag: *Boost onder (EPEX-dag)* (standaard 10 %), *Boost bij export onder
  (EPEX-dag)* (standaard 20 %) en *Pauze boven (EPEX-dag)* (standaard 80 %). Een grens
  t.o.v. het lopende kwartier bewoog met de prijs mee: op een dure dag als 3 december 2026
  mocht een boost om 18:00 nog tot ongeveer € 1,00/kWh, terwijl de nacht € 0,40 kostte. Zie
  [Prijsgrenzen](README.md#prijsgrenzen-vast-of-tov-de-epex-dag).
  - De keuze heet nu *t.o.v. EPEX-dag*; wie *t.o.v. EPEX* had gekozen, houdt die keuze.
  - De drie oude percentages (`number.bevcc_pauze_boven_t_o_v_epex`,
    `number.bevcc_boost_onder_t_o_v_epex` en `number.bevcc_boost_bij_export_onder_t_o_v_epex`)
    zijn vervangen door `number.bevcc_pauze_boven_epex_dag`,
    `number.bevcc_boost_onder_epex_dag` en `number.bevcc_boost_bij_export_onder_epex_dag`, met
    de standaardwaarden. De oude verdwijnen vanzelf. Gebruik je ze in een eigen automatisering,
    pas die dan aan.
  - De pauzegrens zakt nooit onder de boostgrens.
  - De EPEX-prijzen van vandaag komen van Tenergy. Die toont alleen tot ongeveer 11 uur
    vooruit; tot het begin van de middag haalt BEVCC de prijzen van vandaag daarom op bij
    [energy-charts](https://energy-charts.info) (Fraunhofer ISE): één keer per dag, en alleen
    met *t.o.v. EPEX-dag*. Home Assistant moet dan ook `api.energy-charts.info` kunnen
    bereiken.
  - Kent BEVCC minder dan 90 % van de kwartierprijzen van vandaag, dan gelden de vaste
    grenzen (`bron`: `vast (EPEX onbekend)`).
  - `sensor.bevcc_epex_prijs` heeft nieuwe attributen `laagste_vandaag` en `hoogste_vandaag`.
- *Boost bij*: de keuze *aFRR + onbalans* heet nu **aFRR + dynamisch + onbalans**. Het gedrag
  is hetzelfde; die keuze telde dynamische import altijd al mee, maar de naam liet dat weg.
  Een gekozen *aFRR + onbalans* gaat vanzelf over. Gebruik je de oude naam in een eigen
  automatisering, pas die dan aan.
- Dashboardkaart: de drie nieuwe percentages, en de kop toont de goedkoopste en de duurste
  EPEX-prijs van vandaag. Plak de kaart opnieuw.

### Opgelost

- **Entiteit-ID's met de naam van een ruimte.** Wees je het apparaat BEVCC toe aan een
  ruimte, dan zette Home Assistant de naam van die ruimte voor nieuwe of opnieuw gemaakte
  entiteit-ID's (zoals `sensor.garage_bevcc_afnameprijs`), en vond de dashboardkaart ze niet
  meer. De ID's blijven nu altijd `bevcc_…`. Zijn ze bij jou al veranderd, zie dan
  [Probleemoplossing](README.md#probleemoplossing).

## [2.1.1] - 2026-12-05

### Toegevoegd

- Een eigen icoon voor BEVCC, in Instellingen → Apparaten en diensten en in HACS (vanaf Home
  Assistant 2026.3).

### Gewijzigd

- Dashboardkaart: *Boost bij* en *Prijsgrenzen* staan bovenaan de instellingen, onder een
  kop *Instellingen*. De EVCC-modus staat bij de toestand. Plak de kaart opnieuw om dit te
  zien.
- README: de dashboardkaart is optioneel. BEVCC werkt ook zonder; alle instellingen staan
  ook op de pagina van het apparaat BEVCC.

## [2.1.0] - 2026-12-05

### Toegevoegd

- **Inloggen met gebruikersnaam en wachtwoord** van het Balans-dashboard, in plaats van
  een sessiecookie uit de ontwikkelhulpmiddelen van je browser. BEVCC logt zelf in en
  logt opnieuw in als de sessie verloopt; je hoeft geen cookie meer te vernieuwen. Het
  wachtwoord gaat alleen naar `dashboard.balansenergie.nl`. Weigert Balans het wachtwoord
  (bijvoorbeeld na een wijziging), dan vraagt Home Assistant om het nieuwe. Na een
  mislukte inlogpoging wacht BEVCC 5 minuten, zodat het account niet geblokkeerd raakt.
- De sessiecookie blijft beschikbaar als geavanceerde keuze, voor wie geen wachtwoord in
  Home Assistant wil zetten.

### Gewijzigd

- Instellen, *Opnieuw configureren* en opnieuw inloggen beginnen met de keuze hoe BEVCC
  inlogt. Een bestaande installatie met een cookie blijft werken; verloopt de cookie, dan
  kun je meteen overstappen op gebruikersnaam en wachtwoord. Overstappen kan ook nu al via
  BEVCC → ⋮ → *Opnieuw configureren*.
- BEVCC gebruikt voor Balans een eigen verbinding zonder gedeelde cookies: de cookies van
  Balans komen niet in de gedeelde sessie van Home Assistant.
- De diagnose laat ook de gebruikersnaam en het wachtwoord weg, en noemt hoe BEVCC inlogt.

## [2.0.0] - 2026-12-05

BEVCC is nu een **integratie** voor Home Assistant, te installeren via HACS, in plaats
van een YAML-package. Instellen gaat via de gebruikersinterface; `secrets.yaml` en
`packages/bevcc.yaml` zijn niet meer nodig. **Overstappen vraagt een paar stappen: zie
[Overstappen van versie 1](README.md#overstappen-van-versie-1-yaml-package) in de README.**

### Toegevoegd

- Instellen via *Instellingen → Apparaten en diensten*: Balans-cookie, EVCC-prefix en
  laadpunt, met controle bij het invullen. Werkt de cookie 10 minuten niet, dan vraagt
  Home Assistant om een nieuwe (in plaats van een melding). Prefix, laadpunt en cookie
  wijzig je via *Opnieuw configureren*. *Diagnose downloaden* voor een probleemmelding
  (zonder cookie).
- **Prijsgrenzen vast of t.o.v. EPEX** (`select.bevcc_prijsgrenzen`): pauze, boost en boost
  bij export als percentage boven of onder de all-in EPEX-prijs van het kwartier
  (standaard +20 %, −20 % en −10 %), bijvoorbeeld 'pauze als de prijs 20 % boven EPEX
  ligt'. Zonder EPEX-prijs gelden de vaste grenzen. De pauzegrens zakt niet onder € 0,00:
  ook bij een negatieve EPEX-prijs pauzeert BEVCC nooit terwijl je betaald krijgt om af te
  nemen. De EPEX-prijs komt van dezelfde pagina van Tenergy als de onbalansprijs. Nieuwe sensoren: `sensor.bevcc_epex_prijs`,
  `sensor.bevcc_pauzegrens`, `sensor.bevcc_boostgrens` en `sensor.bevcc_exportgrens` (de
  grenzen die nu gelden).
- **Laadstroom bij boost** (`select.bevcc_laadstroom_bij_boost`): *vol vermogen*, *regelen op
  import/export* (de regeling uit 1.4) of *vaste laadstroom* (`number.bevcc_vaste_laadstroom`).
- Hoofdschakelaar `switch.bevcc_actief` (was: de automatisering *BEVCC prijssturing* aan/uit).
  Uitzetten tijdens een pauze of boost zet EVCC meteen terug.
- Verwijder je BEVCC tijdens een pauze of boost, dan zet BEVCC EVCC eerst terug.

### Gewijzigd

- **Balans-API van 20 november 2026**: in ingeplande dynamische kwartieren geeft Balans
  geen prijs meer (`day_ahead_import: null`). BEVCC herkent dynamische import nu aan het
  plan (`dayAheadPlans`, nieuw: `binary_sensor.bevcc_dynamische_import`) en vult de prijs
  aan met de EPEX-prijs. Versie 1.4 zag dynamische import sinds 20 november niet meer.
- Bij de overstap neemt BEVCC je instellingen over uit de helpers van versie 1, zolang Home
  Assistant die nog kent (tot 7 dagen na het verwijderen van het package). Het instellen
  ruimt de achtergebleven entiteiten van het package op, zodat de integratie dezelfde
  entiteit-ID's krijgt (geen `sensor.bevcc_afnameprijs_2`). Draait het package nog, dan
  weigert het instellen.
- Andere entiteit-ID's voor de instellingen (`number.`, `select.`, `switch.` in plaats van
  `input_…`) en de status (`sensor.bevcc_status`); zie de tabel in de README. Nieuwe
  dashboardkaart.
- Updates via HACS. De eigen updatecontrole van BEVCC (`sensor.bevcc_versie`,
  `sensor.bevcc_laatste_versie`, `binary_sensor.bevcc_update_beschikbaar`) is weg.
- De sturing is Python in plaats van templates en automatiseringen. Het gedrag is gelijk;
  de tests van versie 1 draaien met dezelfde situaties en getallen.
- *Dynamisch + aFRR* zonder gemengde prijs van Balans: de kwartierprijs is het gemiddelde,
  zoals Balans hem toonde.

### Verwijderd

- `packages/bevcc.yaml`, `secrets.example.yaml` en de automatiseringen van versie 1.

## [1.4.1] - 2026-11-18

De live onbalansprijs komt nu uit de grafiekdata op de pagina van Tenergy, met een echt
tijdstip per minuut. Lukt dat niet, dan uit de tabel, zoals eerder.

### Gewijzigd

- `sensor.bevcc_tennet_onbalans` leest de minuutwaarden met tijdstip uit de grafiekdata van
  de pagina. Nieuwe attributen: `tijdstip` (ms sinds 1970) en `bron` (`grafiek` of
  `tabel`). Een vooruitgeschoven laatste punt op de pagina telt niet.
- De controle op een verouderde prijs (10 minuten) gebruikt dat tijdstip. Home Assistant
  hoeft daarvoor niet meer in de tijdzone Europe/Amsterdam te staan.
- Negatieve prijzen komen uit de grafiekdata als gewone getallen; de tabel blijft als
  terugval, met de bestaande controle op het minteken.

## [1.4.0] - 2026-11-17

Laadstroom regelen tijdens een boost, en boosten bij goedkope teruglevering. Beide staan
standaard uit; zonder ze aan te zetten werkt BEVCC zoals in 1.3.

### Toegevoegd

- **Laadstroom regelen bij boost** (`input_boolean.bevcc_laadstroom_regelen`): tijdens een
  boost zet BEVCC de maximale laadstroom van EVCC
  (`select.<prefix>_<laadpunt>_max_current`) zo, dat de auto niet meer neemt dan er naar de
  thuisaccu gaat. Zo ontlaadt een auto van 10 kW de thuisaccu niet meer tijdens een import
  van 5 kW. Na de boost komt de oorspronkelijke maximale stroom terug. Met de regeling
  start een boost alleen als de auto minstens op zijn minimale stroom kan laden, en stopt
  hij als de thuisaccu toch 2 minuten lang meer dan 1 kW ontlaadt.
- **Boost bij export** (`input_number.bevcc_boost_export_onder`, all-in): verkoopt het EMS
  stroom uit de thuisaccu voor deze prijs of minder, dan zet BEVCC EVCC op Snel zodat de
  auto die stroom krijgt. Met `input_boolean.bevcc_boost_export_negeer_ondergrens` geldt de
  accu-ondergrens daarbij niet. De boost loopt door zolang het net nog meer dan 0,2 kW
  terugkrijgt: buiten de handel dekt het EMS de auto ook uit de thuisaccu, en dat is alleen
  van een teruglevering te onderscheiden zolang er iets teruggeleverd wordt.
- Nieuwe entiteiten: `binary_sensor.bevcc_afrr_exportsessie`,
  `binary_sensor.bevcc_dynamische_export`, `sensor.bevcc_balans_exportprijs`,
  `sensor.bevcc_exportprijs` (all-in, zelfde formule als de afnameprijs; attribuut `kaal`),
  `binary_sensor.bevcc_ems_export`,
  `binary_sensor.bevcc_goedkope_export`, `sensor.bevcc_laadstroom_doel`,
  `select.bevcc_evcc_max_laadstroom`, `sensor.bevcc_min_laadstroom`,
  `sensor.bevcc_laadfasen` en de automatisering *BEVCC laadstroomregeling*.
- `sensor.bevcc_doel` heeft het attribuut `reden` (`import` of `export`).

### Gewijzigd

- **Balans-API van 18 november 2026.** Balans geeft alleen nog de prijzen die voor jouw EMS
  gelden (aFRR-importprijs tijdens een sessie, dynamische prijs), niet meer de
  onbalansprijzen. Daardoor was `sensor.bevcc_balans_kwartierprijs` altijd *niet
  beschikbaar* (ook in 1.3). Die toont nu weer de prijs van Balans tijdens een aFRR-sessie
  of dynamische import; daarbuiten is hij niet beschikbaar. De sessieherkenning en de
  live TenneT-prijzen werkten gewoon door. Valt TenneT weg buiten een sessie of dynamische
  import, dan heeft BEVCC geen terugvalprijs meer en doet het niets.
- **Verouderde TenneT-prijs telt niet.** Is de nieuwste minuut op de onbalanspagina meer dan
  10 minuten oud, dan is `sensor.bevcc_tennet_onbalans` niet beschikbaar en beslist BEVCC
  niet op een oude prijs. Home Assistant moet daarvoor in de tijdzone Europe/Amsterdam
  staan.
- **Boost aan/uit met een schakelaar** (`input_boolean.bevcc_boost_import`,
  `input_boolean.bevcc_boost_export`) in plaats van *Boost onder* op − € 0,50. Prijzen
  kunnen negatief zijn (bij onbalans soms honderden euro's per MWh onder nul), dus elke
  grens is een geldige prijs. *Boost onder* en *Boost bij export onder* mogen nu tot
  − € 2,00 all-in: zo kun je bijvoorbeeld alleen boosten als je betaald krijgt om af te
  nemen.
- Bijwerken gaat vanzelf: na de herstart staat *Boost bij goedkope import* aan als boost in
  1.3 aan stond (ook met een negatieve grens). Stond *Boost onder* op − € 0,50 (uit), dan
  gaat de schakelaar uit en krijgt de grens weer € 0,20. Nieuwe instellingen krijgen voortaan
  eenmalig een beginwaarde (`input_text.bevcc_instellingen_versie`).
- De TenneT-tabel wordt ook gelezen als een negatieve prijs met een typografisch minteken
  (−) staat.
- *Boost min. EMS-import* heet nu *Boost min. EMS-vermogen*: het geldt ook voor de start
  van een boost bij export. Entiteit en waarde blijven hetzelfde.
- Het logboek noemt ook het laadvermogen van de auto.
- *Standaardwaarden herstellen* zet ook de nieuwe instellingen uit.

## [1.3.0] - 2026-11-06

Ondersteuning voor dynamische (day-ahead) import van Balans, in het Balans-dashboard
*Dynamisch*.

### Toegevoegd

- `sensor.bevcc_balans_dynamisch_prijs`: de dynamische prijs van het lopende kwartier.
- `sensor.bevcc_boostprijs`: de prijs waarop BEVCC een boost beslist. In een kwartier met
  alleen dynamische import is dat de dynamische prijs, anders de afnameprijs.
- *Boost bij* heeft een nieuwe keuze *aFRR + dynamisch*: ook boosten tijdens dynamische
  import. *aFRR + onbalans* telt dynamische import nu ook mee en start daar direct. De
  standaard blijft *alleen aFRR*; je huidige keuze blijft staan.

### Gewijzigd

- `sensor.bevcc_balans_kwartierprijs` toont de prijs zoals het Balans-dashboard, ook
  *Dynamisch* en *Dynamisch + aFRR*.
- De afnameprijs (pauze en dashboard) gebruikt de dynamische prijs niet: dat volume is al
  ingekocht, dus een pauze bespaart daar niets op. In een kwartier met dynamisch + aFRR
  beslist de aFRR-prijs, zoals in 1.2.
- Het logboek noemt bij een boost de boostprijs en de bron.
- Tests en testgegevens bijgewerkt voor de nieuwe vorm van de Balans-API (`dayAheadPlans`,
  `missing_bid`, `checkedAt`).

## [1.2.1] - 2026-10-26

Na een boost wacht BEVCC 5 minuten voordat een nieuwe boost kan starten. De boost
verandert zelf de vermogens die BEVCC meet (het EMS reageert op de auto); zonder die rust
kan een boost steeds aan- en uitgaan.

## [1.2.0] - 2026-10-23

Boost stopt nu wanneer de import van het net onder de 'Boost min. EMS-import' − 1 kW daalt, maar nooit minder dan 0 kW.

## [1.1.0] - 2026-10-23

Update mechanisme verbeterd

## [1.0.0] - 2026-10-23

Eerste publieke versie.

### Toegevoegd

- Pauze (EVCC-modus Uit) bij een prijspiek, alleen terwijl de auto laadt, en daarna
  terug naar de modus die er stond (Smart of Snel).
- Boost (EVCC-modus Snel) tijdens goedkope EMS-import, alleen vanuit Smart, met een
  ondergrens voor de laadtoestand van de thuisaccu.
- Keuze 'Boost bij': alleen tijdens aFRR-importsessies of ook bij onbalans-import.
- Prijs per minuut: aFRR-importsessie uit de Balans-API gecombineerd met de live
  onbalansprijs (Tenergy), met terugval op de kwartierprijs van Balans.
- Ingebouwde TenneT-onbalansprijs (`sensor.bevcc_tennet_onbalans`).
- EVCC-koppeling via `bevcc_evcc_prefix` en `bevcc_evcc_laadpunt` in secrets.yaml.
- Instelbare energiebelasting en leverkosten; instellingen blijven bewaard bij updates.
- Meldingen: Balans-API onbereikbaar (verlopen cookie), modus niet overgenomen,
  terugzetten mislukt, nieuwe BEVCC-versie beschikbaar.
- Nederlandstalige dashboardkaart.
- Tests (pytest) en controle met yamllint en de configuratiecontrole van Home Assistant.
