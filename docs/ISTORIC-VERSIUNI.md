# Istoric versiuni — Termic Hub
Arhivă creată la curățenia repository-ului din 17 decembrie 2026, înainte de ștergerea versiunilor vechi de pe GitHub. Au rămas publicate doar ultimele două versiuni (v0.7.29 și v0.7.28). Notele de mai jos rezumă fiecare versiune; documentele detaliate per versiune sunt în `docs/istoric/`, iar conținutul integral al vechilor fișiere `RELEASE-*.md` din rădăcină este reprodus în anexă. Codul tuturor versiunilor rămâne în istoricul git al ramurii `main` (commiturile sunt strămoși ai lui main după unirea din 17 decembrie 2026).
| Versiune | Data | Commit | Ce a adus |
|---|---|---|---|
| v0.7.29 **(păstrată)** | 2026-12-17 | `88a17cb` | Analiză nocturnă configurabilă (implicit 18:00–08:00), monitorizare cumulativă orară după 48 h (max 14 zile), raport final păstrat, protecții date insuficiente, recuperare afișare putere. |
| v0.7.28 **(păstrată)** | 2026-12-13 | `ce09bc9` | Poziția «deschis complet» declarată per circuit; referință termică automată ±0,5 °C; indicații compacte de debit cu marcaj de probă manuală. |
| v0.7.27 | 2026-12-13 | `7b6a20a` | Temperatură constantă 24 h = avertisment, nu blocaj; referințe suspecte excluse temporar din analiza direcțională. |
| v0.7.26 | 2026-12-13 | `0da3f25` | Sesiune persistentă de reglaj pentru tot distribuitorul: citiri finale complete, salvare atomică, supraviețuiește reîncărcării. |
| v0.7.25 | 2026-12-13 | `16e2579` | Reevaluare consultativă după 48 h de date valide; evaluarea la 72 h și calculul cantitativ rămân separate. |
| v0.7.24 | 2026-12-11 | `7e52d8e` | Senzori comuni compatibili nu mai blochează direcțiile; fiecare circuit primește direcția referinței sale. |
| v0.7.23 | 2026-12-11 | `782fb9e` | Analiză relativă pe intervale comparabile cu sursa principală declarată; goluri de date explicite, fără interpolare. |
| v0.7.22 | 2026-12-11 | `aad5ef1` | Aspect compact orizontal al distribuitorului (ca în 0.7.20), la cererea utilizatorului. |
| v0.7.21 | 2026-12-10 | `c353cb6` | Indicații de echilibrare direct lângă debitmetre, în Termoreglare → Circuite. |
| v0.7.20 | 2026-12-10 | `e9cd300` | Corecție amprentă termică; migrare doar la echivalență demonstrată; diagnostic hidraulic la revenirea/pierderea senzorilor. |
| v0.7.19 | 2026-12-10 | `8f3a9ee` | Telemetrie live fără reconstruirea cardurilor; jurnal tranziții termice salvat atomic; diagnostic hidraulic coerent. |
| v0.7.18 | 2026-12-09 | `e6885af` | Popup comun de erori RO/EN pentru acțiuni, cu motiv, cod și pași de verificare; fără repetare automată a comenzilor. |
| v0.7.17 | 2026-12-09 | `c896266` | Eliminare confirmată a camerei fără circuite; transfer explicit de senzor între camere. |
| v0.7.16 | 2026-12-09 | `87abc13` | Import explicit al camerelor selectate din HA; diagnostic de asociere fizică per cameră. |
| v0.7.15 | 2026-12-09 | `430db92` | Diagnostic actualizat după pornirea motorului; explicarea blocajelor colectării comune. |
| v0.7.14 | 2026-12-09 | `0c86689` | Corecție termen reevaluare hidraulică; progres real din observații, acoperire și intervale lipsă. |
| v0.7.13 | 2026-12-09 | `428b2a7` | Diagnostic nativ HA (referințe, învățare, acoperire, prospețime, stocare); migrare durabilă a referințelor vechi. |
| v0.7.12 | 2026-12-09 | `8f841a1` | Echilibrarea independentă de contorul electric/tarife; identități termice separate; preluare ANM. |
| v0.7.11 | 2026-12-09 | `3d5079c` | Meteo prin Meteo România cu localitate explicită; putere electrică instantanee în W în cadranul PDC. |
| v0.7.10 | 2026-12-09 | `e6f2564` | Separare completă topologie hidraulică vs deduplicare referințe de temperatură. |
| v0.7.9 | 2026-12-09 | `e496b8c` | Referințe comune compatibile analizate ca grup termic, o singură observație independentă. |
| v0.7.8 | 2026-12-09 | `782a0d7` | Același senzor de temperatură în mai multe camere; înlocuire directă cu păstrarea istoricului. |
| v0.7.7 | 2026-12-09 | `d33645f` | Configurare inițială debite și intervenții manuale; analiză etapizată; contoare externe; Open-Meteo; factori predictivi validați. |
| v0.7.6 | 2026-12-09 | `22ff2c3` | Verificări de siguranță la salvarea curbei 9: stare inițială zonă, confirmare explicită la reactivare. |
| v0.7.5 | 2026-12-09 | `9d76044` | Grafic interactiv curba 9 cu glisare directă; previzualizarea nu trimite comenzi. |
| v0.7.4 | 2026-12-09 | `c1713bf` | Configurator simplificat; adăugare Ariston/Midea prin mapare verificată; agent termic (glicol) configurabil. |
| v0.7.3 | 2026-12-09 | `ccaf7c8` | Remediere distribuție: tag-ul conține exact motorul testat în CI; metadate services.yaml. |
| v0.7.2 | 2026-12-09 | `61246c4` | Catalog independent de Termoreglare; surse principală/auxiliare, cascadă; configurator curba 9 Midea. |
| v0.7.1 | 2026-12-08 | `4d55665` | Limite de confort asimetrice; răcire predictivă cu screening condens; Termoreglare prin motor intern, fără ThermelYVO separat. |
| v0.7.0-beta.3 | 2026-12-08 | `d44a24c` | Beta lotul 3: terminale universale, echilibru 24 h / dezechilibru 48 h, prognoze condiționate (conținutul devenit 0.7.0). |
| v0.7.0-beta.2 | 2026-12-08 | `ad990a9` | Beta lotul 2: trepte electrice, ACM/auxiliare, scenarii PV, costuri pe intervale observate. |
| v0.7.0-beta.1 | 2026-12-08 | `5f44c60` | Beta lotul 1: configurator universal, migrare AHS explicită, backup topologie, controler cascadă. |
| v0.7.0 | 2026-12-08 | `5713287` | Prima distribuție stabilă Universal: terminale universale, prognoze condiționate, scenarii curbă/PV/tarif; fără comenzi automate. |
| v0.6.1 | 2026-12-08 | `3892bb8` | Tabul ThermelYVO devine Termoreglare, cu setări proprii; reset configurare cu arhivă exportabilă. |
| v0.6.0 | 2026-12-08 | `fbdca01` | AHS Control devine Termic Hub; motor ThermelYVO RC5 înglobat complet, offline; identități păstrate. |
| v0.5.17 | 2026-12-08 | `a6355c8` | Mod Utilizator cu o singură recomandare; echilibru 24 h; recomandarea de tur blocată la date vechi/neconfirmate. |
| v0.5.16 | 2026-12-08 | `7bd47c0` | Import retrospectiv Recorder (7 zile, loturi 6 h); identificare termică C/H cu validare cronologică. |
| v0.5.15 | 2026-12-08 | `bebb8d2` | Raport termic la fiecare minut; reglaje confirmate în 3 minute distincte; comparații la exterior apropiat. |
| v0.5.14 | 2026-12-08 | `19c8a56` | Model termic local per cameră, ritmuri 1/3/6/12/24 h; echilibrare relativă înainte de recomandări de tur. |
| v0.5.13 | 2026-12-08 | `2ae3b4f` | Corecții conversii HA; frecvență păstrată max 90 min marcată ca atare; referință tehnică Hyundai R32 6 kW. |
| v0.5.12 | 2026-12-08 | `0a1f5ca` | Corecție urgentă compatibilitate HA (Entity.enabled read-only bloca platforma sensor). |
| v0.5.11 | 2026-12-08 | `b3ff90b` | Valabilități măsurători (90/15/2/120 min); istoric necitibil nu e înlocuit cu unul gol; diagnostic erori. |
| v0.5.10 | 2026-12-06 | `feb7a3c` | Corecție urgentă ecran alb (constructor frontend). |
| v0.5.9 | 2026-12-06 | `e38bf68` | Setări grafice teal/auriu; pagini consum/costuri, contor, jurnal, diagnostic; Învățare Utilizator/Expert. |
| v0.5.8 | 2026-12-06 | `c84d2be` | Motor de observații local nou, agregare 15 min; analize Hyundai/Ariston/degivrări/confort/comutări AHS. |
| v0.5.7 | 2026-12-06 | `dc091b1` | Redenumire HomeHeat Control → AHS Control, identitate internă păstrată. |
| v0.5.6 | 2026-12-06 | `db2d818` | Buton Update în Setări; versiune instalată/disponibilă din HA; icon brand HA. |
| v0.5.5 | 2026-12-06 | `d6ca4c5` | Selectoare grafice uniforme cu confirmare; pictogramă degivrare; eliminare valori invalide (255 °C). |
| v0.5.4 | 2026-12-05 | `7936e19` | Glisoare manuale fără popup; compensare meteo Ariston cu recitire nativă unică. |
| v0.5.3 | 2026-12-05 | `1d185c3` | Interfață Acasă cu două carduri, selector AHS integrat, cadrane glisabile numai în manual. |
| v0.5.2 | 2026-12-05 | `58a1b56` | Comutare AHS independentă de AUTO/manual; doar parametrii 3.4, 7.6 și reactivare Hyundai. |
| v0.5.1 | 2026-12-05 | `8959e3d` | Remediere blocaj AHS: comutare backend, sincronizare praguri, confirmare și revenire controlată. |
| v0.5.0-beta.1 | 2026-12-05 | `e9fe0f8` | Beta pentru testare controlată prin HACS; nu înlocuiește stabila v0.4.2. |
| v0.5.0 | 2026-12-05 | `4f23670` | Două carduri Hyundai/Ariston; AHS compensare meteo (prag implicit −5 °C) și manual; învățare locală per sursă. |
| v0.4.2 | 2026-12-03 | `d923673` | Versiune de revenire dinaintea seriei 0.5 (detalii în notele de release arhivate mai jos). |
| v0.4.1 | 2026-12-03 | `83e376b` | Versiune timpurie HomeHeat Control (detalii în notele arhivate mai jos). |
| v0.4.0 | 2026-12-03 | `c107e00` | Versiune timpurie HomeHeat Control (detalii în notele arhivate mai jos). |
| v0.3.0 | 2026-12-03 | `0ab5870` | Versiune timpurie: panou grafic încălzire/degivrare/cerere auxiliară, analiză statistică locală. |
| v0.2.0 | 2026-12-03 | `bc6776c` | Prima versiune: parametri Hyundai, curbă meteo, diagnostic; catalog 213 definiții, 47 setări numerice. |

## Anexă — conținutul integral al vechilor fișiere RELEASE-*.md
Aceste fișiere au fost scoase din rădăcina repository-ului la curățenie; textul lor integral e păstrat aici.

### RELEASE-0.5.0.md
## HomeHeat Control v0.5.0

Release disponibil prin Marketplace în Home Assistant. Versiunea v0.4.2 rămâne disponibilă pentru revenire. Validarea pe instalația fizică nu a fost încă efectuată.

- Două carduri grafice Hyundai și Ariston, meniuri Acasă și Setări.
- AHS cu compensare meteo: prag implicit −5 °C, ambele surse în compensare meteo.
- AHS manual: pragurile native +10 °C pentru centrală / −15 °C pentru PDC; comutarea manuală păstrează configurația Hyundai existentă.
- Reglarea temperaturii fixe este disponibilă numai cu compensarea meteo dezactivată.
- Ariston: curba se configurează la centrală; HomeHeat Control permite activarea AUTO și decalarea curbei.
- Învățare locală cu observații separate pentru cele două surse.
- Identitatea integrării Home Assistant și datele locale existente sunt păstrate.

Limitări: comutarea manuală nu este garantată în afara pragurilor native; Ariston NET poate raporta cu întârziere. Testele CI folosesc exclusiv date simulate, nu echipamentul fizic. Salvați un backup Home Assistant înaintea instalării. În caz de probleme, reveniți la v0.4.2 prin Marketplace.

### RELEASE-0.5.1.md
# HomeHeat Control v0.5.1

Remediere blocaj AHS: comutare backend, sincronizare praguri, Hyundai ON, confirmare și revenire controlată, selector grafic, ținte manuale separate de țintele controlerului. Testare sintetică, nu validare fizică. Actualizați și reporniți Home Assistant; evitați selectorul vechi dacă pragurile sunt deja diferite.

### RELEASE-0.5.10.md
# AHS Control v0.5.10

Corecție urgentă a ecranului alb: constructorul componentei frontend nu mai modifică atributele elementului. Testul mobil reproduce încărcarea modulelor și crearea sincronă a panoului. Designul 0.5.9, funcțiile AHS și istoricul rămân neschimbate. După instalare, reporniți Home Assistant și redeschideți aplicația.

### RELEASE-0.5.11.md
# AHS Control v0.5.11

- Valabilitate: interior/exterior/tur/retur Hyundai 90 min; Ariston 15 min; debit/frecvență 2 min; energie 120 min.
- Senzorul rămâne prezent când învățarea este oprită; pauza nu șterge istoricul.
- Recuperarea inițializării, erorile de citire și modelele independente sunt diagnosticate; un model nu oprește celelalte.
- Istoricul necitibil nu este înlocuit cu un istoric gol.
- Ritmul interior pentru senzori lenți folosește ferestre de aproximativ o oră și raportări distincte.
- Interfața Expert arată erorile și vârsta măsurătorilor.
- Recomandări prudente, în funcție de cazuri comparabile: se separă imposibilitatea de a atinge turul cerut de situația în care turul este urmărit, dar casa nu se încălzește. Reglarea manuală se compară minimum 24 h, după verificarea echilibrului camerelor.
- Teste de ciclu de viață cu dubluri Home Assistant pentru pornire, pauză, recuperarea istoricului și erori parțiale. Nu sunt teste pe echipament fizic.
- Reglajele și serviciile AHS rămân neschimbate. Nu se activează control adaptiv automat.
- Cauza exactă a indisponibilității anterioare nu a fost confirmată în logurile accesibile. Validarea pe instalație este obligatorie după instalare.

Actualizați din Marketplace și reporniți Home Assistant. Faceți backup înainte.

### RELEASE-0.5.12.md
# AHS Control v0.5.12

Corecție urgentă de compatibilitate Home Assistant.

- În v0.5.11, constructorul LearningSensor atribuia o valoare proprietății Entity.enabled, gestionată de Home Assistant și fără setter. Această eroare poate împiedica inițializarea întregii platforme sensor, inclusiv temperatura medie.
- Preferința de învățare este acum păstrată separat în _learning_enabled. Registrul de entități este nemodificat.
- Testul de ciclu de viață reproduce proprietatea read-only și verifică inițializarea în ambele moduri, activ și pauză.
- Corecțiile v0.5.11 pentru raportare orară, protecția istoricului și diagnostic sunt păstrate.
- Nu se modifică parametrii sau comenzile AHS. Cauza indisponibilității anterioare versiunii v0.5.11 rămâne neconfirmată.
- După instalare prin Marketplace, reporniți Home Assistant și verificați starea ambelor entități. Testele sunt simulate, nu o validare pe instalația fizică.

### RELEASE-0.5.13.md
# AHS Control v0.5.13

- Corecție a conversiilor Home Assistant: temperatura fixă Ariston fără unitate nu mai declanșează excepția convertorului. Unitățile necunoscute sunt respinse individual.
- Frecvența constantă poate fi păstrată până la 90 minute în încălzire stabilă, numai cu alt semnal recent al modulului. Este marcată ca valoare păstrată, nu raportare nouă.
- Expert afișează referința tehnică publică pentru familia Hyundai R32 monobloc 6 kW: puncte A7/W35, W45, W55, ΔT și interval orientativ de fluxostat. Modelul fizic trebuie confirmat; nu se confundă puterea nominală cu cea maximă.
- Calculul hidraulic afișează echivalentul pentru apă pură, nu puterea validată a amestecului cu antigel. Interpolarea nu extrapolează.
- Datele din documentele cu acces restricționat nu sunt publicate în acest repository.
- Diagnostic suplimentar al tipului și liniei erorilor. Fără comenzi automate, fără modificarea instalației.
- Cauza exactă a erorii de observații din instalația reală rămâne de confirmat după instalare. Importul retrospectiv și modelul adaptiv complet nu sunt incluse.

### RELEASE-0.5.14.md
# AHS Control v0.5.14

- Model termic local per cameră, citiri la minut și raportări distincte, ritmuri 1/3/6/12/24 h.
- Echilibrare relativă înainte de recomandări de tur: 6 h abateri persistente, 24 h consecutive cu acoperire suficientă și temperaturi stabilizate pentru testul ±1°C.
- Configurarea opțională a țintei și circuitelor cu debit manual pe cameră în opțiunile integrării; jurnal de reglaje fizice și comparații la exterior apropiat.
- Energie termică PDC estimată din puterea raportată pe minute acoperite, nu energie pe cameră. Nu estimează încă C/R fizice sau întârzierea cauzală a fiecărei camere.
- Istoric independent, local, maximum 30 zile; păstrează modelele anterioare. Fără comenzi automate. Validare fizică necesară după instalare.

- Selectare opțională a unui contor de putere electrică instantanee dedicat PDC. Nu se presupune existența sau identitatea contorului.
- Recomandările de tur Hyundai sunt blocate dacă sursa curentă nu este PDC sau dacă istoricul conține prea multe tranziții/intervale neconfirmate.

### RELEASE-0.5.15.md
# AHS Control v0.5.15

- Raport termic actualizat la fiecare citire de minut; inițializarea HA poate afișa date incomplete temporar.
- Setări indisponibile nu declanșează schimbări; reglajele noi sunt confirmate în trei minute distincte pe minimum 120 s. Evenimentele v1.0 sunt păstrate separat ca neconfirmate, fără a le prezenta ca intervenții reale. Istoricul vechi este păstrat; fereastra de validare termică se recalculează după migrare.
- Calcul al ritmului pe intervale reale ne-supravapuse și telemetrie de minut; funcționează cu senzori rapizi sau orari decalați. Raportările rapide sunt grupate la 5 minute pentru limitarea stocării. Verificare a distribuției raportărilor în timp, nu doar număr total.
- Echilibrarea și confortul validează și abaterile din citirile de minut; recomandarea de tur cere urmărirea țintei în cel puțin 80% din citirile comparabile și confirmarea curentă. Vechiul model nu mai poate recomanda singur creșterea turului.
- Compararea intervențiilor verifică sursa și acoperirea senzorilor. Energie estimată din minutele măsurate în fereastra ultimelor 24 de ore calendaristice, inclusiv ora în curs; acoperirea vizibilă.
- Fără schimbări ale instalației, fără control automat. Asocierea circuitelor rămâne manuală. Modelul fizic C/R și importul retrospectiv nu sunt incluse.

Validare pe codul de dezvoltare: 56 teste Python și 12 teste JavaScript trecute. Publicarea este condiționată de testele Python, JavaScript și interfață mobilă ale commitului de release.

### RELEASE-0.5.16.md
# AHS Control v0.5.16

- Import retrospectiv local din Recorder: ultimele 7 zile disponibile, în loturi de 6 ore, maximum un lot pe minut; cursor persistent, deduplicare, retry după erori, executorul Recorder. Nu se trimit date în exterior și nu se modifică baza Recorder.
- Date istorice separate de observațiile live: nu sunt folosite la validarea echilibrului de 24 h. Date lipsă sau neconfirmate sunt respinse; fără extrapolare a temperaturilor interioare.
- Ferestre de 3 h, interpolare numai între valori înregistrate la maximum 2 h distanță, telemetrie hidraulică recentă și sursă confirmată; excludere AHS/degivrare și intervale de zi din calibrarea fizică.
- Identificare termică efectivă C/H pe baza relației dT/dt = a·Q+b·(Tin−Tout)+c. Parametri pozitivi, variație suficientă, încălzire/repaus, validare cronologică separată și stabilitate. Fără estimare dacă datele nu susțin modelul. Nu reprezintă masa materialelor sau pierderi certificate.
- Afișare Expert: progres, ferestre acceptate/respinse, erori, C efectiv kWh/K, H efectiv kW/K, constantă de timp și eroare validare. Ritmuri istorice pe camere; nu estimează căldura pe circuit sau întârzierea cauzală individuală.
- Modelele existente și istoricul păstrate; fără control automat și fără modificări ale instalației. Testele folosesc date sintetice și adapter Recorder verificat în sursa HA; validarea pe HA real este necesară.

- Calibrare continuă și pe ferestre live nocturne de 3 h, cu temperaturi între raportări reale și minimum 54 minute valide pe oră. Ferestrele live suprascriu numai duplicatele în calculul estimării; istoricul brut rămâne separat. Sunt excluse schimbările de configurație și fazele incompatibile.

- Test de integrare a importului cu Recorder simulat: loturile istorice nu cresc contorul observațiilor live și nu sunt contabilizate ca minute de echilibrare.

### RELEASE-0.5.17.md
# AHS Control v0.5.17

Actualizare cumulativă; include toate funcțiile v0.5.15 și v0.5.16.

- Modul Utilizator: o singură recomandare principală, motivul, acțiunea recomandată și starea curentă; fără decizii contradictorii din modelele vechi.
- Temperaturile camerelor, țintele și starea față de toleranța ±0,3°C; tendința pe 3 h numai dacă este calculabilă. Recomandările de echilibrare enumeră camerele și circuitele configurate, fără a atribui automat cauza debitului.
- Progresul echilibrului de 24 h și verificările încă neîndeplinite; separă orele consecutive cu date de orele consecutive echilibrate. Importul Recorder nu contează ca timp live validat.
- Recomandarea de tur este blocată în interfață dacă raportul este vechi, lipsesc camere sau condițiile modelului nu sunt confirmate. Reglaje exclusiv manuale.
- Calibrarea termică explicată în limbaj uzual; valori și respingeri tehnice în Expert. Link intern către Expert.
- Teste UI și simulări de stări, inclusiv afișare mobilă, date lipsă și recomandări neconfirmate.
- Nu schimbă automat setările, nu șterge istoricul; estimarea capacității termice rămâne condiționată de date. Validare pe Home Assistant real după actualizare.

### RELEASE-0.5.2.md
# HomeHeat Control v0.5.2

Comutarea AHS independentă de AUTO/manual la ambele surse. Doar 3.4, 7.6 și, dacă este OFF, reactivarea Hyundai ON. Elimină dependența de scrieri Ariston NET și afișează erorile cu valorile reale. Teste sintetice pentru 24 combinații de tranziții și moduri de reglare. Actualizați și reporniți Home Assistant conform procedurii obișnuite. Validarea fizică nu este inclusă.

### RELEASE-0.5.3.md
# HomeHeat Control v0.5.3

Interfață Acasă cu două carduri, selector AHS integrat și confirmare directă, pictograme de stare, cadrane glisabile numai în manual cu limite dinamice și confirmare explicită, schimbare AUTO/manual fără blocarea globală. Backend AHS neschimbat. Testare sintetică, validare fizică necesară.

### RELEASE-0.5.4.md
# HomeHeat Control v0.5.4

Glisoare manuale fără popup: salvare directă la eliberare, validare și confirmare din HA. Actualizare compensare meteo Ariston cu progres local, recitire nativă unică și timeout. Comutarea AHS rămâne neschimbată. Testare sintetică; latența cloud trebuie verificată pe instalația reală.

### RELEASE-0.5.5.md
# HomeHeat Control v0.5.5

Selectoare grafice uniforme pentru mod Hyundai și sursă AHS, cu confirmare separată. Pictogramă albastră de degivrare prioritară. Eliminare afișaj redundant și valori invalide (255°C). Păstrează comutarea AHS și glisoarele manuale. Testare sintetică, nu validare fizică.

### RELEASE-0.5.6.md
# HomeHeat Control v0.5.6

- Buton Update în Setări: acces direct la pagina Marketplace a integrării.
- Versiune instalată și disponibilă, citite din Home Assistant.
- Icon HomeHeat Control inclus în formatul nativ de brand Home Assistant (256/512 px).
- AHS, reglarea temperaturilor și funcționarea instalației rămân neschimbate.

### RELEASE-0.5.7.md
# AHS Control v0.5.7

- Redenumire HomeHeat Control → AHS Control, cu identitate internă păstrată.
- Icon nou: pompă de căldură, flacără și săgeți de comutare.
- Setări simplificate, fără Comenzi zona 1 și Configurare AHS duplicate.
- Pragul automat AHS este disponibil în popup-ul Sursă de căldură; se aplică numai după confirmare.
- Update și toate funcțiile existente sunt păstrate.

### RELEASE-0.5.8.md
# AHS Control v0.5.8

- Motor de observații local nou, cu indicatori independenți și agregare la 15 minute.
- Analize distincte Hyundai, Ariston, degivrări, confort și comutări AHS.
- Interfață Utilizator / Expert, calitatea datelor și motive de respingere pe indicator.
- Consumuri observate, COP din contoare pereche, ritm interior comparabil și estimare condiționată de date.
- Istoricul vechi păstrat, fără comenzi automate către echipamente. Testare sintetică; validarea pe instalație rămâne necesară.

### RELEASE-0.5.9.md
# AHS Control v0.5.9

- Setări grafice după conceptul aprobat: ilustrații Hyundai/Ariston, carduri și pictograme teal/auriu.
- Pagini funcționale pentru consum și costuri, contor, jurnal, diagnostic avansat și informații.
- Învățare Utilizator / Expert, cu grupuri pliabile și grafice; istoric vechi păstrat.
- Frecvență compresor actuală / solicitată, fără etichete suplimentare.
- Frontend versionat distinct pentru a evita reutilizarea elementului vechi. Reporniți HA după instalare.
- Logica AHS și setările echipamentelor rămân neschimbate.

### RELEASE-0.6.0.md
# Termic Hub v0.6.0

AHS Control becomes Termic Hub, preserving the existing integration domain, entity IDs, config entry, service and heating-source controls. Native ThermelYVO tab with a unified petrol-blue/gold AHS visual theme. Includes the complete pinned ThermelYVO RC5 engine, all production native configuration forms and graphical advanced options, local history and advisory-only analysis.

## Update
1. Create a full Home Assistant backup before installing through Marketplace. Update the existing integration; do not remove AHS Control.
2. Restart Home Assistant and open Termic Hub. Verify Hyundai/Ariston controls; open ThermelYVO. Existing ThermelYVO RC5 can still operate separately during this verification.
3. For permanent integration, disable (do not delete) the separate ThermelYVO entry, then open the tab and explicitly confirm copying configuration/history. The eleven storage types are verified and originals retained. Verify historical values, topology, profiles, journals and controls before removing the old integration. Do not initialize a fresh installation if existing history must be preserved.
4. If migration fails, preserve originals and backup; use retry only after reviewing the status. The actual installation has not been migrated in CI.

## Distribution
The release tag contains the fully materialized offline engine (not just the generator). GPL-3.0-only with original ThermelYVO licensing/attribution. No runtime source downloads. Published only after candidate and real HA Core CI succeed. Previous stable release v0.5.17 remains available for rollback; restoring a complete HA backup is the safest rollback after migration. No autonomous hardware commands from ThermelYVO.

### RELEASE-0.6.1.md
# Termic Hub v0.6.1

## 🇷🇴 Română
- Tabul ThermelYVO devine **Termoreglare**, cu buton propriu de setări.
- Configurarea poate fi resetată cu istoric arhivat și exportabil sau cu o generație de învățare nouă. Nicio opțiune nu șterge fișierele anterioare de recuperare.
- Analiza surselor este concentrată pe echipamente; vechea calibrare a clădirii din AHS se oprește după activarea motorului integrat. Istoricul vechi AHS nu este convertit automat în noua schemă.
- Identitatea `hyundai_controller`, serviciile și comenzile existente rămân neschimbate.

## 🇬🇧 English
- ThermelYVO is now **Termoreglare (thermal regulation)** with dedicated settings.
- Configuration reset offers an exportable history archive or a fresh learning generation; original recovery files are retained.
- Source analysis focuses on equipment. Legacy building calibration stops when the embedded engine is active. Legacy AHS history is not automatically converted to the new schema.
- The integration domain, existing services and explicit commands remain unchanged.

## Actualizare / Update
**Backup Home Assistant înainte de instalare / Back up Home Assistant before installation.** Update in place through Marketplace, then restart HA. For a standalone ThermelYVO RC5 installation, disable it first (do not delete it) and confirm migration in Termoreglare. Verify data before removing it. Real installations still need validation; CI uses synthetic data. See [migration instructions](https://github.com/mirel2505/hyundai-pdc-controller/blob/development/termic-hub/TERMIC_HUB_MIGRATION.md). GPL-3.0-only. Full embedded engine bundled in the tagged source; no runtime downloads.

[Open Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=mirel2505&repository=hyundai-pdc-controller&category=integration)

### RELEASE-BETA.md
## HomeHeat Control v0.5.0-beta.1

Versiune beta pentru testare controlată prin HACS. Nu înlocuiește versiunea stabilă v0.4.2.

- Două carduri grafice Hyundai și Ariston, meniuri Acasă și Setări.
- AHS cu compensare meteo: prag implicit −5 °C, ambele surse în compensare meteo.
- AHS manual: pragurile native +10 °C pentru centrală / −15 °C pentru PDC; comutarea manuală păstrează configurația Hyundai existentă.
- Reglarea temperaturii fixe este disponibilă numai cu compensarea meteo dezactivată.
- Ariston: curba se configurează la centrală; HomeHeat Control permite activarea AUTO și decalarea curbei.
- Învățare locală cu observații separate pentru cele două surse.
- Identitatea integrării Home Assistant și datele locale existente sunt păstrate.

Limitări: comutarea manuală nu este garantată în afara pragurilor native; Ariston NET poate raporta cu întârziere. Testele CI folosesc exclusiv date simulate, nu echipamentul fizic. Salvați un backup Home Assistant înaintea instalării. În caz de probleme, reveniți la v0.4.2 prin HACS.
