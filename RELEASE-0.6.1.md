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
