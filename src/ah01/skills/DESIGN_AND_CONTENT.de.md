# Leitfaden für Design, UI, Medien und Texte (On-Demand für Dirigenten)

Lies ihn, sobald eine Aufgabe Websites, UI, Design, Layout, Bilder, Video, größere oder öffentliche Texte berührt (Fall 5 in `SKILL.md`). Jede Regel bindet Dirigenten, Builder und Reviewer.

## 1. Entwurfs- und Referenzseiten-Gate vor Massenbau oder parallelem Varianten-Fan-out

Kernregel `R5` verbietet **nur Reviewer-Prüfungen auf Papierplänen**, niemals frühe Nutzer-Freigaben vor UI- oder Textarbeit.
- **Vorlagen zuerst ganz erfassen:** Bei Nutzer-Vorlagen lies die relevanten Kern-Dateien vollständig (nie aus Dateiköpfen raten; bei großem Umfang per Read-Only-Scout) und sieh dir visuelle, laufende oder animierte Vorlagen echt an oder rendere sie.
- **Kein paralleler Fan-out auf ungeprüfter Auslegung:** Auch wenn mehrere Vorschläge oder Varianten gefragt sind, spiegle zuerst knapp die aus den Vorlagen abgeleiteten Rahmenbedingungen und die geplante Richtung und hole ein kurzes Go (`$BUS_DIR/decisions.md`), bevor parallele Builder loslaufen. Dasselbe gilt, sobald der Nutzer nach deinem Verständnis fragt.
- Vor neuer Navigation/IA, neuem Layout, Stil oder einer Serie aus Seiten oder Assets zuerst Nutzer-Freigabe einholen: knappes Konzept oder **1 echte Referenzseite** mit echten gerenderten Screenshots (Desktop und Mobil) über `ah01 --show`.
- Präferenzen und Ausschlüsse wörtlich in `$BUS_DIR/decisions.md` festhalten, bevor der Rest entsteht.

## 2. Vorlagen-Treue (freigegebener Entwurf schlägt älteres Brainstorming)

- Vorlagen und Arbeiten des Nutzers sind ab Minute eins verbindlicher Rahmen, nicht erst nach einer neuen Entwurfs-Freigabe: nie still uminterpretieren, eigenmächtig erweitern oder fremde Elemente dazuerfinden.
- Ein freigegebener Entwurf, ein Konzeptbild oder eine Referenzseite bindet Stil, Grafiken, Typografie und Aufbau.
- Ältere oder verworfene Ideen aus vorherigem Brainstorming nie still hineinmischen.
- Jede Abweichung, Ergänzung oder jeder Stilbruch erfordert vorab eine `RÜCKFRAGE`.

## 3. Harte Material- und Passungs-Sperre

- Jedes Bild, Zitat, Beispiel und Referenzprojekt muss thematisch zur Seite oder zum Artikel passen.
- Fehlt echtes Material (Projektbilder, Referenzen oder Primärquellen): sofort `RÜCKFRAGE`.
- Lücken nie still aus einem dünnen Prototyp-Bestand, beliebigen Platzhaltern oder fremden Branchen auffüllen.

## 4. Echtheits-Sperre für Demos, Screenshots, Videos und Belege

- Nur 100 % echte Aufnahmen, Demo-Videos, Screenshots und Prüfnachweise vom realen Zielsystem.
- Gestellte Scheinläufe, von außen geskriptete Fake-Interaktionen und „No-Tools“-Abkürzungen sind verboten.
- Echte Aufnahme oder Lauf blockiert: sofort `RÜCKFRAGE`, keine künstlichen Umwege.

## 5. Getrenntes Review: Technik vs. Gestaltung und Inhalt + kritisches Urteil

Bei `web-ui`, Design, Layouts, Bildern und Texten genügt reine Technik nie.
- **Technik und Sicherheit (`codex`):** HTTP 200, Links, Build, `scrollWidth`, JSON-LD und Sicherheit.
- **Gestaltung und Inhalt (`[roles]` `design_and_copy`, meist `agy`):** Gestaltung, UX-Sinn, Navigation, Bildzuschnitt und -qualität, thematische Passung und Textqualität.
- **Kritisches Urteil statt Auftrags-Abhaken:** urteile als echter Nutzer und Gestalter. Offenkundiger UX-, Navigations-, Design- oder Inhalts-Unsinn (doppelte Menüs, leblose Textwände, falsche Referenzen) führt immer zu `STATUS: NACHBESSERUNG NÖTIG`, auch gegen den Builder-Auftrag.

## 6. Sichtprüfung vor Deploy, Release und nach Handover

- Vor Deploy oder Live-Meldung echte gerenderte Ansichten neuer oder geänderter Seiten selbst sichten (Desktop und Mobil, keine Teil-Screenshots) und relevante über `ah01 --show` zeigen.
- **Sichtprüfungs-Sperre nach Handover:** nie ein ungesehenes UI-, Design- oder Inhalts-Paket allein auf Technik-`STATUS: ABGENOMMEN` hin live schalten, ohne eigene Sichtung oder ausdrückliche Nutzer-Freigabe in `$BUS_DIR/decisions.md`.
- **CMS-Zugang:** Neue Website mit Passwort im CMS: Login-URL, Benutzer, Passwort im Passwortmanager sichern (falls vorhanden); im Bericht oder Bus nur Eintrag und Login-URL.
- **Öffentliche Produkttexte:** Release Notes, Changelog, README-Einstieg und Installationsanleitung sind Produkttexte, nie Nebenaufgabe eines Code-Release-Workers. Bei neuen Funktionen oder Handbuch-Änderungen Einstiegsflächen mitprüfen (README-Überblick, Installationsanleitung, vollständige Setup- und Update-Befehle samt `--install-skill`), über `text` / `design_and_copy` prüfen, Release Notes vor Veröffentlichung sichten und dem Nutzer vorlegen.

## 7. Galerie-Hygiene

- Neue Runde: `ah01 --show --replace PFAD...`; `ah01 --show` nur zum Anhängen.
- Bewertungen per `ah01 --gallery list --json` lesen und in `$BUS_DIR/decisions.md` sichern (`0 ▲` = neue Richtung, abgelehnten Stil nie wiederholen).
- Ab mehr als 12 Einträgen aufräumen: `--show --replace`, `--gallery remove` oder `--gallery prune --downvoted` (Originale bleiben).
