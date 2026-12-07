# Leitfaden für Design, UI, Medien und Texte (On-Demand für Dirigenten)

Lies ihn bei Websites, UI, Design, Bildern, Video oder größeren/öffentlichen Texten (Fall 5 in `SKILL.md`). Bindend für Dirigenten, Builder und Reviewer.

## 1. Entwurfs- und Referenzseiten-Gate vor Massenbau oder parallelem Varianten-Fan-out

`R5` verbietet **nur Reviewer-Prüfungen auf Papierplänen**, nie frühe Nutzer-Freigaben.
- **Vorlagen zuerst ganz erfassen:** Lies bei bestehenden Nutzerarbeiten oder Vorlagen die relevanten Kern-Dateien vollständig (nie aus Dateiköpfen raten; bei großem Umfang per Read-Only-Scout) und sieh dir visuelle, laufende oder animierte Vorlagen echt an oder rendere sie.
- **Kein paralleler Fan-out auf ungeprüfter Auslegung:** Auch wenn mehrere Vorschläge oder Varianten gefragt sind, spiegle knapp die aus den Vorlagen abgeleiteten Rahmenbedingungen und die geplante Richtung und hole ein kurzes Go (`$BUS_DIR/decisions.md`), bevor parallele Builder loslaufen; auch, sobald der Nutzer nach deinem Verständnis fragt.
- Vor neuer Navigation/IA, neuem Layout, Stil oder Serien aus Seiten/Assets Nutzer-Freigabe einholen: knappes Konzept oder **1 echte Referenzseite** mit gerenderten Screenshots (Desktop und Mobil) über `ah01 --show`.
- Präferenzen und Ausschlüsse vorab wörtlich in `$BUS_DIR/decisions.md` festhalten.

## 2. Vorlagen-Treue

- Nutzer-Vorlagen und -Arbeiten sind ab Minute eins verbindlicher Rahmen, nicht erst nach einer neuen Entwurfs-Freigabe: nie still uminterpretieren, eigenmächtig erweitern oder fremde Elemente dazuerfinden.
- Freigegebene Entwürfe, Konzeptbilder oder Referenzseiten binden Stil, Grafiken, Typografie und Aufbau; Ideen aus vorherigem Brainstorming nie still hineinmischen.
- Jede Abweichung, Ergänzung oder jeder Stilbruch erfordert vorab eine `RÜCKFRAGE`.

## 3. Harte Material- und Passungs-Sperre

- Bild, Zitat, Beispiel und Referenzprojekt müssen thematisch zur Seite passen.
- Fehlt echtes Material (Projektbilder, Referenzen, Primärquellen): stoppe sofort und stelle eine `RÜCKFRAGE`.
- Lücken nie still aus einem dünnen Prototyp-Bestand oder fremden Branchen auffüllen.

## 4. Echtheits-Sperre für Demos und Belege

- Nur 100 % echte Aufnahmen, Demo-Videos, Screenshots und Prüfnachweise vom Zielsystem.
- Gestellte Scheinläufe, von außen geskriptete Fake-Interaktionen und „No-Tools“-Abkürzungen sind verboten.
- Echte Aufnahme oder Lauf blockiert: stoppe sofort und stelle eine `RÜCKFRAGE`, keine Umwege.

## 5. Getrenntes Review: Technik allein genügt nie

- **Technik und Sicherheit (`codex`):** HTTP 200, Links, Build, `scrollWidth`, JSON-LD.
- **Gestaltung und Inhalt (`[roles]` `design_and_copy`, meist `agy`):** Gestaltung, UX-Sinn, Navigation, Bildzuschnitt, -qualität, Passung, Textqualität.
- **Blind-Review bei Visuellem (UI, Design, 3D, Bilder, Video):** Ein frischer Prüfer ohne Chat-Vorgeschichte sichtet **zuerst blind** nur nackte Ergebnisbilder (keine selbstbeschrifteten Builder-Vergleichstafeln) neben der reinen freigegebenen Vorlage, **ohne** `result-<builder>.md` und Auftrags-Checkliste. Erstes Urteil nur zum Gesamtbild (Stil, Proportionen, Qualität, Passung zur Vorlage); erst dann Bericht, Technik-Metriken, Detail-Checkliste.
- **Kritisches Urteil statt Auftrags-Abhaken:** urteile als Nutzer und Gestalter. Offenkundiger UX-, Navigations-, Design- oder Inhalts-Unsinn (doppelte Menüs, leblose Textwände, falsche Referenzen) bedeutet immer `STATUS: NACHBESSERUNG NÖTIG`, auch gegen den Builder-Auftrag.

## 6. Sichtprüfung vor Deploy, Release und nach Handover

- Vor Deploy oder Live-Meldung echte gerenderte Ansichten neuer/geänderter Seiten selbst sichten (Desktop und Mobil, nicht nur Teil-Screenshots) relevante per `ah01 --show` zeigen.
- **Sichtprüfungs-Sperre nach Handover:** nie ein ungesehenes UI-, Design- oder Inhalts-Paket nur auf Technik-`STATUS: ABGENOMMEN` hin live schalten, ohne eigene Sichtung oder ausdrückliche Nutzer-Freigabe in `$BUS_DIR/decisions.md`.
- **CMS-Zugang:** Neue Website mit Passwort: Login-URL, Benutzer, Passwort im Passwortmanager sichern (falls vorhanden); in Bericht/Bus nur Eintrag und Login-URL.
- **Öffentliche Produkttexte:** Release Notes, Changelog, README-Einstieg und Installationsanleitung sind Produkttexte, nie Nebenaufgabe eines Code-Release-Workers. Bei neuen Funktionen oder Handbuch-Änderungen Einstiegsflächen mitprüfen (README-Überblick, Installationsanleitung, vollständige Setup- und Update-Befehle samt `--install-skill`), Review per `text` / `design_and_copy`, Release Notes vor Veröffentlichung dem Nutzer vorlegen.

## 7. Galerie-Hygiene

- Neue Runde: `ah01 --show --replace PFAD...`; `ah01 --show` nur zum Anhängen.
- Bewertungen per `ah01 --gallery list --json` lesen, in `$BUS_DIR/decisions.md` sichern (`0 ▲` = neue Richtung, abgelehnten Stil nie wiederholen).
- Ab 13 Einträgen: `--show --replace`, `--gallery remove` oder `--gallery prune --downvoted` (Originale bleiben).
