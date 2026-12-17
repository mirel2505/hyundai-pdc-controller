# VALIDATION — probleme deschise și criterii de acceptare

> **Document istoric.** Starea curentă a proiectului (v0.7.29, 17 decembrie 2026) este în [AGENTS.md](AGENTS.md) și [docs/ISTORIC-VERSIUNI.md](docs/ISTORIC-VERSIUNI.md). Conținutul de mai jos descrie o etapă anterioară și rămâne păstrat pentru deciziile din el.

Actualizat 2026-12-08, pentru v0.5.17. Fără telemetrie privată publicată. Starea de mai jos se referă la ultima verificare de referință; reverifică HA înainte de intervenții.

## Prioritate 1 — Recorder citește istoricul dar nu produce ferestre utile

**Confirmat:** importul complet al intervalului configurat se încheie fără eroare de transport; toate ferestrele au fost respinse cu `room_endpoints`. Nicio valoare C/H nu este confirmată. Nu descrie importul drept calibrare reușită.

Investigație:
- În `thermal_archive.Series` verifică efectiv obiectele Recorder (last_updated, entity_id, attributes, current_temperature), conversia unităților, starea inițială și intervalele dintre schimbări, separat pe fiecare cameră. Recorder poate suprima rapoartele neschimbate; un interval de peste 2 h între schimbări nu implică neapărat senzor defect.
- `extract_windows` solicită toate camerele interpolabile la ambele capete și în interior. Instrumentează per cameră motivul exact de respingere; verifică și heartbeat-ul, puterea raportată, sursa, curba și condițiile nocturne. Nu relaxa pur și simplu pragurile până apar cifre.
- Proiectează, dacă este justificat, o metodă de istoric cu acoperire și incertitudine explicită, separată de măsurătorile live; o temperatură păstrată nu este raport nou. Datele istorice nu confirmă echilibrul 24 h. Nu amesteca eșantioane incomparabile.
- După remediere, versiune de algoritm/import și reimport controlat al ferestrelor respinse anterior, fără ștergerea arhivei sau duplicare. Cursorul actual nu revine automat la loturile respinse.
- Teste: senzori cu schimbări rare, termostate cu atribute, unknown/unavailable, ore fără telemetrie, unități diferite, restart, deduplicare, lipsă Recorder, import real fără excepție. Acceptare: intervale reale explicabil acceptate sau respinse per motiv; C/H doar dacă validarea statistică trece.

## Prioritate 2 — energie și acoperirea minutelor

**Confirmat:** după migrarea versiunilor, energia termică agregată și numărul minutelor termice acoperite nu sunt consecvente. Ipoteză: `thermal_model.py` păstrează sumele istorice, dar câmpurile `thermal_n` / `electric_kw_n` sunt noi; verifică structura și migrarea, nu considera cauza demonstrată. Corectează prin numărători compatibile sau etichete explicite de acoperire necunoscută; nu inventa minute. Teste cu snapshot v0.5.14, v0.5.15 și v0.5.17, ore parțiale și restart. Verifică fereastra de energie descrisă în UI (ore calendaristice, nu rolling exact).

Verifică separat COP din contoare pereche: unități, sincronizarea timpilor, reset, acoperire, diferența dintre energie cumulată și putere instantanee. Modelele vechi pot utiliza valori held. Nu echivala puterea hidraulică aproximată pentru apă pură cu puterea reală într-un amestec de antigel.

## Prioritate 3 — configurare și referințe

- Contorul de putere dedicat PDC este disponibil în instalația de referință, dar opțiunea nouă `thermal_power_sensor` nu este încă asociată. Identifică entitatea și unitatea în HA, apoi utilizatorul o alege din Configure. Nu publica ID-ul privat.
- Asociază camerele cu circuitele reale și debitele manuale. Numărul de circuite nu stabilește automat distribuția pe camere. Nu deduce reglaje numerice din temperaturi fără date.
- Verifică acoperirea camerelor și reprezentativitatea senzorilor (soare, surse locale, amplasament). Nu folosi media generală drept substitut pentru echilibru.
- Referința Hyundai nominală este parțială, nu hartă completă de capacitate/COP. Model exact, documentație tehnică, circulator și limite trebuie confirmate. Intervalul fluxostat orientativ nu reprezintă automat debit maxim sigur. Fișele cu acces restricționat nu se republică; proiectează import local dacă este necesar.
- Documentează înainte/după la fiecare intervenție. Verifică semnătura setărilor și proveniența jurnalului: o schimbare detectată nu este neapărat modificare manuală confirmată de utilizator.

## Prioritate 4 — validarea fizică și ergonomia

- Verifică versiunea instalată/latest prin update, senzorul de învățare, `learning_errors`, `learning_error_details`, `signals`, `observations`, `thermal_model`, `thermal_archive`. Verifică și progresul la două momente distincte, nu doar existența atributelor. Starea Observare nu garantează lipsa erorilor metodologice.
- Confirmă 6 h de dezechilibru persistent și 24 h consecutive de echilibru cu date reale. Testează situațiile reci/calde, variație în curs, sursă sub țintă, degivrare, schimbări de senzori și lipsa datelor; recomandarea de tur nu poate apărea mai devreme. Nu iniția teste fizice prin modificări autonome.
- Verifică Utilizator/Expert vizual pe telefon, starea actuală, textul recomandării, camerele, progresul și absența overflow/ecran alb. CI cu Playwright folosește simulări; capturile reale necesită acces autorizat la browser HA sau capturi de la utilizator. Conectorul HA read-only nu vede interfața.
- Estimarea întârzierii cauzale exacte pe cameră, identificarea masei fizice, optimizarea economică automată AHS și controlul adaptiv automat nu sunt implementate/validate. Nu le marca drept finalizate. Modelul C/H efectiv este implementat, însă rezultatul depinde de date; fără valori inventate.
- Posibile îmbunătățiri ulterioare: adaptarea automată a pragurilor de prospețime pe senzori, consistența mediei generale cu sursele proaspete, analiză solară, discriminarea regimurilor și surselor, evaluare robustă a intervalelor și recomandări cuantificate numai când dovezile permit.

## Criterii de închidere

Fiecare problemă are reproducere, cauză confirmată sau incertitudine descrisă, test de regresie, commit și CI. Pentru release verifică tag stabil și versiune efectivă HA. Pentru învățare, dovedește colectare corectă și rezultate interpretate, nu numai compilare. Documentează limitările rămase; nu modifica instalația în timpul verificărilor read-only.
