# Leitfaden für Design, UI, Medien und Texte

Gilt für Fall 5 in `SKILL.md`, bindend für alle Rollen.

## 1. Entwurfs-Gate vor Massenbau oder parallelem Varianten-Fan-out

`R5` verbietet **nur Reviewer-Prüfungen auf Papierplänen**, nie frühe Nutzer-Freigaben.
- **Vorlagen zuerst ganz erfassen:** Lies bei bestehenden Nutzerarbeiten oder Vorlagen die relevanten Kern-Dateien vollständig (nie aus Dateiköpfen raten; Großes per Read-Only-Scout), sieh dir visuelle, laufende oder animierte Vorlagen echt an oder rendere sie.
- **Kein paralleler Fan-out auf ungeprüfter Auslegung:** Auch wenn mehrere Vorschläge oder Varianten gefragt sind, spiegle knapp die aus den Vorlagen abgeleiteten Rahmenbedingungen und die geplante Richtung und hole ein kurzes Go (`$BUS_DIR/decisions.md`), bevor parallele Builder loslaufen; auch, sobald der Nutzer nach deinem Verständnis fragt.
- Vor neuer Navigation/IA, neuem Layout, Stil oder Serien aus Seiten/Assets Nutzer-Freigabe: knappes Konzept oder **1 echte Referenzseite** mit gerenderten Screenshots (Desktop, Mobil) per `ah01 --show`.
- Präferenzen, Ausschlüsse vorab wörtlich in `decisions.md`.

## 2. Vorlagen-Treue

- Nutzer-Vorlagen und -Arbeiten sind ab Minute eins verbindlicher Rahmen, nicht erst nach einer neuen Entwurfs-Freigabe: nie still uminterpretieren, eigenmächtig erweitern oder fremde Elemente dazuerfinden.
- Freigegebene Entwürfe, Konzeptbilder, Referenzseiten binden Stil, Grafiken, Typografie, Aufbau; Ideen aus vorherigem Brainstorming nie still hineinmischen.
- Jede Abweichung, Ergänzung oder jeder Stilbruch erfordert vorab eine `RÜCKFRAGE`.

## 3. Material- und Passungs-Sperre

- Bild, Zitat, Beispiel, Referenzprojekt müssen thematisch zu Seite oder Artikel passen.
- Fehlt echtes Material (Projektbilder, Referenzen, Primärquellen): stoppe sofort und stelle eine `RÜCKFRAGE`.
- Lücken nie still aus einem dünnen Prototyp-Bestand, beliebigen Platzhaltern oder fremden Branchen auffüllen.

## 4. Echtheits-Sperre

- Nur 100 % echte Aufnahmen, Demo-Videos, Screenshots, Prüfnachweise vom Zielsystem.
- Verboten: Gestellte Scheinläufe, geskriptete Fake-Interaktionen, „No-Tools“-Abkürzungen.
- Echte Aufnahme oder Lauf blockiert: stoppe sofort und stelle eine `RÜCKFRAGE`.

## 5. Getrenntes Review: nie nur Technik

- **Technik (`codex`):** HTTP 200, Links, Build, `scrollWidth`, JSON-LD, Sicherheit.
- **Gestaltung/Inhalt (`[roles]` `design_and_copy`, meist `agy`):** UX-Sinn, Navigation, Bildzuschnitt/-qualität, Passung, Textqualität.
- **Erst Nutzer-Sichtung, dann Härtung:** Animation, 3D-Bewegung, Shader/Look, Spielgefühl, Sound, Kreativ-Prototypen spürt der Nutzer live in Sekunden, KI per Standbild/1-fps-Video/Metrik nie sicher: Basis-Check (baut, kein Crash, Vorschau läuft), sofort zeigen; vor Nutzer-Go auf Richtung/Bewegung keine Performance-, CSP-, Reduced-Motion- oder Review-Schleifen, volle Spur-2-Härtung danach.
- **Blind-Review bei Visuellem (UI, Design, 3D, Bilder, Video):** Ein frischer Prüfer ohne Chat-Vorgeschichte sichtet **zuerst blind** nur nackte Ergebnisbilder (keine selbstbeschrifteten Builder-Vergleichstafeln) neben der reinen freigegebenen Vorlage, **ohne** `result-<builder>.md` und Auftrags-Checkliste. Erstes Urteil nur zum Gesamtbild (Stil, Proportionen, Qualität, Passung zur Vorlage); erst nach bestandenem Erstblick Bericht, Technik-Metriken, Detail-Checkliste.
- **Kritisches Urteil:** Offenkundiger UX-, Navigations-, Design-, Inhalts-Unsinn (doppelte Menüs, leblose Textwände, falsche Referenzen) heißt immer `STATUS: NACHBESSERUNG NÖTIG`, auch gegen den Builder-Auftrag.

## 6. Sichtprüfung vor Deploy/Release

- Vor Deploy/Live-Meldung gerenderte Ansichten neuer/geänderter Seiten selbst sichten (Desktop und Mobil, nicht nur Teil-Screenshots) und relevante per `ah01 --show` zeigen.
- **Sichtprüfungs-Sperre nach Handover:** Ungesehenes (UI, Design, Inhalt) nie nur auf Technik-`STATUS: ABGENOMMEN` hin live schalten, ohne eigene Sichtung oder ausdrückliche Nutzer-Freigabe in `decisions.md`.
- **CMS-Zugang:** Login-URL, Benutzer, Passwort neuer Websites im Passwortmanager sichern (falls vorhanden); in Bericht/Bus nur Eintrag, Login-URL.
- **Öffentliche Produkttexte:** Release Notes, Changelog, README-Einstieg, Installationsanleitung: nie Nebenaufgabe eines Code-Release-Workers. Bei neuen Funktionen oder Handbuch-Änderungen Einstiegsflächen mitprüfen (README-Überblick, Installationsanleitung, vollständige Setup- und Update-Befehle samt `--install-skill`), Review per `text` / `design_and_copy`, Release Notes vor Veröffentlichung selbst sichten, dem Nutzer vorlegen.

## 7. Galerie-Hygiene

- Neue Runde: `ah01 --show --replace PFAD...`; `--show` hängt nur an.
- Bewertungen per `ah01 --gallery list --json` lesen, in `decisions.md` sichern (`0 ▲` = neue Richtung, abgelehnten Stil nie wiederholen).
- Ab 13 Einträgen: `--show --replace`, `--gallery remove` oder `--gallery prune --downvoted` (Originale bleiben).
