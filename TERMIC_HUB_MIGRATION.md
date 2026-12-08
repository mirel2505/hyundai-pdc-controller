# Termic Hub v0.6.0 — candidat nepublicat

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
