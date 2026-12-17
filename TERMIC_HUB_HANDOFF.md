# TERMIC_HUB_HANDOFF — checkpoint universal, 2026-12-08

> **Document istoric.** Starea curentă a proiectului (v0.7.29, 17 decembrie 2026) este în [AGENTS.md](AGENTS.md) și [docs/ISTORIC-VERSIUNI.md](docs/ISTORIC-VERSIUNI.md). Conținutul de mai jos descrie o etapă anterioară și rămâne păstrat pentru deciziile din el.

**Acest antet înlocuiește instrucțiunile de continuare din checkpointul vechi de mai jos.** Repository public: fără date private, secrete sau istoricul locuinței.

- Ramură activă: `development/termic-hub-universal`. Citește întâi `docs/istoric/UNIVERSAL_ROADMAP.md` și `docs/istoric/FINAL-ACCEPTANCE.md`. Main și backupul original rămân neatinse.
- Ultima beta publicată: [v0.7.0-beta.2](https://github.com/mirel2505/hyundai-pdc-controller/releases/tag/v0.7.0-beta.2). Nu confunda cu un release stabil. Ultima stabilă rămâne v0.6.1.
- Motor ThermelYVO pin RC5 d0c682d0bbc7e274f93ec8e4fccc7840553f349b; toate modificările motorului trebuie să fie reproductibile prin `tools/vendor_thermelyvo.py`. Nu schimba domeniul și entitățile legacy. Două taburi: Surse de căldură și Termoreglare, temă comună.
- CI complet verde: [48110268738](https://github.com/mirel2505/hyundai-pdc-controller/actions/runs/48110268738) pentru db8c13d0e236696c345cb7d23b85560d9f787324, include prognoză de confort validată condiționată și tarif orar 24h. Modificări ulterioare: localizare configurator 6fb00497929dd3838d10cc0dcb40528bba1d3572 și catalog 208 titluri EN (commitul acestui document). Verifică CI la HEAD, nu presupune succes.
- Rămân: traducerea tuturor narațiunilor legacy, validarea fizică pe HA, paritatea completă a configurării, modelarea efectului schimbării turului/puterii (prognoza actuală presupune regim neschimbat). Nicio secvențiere autonomă, nicio comandă fără confirmare explicită, nicio publicare stabilă prematură. Beta.2 rămâne separată.

## Checkpoint istoric (nu reprezintă starea curentă)

# TERMIC_HUB_HANDOFF — continuarea proiectului într-un chat nou

Checkpoint: 2026-12-08. Document public, fără date private, tokenuri, adrese sau istoric brut al locuinței. Nu este un release și nu autorizează instalarea sau eliminarea ThermelYVO.

## Identitate, surse și stare

- Repository: https://github.com/mirel2505/hyundai-pdc-controller
- Ramură activă: development/termic-hub. Nu modifica main sau development/homeheat-control pentru această etapă.
- Cod candidat Termic Hub v0.6.0: commit 5db51cadf5f35d380783dedaef6d532283f7a28b, tree 12c8b2c8ba8289914ea36907cd32b2b93ff3e990.
- Ultima versiune stabilă verificată: AHS Control v0.5.17, cod a6355c82b5ec45d430102a074ca8591cbe90528d, ramura development/homeheat-control.
- ThermelYVO instalat separat la ultima verificare: 0.1.0-rc.5, domeniu irpat_efficiency. Sursa completă: https://github.com/mirel2505/irpat-efficiency/tree/d0c682d0bbc7e274f93ec8e4fccc7840553f349b . RC6 este o dezvoltare separată, neintegrată. Nu schimba pinul fără analiză.
- thermelyvo-memory este repository de memorie/documentație, nu codul instalabil.
- PROJECT_STATE.md, VALIDATION.md și anexa din docs/ISTORIC-VERSIUNI.md păstrează deciziile AHS. TERMIC_HUB_MIGRATION.md descrie noua arhitectură și migrarea. Acest handoff are prioritate pentru direcția nouă.

## Cerința finală

Un singur panou Home Assistant, nume afișat Termic Hub, două taburi principale: Surse de căldură și ThermelYVO. ThermelYVO trebuie să funcționeze integral în Termic Hub după eliminarea integrării separate. Reutilizarea temporară a motorului extern RC5 este doar pentru tranziție și verificare. Păstrează domeniul hyundai_controller, calea controller-pdc, config entry, ID-urile entităților, automatizările, serviciul select_heat_source și datele AHS. Migrarea ThermelYVO păstrează ID-urile topologiei, asocierea senzorilor, opțiunile, generația și istoricul; nu deduce circuitele din denumiri. Nu dezinstala înainte de backup HA, verificarea migrării reale și aprobare distinctă.

ThermelYVO analizează și recomandă; numai AHS comandă echipamentele prin acțiuni explicite. Păstrează colectarea AHS anterioară și istoricul, fără decizii independente contradictorii în UI. Nu modifica fizic echipamentele în testare. Nu pierde funcțiile de camere, etaje, zone, construcție, circuite și debite, senzori suplimentari, jurnal, profiluri, învățare, inerție, referințe tehnice, curbe, degivrare, costuri, combustibili, COP, strategie hibridă, rapoarte, export/restaurare și configurare avansată. Resetul beta este ascuns intenționat.

## Design (ultima discuție)

Surse de căldură păstrează designul AHS turcoaz–auriu, două carduri Hyundai/Ariston, comenzi confirmate, cadran manual vizibil numai în manual, frecvență actuală / cerută, simboluri compresor/degivrare/flacără, setări grafice și ergonomie mobilă. ThermelYVO folosește momentan frontendul original RC5, montat nativ, cu formularele suplimentare în stilul propriu. Cele două stiluri NU sunt încă uniformizate. La întrebarea utilizatorului dacă au același design, răspunsul a fost nu în totalitate. Propunere de continuare, care necesită confirmare: armonizare vizuală completă turcoaz–auriu, carduri, butoane, meniuri, iconografie, grafice, tipografie și spațiere; păstrează toate funcțiile, nivelele Simplu/Expert, navigarea internă și accesibilitatea. Nu prezenta conceptul anterior drept captură reală. Testează teme și viewport mobil. Nu este implementată în acest checkpoint.

## Arhitectura candidatului

- custom_components/hyundai_controller/panel.js: două taburi native, lazy mount, verificare administrator, adaptor client limitat la API-urile de analiză/configurare și istoricul HA; fără callService în componenta ThermelYVO. Izolează erorile; controlul surselor rămâne accesibil. AHS vechi etichetat Istoric AHS.
- thermelyvo_bridge.py: detectare legacy/embedded, stări migration_ready, fresh_ready, retry_ready, conflict, unsupported, missing; API status/initialize admin-only; lock global transfer și lock per proprietar. Migrare explicită numai dintr-un entry RC5 dezactivat și descărcat, nu șters. Copierea celor 11 tipuri Store active (cu generație), comparație payload, refuz destinație divergentă, verificarea opțiunilor înainte de commit. Originalele rămân. Retry fără recopiere. Nu trata o migrare incompletă drept validată.
- tools/vendor_thermelyvo.py: include integral codul upstream fixat la commitul RC5, cu licență și modificări deterministe. Namespace intern hyundai_controller_thermelyvo, API WebSocket separat, custom element termic-hub-thermelyvo-panel, static path separat, fără al doilea sidebar. Generatorul rulează la build, nu la runtime HA.
- tools/embedded_entry.py: EntryView păstrează source_entry_id, date și opțiuni separate în thermelyvo_embedded din config entry-ul gazdă. Nu creează un al doilea entry HA.
- tools/unified_options.py: păstrează formularele native upstream (Configure → Termic Hub → ThermelYVO · configurare avansată), prefixe distincte, traduceri, checkpointuri și scriere doar a opțiunilor ThermelYVO. Nu reîncarcă sursele la editare. Reset beta ascuns, finalizarea închide flow-ul prin mesaj de salvare după checkpoint.
- tools/advanced_config.py și advanced_ui.js: senzori de umiditate/suprafețe și distribuitoare, lungime/poziție circuit, COP scenariu, combustibili/GPL, tarife și conversii, randament, auxiliar electric, strategie hibridă declarată. Validatoare upstream; fără comenzi fizice.
- backup.py: forwarding hooks de pregătire a backupului nativ HA către motorul intern.
- LICENSE și NOTICE.md: GPL-3.0-only la solicitarea utilizatorului, cu păstrarea licenței upstream. Declarația este condiționată de drepturile asupra contribuțiilor terților; nu este audit juridic complet.
- Directorul generat thermelyvo_engine nu este încă materializat în Git tree. Pin + generator + workflow permit reproducerea candidatului. Nu publica tagul brut fără motorul inclus: verifică exact formatul de pachet pe care Marketplace îl descarcă. Este un blocaj de release, nu de build CI.

## Rezultate verificate, nu estimări

CI https://github.com/mirel2505/hyundai-pdc-controller/actions/runs/48052868664 — ambele joburi success la commit 5db51cad. Motor generat: 95 fișiere Python. 575 teste Python upstream, 67 Python AHS, 13 JS, Chromium control mobil și montare nativă legacy/embedded: PASS. Cinci teste HA Core 2026.11.2: PASS:
1. inițializare independentă fără legacy;
2. copiere idempotentă a unui store și refuz destinație divergentă;
3. transfer din RC5 real în mediul de test, jurnal/profil/topologie, ștergere entry sintetic legacy, reload și verificare;
4. opțiuni native avansate: adăugare etaj, păstrarea setărilor gazdă și fără unload;
5. acțiuni avansate grafice prin WS: senzori, respingere unitate incompatibilă, COP, GPL, strategie hibridă și circuit.

Nu echivala 575 teste upstream cu testarea tuturor funcțiilor după adaptare. Testele Core folosesc date sintetice și nu validează fiecare formular sau toate stocările reale. Testul browser nu verifică exhaustiv noua interfață avansată. Cinci warnings Core; inspectează logurile înainte de release. Artefact candidat ID 16164601807, disponibil temporar la https://github.com/mirel2505/hyundai-pdc-controller/actions/runs/48052868664/artifacts/16164601807 , expiră 2026-12-22 11:46:25 UTC. Artefactul nu este release permanent; recreează-l din commit și pin dacă expiră. Nu confunda backupul de cod cu backupul HA.

## Ce mai trebuie făcut

1. Confirmă direcția designului cu utilizatorul; uniformizarea nu este încă aprobată explicit. Păstrează funcțiile, fără rescrierea motorului.
2. Verifică paritatea tuturor formularelor și a celor 11 store-uri, inclusiv migrare, repornire, salvări simultane, import/export, permisiuni non-admin, modul absent și erori. Nu relua inutil testele validate; adaugă regresii pentru lacune. Verifică comportamentul dacă legacy e reactivat după migrare și scenariul de revenire; nu promite rollback cu date noi fără reconciliere.
3. Rezolvă ambalarea release-ului Marketplace astfel încât motorul și traducerile generate să fie livrate efectiv offline. Verifică manifest, metadata, căile JS și fișierele licenței. Nu schimba main sau versiunea stabilă fără aprobare.
4. După aprobare separată de publicare, instalează prin Marketplace (nu HACS); verifică versiunea și funcționalitatea. Conectorul HA este read-only: nu poate instala, dezactiva sau reporni și nu vede UI. Pentru verificare vizuală folosește capturi furnizate sau acces browser autorizat.
5. În HA real: backup complet, confirmă configurația/istoricul, dezactivează vechiul ThermelYVO fără a-l șterge, pornește migrarea explicită, verifică toate datele și funcțiile după restart; eliminarea vechii integrări numai la aprobare distinctă.
6. Probleme vechi AHS rămân în VALIDATION.md: Recorder citește loturile dar nu acceptase ferestre reale pentru calibrare; energie/acoperire, mapări senzori/circuite. Nu afirma că sunt remediate de reunirea panourilor.
7. Actualizează această documentație la fiecare etapă importantă. Nu publica datele locuinței sau credențiale. Backupul termic/configurația reală se face separat în HA. 

## Prompt de preluare

Continuăm Termic Hub, repository mirel2505/hyundai-pdc-controller, ramura development/termic-hub. Citește TERMIC_HUB_HANDOFF.md și TERMIC_HUB_MIGRATION.md, apoi documentația AHS și VALIDATION.md. Verifică HEAD, release și CI înainte de modificări. Candidatul v0.6.0 are testele de bază trecute; motorul este independent în build, dar nu este publicat și nu este migrat în HA real. Ultima întrebare privește uniformizarea designului ThermelYVO cu AHS. Nu publica și nu modifica instalația fără confirmare. Continuă de aici.


## Politică distribuție actualizată — 8 decembrie 2026
La cererea explicită a utilizatorului, distribuțiile pentru instalare prin HA Marketplace trebuie publicate ca release normal, numerotare finală (fără sufix beta/RC), latest, după succesul CI candidate și Core. Nu folosi prerelease pentru update-urile destinate utilizatorului. Versiunea 0.7.0 conține codul validat al beta.3, cu metadate de versiune actualizate; testarea fizică și calibrarea rămân necesare. Release-urile anterioare și ramura main se păstrează pentru rollback. Nu afirma că update-ul a ajuns în HA înainte de verificarea entității Marketplace. Această politică înlocuiește instrucțiunile anterioare privind canalul beta.
