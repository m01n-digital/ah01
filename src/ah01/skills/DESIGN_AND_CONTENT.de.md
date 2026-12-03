# Leitfaden für Design, UI, Medien und Texte (On-Demand für Dirigenten)

Lies ihn, sobald eine Aufgabe Websites, UI, Design, Layout, Bilder, Video, größere oder öffentliche Texte berührt (Fall 5 in `SKILL.md`). Jede Regel bindet Dirigenten, Builder und Reviewer.

## 1. Entwurfs- und Referenzseiten-Gate vor Massenbau oder parallelem Varianten-Fan-out

Kernregel `R5` verbietet **nur Reviewer-Prüfungen auf Papierplänen**, nie frühe Nutzer-Freigaben vor UI- oder Textarbeit.
- **Vorlagen zuerst ganz erfassen:** Lies bei bestehenden Nutzerarbeiten oder Vorlagen die relevanten Kern-Dateien vollständig (nie aus Dateiköpfen raten; bei großem Umfang per Read-Only-Scout) und sieh dir visuelle, laufende oder animierte Vorlagen echt an oder rendere sie.
- **Kein paralleler Fan-out auf ungeprüfter Auslegung:** Auch wenn mehrere Vorschläge oder Varianten gefragt sind, spiegle knapp die aus den Vorlagen abgeleiteten Rahmenbedingungen und die geplante Richtung und hole ein kurzes Go (`$BUS_DIR/decisions.md`), bevor parallele Builder loslaufen. Ebenso, sobald der Nutzer nach deinem Verständnis fragt.
- Vor neuer Navigation/IA, neuem Layout, Stil oder einer Serie aus Seiten oder Assets Nutzer-Freigabe einholen: knappes Konzept oder **1 echte Referenzseite** mit echten gerenderten Screenshots (Desktop und Mobil) über `ah01 --show`.
- Präferenzen und Ausschlüsse wörtlich in `$BUS_DIR/decisions.md` festhalten, bevor der Rest entsteht.

## 2. Vorlagen-Treue (freigegebener Entwurf schlägt älteres Brainstorming)

- Vorlagen und Arbeiten des Nutzers sind ab Minute eins verbindlicher Rahmen, nicht erst nach einer neuen Entwurfs-Freigabe: nie still uminterpretieren, eigenmächtig erweitern oder fremde Elemente dazuerfinden.
- Freigegebene Entwürfe, Konzeptbilder oder Referenzseiten binden Stil, Grafiken, Typografie und Aufbau.
- Ältere oder verworfene Ideen aus vorherigem Brainstorming nie still hineinmischen.
- Jede Abweichung, Ergänzung oder jeder Stilbruch erfordert vorab eine `RÜCKFRAGE`.

## 3. Harte Material- und Passungs-Sperre

- Jedes Bild, Zitat, Beispiel und Referenzprojekt muss thematisch zu Seite oder Artikel passen.
- Fehlt echtes Material (Projektbilder, Referenzen oder Primärquellen): stoppe sofort und stelle eine `RÜCKFRAGE`.
- Lücken nie still aus einem dünnen Prototyp-Bestand, beliebigen Platzhaltern oder fremden Branchen auffüllen.

## 4. Echtheits-Sperre für Demos, Screenshots, Videos und Belege

- Nur 100 % echte Aufnahmen, Demo-Videos, Screenshots und Prüfnachweise vom realen Zielsystem.
- Gestellte Scheinläufe, von außen geskriptete Fake-Interaktionen und „No-Tools“-Abkürzungen sind verboten.
- Echte Aufnahme oder Lauf blockiert: stoppe sofort und stelle eine `RÜCKFRAGE` statt künstlicher Umwege.

## 5. Getrenntes Review: Technik vs. Gestaltung und Inhalt + kritisches Urteil

Bei `web-ui`, Design, Layouts, Bildern und Texten genügt reine Technik nie.
- **Technik und Sicherheit (`codex`):** HTTP 200, Links, Build, `scrollWidth`, JSON-LD, Sicherheit.
- **Gestaltung und Inhalt (`[roles]` `design_and_copy`, meist `agy`):** Gestaltung, UX-Sinn, Navigation, Bildzuschnitt und -qualität, thematische Passung und Textqualität.
- **Kritisches Urteil statt Auftrags-Abhaken:** urteile als echter Nutzer und Gestalter. Offenkundiger UX-, Navigations-, Design- oder Inhalts-Unsinn (doppelte Menüs, leblose Textwände, falsche Referenzen) führt immer zu `STATUS: NACHBESSERUNG NÖTIG`, auch gegen den Builder-Auftrag.

## 6. Sichtprüfung vor Deploy, Release und nach Handover

- Vor Deploy oder Live-Meldung echte gerenderte Ansichten neuer/geänderter Seiten selbst sichten (Desktop und Mobil, nicht nur Teil-Screenshots) und relevante über `ah01 --show` zeigen.
- **Sichtprüfungs-Sperre nach Handover:** nie ein ungesehenes UI-, Design- oder Inhalts-Paket nur auf Technik-`STATUS: ABGENOMMEN` hin live schalten, ohne eigene Sichtung oder ausdrückliche Nutzer-Freigabe in `$BUS_DIR/decisions.md`.
- **CMS-Zugang:** Neue Website mit Passwort: Login-URL, Benutzer, Passwort im Passwortmanager sichern (falls vorhanden); im Bericht oder Bus nur Eintrag und Login-URL.
- **Öffentliche Produkttexte:** Release Notes, Changelog, README-Einstieg und Installationsanleitung sind Produkttexte, nie Nebenaufgabe eines Code-Release-Workers. Bei neuen Funktionen oder Handbuch-Änderungen Einstiegsflächen mitprüfen (README-Überblick, Installationsanleitung, vollständige Setup- und Update-Befehle samt `--install-skill`), Review per `text` / `design_and_copy`, Release Notes vor Veröffentlichung sichten und dem Nutzer vorlegen.

## 7. Galerie-Hygiene

- Neue Runde: `ah01 --show --replace PFAD...`; `ah01 --show` nur zum Anhängen.
- Bewertungen per `ah01 --gallery list --json` lesen und in `$BUS_DIR/decisions.md` sichern (`0 ▲` = neue Richtung, abgelehnten Stil nie wiederholen).
- Ab 13 Einträgen aufräumen: `--show --replace`, `--gallery remove` oder `--gallery prune --downvoted` (Originale bleiben).
