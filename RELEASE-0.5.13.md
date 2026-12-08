# AHS Control v0.5.13

- Corecție a conversiilor Home Assistant: temperatura fixă Ariston fără unitate nu mai declanșează excepția convertorului. Unitățile necunoscute sunt respinse individual.
- Frecvența constantă poate fi păstrată până la 90 minute în încălzire stabilă, numai cu alt semnal recent al modulului. Este marcată ca valoare păstrată, nu raportare nouă.
- Expert afișează referința tehnică publică pentru familia Hyundai R32 monobloc 6 kW: puncte A7/W35, W45, W55, ΔT și interval orientativ de fluxostat. Modelul fizic trebuie confirmat; nu se confundă puterea nominală cu cea maximă.
- Calculul hidraulic afișează echivalentul pentru apă pură, nu puterea validată a amestecului cu antigel. Interpolarea nu extrapolează.
- Datele din documentele cu acces restricționat nu sunt publicate în acest repository.
- Diagnostic suplimentar al tipului și liniei erorilor. Fără comenzi automate, fără modificarea instalației.
- Cauza exactă a erorii de observații din instalația reală rămâne de confirmat după instalare. Importul retrospectiv și modelul adaptiv complet nu sunt incluse.
