<div align="center">
<img src="custom_components/hyundai_controller/brand/icon@2x.png" width="100" alt="Termic Hub">
<h1>Termic Hub</h1>
<p><strong>Controlul surselor de căldură și analiza termică a locuinței, într-o singură integrare Home Assistant.</strong><br>
Heating-source control and home thermal analysis in one Home Assistant integration.</p>

[![Latest release](https://img.shields.io/github/v/release/mirel2505/hyundai-pdc-controller?style=flat-square&label=Release&color=0a6578)](https://github.com/mirel2505/hyundai-pdc-controller/releases/latest) [![License](https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square)](LICENSE) [![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.11+-18BCF2?style=flat-square&logo=homeassistant&logoColor=white)](https://www.home-assistant.io/integrations/marketplace/)

[![Open in Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=mirel2505&repository=hyundai-pdc-controller&category=integration)
[![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hyundai_controller)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-Support%20development-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/rmirel2505o)

[🇷🇴 Română](#română) · [🇬🇧 English](#english) · [Capturi / Screenshots](#capturi--screenshots) · [Releases](https://github.com/mirel2505/hyundai-pdc-controller/releases) · [Issues](https://github.com/mirel2505/hyundai-pdc-controller/issues)
</div>

---

## Română

Termic Hub reunește AHS Control și ThermelYVO într-un panou local, cu două secțiuni: **Surse de căldură** și **Termoreglare**. Controlezi echipamentele prin acțiuni explicite și înțelegi cum răspunde instalația la vreme, debite și temperaturi.

### Ce oferă

| Surse de căldură | Termoreglare |
|---|---|
| Hyundai prin ESPHome 3DStar/Modbus, Ariston Genus One+ Wi-Fi opțional | Etaje, camere, zone, distribuitoare și circuite IPAT |
| Mod manual/compensare meteo, selectarea sursei și praguri AHS cu confirmare | Temperatură, țintă de confort, umiditate, senzori de suprafață |
| Tur/retur, frecvență compresor actuală/cerută, degivrări, consum | Recomandări de echilibrare hidraulică și termică, jurnal de intervenții |
| Analiza COP, consumului, comutărilor și comportamentului surselor, când există date suficiente | Analiză inerție, curbe, comparații, costuri hibride, profiluri și rapoarte |
| Configurare separată a surselor | Configurare avansată și reset cu arhivă exportabilă sau învățare nouă |

Interfață română/engleză în Termoreglare, mod Utilizator/Expert, design comun albastru petrol și auriu. Datele sunt procesate și stocate local în Home Assistant. Senzorii și limitele de măsurare trebuie configurați; estimările nu sunt măsurători certificate. Termoreglare **nu execută automat** recomandările și nu garantează economii.

### Echilibrarea instalației, pas cu pas

Termic Hub monitorizează răspunsul termic al casei și oferă direcții consultative lângă fiecare debitmetru. Nu acționează distribuitorul și nu inventează valori în L/min atunci când datele nu susțin un calcul cantitativ.

1. Înregistrează referința inițială a tuturor circuitelor și debitul sursei.
2. Colectează minimum 48 de ore de date după ultimul reglaj complet. Analiza continuă dacă amâni intervenția, fără un ciclu care expiră automat.
3. Verifică recomandările din **Termoreglare → Circuite** și condițiile în care au fost obținute.
4. Alege **Continuă monitorizarea** sau **Începe reglajele**. Efectuează toate reglajele fizice înainte de a citi din nou debitmetrele.
5. După stabilizarea debitului, introdu toate citirile finale, inclusiv ale buclelor neatinse; marchează circuitele reglate direct și apasă **Finalizează reglajele**. Noua perioadă de analiză pornește la salvare, fără ștergerea istoricului.

Senzorii comuni compatibili nu mai blochează direcțiile pe circuitele asociate. Analiza meteo compară intervalele relevante; golurile de date și perioadele de revenire sunt tratate explicit. Temperatura constantă este un avertisment, nu un defect demonstrat. O referință cu date suspecte sau insuficiente poate fi exclusă temporar, fără a bloca automat restul camerelor. Recomandările depind în continuare de calitatea datelor și de regimul instalației.

### Ce este nou în seria 0.7.2x

| Versiune | Îmbunătățire |
|---|---|
| 0.7.23 | Analiză relativă adaptivă, sursă principală și tratarea golurilor de observații |
| 0.7.24 | Direcții pe circuite cu senzori comuni; propuneri de verificare manuală |
| 0.7.25 | Reevaluarea consultativă după 48 h, inclusiv după intervenții pe mai multe circuite |
| 0.7.26 | Sesiune persistentă de reglaj, salvare completă a distribuitorului și monitorizare continuă |
| 0.7.27 | Avertismente locale pentru temperaturi constante; izolarea referințelor cu date problematice |
| 0.7.28 | Poziția «deschis complet» per circuit; referință termică automată ±0,5 °C |
| 0.7.29 | Analiză nocturnă configurabilă și raport zi/noapte; monitorizare cumulativă orară |
| 0.7.30 | Robustețe: salturi de contor implauzibile excluse și marcate, flacără necunoscută păstrată necunoscută, avertisment la pornire dacă pragurile AHS diferă, notificare când analiza de 48 h e gata, salvări atomice și mai rare, panou mai rapid și doar pentru administratori |
| 0.7.31 | Regim pompă persistent: „Heating” neschimbat nu mai e respins ca necunoscut (prospețimea comunicației se dovedește din debit/frecvență/tur-retur), nopțile deja colectate se validează retroactiv cu debitul stocat (marcat ca dovadă debit), panoul spune cauza exactă când lipsește dovada regimului, avertisment înainte ca istoricul ciclului să iasă din retenția de 14 zile |
| 0.7.32 | Schimbarea senzorului de temperatură al unei camere nu mai resetează ciclul de echilibrare: istoricul și recomandările rămân, schimbarea e marcată transparent, încrederea scade temporar doar pentru camera afectată, iar panoul avertizează dacă noul senzor diferă mult de cel vechi; epocile deja resetate de o schimbare de senzor se recuperează din istoricul stocat |
| 0.7.33 | Butoanele „senzorul e bun” / „exclude camera” funcționează (comanda lipsea din lista permisă a panoului); un eșantion curent lipsă nu mai anulează verdictul nopților complete, direcția și încrederea sunt vizibile lângă fiecare debitmetru, iar camerele fără direcție spun exact de ce și când pot decide |
| 0.7.34 | Debit total Modbus live în funcționare și la reglaje: plutitoarele urmează debitul real la secundă, fără cache vechi; un debit neschimbat nu mai e respins ca „prea vechi” cât entitatea e disponibilă și comunicația e dovedită; salvarea reglajului spune exact ce circuit nu are bifat „Reglat fizic”, citirile introduse rămân la eroare și la repornirea măsurării; formularul de reglaje arată lângă fiecare circuit recomandarea înghețată la deschiderea sesiunii (crește/scade/lasă așa, cu încrederea), salvată în jurnal lângă ce s-a reglat fizic |
| 0.7.35 | Debitmetrele se pot citi pe oricare scală fizică: 1–6 l/min sau 0,25–1,5 GPM (galoane americane pe minut), cu unitatea aleasă per circuit în formularul de reglaje, conversie automată și totalul distribuitorului afișat în l/min și GPM; jurnalul păstrează valoarea și unitatea citite fizic, intern rămâne l/min fără resetarea datelor. Debitmetrele ilustrate arată ca cele reale, înfrumusețate grafic (tub roz/violet, plutitor roșu, capac roșu): scala l/min 1–6 în stânga tubului și scala GPM 0,25–1,5 în dreapta, cu unitățile scrise deasupra scalelor, ambele de sus în jos; plutitorul coboară când debitul crește și urcă când scade, live și proporțional la toate circuitele după debitul total Modbus, afișat modest în stânga în m³/h |
| 0.7.36 | Analiza nocturnă se judecă pe cameră, nu pe intersecția tuturor camerelor: fiecare cameră își folosește eșantioanele ei, o noapte parțială contează proporțional și scade doar încrederea camerei respective, iar o cameră cu date puține rămâne neclară singură, fără să blocheze verdictul celorlalte; pragul de direcție ±0,5 °C, intervalul 18:00–08:00 și redistribuirea de la circuitele deschise complet rămân neschimbate |

[Ultimele versiuni publicate](https://github.com/mirel2505/hyundai-pdc-controller/releases) · [Istoricul complet al versiunilor](docs/ISTORIC-VERSIUNI.md)

### Instalare și actualizare

1. Fă un backup complet Home Assistant.
2. Apasă butonul **Open in Home Assistant Marketplace**. Dacă repository-ul nu este încă adăugat, confirmă adăugarea lui ca Integration.
3. Instalează ultima versiune stabilă și repornește Home Assistant. Dacă actualizezi AHS Control, păstrează integrarea existentă.
4. La instalare nouă, apasă **Add integration** după descărcarea componentei și selectează bridge-ul 3DStar compatibil. Deschide Termic Hub din bara laterală.
5. Configurează entitățile, sursele și topologia casei. Pentru ThermelYVO separat RC5, verifică mai întâi funcționarea; dezactivează (nu șterge) integrarea veche, apoi confirmă migrarea în Termoreglare. Verifică istoricul înainte de eliminarea vechii integrări.

[Versiune stabilă și note de actualizare](https://github.com/mirel2505/hyundai-pdc-controller/releases/latest) · [Migrare și detalii tehnice](TERMIC_HUB_MIGRATION.md)

### Compatibilitate și limite

Necesită Home Assistant și entitățile echipamentului deja disponibile. Controlul specific este destinat Hyundai/3DStar și Ariston compatibile; Termoreglare poate analiza și alte tipuri de surse declarate. Nu presupune compatibilitate universală cu toate modelele sau registrele. Testele folosesc o instalație simulată; validarea instalației proprii și protecțiile producătorului rămân obligatorii. Nu șterge backupul înainte de verificarea migrării. Istoricul vechi AHS este păstrat separat, nu convertit automat în schema Termoreglare.

---

## English

Termic Hub brings AHS Control and ThermelYVO together in one local Home Assistant panel. **Heating sources** manages compatible heating equipment through explicit user commands; **Termoreglare (thermal regulation)** analyses the building and provides advisory recommendations.

### Features

| Heating sources | Thermal regulation |
|---|---|
| Hyundai via ESPHome 3DStar/Modbus; optional compatible Ariston Genus One+ Wi-Fi | Floors, rooms, zones, manifolds and radiant loops |
| Manual/weather-compensated operation and confirmed AHS source selection | Room targets, temperature, humidity and surface sensors |
| Supply/return, actual/requested compressor frequency, defrost and energy | Thermal/hydraulic balancing advice and intervention journal |
| Source performance, COP, energy and switching observations | Inertia, curves, profiles, reports and hybrid-cost scenarios |
| Dedicated source settings | Advanced configuration; reset with exportable archive or a fresh learning session |

A unified petrol-blue and gold interface, user/expert modes, local data storage and bilingual thermal-regulation views. Analysis requires suitable sensors and sufficient history. Advice is **not autonomous equipment control**; savings and hydraulic balance are not guaranteed.

### Balancing workflow

Termic Hub shows advisory directions next to the flow meters; it does not operate the manifold or invent exact L/min values without sufficient evidence.

1. Record a complete initial manifold reference and the heat-source flow.
2. Collect at least 48 hours after the last completed adjustment. Monitoring continues if you postpone the next intervention.
3. Review the directions and operating conditions in **Thermal regulation → Circuits**.
4. Choose **Continue monitoring** or **Start adjustments**. Complete all physical valve changes before reading the meters again.
5. Once the flow has settled, record every final reading, including untouched loops, mark the valves adjusted directly, and choose **Finish adjustments**. Saving begins the new observation period without deleting the previous history.

Compatible shared sensors no longer suppress directions for their linked circuits. Adaptive comparisons account for comparable weather intervals and observation gaps. A constant temperature is a warning, not a confirmed sensor failure. References with anomalous or insufficient readings can be temporarily excluded without automatically blocking other rooms. Directions remain dependent on adequate evidence; global supply changes and numerical flow calculations retain stricter safeguards.

### Recent improvements

| Version | Improvement |
|---|---|
| 0.7.23 | Adaptive relative review, primary heat source and observation gaps |
| 0.7.24 | Shared-sensor directions and manual review candidates |
| 0.7.25 | Advisory reassessment after 48 h, including multi-loop adjustments |
| 0.7.26 | Persistent manifold adjustment session, complete final readings and continuous monitoring |
| 0.7.27 | Local constant-temperature warnings and isolation of problematic references |
| 0.7.28 | Per-circuit fully-open position; automatic thermal reference ±0.5 °C |
| 0.7.29 | Configurable night analysis with day/night report; cumulative hourly monitoring |
| 0.7.30 | Robustness: implausible counter jumps excluded and marked, unknown flame kept unknown, startup warning if AHS thresholds differ, notification when the 48 h analysis is ready, atomic and less frequent saves, faster admin-only panel |
| 0.7.31 | Persistent heat-pump mode: an unchanged "Heating" is no longer rejected as unknown (communication freshness is proven by flow/frequency/supply-return), already-collected nights are validated retroactively from the stored flow (marked as flow evidence), the panel names the exact cause when mode evidence is missing, and warns before cycle history leaves the 14-day retention |
| 0.7.32 | Changing a room temperature sensor no longer resets the balancing cycle: history and recommendations stay, the swap is marked transparently, confidence drops temporarily only for the affected room, and the panel warns when the new sensor differs greatly from the old one; epochs already reset by a sensor swap are recovered from stored history |
| 0.7.33 | The "sensor is fine" / "exclude room" buttons work (the command was missing from the panel allowlist); one missing current sample no longer cancels the complete-night verdict, direction and confidence are visible beside every flow meter, and rooms without a direction say exactly why and when they can decide |
| 0.7.34 | Live Modbus total flow in normal operation and during adjustments: floats follow the real flow every second, with no stale cache; an unchanged flow is no longer rejected as "too old" while the entity is available and communication is proven; saving an adjustment names the exact loop missing the "Physically adjusted" tick, and entered readings survive errors and measurement restarts; the adjustment form shows the recommendation frozen at session start beside every loop (increase/decrease/leave, with confidence), saved in the journal next to what was physically adjusted |
| 0.7.35 | Meters can be read on either physical scale: 1–6 l/min or 0.25–1.5 GPM (US gallons per minute), with the unit chosen per loop in the adjustment form, automatic conversion and the manifold total shown in l/min and GPM; the journal keeps the value and unit read physically, storage stays l/min with no data reset. Illustrated meters match the real ones, graphically polished (pink/violet tube, red float, red cap): the l/min 1–6 scale left of the tube and the GPM 0.25–1.5 scale right of it, units written above each scale, both top to bottom; the float sinks as flow increases and rises as it drops, live and proportional on every loop from the Modbus total, shown modestly on the left in m³/h |
| 0.7.36 | Night analysis is judged per room, not on the intersection of all rooms: each room uses its own samples, a partial night counts proportionally and only lowers that room's confidence, and a data-poor room stays unclear alone without blocking the verdict of the others; the ±0.5 °C direction threshold, the 18:00–08:00 window and redistribution from fully-open loops are unchanged |

[Latest published releases](https://github.com/mirel2505/hyundai-pdc-controller/releases) · [Full version history](docs/ISTORIC-VERSIUNI.md)

### Installation

1. Back up Home Assistant.
2. Use the Marketplace button above and add the repository as a custom Integration if prompted.
3. Install the latest stable release and restart Home Assistant. Existing AHS Control installations should be updated in place.
4. For a new installation, use the Add integration button once the component is installed, select the compatible 3DStar bridge and open Termic Hub from the sidebar.
5. Configure your sensors, equipment and home topology. For standalone ThermelYVO RC5, verify operation, disable (do not delete) the old integration, then explicitly migrate its settings and history. Verify migrated data before removing the old integration.

[Release notes and downloads](https://github.com/mirel2505/hyundai-pdc-controller/releases/latest) · [Migration details](TERMIC_HUB_MIGRATION.md)

### Compatibility and safety

Equipment-specific controls require supported Hyundai/3DStar and Ariston entities. Additional declared heat sources can be analysed when adequate measurements are available. Not every model or register is supported. CI uses synthetic installations, so real installations still require verification. Existing AHS dwelling history is retained separately, not automatically converted to the thermal-regulation data schema. Keep manufacturer safety protections in place.

---

## Capturi / Screenshots

Capturi generate automat în Chromium din interfața reală, cu date demonstrative; nu sunt imagini din locuința unui utilizator. / Real Chromium UI test captures with synthetic data; not a user's private installation.

<!-- SCREENSHOT_GALLERY_START -->
**Capturi din / Captured from v0.7.33** · [Release](https://github.com/mirel2505/hyundai-pdc-controller/releases/tag/v0.7.33)

<table>
<tr><th>Surse de căldură / Heating sources</th><th>Setări / Settings</th></tr>
<tr><td><img src="docs/screenshots/homeheat-mobile.png" width="360" alt="Surse de căldură / Heating sources"></td><td><img src="docs/screenshots/homeheat-settings.png" width="360" alt="Setări / Settings"></td></tr>
<tr><th>Termoreglare / Thermal regulation</th><th>Configurare / Configuration</th></tr>
<tr><td><img src="docs/screenshots/termic-hub-embedded.png" width="360" alt="Termoreglare / Thermal regulation"></td><td><img src="docs/screenshots/termic-hub-configuration.png" width="360" alt="Configurare / Configuration"></td></tr>
<tr><th>Recomandări la debitmetre / Circuit advice</th><th>Avertismente locale / Local warnings</th></tr>
<tr><td><img src="docs/screenshots/termic-hub-circuit-advice.png" width="360" alt="Recomandări la debitmetre / Circuit advice"></td><td><img src="docs/screenshots/termic-hub-sensor-warnings.png" width="360" alt="Avertismente locale / Local warnings"></td></tr>
<tr><th>Sesiune de reglaj / Adjustment session</th><th>Citiri finale / Final readings</th></tr>
<tr><td><img src="docs/screenshots/termic-hub-adjustment-session.png" width="360" alt="Sesiune de reglaj / Adjustment session"></td><td><img src="docs/screenshots/termic-hub-final-readings.png" width="360" alt="Citiri finale / Final readings"></td></tr>
<tr><th>Analiza surselor / Source analysis</th><th>Expert</th></tr>
<tr><td><img src="docs/screenshots/homeheat-learning-user.png" width="360" alt="Analiza surselor / Source analysis"></td><td><img src="docs/screenshots/homeheat-learning.png" width="360" alt="Expert"></td></tr>
</table>
<!-- SCREENSHOT_GALLERY_END -->

## Contribuții / Contributing

Raportează erorile cu versiunea, configurația relevantă anonimizată și pașii de reproducere. Nu trimite tokenuri, adrese private sau exporturi brute. / Report issues with the version, anonymised relevant configuration and reproduction steps. Never share credentials or private data.

[Deschide un issue / Open an issue](https://github.com/mirel2505/hyundai-pdc-controller/issues/new) · [Codul versiunilor publicate / Released source](https://github.com/mirel2505/hyundai-pdc-controller/tags) · [CI](https://github.com/mirel2505/hyundai-pdc-controller/actions)

## Susține proiectul / Support

Dacă integrarea îți este utilă, poți susține voluntar dezvoltarea. Funcțiile nu sunt condiționate de donații. / If the integration helps you, voluntary contributions support development. Features are not donation-gated.

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/rmirel2505o)

## Licență / License

GPL-3.0-only — [LICENSE](LICENSE) · [NOTICE](NOTICE.md). Include motorul ThermelYVO RC5 cu atribuirea și licența originală. / Includes the original ThermelYVO RC5 engine with attribution and licensing. Community project, not an official Hyundai, Ariston or Home Assistant product.
