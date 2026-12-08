# AHS Control v0.5.16

- Import retrospectiv local din Recorder: ultimele 7 zile disponibile, în loturi de 6 ore, maximum un lot pe minut; cursor persistent, deduplicare, retry după erori, executorul Recorder. Nu se trimit date în exterior și nu se modifică baza Recorder.
- Date istorice separate de observațiile live: nu sunt folosite la validarea echilibrului de 24 h. Date lipsă sau neconfirmate sunt respinse; fără extrapolare a temperaturilor interioare.
- Ferestre de 3 h, interpolare numai între valori înregistrate la maximum 2 h distanță, telemetrie hidraulică recentă și sursă confirmată; excludere AHS/degivrare și intervale de zi din calibrarea fizică.
- Identificare termică efectivă C/H pe baza relației dT/dt = a·Q+b·(Tin−Tout)+c. Parametri pozitivi, variație suficientă, încălzire/repaus, validare cronologică separată și stabilitate. Fără estimare dacă datele nu susțin modelul. Nu reprezintă masa materialelor sau pierderi certificate.
- Afișare Expert: progres, ferestre acceptate/respinse, erori, C efectiv kWh/K, H efectiv kW/K, constantă de timp și eroare validare. Ritmuri istorice pe camere; nu estimează căldura pe circuit sau întârzierea cauzală individuală.
- Modelele existente și istoricul păstrate; fără control automat și fără modificări ale instalației. Testele folosesc date sintetice și adapter Recorder verificat în sursa HA; validarea pe HA real este necesară.

- Calibrare continuă și pe ferestre live nocturne de 3 h, cu temperaturi între raportări reale și minimum 54 minute valide pe oră. Ferestrele live suprascriu numai duplicatele în calculul estimării; istoricul brut rămâne separat. Sunt excluse schimbările de configurație și fazele incompatibile.

- Test de integrare a importului cu Recorder simulat: loturile istorice nu cresc contorul observațiilor live și nu sunt contabilizate ca minute de echilibrare.
