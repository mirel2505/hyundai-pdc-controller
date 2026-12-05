## HomeHeat Control v0.5.0

Release disponibil prin Marketplace în Home Assistant. Versiunea v0.4.2 rămâne disponibilă pentru revenire. Validarea pe instalația fizică nu a fost încă efectuată.

- Două carduri grafice Hyundai și Ariston, meniuri Acasă și Setări.
- AHS cu compensare meteo: prag implicit −5 °C, ambele surse în compensare meteo.
- AHS manual: pragurile native +10 °C pentru centrală / −15 °C pentru PDC; comutarea manuală păstrează configurația Hyundai existentă.
- Reglarea temperaturii fixe este disponibilă numai cu compensarea meteo dezactivată.
- Ariston: curba se configurează la centrală; HomeHeat Control permite activarea AUTO și decalarea curbei.
- Învățare locală cu observații separate pentru cele două surse.
- Identitatea integrării Home Assistant și datele locale existente sunt păstrate.

Limitări: comutarea manuală nu este garantată în afara pragurilor native; Ariston NET poate raporta cu întârziere. Testele CI folosesc exclusiv date simulate, nu echipamentul fizic. Salvați un backup Home Assistant înaintea instalării. În caz de probleme, reveniți la v0.4.2 prin Marketplace.
