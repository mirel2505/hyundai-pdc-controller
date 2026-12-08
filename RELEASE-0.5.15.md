# AHS Control v0.5.15

- Raport termic actualizat la fiecare citire de minut; inițializarea HA poate afișa date incomplete temporar.
- Setări indisponibile nu declanșează schimbări; reglajele noi sunt confirmate în trei minute distincte pe minimum 120 s. Evenimentele v1.0 sunt păstrate separat ca neconfirmate, fără a le prezenta ca intervenții reale. Istoricul vechi este păstrat; fereastra de validare termică se recalculează după migrare.
- Calcul al ritmului pe intervale reale ne-supravapuse și telemetrie de minut; funcționează cu senzori rapizi sau orari decalați. Raportările rapide sunt grupate la 5 minute pentru limitarea stocării. Verificare a distribuției raportărilor în timp, nu doar număr total.
- Echilibrarea și confortul validează și abaterile din citirile de minut; recomandarea de tur cere urmărirea țintei în cel puțin 80% din citirile comparabile și confirmarea curentă. Vechiul model nu mai poate recomanda singur creșterea turului.
- Compararea intervențiilor verifică sursa și acoperirea senzorilor. Energie estimată din minutele măsurate în fereastra ultimelor 24 de ore calendaristice, inclusiv ora în curs; acoperirea vizibilă.
- Fără schimbări ale instalației, fără control automat. Asocierea circuitelor rămâne manuală. Modelul fizic C/R și importul retrospectiv nu sunt incluse.

Validare pe codul de dezvoltare: 56 teste Python și 12 teste JavaScript trecute. Publicarea este condiționată de testele Python, JavaScript și interfață mobilă ale commitului de release.
