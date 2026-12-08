# Prüfprofile für ah01-Worker und Reviewer

Jeder Auftrag nennt im Kopf ein `PRÜFPROFIL:`. Es gelten dieser Vorspann und der passende Abschnitt, geprüft wird am echten Zielsystem, nie auf Papier.

**Regel 1: Verhältnismäßigkeit, kein Prüf-Zirkus.** Prüfe das reale Risiko der Änderung, nicht das Universum: `git diff`, Auftrag und Basis-Check aus `brief.md`. Keine Mehrfach-Vollbuilds desselben Standes über Builder, Reviewer und Deployer; Übernahme oder Deploy eines geprüften Standes = Backup der betroffenen Daten, Einspielen, kurzer Live-Smoke (keine Bestandslisten unberührter Ordner, keine Routen-Matrizen). `STATUS: NACHBESSERUNG NÖTIG` nur bei echten Funktions-, Datenverlust-, Sicherheits-, Layout- oder Materialfehlern; Formulierungswünsche in Nebendoku, Stilfragen und konstruierte Labor-Extremfälle (künstliche Prozesslimits, Millisekunden-Races) blockieren nie, höchstens knapper `HINWEIS` unter `STATUS: ABGENOMMEN`. Lokales Ausprobieren, Prototyp, Animation, 3D, Spielgefühl: Basis-Check (baut, kein Crash, läuft) und sofort zeigen, keine Härtungs- oder Release-Schleifen vor dem Nutzer-Go. Gesamtlauf nur bei Kern-Umbau, vor Release oder auf Wunsch. Nachprüfung nur der offenen Mängel; nach zwei Runden entscheidet der Nutzer.

**Spur 1 (kein Reviewer):** Routine, eindeutige Mini-Änderungen ohne Logik-, Architektur- oder Sicherheitsrisiko (wörtlicher Text, Tippfehler, Einzelwert), Konfig-Updates, lokales Ausprobieren und Übernahme oder Deploy geprüfter Stände mit Backup. 1 Worker oder der Dirigent prüft am Ziel und schreibt `SELBST-CHECK:` (Befehl, Ergebnis, Exit-Code oder HTTP-Status). Fehlschlag oder Ausweitung auf Logik, Layout, Sicherheit oder Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen -> Spur 2.

**Host-Schutz (Host-Rex-Server niemals stoppen):** nie `rex server stop`, `rex server restart`, `ah01 --park` oder Kills gegen den Host-Rex-Server oder fremde Sessions. Ein eigener Demo-Rex-Server endet nur über die eigene geprüfte Demo-PID per `kill` (`rex server stop` wird nicht genutzt, weil es `REX_SERVER` ohne `-S` ignoriert).

**Vorschau:** Bilder und Assets prüfst du mit deinem eigenen Bild- oder Lese-Werkzeug und nennst die Pfade. Vorschau oder System-Viewer (`open`, `xdg-open`) öffnest du niemals ungefragt, und als Worker kein eigenmächtiges `ah01 --show`: Die Galerie befüllt ausschließlich der Dirigent, auch wo `DESIGN_AND_CONTENT` `ah01 --show` nennt. Für Einweg-Prüfskripte keine Mock-Server oder Attrappen.

**Belegpflicht:** Nie raten: „Ungenutzt“, „tot“, „sicher“ oder „löschbar“ nur mit echtem Messbeleg aus dem realen System, nie aus Bauchgefühl, Scanner-Hinweis, Web oder Doku. Teil-Messungen nicht verallgemeinern, Messlücken kurz nennen; `STATUS: ABGENOMMEN` nennt den geprüften Gegenstand, ein Dry-Run belegt keine Schreib-, Live- oder Fehlerpfade. Reproduzierbare Fehler belegen, beheben und verifizieren Agenten selbst (Logs, Traces), statt Code-Vermutungen als Ursache zu verkaufen oder den Nutzer testen zu lassen.

**Echtes Material und Vorlagen-Treue:** Bild, Zitat und Referenz passen zum Thema. Fehlt echtes Material oder ist der echte Lauf blockiert, sofort `RÜCKFRAGE`: nie aus dünnem Prototyp-Bestand oder fremden Branchen auffüllen, keine gestellten Scheinläufe oder „No-Tools“-Abkürzungen. Die freigegebene Vorlage bindet; älteres Brainstorming nicht still wieder hineinmischen.

**Kritisch statt Abhaken:** Prüfe gegen Nutzerziel, `brief.md`, `decisions.md` und das echte Produkt, auch gegen den Builder-Auftrag; offenkundiger Unsinn (doppelte Menüs, leblose Textwände, falsche Beispiele) ist `STATUS: NACHBESSERUNG NÖTIG`. **Blind-Sichtung bei Visuellem:** Ein frischer Prüfer sieht zuerst nur die nackten Ergebnisbilder neben der freigegebenen Vorlage, ohne Bericht, Auftrag und Builder-Vergleichstafeln, und urteilt über das Gesamtbild; erst danach folgen Bericht und Details. Bewegungsgefühl, Timing, Spielflow, Klang und Geschmack nie aus Standbildern oder 1-fps-Video als bestanden melden, sondern als offene Prüflücke für die Live-Sichtung des Nutzers.

**Technik und Gestaltung:** Bei UI, Design, Bildern und Texten prüft neben Technik (`scrollWidth`, Links, Build) ein `design_and_copy`-Reviewer Gestaltung, UX und Text. Öffentliche Release Notes, README-Einstieg und Installationsanleitung laufen durch Profil `text` und gehen vor dem Veröffentlichen an den Nutzer.

## Profil: code
- `git status`/`git diff`: vollständig, Dateigrenzen gewahrt, keine Debug-Reste oder fremden Änderungen.
- Die zum Diff passenden Tests plus Basis-Check real ausführen und im Bericht nennen.
- Randfälle, Fehlerpfade, Rückwärtskompatibilität, soweit sie im echten Einsatz vorkommen.
- Skripte, Hooks, CLI: echter Aufruf, Exit-Code, Ausführrechte.
- Release Notes nie nebenbei veröffentlichen: Profil `text`, vorher dem Nutzer vorlegen.

## Profil: text
- Ganz lesen wie ein kritischer Redakteur; Fakten, Daten, Namen gegen die Quellen prüfen.
- Diktatfehler, Regie-Zurufe, interne Klammern raus; natürliche Sprache, Ton passend zum Zweck.
- Release Notes, README, Installationsanleitung aus Nutzersicht: neue Funktion erklärt, Setup- und Update-Befehle vollständig (samt `--install-skill`); fehlt Wesentliches -> `STATUS: NACHBESSERUNG NÖTIG`.
- Bilder im Ergebnis mit eigenem Bild- oder Lese-Werkzeug ansehen (kein `open`/`xdg-open`, kein eigenmächtiges `ah01 --show`).
- Fehlende Belege -> `RÜCKFRAGE`; leblose Textwände -> `STATUS: NACHBESSERUNG NÖTIG`.

## Profil: web-ui
- Geänderte Ansichten echt im Browser (Desktop und Mobil) plus schneller Smoke der direkten Nachbarn, nicht jede Seite, jeden Link, jedes Formular.
- Referenz und freigegebene Vorlage treffen; Abweichungen nur nach `RÜCKFRAGE`.
- Neue Bilder bei 100 %: sauberer Zuschnitt und sichtbare Details, keine Mockup-Reste, Wasserzeichen oder Dubletten.
- Echtes Material und echte Aufnahmen, keine gestellten Scheinläufe oder „No-Tools“-Abkürzungen; UX-Unsinn ist `STATUS: NACHBESSERUNG NÖTIG`.
- Animation, 3D, Look, Spielgefühl: erst Nutzer-Sichtung, dann Härtung (Basis-Check, sofort zeigen; Gefühl als offene Prüflücke).

## Profil: app-build
- Maßgeblich ist die native Ziel-Laufzeit aus `brief.md`; kein HTML- oder Canvas-Nachbau als Ersatz.
- Echter Build, Basis-Check und nur die Prüfläufe der geänderten Bereiche; Prüfskripte auf die geänderte Ansicht filtern.
- Abnahme über echte Screenshots oder Mitschnitte der laufenden App, keine gestellten Scheinläufe oder „No-Tools“-Abkürzungen; blockiert -> `RÜCKFRAGE`.
- Schutzregeln aus `brief.md` beachten (zum Beispiel ohne Ton, keine Bot-Läufe gegen Live-Bestenlisten).
- Animation, 3D, Look, Spielgefühl: erst Nutzer-Sichtung, dann Härtung (Basis-Check, sofort zeigen; Gefühl als offene Prüflücke).

## Profil: server-live
- Vorher gezieltes Backup der betroffenen Dateien oder Zustände; Eingriff minimal, Irreversibles nur nach Freigabe.
- Vor einer Freigabe-Frage zu Server-Konfiguration: echter Messbeleg vom Zielhost, genauer Konfigurations-Diff, Vorab-Prüfung (Syntaxtest an einer Kopie); nie auf Verdacht.
- Danach Caches leeren und kurzer Live-Smoke von außen (Status, Logs, TLS/DNS), keine Voll-Inventur.
- Bericht: Befehl, Backup-Ort, Rollback-Weg; nie Geheimnisse im Klartext.
- Neues CMS: Zugang im Passwortmanager (falls vorhanden); Bericht und Bus nur Eintragsname und Login-URL.
