# AHS Control v0.5.11

- Valabilitate: interior/exterior/tur/retur Hyundai 90 min; Ariston 15 min; debit/frecvență 2 min; energie 120 min.
- Senzorul rămâne prezent când învățarea este oprită; pauza nu șterge istoricul.
- Recuperarea inițializării, erorile de citire și modelele independente sunt diagnosticate; un model nu oprește celelalte.
- Istoricul necitibil nu este înlocuit cu un istoric gol.
- Ritmul interior pentru senzori lenți folosește ferestre de aproximativ o oră și raportări distincte.
- Interfața Expert arată erorile și vârsta măsurătorilor.
- Recomandări prudente, în funcție de cazuri comparabile: se separă imposibilitatea de a atinge turul cerut de situația în care turul este urmărit, dar casa nu se încălzește. Reglarea manuală se compară minimum 24 h, după verificarea echilibrului camerelor.
- Teste de ciclu de viață cu dubluri Home Assistant pentru pornire, pauză, recuperarea istoricului și erori parțiale. Nu sunt teste pe echipament fizic.
- Reglajele și serviciile AHS rămân neschimbate. Nu se activează control adaptiv automat.
- Cauza exactă a indisponibilității anterioare nu a fost confirmată în logurile accesibile. Validarea pe instalație este obligatorie după instalare.

Actualizați din Marketplace și reporniți Home Assistant. Faceți backup înainte.
