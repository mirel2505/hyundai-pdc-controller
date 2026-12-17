# PROJECT_STATE — AHS Control (baza istorică)

> **Document istoric.** Starea curentă a proiectului (v0.7.29, 17 decembrie 2026) este în [AGENTS.md](AGENTS.md) și [docs/ISTORIC-VERSIUNI.md](docs/ISTORIC-VERSIUNI.md). Conținutul de mai jos descrie o etapă anterioară și rămâne păstrat pentru deciziile din el.

**Dezvoltarea Termic Hub continuă în [TERMIC_HUB_HANDOFF.md](TERMIC_HUB_HANDOFF.md), ramura development/termic-hub.** Informațiile de mai jos descriu baza stabilă AHS v0.5.17.

Ultima actualizare documentară: 2026-12-08. Acest document este punctul de intrare pentru un chat nou. Documentație publică, generică: fără date private ale utilizatorului sau telemetrie brută.

## 1. Identitate și stare verificată

- Repository: `mirel2505/hyundai-pdc-controller` (public).
- Dezvoltare: `development/homeheat-control`; nu modifica `main` fără decizie explicită.
- Domeniu persistent HA: `hyundai_controller`. Titlu: AHS Control. Păstrează ID-urile de configurare, entitățile, fișierul de stocare și calea panoului `controller-pdc` la actualizări. Schimbarea numelui comercial nu implică migrarea domeniului.
- Ultima versiune stabilă verificată la întocmire: [v0.5.17](https://github.com/mirel2505/hyundai-pdc-controller/releases/tag/v0.5.17); commit cod `a6355c82b5ec45d430102a074ca8591cbe90528d`. CI [48035461067](https://github.com/mirel2505/hyundai-pdc-controller/actions/runs/48035461067). 67 teste Python, 13 JS; test mobil și publicare trebuie verificate pe rezultatul final al CI înainte de orice afirmație ulterioară.
- Instalare de referință: v0.5.17 confirmată în HA; motorul este activ, nu raportează erori de învățare, senzorii configurați sunt disponibili. Importul Recorder termină citirea loturilor, dar nu produce încă ferestre acceptate pentru calibrare. Acest fapt este diferit de validarea estimatorului pe instalația reală.
- Documentele de release `docs/ISTORIC-VERSIUNI.md` (anexa cu vechile `RELEASE-0.5.*.md`) explică fiecare etapă. README vechi păstrat ca istoric, nu ca instrucțiuni active.

## 2. Scop și cerințe funcționale

Integrare locală pentru managementul încălzirii: pompă aer-apă Hyundai/3DStar, sursă auxiliară Ariston dacă este detectată neambiguu, monitorizarea locuinței și recomandări justificate. Ordinea deciziilor: întâi calitatea datelor și echilibrarea camerelor, apoi necesarul de tur, diagnostic hidraulic și capacitate; nu presupune că temperatura medie singură dovedește confortul.

Cerințe de interfață stabilite:
- Acasă: două carduri principale, separate pe surse; selector AHS integrat; comenzi explicite cu confirmare unde sunt prevăzute; temperatură manuală glisabilă doar în mod manual; în meteo glisor ascuns. Nu dubla aceleași comenzi și nu introduce un buton Aplică redundant pentru selectoare.
- Frecvența compresorului: actuală / cerută, fără etichete inutile. Simbol compresor numai la funcționare, degivrare distinctă cu prioritate; flacăra corespunde stării AHS/centralei, nu unei presupuneri de funcționare.
- Setări grafice teal/auriu, subcategorii clare, optimizare mobilă și fără ecran alb; meniuri în română pentru utilizator. Marketplace, nu instrucțiuni HACS pentru instalația de referință.
- Învățare: taburi Utilizator și Expert. Utilizator vede o decizie, motivul și pasul următor, temperaturi pe camere și progres. Expert păstrează cifrele, sursele, calitatea datelor, jurnalele, respingerile și limitele algoritmilor.
- Nu impune țintă unică tuturor instalațiilor: implicit 22°C, toleranță ±0,3°C, ținte individuale opționale. O cameră mai rece nu dovedește singură debit incorect. Circuitele și debitele sunt date manuale, pot exista mai multe circuite per cameră.
- Recomandă verificarea echilibrării chiar înainte de atingerea temperaturii țintă. După intervenție salvează configurația, observă și compară în condiții apropiate. Dacă echilibrul persistă 24 h și toate camerele rămân prea reci/calde, verifică mai întâi turul cerut versus real și stabilizarea. Recomandări fără acționări autonome.

## 3. Arhitectura

Toate modulele sunt în `custom_components/hyundai_controller/`.

| Fișier | Responsabilitate |
|---|---|
| `__init__.py`, `manifest.json` | lifecycle HA, rute JS și icon versionate, entități, panel |
| `config_flow.py`, `strings.json`, `translations/` | detectare bridge, opțiuni contor, camere, învățare, ținte/debite, jurnal |
| `panel.js`, `catalog.js`, `brand/` | interfață ES module, catalog și comenzi, prezentare pe niveluri |
| `ahs.py`, `ahs_service.py` | tranziție serializată, limite, confirmare HA, restaurare condiționată |
| `sensor.py` | senzori HA, media interioară aritmetică din surse disponibile |
| `learning.py`, `freshness.py` | orchestrare, colectare minut + tranziții, unități, vârsta datelor, stocare |
| `model.py`, `hybrid.py` | modele istorice păstrate; diagnostic/observații, nu decizia de tur |
| `observations.py` | agregate 15 minute, faze, degivrare, contoare pereche, rate comparabile |
| `technical_reference.py` | profil tehnic nominal, referințe publice, diagnostic orientativ |
| `thermal_model.py` | camere, istoric pe reglaje, echilibru, ritmuri, recomandare |
| `thermal_archive.py` | backfill Recorder, ferestre termice live, estimator C/H |

Identitatea surselor se bazează pe prefixul ales, entitățile efectiv disponibile, unități și configurație. Nu hardcoda prefixuri ale instalațiilor reale. Ariston: descoperire numai dacă există o singură rădăcină compatibilă. Curba Ariston se setează fizic la centrală când integrarea cloud nu o expune; AUTO și decalarea prin entitățile disponibile. Nu promite scrierea curbei dacă entitatea lipsește.

## 4. AHS: reguli obligatorii

- Comutarea explicită spre gaz folosește prag +10°C; spre PDC −15°C; Automat prag configurabil (implicit −5°C). T4HMIN (3.4) și T4_AHS_ON (7.6) sincronizate. Limitele sunt ale implementării existente, nu o garanție universală pentru alte modele.
- Comutarea permite exclusiv scrierea celor două praguri și reactivarea încălzirii zonei 1 pe ON dacă este necesar. Păstrează modul meteo/manual, curba și ținta fiecărei surse.
- Ordinea scrierilor depinde de direcția schimbării, confirmare prin citire, pauze și timeout. Nu executa dacă modul nu este Heat, degivrarea este activă/necunoscută, exteriorul este indisponibil ori depășește limitele. Forțarea gaz/PDC în afara pragului nativ este blocată. M1/M2 nu este inclus.
- Separă configurația confirmată de pornirea reală a sursei; verifică semnal AHS, compresor, flacără/cerere acolo unde sunt disponibile. Nu forța revenirea la o configurație inițial incoerentă.
- Modelul de învățare este read-only. Nu activa optimizare automată, acționare a pompei de circulație sau reglaje hidraulice din acest model fără proiectare și aprobare distincte.

## 5. Colectare și validare

- Citiri minut și tranziții; raport termic pe camere actualizat la minut, restul analizelor periodic (~5 min). Nu echivala un minut de colectare cu un nou raport de la senzor.
- `freshness.py`: ROOM_MAX/THERMAL_MAX 5400 s, BOILER_MAX 900 s, DYNAMIC_MAX 120 s, ENERGY_MAX 7200 s. Preferă last_reported, fallback last_updated. O stare binară/config stabilă nu devine falsă numai pentru că nu s-a schimbat. Unknown/unavailable nu sunt valori fizice.
- Frecvența poate fi păstrată temporar numai cu semnal live de la bridge, încălzire confirmată și condițiile codului; marchează held și nu o număra ca nouă măsurătoare. Inspectează separat modelele istorice pentru efectele agregării valorilor păstrate.
- Conversie explicită °C/°F/K, Wh/kWh/MWh și W/kW; nu interpreta un contor de energie ca putere instantanee pe baza numelui entității. Filtrează 255°C și alte valori nevalide.
- Observații: separă PDC, AHS, repaus, degivrare, tranziție, necunoscut/alte moduri; nu combina energia produsă și consumul din intervale nealiniate. COP din variația contoarelor pereche, acoperire explicită, reseturile nu produc consum negativ. COP raportat de echipament și COP calculat sunt distincte.
- Media casei este o medie a surselor configurate, nu medie ponderată pe suprafețe. Nu afirma că toate camerele sunt validate dacă nu sunt monitorizate.

## 6. Model termic adaptiv (v0.5.14–17)

Raport `thermal_model` v1, stocare `thermal_v1` schema 2. Ferestre pe ore; temperaturi pe cameră, rate 1/3/6/12/24 h din timestampuri distincte. Raportări rapide grupate la 5 min; telemetrie de minut pentru ferestre ne-suprapuse, rate pe surse. Nu trata valori repetate în memorie ca rapoarte noi. Calculează abaterea de la ținta individuală și abaterea relativă față de media abaterilor.

- Configurarea camerelor: `temperatures`, `room_config` (target, circuits), `thermal_revision`, `thermal_power_sensor`. Debitele în l/min se introduc explicit; nu deduce topologia din denumiri. Un circuit nu se atribuie la două camere în configurația actuală.
- Confirmă o schimbare de reglaj în minimum trei citiri distincte pe cel puțin 120 s; nu transforma indisponibilitatea de la pornire în intervenție. Evenimentele vechi neconfirmate se păstrează separat.
- Fereastră validă: minimum 45 minute acoperite pe oră pentru toate camerele, abatere relativă monitorizată în citirile valide, configurație stabilă. Cerința de distribuție a raportărilor: cel puțin 12 ore cu rapoarte distincte în 24 h pentru validarea finală; abaterile persistente pentru 6 h cer cel puțin 3 ore cu raportări distincte în fereastra respectivă.
- Pentru `raise_flow` / `lower_flow`: minimum 24 h consecutive cu date și echilibru relativ, toate camerele sub/peste țintă, ritm 24 h confirmat și |ritm| ≤0,03°C/h, PDC activ și istoric comparabil, cel puțin 12 ore cu gap măsurat și minimum 80% din citirile comparabile cu |gap|≤1°C, inclusiv abatere actuală în limită. Recomandă test manual ±1°C, nu modificare automată. Dacă turul este persistent sub cerere >2°C, recomandă diagnostic, nu creșterea necondiționată a cererii.
- `balance`: abateri relative persistente în 6 h, verificare senzori, cauze locale și circuite; fără concluzie automată de cauzalitate. `collecting`, `settling`, `missing`, `settings_pending`, `review`: păstrează reglajele. `comfort`: păstrează reglajele dacă sunt îndeplinite condițiile.
- Compararea intervențiilor: înainte/după cu exterior apropiat ±2°C, sursă dominantă compatibilă și acoperire. Nu dovedește cauzalitatea și nu calculează în prezent timpul de stabilizare exact.
- În v0.5.17 frontend `learningOverview` verifică starea, prospețimea raportului ≤180 s și dovezile din `checks`; modelele vechi nu pot decide turul. Informațiile tehnice rămân Expert. Raportul curent are timestamp și parametri instantanei separat de mediile istorice.

## 7. Import retrospectiv și calibrare (v0.5.16–17)

`thermal_archive_v1`: import incremental din Recorder pe executorul propriu, 7 zile, loturi 6 h, ferestre 3 h, padding 2 h. Cursor persistent, deduplicare, retry temporar, fără scrieri în Recorder. Datele istorice rămân separate de poarta de 24 h live. State changes nu sunt confirmări de raportare; nu reda retrospectiv datele drept minute noi.

Estimare: dT/dt = a·Q+b·(Tin−Tout)+c, C=1/a, H=−b/a, τ=−1/b, aport rezidual=c/a. Estimare numai pentru parametri pozitivi plauzibili, variație suficientă, încălzire/repaus, subset cronologic de validare și stabilitate. Fereastra de analiză exclude AHS și degivrările, solicită telemetrie și intervale nocturne pentru fit. Date live: ferestre de 3 h, minimum 54 minute valide/oră, fără faze incompatibile și schimbări de configurație. Preferă live la ferestre duplicate. Nu confunda C efectiv cu masa fizică, H efectiv cu pierderi certificate sau puterea termică raportată cu energie măsurată în fiecare cameră.

**Atenție:** importul a rulat efectiv, dar metoda strictă de interpolare nu a acceptat încă ferestre reale pe instalația de referință. Este o problemă deschisă, nu dovada că modelul termic este calibrat. Vezi VALIDATION.md.

## 8. Persistență, siguranță, release

Stocare privată HA Store, versiune exterioară 1: `.storage/hyundai_controller.<entry_id>.learning`, snapshot include modelul vechi, `system`, `observations_v2`, `thermal_v1`, `thermal_archive_v1`. Retenție agregate aproximativ 30 zile; unele ferestre au limite distincte. Pauză fără ștergere. Încărcarea defectuoasă se reîncearcă; nu suprascrie istoricul invalid cu unul gol. Eliminarea integrării șterge fișierul; backup înainte de eliminare.

GitHub nu este backup pentru HA. Nu publica în repository-ul public credențiale, fișiere .storage, Recorder, adrese/IP-uri, configurații private, entități reale sau documente cu acces restricționat. Datele pentru teste trebuie sintetice. Se pot documenta generic parametri și surse publice verificate. Exporturi private necesită destinație privată autorizată și nu fac parte din acest handoff.

Flux:
1. Citește HEAD și tree ale ramurii active; compară release-ul și versiunea instalată. Nu lucra pe main.
2. Schimbă codul și teste relevante, păstrează compatibilitatea. Commit atomic, actualizare ref cu expected SHA.
3. Pentru release modifică versiunea în manifest, __init__, panel, testul mobile și workflow; actualizează tag-ul custom element și rutele JS/catalog/icon. Adaugă RELEASE-X.Y.Z.md.
4. Trigger existent: mesaj exact `Publish AHS Control vX.Y.Z after CI`, workflow configurat la aceeași versiune, numai ramura activă. Nu suprascrie release existent. CI models + mobile obligatorii. Verifică rezultatele și apoi release latest stabil, nu doar commitul.
5. Actualizare manuală Marketplace + restart HA. Verifică `update.controller_pdc_hyundai`, senzorul de învățare, diagnosticul și datele efective. Conectorul HA este read-only; nu susține că ai instalat, repornit sau văzut ecranul dacă nu ai făcut acest lucru.
6. Actualizează PROJECT_STATE.md și VALIDATION.md după schimbări importante. Nu crea o versiune nouă doar pentru documentație.

## 9. Reluare într-un chat nou

Citește mai întâi acest fișier, VALIDATION.md, README.md și nota ultimei versiuni. Verifică HEAD, release și HA live prin conectorii disponibili. Nu relua de la main și nu reconstrui proiectul. Începe cu problemele reale nevalidate; nu cere utilizatorului informații deja disponibile. Lucrează în pași, testează, publică numai după succes și explică în română diferența dintre cod implementat, teste simulate, release publicat și validare fizică.
