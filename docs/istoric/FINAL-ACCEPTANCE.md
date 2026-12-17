# Termic Hub — final lot acceptance gates (9–12)

The published beta.2 is the rollback/test baseline. No stable release or automatic hardware control is authorized by this document.

## Automated checks

- Stage 9: emitter-specific reference calculations, observation gates, mixed emitter exclusions, history reset and portable references. Corrected CI: https://github.com/mirel2505/hyundai-pdc-controller/actions/runs/48106420239
- Stage 10: common tariff and PV settings, shared observations, no conflicting fixed/variable tariffs. https://github.com/mirel2505/hyundai-pdc-controller/actions/runs/48106991968
- Stage 11: language persistence, narrow-screen layout, embedded theme, source controls and import/restore regression checks. https://github.com/mirel2505/hyundai-pdc-controller/actions/runs/48108608668
- Stage 12: require a green candidate and HA Core run for the release commit, plus manual HA acceptance below. Do not equate simulation with physical validation.

## Manual acceptance (not yet verified)

- Backup HA; retain beta.2 and verify rollback path.
- Upgrade a legacy AHS installation without loss of entities, source mode, settings, history or existing automations.
- Configure a fresh universal installation with one and multiple heat pumps, gas-only, resistive stages, mixed emitters, unavailable sensors and no PV.
- Check read-only telemetry against HA; verify each authorized command individually and ensure unknown or stale capabilities never write.
- Compare tariff intervals and measured energy/cost against independent meter and tariff records; check currency, local time and DST.
- Verify both tabs show the same saved tariff, source, PV and room mappings after refresh and restart.
- Verify Romanian/English navigation and forms on phone and desktop; review remaining legacy narratives and catalog translations.
- Verify terminal-specific recommendations with sufficient real observations and confirm cooling/condensation and predictive-model limits. Recommendations must not issue autonomous writes.
- Export/import with explicit remapping, verify archive integrity, cancel restore, then test rollback.

Physical equipment behavior and model performance need recorded real-world evidence before declaring stable. Remaining software gaps must not be hidden by publishing a release.

## Beta.3 test distribution
Authorized prerelease only after both candidate and Core pass on the release branch. The learned 3-hour supply response and 27-sequence optimizer require real calibration and manual acceptance. No stable publication or automatic physical commands.


## Politică distribuție actualizată — 8 decembrie 2026
La cererea explicită a utilizatorului, distribuțiile pentru instalare prin HA Marketplace trebuie publicate ca release normal, numerotare finală (fără sufix beta/RC), latest, după succesul CI candidate și Core. Nu folosi prerelease pentru update-urile destinate utilizatorului. Versiunea 0.7.0 conține codul validat al beta.3, cu metadate de versiune actualizate; testarea fizică și calibrarea rămân necesare. Release-urile anterioare și ramura main se păstrează pentru rollback. Nu afirma că update-ul a ajuns în HA înainte de verificarea entității Marketplace. Această politică înlocuiește instrucțiunile anterioare privind canalul beta.
