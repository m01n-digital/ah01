# Leitfaden für Design, UI, Medien, Texte

Für Fall 5 in `SKILL.md` und öffentliche Texte; bindend für alle Rollen. Prüfumfang und Verhältnismäßigkeit: `REVIEW_PROFILES.md`.

## 1. Entwurfs-Gate vor Massenbau oder Varianten-Fan-out

`R5` verbietet nur Reviewer-Prüfungen auf Papierplänen, nie frühe Nutzer-Freigaben.
- **Vorlagen zuerst ganz erfassen:** Kern-Dateien bestehender Nutzerarbeiten vollständig lesen (nie aus Dateiköpfen raten; Großes per Read-Only-Scout), Visuelles, Laufendes oder Animiertes echt ansehen oder rendern.
- **Kein paralleler Fan-out auf ungeprüfter Auslegung:** Rahmen und Richtung knapp spiegeln und ein kurzes Go (`$BUS_DIR/decisions.md`) holen, bevor parallele Builder loslaufen.
- Neue Navigation, Layouts, Stile oder Serien erst nach Freigabe von knappem Konzept oder **1 echte Referenzseite** (Screenshots Desktop und Mobil per `ah01 --show`). Präferenzen wörtlich in `decisions.md`.

## 2. Vorlagen-Treue

- Nutzer-Vorlagen sind ab Minute eins verbindlich: nie still uminterpretieren, eigenmächtig erweitern oder fremde Elemente dazuerfinden.
- Freigegebene Entwürfe binden Stil, Grafiken, Typografie, Aufbau; Ideen aus vorherigem Brainstorming nie still hineinmischen. Abweichungen nur nach `RÜCKFRAGE`.
- **Kein Alt-Flickwerk:** Ändert ein neu freigegebener Entwurf Aufbau, Kamera, Raum oder Layout: aus der Vorlage neu aufsetzen, nie Altes still weiterflicken.

## 3. Material- und Passungs-Sperre

- Bild, Zitat, Beispiel, Referenz müssen zu Seite oder Artikel passen.
- Fehlt echtes Material (Projektbilder, Referenzen, Quellen): stoppe sofort und stelle eine `RÜCKFRAGE`; nie aus dünnem Prototyp-Bestand, beliebigen Platzhaltern oder fremden Branchen auffüllen.

## 4. Echtheits-Sperre

- Nur echte Aufnahmen, Screenshots, Nachweise vom Zielsystem; verboten sind gestellte Scheinläufe, geskriptete Fake-Interaktionen, „No-Tools“-Abkürzungen.
- Echte Aufnahme oder Lauf blockiert: stoppe sofort und stelle eine `RÜCKFRAGE`.

## 5. Review: nie nur Technik

- **Technik:** Build, Links, `scrollWidth`. **Gestaltung/Inhalt (`design_and_copy`):** UX, Navigation, Bildzuschnitt, Passung, Textqualität.
- **Erst Nutzer-Sichtung, dann Härtung:** Animation, 3D, Look, Spielgefühl, Sound, Prototypen: schnell nur das reine Grundbild (Aufbau, Kamera, Proportionen) bauen, Basis-Check (baut, kein Crash, läuft), bei Vorlage den Blind-Check unten, dann früh zeigen. Nie still alles fertigbauen: keine Varianten, Tageszeiten, Wetter, Mobil- oder Poster-Serien, keine Code-Härtung, keine Performance-, CSP- oder Review-Schleifen vor dem Nutzer-Go. Gefühl, Geschmack nie per Standbild abnehmen: offene Prüflücke.
- **Blind-Review bei Visuellem:** Vor dem Zeigen genau **1 kurzer blinder Vorlagen-Check**: Ein frischer Prüfer sieht nur nackte Ergebnisbilder neben der freigegebenen Vorlage, ohne Bericht und Checkliste, und meldet grobe Abweichungen (Perspektive, Proportionen, Alt-Flickwerk); Details erst danach.
- **Kritisches Urteil:** doppelte Menüs, leblose Textwände, falsche Referenzen sind `STATUS: NACHBESSERUNG NÖTIG`, auch gegen den Builder-Auftrag.

## 6. Sichtprüfung vor Deploy/Release

- Neue oder geänderte Seiten vor Deploy gerendert selbst sichten (Desktop und Mobil, nicht nur Teil-Screenshots) und relevante per `ah01 --show` zeigen.
- **Sichtprüfungs-Sperre nach Handover:** Ungesehenes nie nur auf Technik-`STATUS: ABGENOMMEN` live schalten; erst eigene Sichtung oder Nutzer-Freigabe.
- **CMS-Zugang** neuer Websites im Passwortmanager (falls vorhanden); Bericht und Bus nur Eintrag und Login-URL.
- **Öffentliche Produkttexte:** Release Notes, README-Einstieg, Installationsanleitung sind nie Nebenaufgabe eines Code-Release-Workers: Einstiegsflächen und vollständige Setup- und Update-Befehle samt `--install-skill` mitprüfen (`text` / `design_and_copy`), dem Nutzer vorlegen.

## 7. Galerie-Hygiene

- Neue Runde: `ah01 --show --replace PFAD...`; `--show` hängt nur an.
- Bewertungen per `--gallery list --json` in `decisions.md` sichern (`0 ▲` = neue Richtung, abgelehnten Stil nie wiederholen).
- Ab 13 Einträgen: `--replace`, `--gallery remove` oder `prune --downvoted` (Originale bleiben).
