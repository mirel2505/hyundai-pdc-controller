# AGENTS.md — context pentru lucrul la Termic Hub

Fișier de context pentru Muse (și orice asistent AI) care lucrează la această integrare.
Creat la curățenia repository-ului din 17 decembrie 2026, din documentele existente ale proiectului.
Starea curentă la creare: **v0.7.29**, codul de pe `main` este codul versiunii curente.

## Ce este

Termic Hub este o integrare custom Home Assistant pentru controlul surselor de căldură și analiza
termică a locuinței, într-un singur panou local cu două secțiuni: **Surse de căldură** și
**Termoreglare**. Datele sunt procesate și stocate local în Home Assistant. Termoreglare
recomandă, **nu execută automat** recomandările și nu garantează economii.

Istoricul numelor: Controller PDC (0.2) → HomeHeat Control (0.3–0.5.6) → AHS Control
(0.5.7–0.5.17) → Termic Hub (0.6.0+) → Termic Hub Universal (0.7.0+).
Istoricul complet al versiunilor: `docs/ISTORIC-VERSIUNI.md`. Documentele detaliate vechi:
`docs/istoric/`.

## Identități care NU se schimbă

- Domeniu HA persistent: `hyundai_controller` (chiar dacă numele comercial e Termic Hub).
- Calea panoului: `controller-pdc`. ID-urile de configurare, entitățile, fișierul de stocare
  și serviciul `select_heat_source` rămân compatibile la actualizări.
- Schimbarea numelui comercial nu implică migrarea domeniului.
- Motorul Termoreglare este ThermelYVO 0.1.0-rc.5 înglobat (pin
  `d0c682d0bbc7e274f93ec8e4fccc7840553f349b`, GPL-3.0-only), materializat în
  `custom_components/hyundai_controller/thermelyvo_engine/` prin `tools/vendor_thermelyvo.py`.
  Modificările motorului trebuie să fie reproductibile prin acel generator; nu schimba pinul
  fără analiză. Runtime separat `hyundai_controller_thermelyvo`, fără a doua intrare în sidebar.
- Repository public: fără date private, secrete, tokenuri, adrese sau ID-uri reale de entități.

## Arhitectură (pe scurt)

- `custom_components/hyundai_controller/` — integrarea.
  - Surse de căldură / AHS: `ahs.py`, `ahs_service.py`, `source_control.py`,
    `source_inventory.py`, `cascade_control.py`, `auxiliary_control.py`, `hybrid.py`.
  - Analiză și învățare legacy: `learning.py`, `model.py`, `observations.py`,
    `thermal_model.py`, `thermal_archive.py`, `thermal_audit.py`.
  - Optimizare și sfaturi: `supply_optimizer.py`, `joint_optimizer.py`,
    `cooling_optimizer.py`, `predictive_advice.py`, `solar_advice.py`, `tariff_scenarios.py`.
  - Punte spre motor: `thermelyvo_bridge.py`; motorul înglobat: `thermelyvo_engine/`.
  - Panou: `panel.js` + `catalog.js` (catalog parametri Hyundai/Midea), tradus RO/EN
    (`strings.json`, `translations/`).
- `tools/` — generatoare și patch-uri de materializare a versiunilor (multe `*_patch.py`
  sunt istorice, câte unul per versiune 0.7.x; nu le șterge fără să verifici dacă
  reproducerea unei versiuni vechi mai e necesară).
- `tests/` — teste Python (unittest) și JS (node), fără Home Assistant complet.
- `tests_ha/` — teste cu Home Assistant real (pytest-homeassistant), câte un fișier de audit
  per versiune.
- `docs/` — `ISTORIC-VERSIUNI.md`, capturi (`docs/screenshots/`, cu date sintetice),
  `PUBLIC_PAGE_MAINTENANCE.md`, `istoric/` (documente vechi păstrate).

## Reguli de siguranță (din proiect, valabile în continuare)

- Nicio comandă către echipamente fără confirmare explicită a utilizatorului; nicio
  secvențiere autonomă. Termoreglare nu comandă automat instalația.
- Nu scrie la pornire (startup); comenzile verifică limitele/step/enum din HA, au timeout,
  readback și rollback numai când e sigur. Fără comenzi pentru entități lipsă/nesuportate.
- Datele vechi, lipsă sau neconfirmate blochează recomandările, nu le relaxează:
  fără interpolare inventată, fără debit zero inventat, fără valori în L/min nesusținute.
- Migrarea de la ThermelYVO separat e explicită, cu backup confirmat de administrator;
  datele originale rămân; nu rula migrarea automat.
- Estimările nu sunt măsurători certificate; validarea pe instalația reală și protecțiile
  producătorului rămân obligatorii. CI folosește date sintetice — nu echivala simularea
  cu validarea fizică.
- Înainte de orice modificare pe instalația reală a lui Mirel: backup, schimbarea arătată
  și aprobată de el, verificare după, cale de întoarcere.

## Cum se testează (local, fără minute GitHub Actions)

Mirel are foarte puține minute GitHub Actions: verificări locale întâi, schimbări grupate,
fără rulări de probă.

```bash
python3 -m unittest discover -s tests        # 103 teste la v0.7.29, ~1 s
node tests/test_panel.cjs                     # teste JS panou
python3 -m pytest tests_ha -v -p no:respx -o asyncio_mode=auto \
  -o asyncio_default_fixture_loop_scope=function -o pythonpath=.   # cere homeassistant + pytest-homeassistant
```

## Cum se publică (regula nouă, din 17 decembrie 2026)

Până la curățenie, `main` era doar pagina de prezentare, iar codul nou trăia doar în
release-uri/tag-uri (main rămăsese la 0.6.1, release-urile ajunseseră la 0.7.29).
Regula veche din `docs/PUBLIC_PAGE_MAINTENANCE.md` („nu uni codul de dezvoltare în main
doar pentru pagină") a fost înlocuită:

- `main` conține întotdeauna codul versiunii curente publicate.
- O versiune nouă se publică dintr-un commit de pe `main`: bump în `manifest.json`
  (și sincronizarea versiunii în asset-urile frontend), tag `vX.Y.Z`, release cu note.
- Se păstrează publicate doar ultimele două versiuni; notele celor vechi se arhivează în
  `docs/ISTORIC-VERSIUNI.md` înainte de ștergere.
- README RO+EN se actualizează la fiecare versiune vizibilă; capturile sunt sintetice și
  arată versiunea reală capturată (`docs/screenshots/version.txt`).
- Workflow-urile CI pornesc pe ramuri de dezvoltare, nu pe `main` (excepție:
  `docs-screenshots.yml`, doar la schimbarea fișierelor lui). Nu consuma minute Actions
  pentru verificări care merg local.

## Documente de stare

- `PROJECT_STATE.md`, `TERMIC_HUB_HANDOFF.md`, `TERMIC_HUB_MIGRATION.md`, `VALIDATION.md`
  sunt documente istorice (starea la 0.5.17–0.7.0-beta); deciziile din ele rămân valabile
  unde nu sunt contrazise mai sus, dar starea curentă e cea din acest fișier și din
  `docs/ISTORIC-VERSIUNI.md`.
- Probleme deschise cunoscute la ultimul audit static (17 decembrie 2026, pe codul vechi
  de pe main — de reverificat pe 0.7.29): editorul de parametri poate ocoli protecțiile
  AHS; panoul vizibil utilizatorilor ne-admin; comutarea AHS fără verificare de prospețime
  și fără revenire la anulare; învățare contaminabilă de senzori înghețați; salturi de
  contor fără plafon de plauzibilitate; calcule grele sincrone la deschiderea panoului;
  istorice salvate fără scriere atomică.
