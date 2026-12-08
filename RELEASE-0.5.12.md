# AHS Control v0.5.12

Corecție urgentă de compatibilitate Home Assistant.

- În v0.5.11, constructorul LearningSensor atribuia o valoare proprietății Entity.enabled, gestionată de Home Assistant și fără setter. Această eroare poate împiedica inițializarea întregii platforme sensor, inclusiv temperatura medie.
- Preferința de învățare este acum păstrată separat în _learning_enabled. Registrul de entități este nemodificat.
- Testul de ciclu de viață reproduce proprietatea read-only și verifică inițializarea în ambele moduri, activ și pauză.
- Corecțiile v0.5.11 pentru raportare orară, protecția istoricului și diagnostic sunt păstrate.
- Nu se modifică parametrii sau comenzile AHS. Cauza indisponibilității anterioare versiunii v0.5.11 rămâne neconfirmată.
- După instalare prin Marketplace, reporniți Home Assistant și verificați starea ambelor entități. Testele sunt simulate, nu o validare pe instalația fizică.
