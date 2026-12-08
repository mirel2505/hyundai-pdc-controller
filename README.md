# Termic Hub v0.6.0

**Dezvoltare activă:** [TERMIC_HUB_HANDOFF.md](TERMIC_HUB_HANDOFF.md). Această ramură include panoul comun, tema AHS și generatorul motorului ThermelYVO autonom; tag-ul v0.6.0 include pachetul complet offline după trecerea CI. Consultă [instrucțiunile de actualizare și migrare](RELEASE-0.6.0.md). Instrucțiunile istorice de mai jos descriu AHS Control v0.5.17.

Integrare locală Home Assistant pentru pompe Hyundai cu ESPHome 3DStar/Modbus și, opțional, centrală Ariston. Monitorizare, comenzi explicite și învățare termică fără reglaje autonome.

**Versiune stabilă de referință: [v0.5.17](https://github.com/mirel2505/hyundai-pdc-controller/releases/tag/v0.5.17).**  
**Ramura stabilă AHS:** `development/homeheat-control`. Ramura implicită `main` nu reprezintă ultima implementare.

- [Starea proiectului și instrucțiuni de preluare](PROJECT_STATE.md)
- [Plan de verificare și probleme deschise](VALIDATION.md)
- [Istoricul documentației (versiuni vechi)](docs/README-legacy.md)
- [Notele v0.5.17](RELEASE-0.5.17.md)

## Instalare și actualizare

Pentru instanțele care utilizează Marketplace integrat în Home Assistant, deschide Marketplace și caută repository-ul `mirel2505/hyundai-pdc-controller`, categoria Integration. Descarcă versiunea stabilă și repornește Home Assistant. Pentru o configurare nouă, folosește **Settings → Devices & services → Add integration → AHS Control** (denumiri pot diferi între versiunile HA). Selectează modulul 3DStar detectat, apoi deschide **AHS Control** din bara laterală. Pentru actualizare, butonul Update din Setări deschide pagina Marketplace nativă; instalarea rămâne manuală. Nu confunda fișierul tehnic de metadate `hacs.json` cu fluxul Marketplace al instalației.

## Funcționalități

- **Acasă:** două carduri Hyundai/Ariston; simboluri distincte compresor, degivrare și flacără; temperatură reală și țintă; frecvență actuală/cerută. Cadranul manual este activ doar în regimul corespunzător.
- **AHS:** selector confirmat explicit, praguri native T4HMIN și T4_AHS_ON; nu schimbă automat curbe, AUTO sau ținte. Configurația aplicată nu garantează pornirea efectivă.
- **Setări:** contor, surse interioare, diagnostic, jurnal, costuri observate, actualizare. Configure permite ținte individuale, circuite și debite manuale, senzor electric instantaneu și înregistrarea intervențiilor.
- **Învățare / Utilizator:** o singură recomandare, motivul, acțiunea sugerată, camere și progresul de echilibrare.
- **Învățare / Expert:** telemetrie, observații pe surse, degivrări, referințe tehnice, reglaje și calibrare termică. Import Recorder incremental, separat de validarea live.

## Configurare termică

Adaugă senzorii reprezentativi ai camerelor, cu ținte configurabile (implicit 22°C). Asociază circuitele și debitele citite manual în l/min, de exemplu `1:0.9,2:0.8`. Nu presupune că orice cameră are un singur circuit sau că debitul este măsurat automat. Selectează, dacă există, senzorul de putere dedicat pompei în W/kW. Pentru o intervenție fizică notează modificarea în opțiunile integrării. Senzorii lipsă sau raportările întârziate nu trebuie transformați în valori fictive.

Mai întâi echilibrarea camerelor, apoi eventual optimizarea turului. Recomandările de ±1°C sunt teste manuale condiționate de date comparabile, echilibru relativ 24 h, stabilizarea temperaturilor și urmărirea țintei. C/H reprezintă parametri efectivi estimați ai sistemului, nu caracteristici certificate sau masa fizică exactă a casei.

## Confidențialitate și continuitate

Datele de învățare sunt stocate local în fișierul privat HA `.storage/hyundai_controller.<entry_id>.learning`; configurarea rămâne în Home Assistant. Pauza de învățare nu șterge istoricul. Eliminarea integrării șterge fișierul modelului conform codului actual. Fă un backup HA separat înainte de operații distructive. GitHub salvează codul, testele și documentația, nu istoricul Recorder, setările private sau datele măsurate din locuință. Nu publica tokenuri, adrese, ID-uri private, exporturi brute, baze de date sau documente cu acces restricționat.

## Testare

```sh
python -m compileall -q custom_components
python -m unittest discover -s tests -v
node --test tests/test_panel.cjs
npm install --no-save --ignore-scripts playwright@1.51.1
npx playwright install --with-deps chromium
node tests/mobile.cjs
```

CI folosește entități și comenzi simulate; succesul testelor nu demonstrează funcționarea instalației reale. Publicarea este condiționată de testele Python, JS și Chromium. Pentru dezvoltare pornește de la [PROJECT_STATE.md](PROJECT_STATE.md), nu de la documentația istorică.

## Licență

Codul Termic Hub este licențiat GPL-3.0-only; vezi [LICENSE](LICENSE) și [NOTICE.md](NOTICE.md). Ramura de dezvoltare Termic Hub este `development/termic-hub`; ultima versiune publicată rămâne cea indicată mai sus. Vezi [TERMIC_HUB_MIGRATION.md](TERMIC_HUB_MIGRATION.md).
