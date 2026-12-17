# Termic Hub v0.6.0 — candidat nepublicat

> **Document istoric.** Starea curentă a proiectului (v0.7.29, 17 decembrie 2026) este în [AGENTS.md](AGENTS.md) și [docs/ISTORIC-VERSIUNI.md](docs/ISTORIC-VERSIUNI.md). Conținutul de mai jos descrie o etapă anterioară și rămâne păstrat pentru deciziile din el.

Schimbarea cerinței: Termic Hub trebuie să poată funcționa după eliminarea integrării ThermelYVO separate. Nu este suficient un link sau reutilizarea permanentă a instalării vechi.

## Etapa de compatibilitate
- Două taburi principale, Surse de căldură și ThermelYVO. Componenta originală nativă montată în Shadow DOM, fără iframe și fără copierea datelor cât timp vechiul motor rulează.
- API admin-only pentru detectare, controlul surselor rămâne funcțional dacă analiza lipsește. Adaptorul UI permite numai API-urile de analiză/configurare ThermelYVO și istoricul HA; nu expune callService.
- Identitatea hyundai_controller, calea controller-pdc, entity IDs, serviciul select_heat_source și stocarea AHS rămân neschimbate. Vechea învățare AHS colectează în continuare; recomandările active sunt în ThermelYVO.

## Pachetul independent
- Generatorul tools/vendor_thermelyvo.py include întreaga sursă RC5, fixată la commit d0c682d0bbc7e274f93ec8e4fccc7840553f349b, cu licența originală GPL-3.0. Nu descarcă nimic în HA la runtime.
- Runtime separat hyundai_controller_thermelyvo, API WebSocket separat, componentă nativă separată, fără înregistrarea unei a doua intrări sidebar. EntryView păstrează ID-ul instalației vechi, iar opțiunile sunt izolate în config entry-ul Termic Hub.
- Migrarea este explicită, necesită backup confirmat de administrator și ThermelYVO vechi dezactivat și descărcat (nu șters). Copiază toate cele 11 tipuri Store ale RC5, inclusiv generația, verifică fiecare copie, refuză suprascrierea unei destinații diferite. Datele originale rămân. Configurația se aplică numai după copiere; nu rulează migrarea automat.
- Pentru instalări fără ThermelYVO vechi, inițializare explicită a unei topologii noi.
- Copia independentă nu depinde de domeniul irpat_efficiency pentru funcționare. Ștergerea vechii integrări este permisă numai după validare, backup și confirmare separată.
- Editorul grafic, toate motoarele, datele și API-urile RC5 sunt incluse. Config flow-ul nativ standalone nu devine o a doua integrare; paritatea tuturor opțiunilor native față de editorul grafic trebuie verificată. RC6 nepublicat nu este sursă de migrare.
- GPL-3.0 inclus pentru sursa preluată; înainte de distribuția comună trebuie confirmată licența compatibilă a pachetului combinat.

## Stare
Ramură development/termic-hub, nu main și nu ramura de producție. Workflow candidat generează motorul și pachetul offline, testează Chromium cu frontend real și Core. Fără release automat. Nu modifica instalația reală până la verificare. Testele trebuie confirmate; migrarea pe datele reale, backupul și echivalența completă a funcțiilor nu sunt demonstrate încă.

Test de migrare pe HA Core cu integrarea RC5 reală, încărcată doar în mediul CI: se salvează jurnal și profil, se dezactivează vechiul entry, se copiază, se verifică datele și se șterge exclusiv entry-ul sintetic înainte de reload Termic Hub. Nu este test pe datele utilizatorului. Migrarea reală nu este autorizată de acest test.

## Paritate configurare avansată și licență
- Termic Hub GPL-3.0-only, LICENSE și NOTICE incluse în pachet; notificările originale ThermelYVO păstrate.
- Formularele native originale de configurare sunt reutilizate în Configure → Termic Hub → ThermelYVO · configurare avansată. Prefixe de pași și traduceri separate; opțiunile sunt scrise numai în zona ThermelYVO a config entry-ului; nu se reîncarcă sursele de căldură la editare. Resetul beta (funcție de dezvoltare, nu de exploatare) nu este expus, pentru a proteja istoricul.
- Editor grafic suplimentar: umiditate/suprafețe, senzori distribuitoare, lungime/poziție circuit, COP scenariu, combustibil/randament/conversii și strategie hibridă declarată. Validatoare originale, fără comenzi de echipament. Teste HA Core pentru configurare și migrare.
- Posibilitate de reîncercare a pornirii interne după copierea datelor; fără recopiere sau ștergere.
- Licența a fost declarată la solicitarea titularului, sub rezerva drepturilor asupra contribuțiilor terților. Testele și migrarea reală trebuie validate înainte de release.

## Checkpoint verificat 2026-12-08
CI 48052868664: ambele joburi success, 575 teste upstream, 67 AHS, 13 JS, browser mobil/nativ și 5 Core. Configurarea avansată și licența sunt implementate; paritatea exhaustivă, ambalarea Marketplace, migrarea reală și uniformizarea designului rămân de validat. Vezi [TERMIC_HUB_HANDOFF.md](TERMIC_HUB_HANDOFF.md) pentru starea actuală și instrucțiunile de continuare. Nu publica sau dezinstala fără aprobare.

## Design comun și publicare autorizată
Tema AHS Control este aplicată în Shadow DOM exclusiv când ThermelYVO este montat în Termic Hub, atât pentru motorul vechi, cât și pentru cel integrat. Foile de stil adoptate persistă la re-render; fallback pentru WebView fără suport. Culorile semantice (rece/cald/confort) rămân distincte. Fără modificări la calcule sau API. CI verifică tema, navigarea, configurarea, dimensiuni mobile/desktop și migrarea. Publicarea v0.6.0 a fost autorizată explicit, numai după CI verde; tag-ul release va conține motorul materializat offline, nu doar generatorul. Vechea integrare nu se elimină înainte de backup și validare reală.

## Următoarea versiune — Termoreglare și resetare
- Tabul vizibil Termoreglare păstrează API-urile, domeniile și identitățile ThermelYVO pentru compatibilitate. Buton separat Setări termoreglare. Resetarea este exclusiv motorului intern, administrator, confirmare, opțiuni arhivă exportabilă sau învățare nouă; ambele păstrează originalele pe disc pentru recuperare, fără ștergere. Generație nouă, date vechi izolate, opțiuni AHS neatinse. Teste Core pentru reset și păstrarea config entry. Arhiva este exportabilă pe tip de date, nu este fuzionată în noile calcule. Nu se publică automat această dezvoltare. 
- Panoul surselor afișează exclusiv observații de echipament. Calibrarea termică veche și importul Recorder AHS sunt oprite când motorul intern este configurat; stocarea veche este conservată. Componentele de compatibilitate legacy/hybrid rămân până la verificarea dependențelor și a echivalenței algoritmice; nu se pretinde migrarea automată a istoricului AHS în schema Termoreglare.

## Publicare v0.6.1
Publicarea a fost autorizată explicit. CI revalidează versiunea și publică tag-ul cu motorul complet, apoi actualizează main prin fast-forward cu sursa release-ului și prezentarea bilingvă, folosind numai capturi Chromium din teste. Nu se introduc date reale ale locuinței în repository.
