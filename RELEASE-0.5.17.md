# AHS Control v0.5.17

Actualizare cumulativă; include toate funcțiile v0.5.15 și v0.5.16.

- Modul Utilizator: o singură recomandare principală, motivul, acțiunea recomandată și starea curentă; fără decizii contradictorii din modelele vechi.
- Temperaturile camerelor, țintele și starea față de toleranța ±0,3°C; tendința pe 3 h numai dacă este calculabilă. Recomandările de echilibrare enumeră camerele și circuitele configurate, fără a atribui automat cauza debitului.
- Progresul echilibrului de 24 h și verificările încă neîndeplinite; separă orele consecutive cu date de orele consecutive echilibrate. Importul Recorder nu contează ca timp live validat.
- Recomandarea de tur este blocată în interfață dacă raportul este vechi, lipsesc camere sau condițiile modelului nu sunt confirmate. Reglaje exclusiv manuale.
- Calibrarea termică explicată în limbaj uzual; valori și respingeri tehnice în Expert. Link intern către Expert.
- Teste UI și simulări de stări, inclusiv afișare mobilă, date lipsă și recomandări neconfirmate.
- Nu schimbă automat setările, nu șterge istoricul; estimarea capacității termice rămâne condiționată de date. Validare pe Home Assistant real după actualizare.
