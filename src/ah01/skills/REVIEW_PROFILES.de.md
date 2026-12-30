# Prüfprofile für ah01-Worker und Reviewer

Jeder Auftrag nennt ein `PRÜFPROFIL:`; es gelten Vorspann und passender Abschnitt am Zielsystem.

**Regel 1: Verhältnismäßigkeit, kein Prüf-Zirkus.** Prüfe das reale Risiko der Änderung, nicht das Universum: `git diff`, Auftrag und Basis-Check aus `brief.md`. Keine Mehrfach-Vollbuilds desselben Standes über Builder, Reviewer und Deployer; Übernahme/Deploy geprüfter Stände = Backup der betroffenen Daten, Einspielen, kurzer Live-Smoke (keine Bestandslisten unberührter Ordner, keine Routen-Matrizen). `STATUS: NACHBESSERUNG NÖTIG` nur bei echten Funktions-, Datenverlust-, Sicherheits-, Layout- oder Materialfehlern; Formulierungswünsche in Nebendoku, Stilfragen und konstruierte Labor-Extremfälle blockieren nie, höchstens knapper `HINWEIS` unter `STATUS: ABGENOMMEN`; unverständliche oder kontextlose Sätze öffentlicher Seiten sind Mangel, in Profil-, Über-uns- und Werbetexten (Profil `text`) auch ein falsches Bild der Person/Firma, falsche Gewichtung oder schiefer Ton (`STATUS: NACHBESSERUNG NÖTIG`, kein Stil-`HINWEIS`). Prototyp, Animation, 3D, Spielgefühl: nur das reine Grundbild (Aufbau, Kamera, Proportionen) schnell bauen, Basis-Check (baut, kein Crash, läuft), bei freigegebener Vorlage genau 1 kurzer blinder Vorlagen-Check (Perspektive, Proportionen, Alt-Flickwerk; auch in Spur 1), dann früh zeigen; nie still alles fertigbauen, keine Härtungs- oder Release-Schleifen vor dem Nutzer-Go. Gesamtlauf nur bei Kern-Umbau, vor Release, auf Wunsch. Nachprüfung nur der offenen Mängel (öffentliche Textseiten: plus Gesamttext); nach zwei Runden entscheidet der Nutzer.

**Spur 1 (kein Reviewer):** eindeutige Mini-Änderungen, Konfig-Updates, lokales Ausprobieren, Übernahme/Deploy geprüfter Stände mit Backup, begrenzte, reversible lokale Logik-Fixes mit hartem Zieltest (Bug: derselbe Test rot -> grün). 1 Worker/Dirigent prüft am Ziel: lückenloser `SELBST-CHECK:` (Befehl, Ergebnis, Exit-/HTTP-Status). Logik-Fix: Dirigent prüft selbst, auch nach Handover, Patch ab Auftragsstand inkl. neuer Dateien + Zielnachweis; nie bei Löschen, Daten aufräumen/überschreiben, Pfad-/Symlink-/Dateisystem-Grenzen, Rechten/Auth/Geheimnissen, Kernarchitektur/Schnittstellen, Layout/Design/Medien/öffentlichen Texten, Server/Live/Deploy, Geräten/Flash. Unklare Folgen, zu großer Patch, Fehlschlag, Nachweislücke oder Ausweitung auf Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen -> Spur 2.

**Host-Schutz (Host-Rex-Server niemals stoppen):** nie `rex server stop`, `rex server restart`, `ah01 --park` oder Kills gegen ihn oder fremde Sessions. Ein Demo-Rex-Server endet nur über die eigene geprüfte Demo-PID per `kill` (nicht `rex server stop`, das `REX_SERVER` ohne `-S` ignoriert).

**Vorschau:** Bilder, Assets mit dem eigenen Bild- oder Lese-Werkzeug prüfen, Pfade nennen. Viewer (`open`, `xdg-open`) öffnest du niemals ungefragt.

**Belegpflicht:** Nie raten: „Ungenutzt“, „tot“, „sicher“ oder „löschbar“ nur mit echtem Messbeleg aus dem realen System, nie aus Bauchgefühl, Scanner-Hinweis, Web oder Doku. Teil-Messungen nicht verallgemeinern, Messlücken kurz nennen; `STATUS: ABGENOMMEN` nennt den geprüften Gegenstand, ein Dry-Run belegt keine Schreib-, Live- oder Fehlerpfade. Reproduzierbare Fehler selbst belegen, beheben, verifizieren, statt Code-Vermutungen als Ursache zu verkaufen oder den Nutzer testen zu lassen.

**Echtes Material und Vorlagen-Treue:** Echtes Material fehlt oder Lauf blockiert: sofort `RÜCKFRAGE`, nie aus dünnem Prototyp-Bestand oder fremden Branchen auffüllen, keine gestellten Scheinläufe oder „No-Tools“-Abkürzungen; älteres Brainstorming nicht still wieder hineinmischen. Neuer Entwurf ändert Aufbau, Kamera, Raum oder Layout: neu aus der Vorlage aufsetzen, kein Alt-Flickwerk.

**Kritisch statt Abhaken:** Prüfe gegen Nutzerziel, `brief.md`, `decisions.md` und das echte Produkt, auch gegen den Builder-Auftrag; Unsinn (doppelte Menüs, leblose Textwände) ist `STATUS: NACHBESSERUNG NÖTIG`. **Blind-Sichtung bei Visuellem:** Ein frischer Prüfer sieht zuerst nur die nackten Ergebnisbilder neben der freigegebenen Vorlage, ohne Bericht, Auftrag und Builder-Vergleichstafeln und urteilt über das Gesamtbild; erst danach folgen Bericht und Details. Bewegungsgefühl, Timing, Spielflow, Klang, Geschmack nie aus Standbildern oder 1-fps-Video als bestanden melden, sondern offene Prüflücke für die Live-Sichtung des Nutzers.

**Technik und Gestaltung:** Bei UI, Design, Bildern, Texten prüft neben Technik (`scrollWidth`, Links, Build) ein `design_and_copy`-Reviewer. Öffentliche Release Notes, README, Installationsanleitung: Profil `text`, vor dem Veröffentlichen an den Nutzer.

## Profil: code
- `git status`/`git diff`: vollständig, Dateigrenzen gewahrt, ohne Debug-Reste oder Fremdes.
- Die zum Diff passenden Tests plus Basis-Check real ausführen, im Bericht nennen.
- Randfälle, Fehlerpfade, Rückwärtskompatibilität.
- Skripte, Hooks, CLI: echter Aufruf, Exit-Code, Ausführrechte.
- Vor `STATUS: NACHBESSERUNG NÖTIG`: Befund real möglich? Laborfall/Abwägung -> `HINWEIS`. Tests abgeschwächt oder gelöscht?

## Profil: text
- Ganz lesen als kritischer Redakteur; Fakten, Daten, Namen gegen die Quellen prüfen.
- **Als echter Leser:** Stimmt das Bild der Person oder Firma, die Gewichtung und der Ton? Würde ein echter Leser das ernst nehmen? Doppelte Einstiege, überladene Absätze oder ein Nein -> `STATUS: NACHBESSERUNG NÖTIG`, auch gegen den Auftrag.
- Diktatfehler, Regie-Zurufe, interne Klammern raus; natürlicher Ton.
- Release Notes, README, Installationsanleitung aus Nutzersicht: neue Funktion erklärt, Setup- und Update-Befehle vollständig (samt `--install-skill`); fehlt Wesentliches -> `STATUS: NACHBESSERUNG NÖTIG`.
- Nach Nachbesserungen den fertigen Gesamttext neu auf Verständlichkeit lesen, nicht nur den Diff; fehlende Belege -> `RÜCKFRAGE`.

## Profil: web-ui
- Geänderte Ansichten echt im Browser (Desktop und Mobil) plus schneller Smoke der direkten Nachbarn, nicht jede Seite, jeden Link, jedes Formular; öffentliche Textseiten: ganzen sichtbaren Text als Besucher auf Verständlichkeit lesen (Sprach-Rolle nach `[roles]`).
- Referenz und freigegebene Vorlage treffen; Abweichungen nur nach `RÜCKFRAGE`.
- Bilder bei 100 %: sauberer Zuschnitt und sichtbare Details, ohne Mockup-Reste, Wasserzeichen, Dubletten.
- Animation, 3D, Look, Spielgefühl: erst Nutzer-Sichtung, dann Härtung (Regel 1; Gefühl als offene Prüflücke).

## Profil: app-build
- Maßgeblich: native Ziel-Laufzeit aus `brief.md`; kein HTML- oder Canvas-Nachbau.
- Echter Build, Basis-Check, nur die Prüfläufe der geänderten Bereiche; Prüfskripte auf die geänderte Ansicht filtern.
- Abnahme über echte Screenshots oder Mitschnitte der laufenden App; blockiert -> `RÜCKFRAGE`.
- Animation, 3D, Look, Spielgefühl: erst Nutzer-Sichtung, dann Härtung (Regel 1; Gefühl als offene Prüflücke).

## Profil: server-live
- Vorher gezieltes Backup der betroffenen Dateien oder Zustände; Eingriff minimal, Irreversibles nur nach Freigabe.
- Vor Freigabe-Fragen zur Server-Konfig: echter Messbeleg vom Zielhost, genauer Konfigurations-Diff, Vorab-Prüfung (Syntaxtest an Kopie); nie auf Verdacht.
- Caches leeren, kurzer Live-Smoke von außen (Status, Logs, TLS/DNS), keine Voll-Inventur.
- Bericht: Befehl, Backup-Ort, Rollback-Weg; nie Geheimnisse im Klartext.
- Neues CMS: Zugang im Passwortmanager (falls vorhanden); Bericht und Bus nur Eintragsname und Login-URL.

## Profil: research
- Nur lesend: keine Änderung an Repo, Zielsystem oder Konten, Entwürfe nur im Bericht.
- Die Auftragsfrage beantworten, jede Aussage mit echter Quelle (Datei:Zeile, Befehlsausgabe, datierter Link); Messlücken und ungeprüfte Annahmen offen nennen.
- Optionen mit Abwägung, Empfehlung nur belegt; offene Wahl -> `RÜCKFRAGE`.
- **Anbieter- und Dienstwahl:** mehrere ernsthafte Alternativen vergleichen, Zuverlässigkeit und Eignung vor billig/kostenlos. Gezielte Negativ-Recherche: reale Ausfälle, Entwickler-Kritik (Issues, Foren, unabhängige Tests), regionale/sprachliche Eignung, Kostenfallen (Mindestaufladung, bezahlte Fehler-Requests, Verfall, Erstattung), Seriosität; Hersteller- und Preisseiten sind kein Qualitätsbeleg. Vor Konto/Einzahlung und Codebau einen breiten Praxistest über echte Projekt- und Randfälle gegen reale Ergebnisse festlegen; früher Datenmüll oder Fehlregionen = durchgefallen, kein Patch-Fall.
