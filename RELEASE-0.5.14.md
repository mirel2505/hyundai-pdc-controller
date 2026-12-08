# AHS Control v0.5.14

- Model termic local per cameră, citiri la minut și raportări distincte, ritmuri 1/3/6/12/24 h.
- Echilibrare relativă înainte de recomandări de tur: 6 h abateri persistente, 24 h consecutive cu acoperire suficientă și temperaturi stabilizate pentru testul ±1°C.
- Configurarea opțională a țintei și circuitelor cu debit manual pe cameră în opțiunile integrării; jurnal de reglaje fizice și comparații la exterior apropiat.
- Energie termică PDC estimată din puterea raportată pe minute acoperite, nu energie pe cameră. Nu estimează încă C/R fizice sau întârzierea cauzală a fiecărei camere.
- Istoric independent, local, maximum 30 zile; păstrează modelele anterioare. Fără comenzi automate. Validare fizică necesară după instalare.

- Selectare opțională a unui contor de putere electrică instantanee dedicat PDC. Nu se presupune existența sau identitatea contorului.
- Recomandările de tur Hyundai sunt blocate dacă sursa curentă nu este PDC sau dacă istoricul conține prea multe tranziții/intervale neconfirmate.
