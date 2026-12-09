# Termic Hub — backup discuție și predare pentru chat nou
Data: 2026-12-09. Stare verificată din GitHub înaintea arhivării.

Acesta este un backup tehnic detaliat, cronologic, al cerințelor și deciziilor disponibile din conversație, nu un export literal al tuturor mesajelor și imaginilor. Mesajele vechi indisponibile nu sunt reconstruite. Repository-ul este public: nu include adresa locuinței, date de autentificare, tokenuri, identificatori personali sau capturi cu date private. Documentele anterioare și istoricul Git rămân sursele pentru detalii suplimentare.

## 1. Punct exact de reluare
- Repository: https://github.com/mirel2505/hyundai-pdc-controller
- Ultimul release public verificat: **v0.7.10**, https://github.com/mirel2505/hyundai-pdc-controller/releases/tag/v0.7.10
- Commit distribuție publicată: e6f2564597a5edd7cd1bd27f1ba631e48c1587fb.
- Commit cod dezvoltare înaintea acestui backup: f6f156468206fdd7802076677ca8c06359356f94.
- Branch activ: development/termic-hub-universal; release/termic-hub-0.7.10. Tag-urile anterioare rămân intacte.
- CI release: https://github.com/mirel2505/hyundai-pdc-controller/actions/runs/48242721290 — candidate, core, publish-marketplace toate completed/success, reverificate înaintea backupului. Core: 55 teste trecute, 5 avertismente. Nu echivalează cu testarea tuturor instalațiilor fizice.
- Ultima instalare live 0.7.10 nu este confirmată de utilizator în conversația disponibilă. Nu afirma că update-ul a fost instalat sau că problema a fost verificată pe instalația reală.
- Nu este autorizată o nouă modificare funcțională prin simpla cerere de backup. Continuă în noul chat de la feedback-ul utilizatorului, nu începe un proiect paralel.

## 2. Reguli de lucru stabilite
- Utilizatorul cere dezvoltare continuă, loturi complete, fără confirmări repetitive când a autorizat implementarea/testarea/publicarea. În etapa de colectare a feedback-ului, nu modifica până la acordul lui.
- Utilizatorul testează din Home Assistant, actualizare normală prin Marketplace și restart. Nu cere terminal, instalare manuală ZIP sau worker ChatGPT pentru acces la HA. Folosește conectorii disponibili, în limitele permisiunilor. Nu schimba configurația HA live fără cerere explicită și acces adecvat.
- Termic Hub este un proiect universal: Midea și clone compatibile, orice putere și monobloc/split cu entități compatibile; centrale generice cu integrare HA; surse electrice, rezistențe, mai multe pompe, cascade, configurații diverse. Nu presupune suport de control hardware acolo unde nu este verificat.
- Română/engleză, mobil/desktop, aspect petrol/auriu, Utilizator/Expert. Utilizator este modul principal, nu versiune cu recomandări restrânse. Două secțiuni Surse de căldură și Termoreglare; configurație comună, fără dublare.
- Respectă datele și istoricul existent, compatibilitatea entităților, permisiunile, limitele de siguranță. Recomandările Termoreglare sunt consultative, fără comenzi automate ale debitmetrelor sau surselor. Nu confunda implementarea, testul automat, publicarea și testul fizic.
- Propunerile utilizatorului exprimă obiective; adaptează corect tehnic soluția, explică diferențele, nu aproba automat ipoteze greșite.
- Salvează cerințele, codul și stadiul verificat în GitHub periodic. Nu promite muncă în fundal în chat.
- Motorul ThermelYVO este vendorizat din mirel2505/irpat-efficiency la pin d0c682d0bbc7e274f93ec8e4fccc7840553f349b. Generator: tools/vendor_thermelyvo.py. Schimbările motorului și frontendului încorporat trebuie aplicate prin patch-uri reproductibile, nu numai în fișierele generate. Domeniu hyundai_controller, namespace embedded hyundai_controller_thermelyvo. Păstrează licența GPL.
- CI .github/workflows/universal-ci.yml: candidate (Python, Node, Chromium), Core (HA), apoi publish-marketplace numai din ramura explicită release și după ambele suite. Versiuni manifest/assets/teste/workflow sincronizate. Release tag materializează exact conținutul ZIP validat; verificare blob cu blob. Nu sări testele pentru a grăbi publicarea.

## 3. Istoric și cerințe până la 0.7.6
- Vezi docs/UNIVERSAL_ROADMAP.md pentru dezvoltarea inițială, universalizare, migrare, surse și configurație. Documentul este istoric, nu reflectă automat starea ultimului release.
- 0.7.2 inventar comun, independent de configurarea camerelor, asocierea surselor, curba 9.
- 0.7.3 remediere distribuție: tag-ul instalabil conține exact motorul validat, nu o copie veche.
- 0.7.4 configurator surse grupat, adăugare rapidă Midea/Ariston, agent termic separat (procent glicol, densitate, capacitate calorică).
- 0.7.5 grafic interactiv curbă meteo, previzualizare la atingere, grilă adaptivă, referință curbă 1.
- 0.7.6 păstrează starea de încălzire când se schimbă curbele 1–9 ori parametrii curbei 9. Nu forțează pornirea compresorului; verificări de stare și confirmare dacă este necesară recuperarea. Testul real relatat în chat: trecerea 1→2→9 fără oprirea încălzirii după remediere. Nu extrapola la toate firmware-urile.

## 4. Cerințe 0.7.7 — discuția integrală la nivel funcțional
Referință: docs/TERMIC_HUB_077_PLAN.md (include planul original și checkpoint-ul de implementare).
### 4.1 UI
- Mutarea analizei predictive „Răspuns la puteri măsurate” din cardul Surse de căldură în Termoreglare → Analiză, detalii Expert; recomandările de bază apar și în Utilizator.
- Buton refresh lângă setări în Surse de căldură; recitire date, animație, fără schimbarea parametrilor.
### 4.2 Distribuitoare și debitmetre
- Prima accesare: configurare obligatorie a tuturor citirilor fizice pe distribuitor. După referința completă salvată, formularul inițial dispare. Nu solicita utilizatorului să aleagă arbitrar faza jurnalului.
- Algoritmul recomandă buclele ce necesită deschidere/închidere, când dovezile permit. După reglaj, utilizatorul înregistrează toate debitele reale, inclusiv buclele neatinse, și marchează ce a reglat fizic.
- Cerință explicită: „Și desigur o funcție de modificare manuala (în afara recomandărilor)”. Disponibilă permanent după inițializare; învață și din intervențiile manuale; păstrează istoricul, reevaluează după stabilizare. Calibrarea fără schimbare de valve este distinctă.
- Circulator cu turație variabilă: la fiecare citire memorează debitul sursei în întreaga fereastră de măsurare, nu doar la salvare; verifică stabilitatea, unitățile, sumă distribuitor, eventual turație. Exemplu discutat: 1.5 m³/h = 25 l/min; 11 × 1 l/min = 11 l/min; diferența de 14 l/min este doar bilanț în exemplu, nu dovadă că tot restul trece prin bypass.
- Nu considera variația naturală a pompei un reglaj fizic. Nu presupune raport fix între debitul sursei și fiecare buclă; bypass, separatoare, actuatoare, mai multe distribuitoare și surse pot schimba distribuția. Prioritate măsurătorilor directe. Interpolare empirică în domeniul observat după cel puțin trei măsurători complete și comparabile, fără extrapolare. Estimarea nu este citire live.
- Implementare: tools/hydraulic_workflow.py, tools/hydraulic_runtime.py, tools/hydraulic_patch.py. Fereastră server 20–1200 secunde, citiri la 10 secunde, prag relativ de stabilitate provizoriu 10%; condiții restrictive pentru calibrare. Teste dedicate tests_ha/test_077_workflow.py. Pragurile sunt euristici, nu norme de punere în funcțiune.
### 4.3 Analiză: funcția centrală
- Întâi echilibru relativ între camere, chiar dacă temperatura țintă nu este atinsă. Utilizatorul a cerut aceeași temperatură +/-0.5°C; implementarea folosește conservator max-min <=0.5°C între abaterile față de ținte și rezidual <=0.3°C față de media comună; țintele diferite intenționat sunt respectate. Toleranța confortului individual este separată.
- Validare echilibru pe minimum 24h cu date reprezentative; numai după aceea recomandă ajustarea globală a turului/curbei meteo. Dacă se pierde echilibrul, revino la analiză hidraulică. Învață casa în regimuri calde/reci, inerție, aport solar, degivrări, intervenții, schimbări de sursă. Ferestrele de evaluare actuale sunt mai lungi pentru recomandările hidraulice (48h și condiții suplimentare de efect); nu confunda acestea cu validarea echilibrului de 24h.
- Utilizator și Expert au aceleași etape, recomandări, progres și acțiuni. Expert adaugă justificări și calitate/diagnoză. Utilizator trebuie să înțeleagă ce se întâmplă, ce modifică, de ce și când se evaluează.
- Recomandările numerice de debit sunt condiționate de date comparabile, limite sigure și identificarea circuitului. Nu inventa valori pentru bypass, surse alternative sau topologii insuficient măsurate.
### 4.4 Energie
- Contor electric extern asociat sursei, prioritar când valid; contorizare din momentul configurării contorului, index inițial, fără consum anterior. Exemplu: configurat 12 februarie, prima lună parțială până în ultima zi; următoarele luni calendaristice complete.
- Istoric pe zile, săptămâni luni–duminică, luni, ani; fus orar HA, cost conform tarifelor configurate. Nu dubla consumul intern/extern. Resetări, înlocuiri, reporniri și goluri tratate explicit. Istoricul vechiului contor arhivat distinct. Intervalele peste miezul nopții cu repartizare necunoscută nu sunt inventate; totalul verificat este inclus doar în perioada care acoperă ambele capete.
- Implementare: external_meter.py, source_observations.py, source_inventory.py, tools/climate_energy_ui.js. Contor dedicat unei surse; asocierea duplicată este refuzată. Contor comun mai multor surse fără dublare și fără alocări inventate este o limitare/cerință de verificat separat. Golurile mari nu sunt completate automat.
### 4.5 Date climatice automate
- Cerință exactă: „Doar introducem locația”. Utilizează locația HA implicit, opțiune de coordonate/locație alternativă, acord explicit pentru Open-Meteo. Nu cere introducerea manuală a factorilor meteorologici.
- Umiditate/punct de rouă exterior, temperatură aer, radiație solară, vânt/direcție, nebulozitate, precipitații, temperatură și umiditate sol la adâncimi disponibile, prognoză. Distinge măsurat local vs modelat, observație vs prognoză, nu pretinde temperatura solului sub fundație. Eșecul API nu trebuie să blocheze integrarea.
- Factorii suplimentari se folosesc predictiv numai dacă îmbunătățesc validarea temporală comparativă și holdout independent. Nu aplica ponderi arbitrare sau pretinde calibrare reală după simpla instalare. Umiditatea interioară măsurată rămâne obligatorie pentru evaluarea sigură a condensului în răcire; nu substitui exteriorul.
- Implementare climate_context.py, tools/climate_features.py și tools/climate_energy_patch.py. Teste: parsare, timestamp, selecție pe validare, refuz holdout nereușit, configurație. Factorii de mediu sunt disponibili, dar influența reală și precizia necesită date acumulate în instalație.
### 4.6 Publicare
- 0.7.7 publicată, confirmată ulterior înainte de 0.7.8. În procesul inițial, a fost corectat locatorul din testul browser al contorului extern și adaptorul admin a permis explicit measurement_start fără comenzi hardware.

## 5. 0.7.8–0.7.10 — corecțiile după testarea utilizatorului
### 0.7.8
Utilizatorul a întrebat de ce senzorul deja asociat Vestibulului nu apare în lista Dressingului și dacă „Elimină” șterge camera. Blocarea duplicatelor între camere era în cod, nu HA. „Elimină” pentru binding elimină asocierea, nu camera. Utilizatorul a cerut implementare, testare, publicare.
- Permis reutilizarea explicită a aceluiași senzor în camere diferite; păstrat refuzul duplicatului în aceeași cameră și conflictului cu exterior/telemetrie.
- Adăugat „Înlocuiește senzorul” atomic: păstrează ID-ul bindingului, camera, circuitele, țintele și istoricul; offset-ul vechiului senzor nu se transferă. Analiza se recalibrează după modificarea configurației.
- Marcaj senzor comun, nu dovezi independente.
- CI 48239236028: 51/51 Core, candidate și publish succes. Release v0.7.8. Document docs/TERMIC_HUB_078.md.
### 0.7.9
Captura utilizatorului după 0.7.8 arăta „Referință comună: Vestibul, Dressing”, urmat de blocarea Etapei 2 cu mesaj „Asociază toate circuitele, senzorii și țintele zonei”. Cauza: temperature_conflicts bloca întregul grup de încălzire.
- 0.7.9 a deduplicat referințele compatibile și a permis analiza restului casei, dar a proiectat temporar circuitele către un reprezentant în modelul de analiză și a oferit recomandări colective. Această abordare a fost respinsă explicit de utilizator, chiar dacă topologia salvată rămânea intactă.
- CI 48241697465: 54/54 Core, candidate și publish succes. Release v0.7.9. Document docs/TERMIC_HUB_079.md. NU reveni la această abordare.
### 0.7.10 — decizia finală, obligatorie
Citat utilizator: „Nu au aceleași circuite hidraulice, vestibulul are 2 circuite, dressingul circuitul lui, așa că nu le lega ... că hidraulica!”
- Vestibul: două circuite proprii. Dressing: un circuit propriu. Senzor de temperatură comun. Nu uni camere, circuite, debite, identificatori, proprietari, jurnal, intervenții sau modelul hidraulic intern.
- Deduplicarea este STRICT statistică, la nivelul observațiilor de temperatură compatibile, cu valori aliniate. Topologia fizică rămâne identică. Fără copiere cu reasociere de circuit nici măcar în analiză. Dacă sunt arii valide, ponderarea poate folosi aria totală reprezentată, nu numărul artificial de senzori.
- În analiza afișată fiecare cameră are propriile bucle și propriul istoric. Nicio recomandare de reglare individuală sau colectivă bazată exclusiv pe temperatura comună. Pentru ambele camere: monitorizare și explicație că lipsesc dovezi termice individuale. Recomandările pentru camerele cu senzori independenți continuă.
- Validarea echilibrului relativ se face între referințele termice independente. Aceasta NU certifică temperatura individuală a celor două camere. Recomandările de tur rămân posibile după îndeplinirea criteriilor existente. Configurațiile cu ținte/calibrări/zone diferite sau suprapuneri parțiale rămân semnalate ca incompatibile; nu inventa o soluție hidraulică.
- tools/shared_thermal_groups.py, tools/shared_balance_patch.py, tools/separate_hydraulics_patch.py și tools/shared_sensor_patch.py. Teste tests_ha/test_078_shared_sensor.py și tests_ha/test_079_shared_balance.py (actualizat pentru 0.7.10).
- Teste specifice: topologia identică, două bucle la Vestibul și una la Dressing, celelalte camere primesc recomandări, tur eligibil când referințele sunt echilibrate, istoric contradictoriu respins, ținte/legături incompatibile detectate, efectul fiecărei bucle păstrează ID-ul camerei fizice. 55/55 Core. Release confirmat și proces de publicare finalizat.
- Document docs/TERMIC_HUB_0710.md. Aceasta este ultima stare autorizată.

## 6. Ce trebuie verificat în noul chat, fără a inventa sarcini noi
1. Confirmă că utilizatorul a instalat v0.7.10 și a repornit HA; dacă a trimis feedback, verifică punctual. Niciun update suplimentar nu este cerut acum.
2. Confirmă în configurare/circuite și Analiză că Vestibulul păstrează 2 bucle, Dressingul 1; nu este necesară reconfigurarea dacă datele sunt intacte. Verifică mesajele și fluxul de recomandări pentru restul camerelor. Nu folosi aceeași măsurătoare ca dovadă independentă. Media de confort din dashboard/senzorul mediu HA și alte modele care utilizează camerele trebuie auditate separat dacă utilizatorul semnalează dublă pondere; 0.7.10 a corectat pipeline-ul de echilibrare și curba, nu dovedește deduplicare în toate statisticile sau toate optimizatoarele.
3. Verifică inițializarea distribuitorului, reglajul manual, fereastra de măsurare și contorul extern după update. Calibrarea empirică și predicțiile climatice necesită date reale. Nu reseta istoricul pentru a grăbi învățarea.
4. Dacă apare o problemă nouă, citește codul exact al tag-ului instalat, reproduce în test, modifică pe branch development, documentează și publică o versiune nouă numai după CI. Nu confunda o problemă de date lipsă cu un defect UI.
5. Pentru backlog universal mai vechi consultă docs/UNIVERSAL_ROADMAP.md și istoricul commiturilor; verifică ce există înainte de a declara restant sau finalizat. Nu transforma cerințele vechi în noi sarcini fără verificare.
6. Limitări cunoscute: senzori comuni nu identifică termic fiecare circuit; numeric flow trial are condiții restrictive; contor comun nealocat mai multor surse; calibrare și validare reală încă necesare; suport universal hardware nu poate fi garantat fără testare. Nu promite control automat unde este doar recomandare.
7. Utilizatorul solicită salvarea progresului în GitHub și transferul la chat nou. Arhiva este documentație tehnică, nu export integral brut al contului ChatGPT sau backup al bazei HA.

## 7. Referințe de continuare
- docs/UNIVERSAL_ROADMAP.md
- docs/TERMIC_HUB_077_PLAN.md
- docs/TERMIC_HUB_078.md
- docs/TERMIC_HUB_079.md
- docs/TERMIC_HUB_0710.md
- tests_ha/test_077_workflow.py, test_078_shared_sensor.py, test_079_shared_balance.py
- tests/termic-hub-browser.cjs, tests/universal-browser.cjs
- Release CI 0.7.10: https://github.com/mirel2505/hyundai-pdc-controller/actions/runs/48242721290

## 8. Mesaj pentru noul chat
„Continuăm proiectul Termic Hub din repository-ul mirel2505/hyundai-pdc-controller. Citește mai întâi docs/CHAT_HANDOFF_2026-12-09.md de pe branch development/termic-hub-universal și documentele indicate acolo. Ultima versiune publicată verificată este 0.7.10. Păstrează toate cerințele și configurația, inclusiv separarea circuitelor Vestibul (2) și Dressing (1), chiar dacă folosesc același senzor de temperatură. Verifică starea actuală din GitHub înainte de modificări. Continuăm de la feedback-ul meu, nu reluăm proiectul de la zero.”
