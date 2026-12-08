# DOCUMENTAȚIE ISTORICĂ — nu folosi pentru instalarea curentă

Acesta este README anterior actualizării documentare din 2026-12-08. Include instrucțiuni și afirmații depășite, păstrate pentru proveniență. Vezi [README curent](../README.md) și [PROJECT_STATE](../PROJECT_STATE.md).

# AHS Control

Panou Home Assistant pentru pompe de căldură Hyundai cu modul ESPHome 3DStar. Afișează temperaturile de tur și retur, frecvența compresorului, degivrarea și cererea sursei auxiliare. Pentru zona 1 permite selectarea modului, temperaturii manuale de tur și curbei meteo.

## Instalare prin HACS

[Adaugă integrarea în HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=mirel2505&repository=hyundai-pdc-controller&category=integration)

1. În HACS, descarcă integrarea și repornește Home Assistant.
2. Deschide **Settings → Devices & services → Add integration → Controller PDC Hyundai**.
3. Confirmă prefixul modulului ESPHome și deschide **Controller PDC** din bara laterală.

## Compatibilitate

Versiune de test pentru entitățile publicate de configurația 3DStar Hyundai. Comenzile de temperatură și curbă vizează zona 1 în modul Heat. Comenzile folosesc permisiunile utilizatorului Home Assistant. Verificarea pe echipament fizic este în curs.

## Versiunea 0.2.0

- **Acasă** păstrează comenzile zonei 1. Atinge turul, returul, temperatura exterioară sau frecvența pentru detaliile și istoricul disponibile în Home Assistant.
- **Parametri** grupează setările pe funcții. Caută după descriere, sufixul entității, numărul de meniu Hyundai sau registru. În secțiunea curbei de încălzire vezi ambele perechi exterior–tur și poți modifica punctele individual.
- **Diagnostic** afișează senzorii și stările disponibile pe modul, inclusiv debitul, energia, frecvența solicitată, erorile și ieșirile auxiliare. COP-ul cumulativ este etichetat separat.
- Catalogul cuprinde 213 definiții. Panoul prezintă entitățile existente pe instalația configurată. Pentru 47 de setări numerice există intervale de editare documentate. Editarea folosește unitatea entității, limitele și pasul. Restul intrărilor din catalog sunt afișate pentru consultare.

Surse pentru parametri: [configurația 3DStar](https://3dstar.ro/integrare_pompa_de_caldura_prin_modbus_in_home_assistant) și tabelele Hyundai [pagina 52](https://www.sibotherm.com/wp-content/uploads/Hyundai-parametri-setari-1.pdf), [pagina 53](https://www.sibotherm.com/wp-content/uploads/Hyundai-parametri-setari-2.pdf), [pagina 54](https://www.sibotherm.com/wp-content/uploads/Hyundai-parametri-setari-3.pdf).

## Configurare și comenzi în 0.3.0

La configurare poți alege modulul detectat. Dacă sunt mai multe, apar într-o listă. Poți introduce și prefixul manual. Pentru a schimba modulul ulterior, deschide **Settings → Devices & services → Controller PDC Hyundai → ⋮ → Reconfigure**.

În **Acasă**, sub o comandă indisponibilă apare motivul. La modificare poți compara valoarea curentă cu cea propusă înainte să apeși **Aplică**. În **Parametri** apar inițial setările reglabile din catalog. Debifează filtrul pentru a consulta și celelalte valori.

### Surse opționale

În **Settings → Devices & services → Controller PDC Hyundai → Configure** poți alege un contor de energie sau adăuga temperaturi. Contorul separat înlocuiește doar energia electrică afișată pe prima pagină. Diagnosticul și COP-ul cumulativ al pompei folosesc în continuare datele 3DS. Dacă un contor separat devine indisponibil, panoul afișează valoare lipsă. Ștergerea selecției revine la 3DS.

Adaugă pe rând senzorii de temperatură sau termostatele și introdu câte un nume liber. Poți redenumi sau elimina sursele. Integrarea creează un senzor Home Assistant pentru media aritmetică a temperaturilor disponibile, convertite în °C înainte de calcul. Termostatele contribuie cu temperatura măsurată. Sursele indisponibile sunt excluse. Dacă niciuna nu are o valoare, media este necunoscută. Panoul afișează sursele individuale și câte contribuie. Nu se creează și nu se atribuie camere HA.

## 0.4.0 · Panou grafic și învățare locală

Pe ecranul principal cadranul afișează ținta de tur la încălzire și turul măsurat la degivrare sau cerere AHS. În **Învățare** sunt disponibile graficul pe 6/24/48 h, abaterea turului, recuperarea temperaturii interioare, istoricul degivrărilor și comparațiile între reglaje. Estimările sunt observații și nu comandă echipamentul.

Integrarea citește entitățile deja disponibile în HA. Ascultă tranzițiile de stare, eșantionează la un minut, actualizează concluziile la aproximativ cinci minute și la tranziții, iar pentru grafic reține câte un punct la 15 minute. Modelul folosește ore complete comparabile, nu fiecare minut ca exemplu independent. Recuperarea spre confort extrapolează ritmul median al orelor similare și se afișează numai pentru ritm pozitiv suficient și orizont de maximum 12 h. Eroarea afișată se referă la predicția temperaturii peste o oră. Comparația curbelor este observațională. Orele care includ sursa auxiliară nu sunt folosite pentru aceste estimări. Pentru temperaturile casei, analiza exclude sursele fără raportare de peste două ore. Pragul de prospețime pentru tur, exterior, frecvență și debit este de 15 minute. Ora fără date continue se abandonează.

**Confidențialitate.** Modelul rulează pe instanța Home Assistant. Integrarea nu include telemetrie, cereri web, servicii AI externe, fonturi sau grafice încărcate de la distanță. Repository-ul conține cod, documentație și teste sintetice. Fișierul privat al modelului este în `.storage`; conține ore agregate și cicluri pentru ultimele 30 de zile și puncte pentru grafic pe 48 h. Selecția surselor rămâne în configurația locală. În **Configure → Învățare locală** poți schimba ținta interioară sau opri analiza. Oprirea șterge fișierul modelului; eliminarea integrării îl șterge de asemenea. Backupurile, Recorder, accesul la distanță și exporturile configurate de administratorul HA au politici independente. Instalarea și actualizarea HACS contactează GitHub.

## 0.4.1 · Configurare de pe panou

În **Acasă**, apasă pe numele auriu al pompei ca să introduci marca și puterea nominală de pe etichetă. Sub contor găsești **Adaugă senzor interior** și **Configurează contorul**. Salvarea acestor opțiuni necesită un cont administrator. Media apare sub **Diferență tur–retur (ΔT)**. Pentru redenumirea sau eliminarea unei surse folosește **Settings → Devices & services → Controller PDC Hyundai → Configure**.

În **Învățare**, ora ultimei citiri se actualizează la eșantionare inclusiv când datele Modbus sunt incomplete. Versiunea corectează conflictul cu proprietatea HA pentru stările enumerate ale unui senzor.

## 0.4.2 · Puterea nominală și senzorii interiori

Pentru o pompă aer-apă R32 recunoscută de 3DS, titlul adaugă capacitatea nominală din registrul 123 atunci când valoarea este între 4 și 30 kW. Un nume care include deja puterea se păstrează. Poți edita titlul atingându-l.

În **Parametri → Senzori interiori** poți vedea toate sursele configurate, inclusiv cele indisponibile, poți adăuga senzori și poți elimina individual o sursă din medie. Eliminarea păstrează entitatea în Home Assistant. Pe ecranul principal rămâne media în cadran.


## 0.5.0-beta.1 — dezvoltare, nu instalație validată

Interfață Acasă cu două carduri, acces la Parametri/Diagnostic pentru fiecare sursă, configurarea AHS și învățarea în Setări. Identitatea domeniului și a entităților existente rămâne neschimbată. Ariston este detectat numai dacă există o singură centrală compatibilă în HA. Curba Ariston este marcată indisponibilă dacă API-ul nu o publică. Reglarea manuală a temperaturii se deschide din cadran doar când compensarea este oprită. Modurile AHS folosesc registrele native T4HMIN și T4_AHS_ON; comanda este explicită, cu confirmare și citire după scriere, fără a garanta activarea imediată. Manual: limita AHS +10 °C și limita PDC −15 °C fac imposibilă forțarea necondiționată prin registrele disponibile. Nu se trimite comanda în afara domeniului suportat. Nu sunt publicate entități private, date reale sau credențiale. Învățarea PDC este păstrată și este adăugat un model hibrid separat, încă nevalidat pe echipament.

### Observații hibride

Modelul de dezvoltare colectează separat orele complete PDC și AHS, exclude tranzițiile și datele indisponibile, păstrează agregatele local 30 de zile și indică ΔT, abaterea de la țintă, ritmul interior (minim 3 ore) și proporția eșantioanelor active. Datele Ariston sunt considerate proaspete maximum 7 minute; proporția eșantioanelor active nu este durata exactă a arderii. Nu compară economic sursele fără contoare validate. Testele sintetice Python sunt adăugate, nu executate pe Home Assistant.

## Verificare automată (ramura de dezvoltare)

GitHub Actions verifică sintaxa Python, testele modelelor, logica AHS și interfața mobilă Chromium cu entități și comenzi complet simulate. Nu folosește un server Home Assistant real, tokenuri sau dispozitive. Comenzi locale: `python -m unittest discover -s tests -v`, `node --test tests/test_panel.cjs`; pentru testul grafic instalați Playwright 1.51.1 și Chromium și rulați `node tests/mobile.cjs`. Captura sintetică este păstrată 7 zile în artefactele CI. Nu este o validare a instalației fizice.

### Limite și restaurare AHS

În comutarea manuală spre centrală și în revenirea manuală spre PDC, codul nu modifică starea compensării Hyundai, curba sau temperatura fixă. Aceste valori rămân în controlerul fizic; nu sunt salvate într-un profil separat. AHS meteo activează explicit compensarea la ambele surse. Ariston are dialoguri de reglare pentru ținta manuală, AUTO și decalarea curbei; selectorul curbei este disponibil doar dacă o entitate reală raportează opțiunile/intervalul. Forțarea manuală în afara pragurilor native rămâne blocată; o comandă fizică M1/M2 ar necesita proiectare și verificare separată. Nicio comandă nu este executată automat de modelul de învățare.

### Decizie finală pentru beta

Curba Ariston se stabilește manual la centrală; din interfață se controlează AUTO și decalarea curbei. Comutarea AHS manuală folosește numai pragurile native validate, fără M1/M2. Versiunea beta se publică separat, după trecerea testelor, fără modificarea ramurii main și fără înlocuirea release-ului stabil.

## 0.5.1 — remediere AHS

Selector grafic și comutare serializată în backend, independentă de telefon. Preia ordinea, pauzele, confirmările și protecțiile din scriptul verificat de utilizator. Pragurile diferite pot fi sincronizate explicit; încălzirea Hyundai este reactivată numai după verificările de siguranță. Starea de configurare este distinctă de funcționarea efectivă. Cadranele separă ținta manuală și turul efectiv; actualizările externe depind de raportarea integrărilor native Ariston/3DS. Nu se scriu automat temperaturile din controler. Validarea fizică rămâne necesară.

## 0.5.2 — comutare independentă

Înlocuiește comportamentul AUTO al versiunilor precedente: selectorul sursei nu comandă compensarea meteo, curbele, decalarea sau țintele niciunei surse. Singurele scrieri permise sunt 3.4, 7.6 și reactivarea zonei 1 pe ON. Ariston NET indisponibil nu mai împiedică aplicarea pragurilor. Confirmarea funcționării rămâne distinctă de aplicarea configurației. Testele simulează cele șase tranziții în toate cele patru combinații AUTO/manual, recuperarea pragurilor diferite și protecțiile. Validarea pe echipament rămâne necesară.

## 0.5.3 — două carduri, cadrane manuale

Acasă afișează numai cele două carduri, cu selectorul AHS integrat în Hyundai și confirmare directă. Cadranele folosesc intervalul raportat de echipament, pasul numeric și confirmarea explicită înainte de scriere. În AUTO glisorul este ascuns. Stările compresor/AHS și flacără sunt afișate prin simboluri. Setarea compensării meteo are stare de așteptare separată și apeluri cu timeout, fără blocarea întregii interfețe. Logica backend AHS din 0.5.2 rămâne neschimbată. Testele sunt simulate.

## 0.5.4 — reglare directă

Glisarea cadranelor manuale transmite o singură comandă la eliberare, fără dialog. Valoarea în curs este separată de confirmarea HA. Se verifică modul manual înaintea scrierii și limitele active. Comutarea compensării afișează starea în curs doar pentru sursa respectivă, verifică starea HA, solicită cel mult o recitire nativă Ariston și încheie verificarea dacă nu primește confirmare. Nu promite răspuns imediat de la cloud. Logica AHS rămâne neschimbată.

## 0.5.5 — selectoare uniforme și degivrare

Două butoane uniforme în cardul Hyundai: mod nativ de funcționare (Auto/Răcire/Încălzire, numai opțiunile raportate) și sursă AHS. Ambele deschid un meniu și o confirmare. Răcirea/Auto nu utilizează cadranul pentru turul de încălzire. Simbolul degivrării are prioritate exclusivă, urmat de compresor și cerere AHS. Cadranele afișează doar ținta activă, cu filtrarea valorilor invalide; algoritmul existent exclude deja 255°C. AHS și salvarea directă a glisoarelor sunt păstrate.

## 0.5.6 — Update și icon

Setări include acces direct la repository-ul HomeHeat Control în Marketplace, cu versiunea raportată de entitatea update. Butonul deschide pagina nativă, nu instalează automat. Imaginile de brand sunt incluse local în `custom_components/hyundai_controller/brand/` (Home Assistant 2026.3+). Nicio modificare a controlului termic.

## 0.5.7 — AHS Control

Denumire și identitate vizuală nouă, fără schimbarea domeniului `hyundai_controller`, repository-ului sau entităților. Comenzile duplicate sunt ascunse în Setări; pragul automat se editează în selectorul de sursă și se aplică numai la confirmarea modului Automat. Update rămâne disponibil. Iconul reprezintă pompa, flacăra și transferul dintre surse. Nu se modifică backendul AHS.

## 0.5.8 — învățare cu observații independente

Algoritm local de colectare la minut, agregare la 15 minute și păstrare până la 30 zile. Indicatorii sunt validați independent; degivrările și tranzițiile sunt clasificate, nu șterg restul datelor. Separă Hyundai, Ariston, degivrare, locuință și AHS. Include consumuri observate (nu totaluri dacă există lacune), COP din contoare pereche, rate interioare comparabile, estimare condiționată a confortului și diagnosticarea datelor lipsă. Nu estimează pierderi fizice sau costul optim fără măsurători suficiente. Nu scrie setări. Istoricul anterior rămâne păstrat și accesibil în Expert. Utilizator prezintă concluzii simple, Expert oferă măsurători și limite.

## 0.5.9 — interfață grafică AHS Control

Setări în stil teal/auriu, cu ilustrații decupate din conceptul aprobat (reprezentări grafice, nu fotografii tehnice), două carduri dispozitive și șase destinații funcționale. Consumuri observate și calculator de cost cu tarife introduse manual, jurnal local de evenimente, diagnostic, informații despre versiune și configurare contor. În Expert, categorii pliabile și taburi persistente. Frecvența compresorului: măsurată / solicitată. Modul frontend și custom element versionate pentru a reduce reutilizarea interfeței vechi; restart HA necesar după update. Nu schimbă AHS sau comenzile echipamentelor. Datele și costurile parțiale sunt marcate explicit. Tarifele sunt păstrate numai pe durata sesiunii panoului.

## 0.5.10 — corecție ecran alb

Elimină modificarea atributelor elementului custom în constructor, incompatibilă cu crearea sincronă prin document.createElement. Navigarea inițială se execută după conectare. Testul Chromium încarcă acum modulele ES reale pe rute versionate și creează elementul după înregistrare, asemenea Home Assistant. Designul 0.5.9 și backendul rămân neschimbate.
