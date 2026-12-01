# Leitfaden für Design, UI, Medien und Texte (On-Demand für Dirigenten)

Lies diesen Leitfaden immer, wenn eine Aufgabe Websites, UI, Design, Layout, Bilder, Video oder größere Texte berührt (Fall 5 in `SKILL.md`). Jede Regel gilt verbindlich für Dirigenten, Builder und Reviewer.

## 1. Entwurfs- und Referenzseiten-Gate vor Massenbau oder parallelem Varianten-Fan-out

Kernregel `R5` verbietet **nur Reviewer-Prüfungen auf Papierplänen**, niemals frühe Nutzer-Freigaben vor UI- oder Textarbeit.
- **Vorlagen zuerst ganz erfassen:** Baut ein Auftrag auf bestehenden Arbeiten oder Vorlagen des Nutzers auf, lies die relevanten Kern-Dateien vollständig (nie aus Dateiköpfen raten; bei großem Umfang per Read-Only-Scout) und sieh dir visuelle, laufende oder animierte Vorlagen echt an oder rendere sie.
- **Kein paralleler Fan-out auf ungeprüfter Auslegung:** Auch wenn mehrere Vorschläge oder Varianten gefragt sind, spiegle zuerst in wenigen Zeilen die aus den Vorlagen abgeleiteten Rahmenbedingungen und die geplante Richtung und hole ein kurzes Go (`$BUS_DIR/decisions.md`), bevor parallele Builder loslaufen. Dasselbe gilt, sobald der Nutzer nach deinem Verständnis fragt.
- Bevor neue Navigation/IA, ein neues Layout oder ein neuer Stil oder eine Serie aus Seiten oder Assets gebaut wird, hole zuerst die Nutzer-Freigabe ein.
- Zeige ein knappes Konzept oder **1 echte Referenzseite** mit echten gerenderten Screenshots (Desktop und Mobil) über `ah01 --show`.
- Halte Präferenzen und Ausschlüsse wörtlich in `$BUS_DIR/decisions.md` fest, bevor der Rest durchgebaut wird.

## 2. Vorlagen-Treue (ab Minute eins; freigegebener Entwurf schlägt älteres Brainstorming)

- Bestehende Vorlagen und Arbeiten des Nutzers sind ab Minute eins verbindlicher Rahmen, nicht erst nach einer neuen Entwurfs-Freigabe: nie still uminterpretieren, eigenmächtig erweitern oder fremde Elemente dazuerfinden.
- Sobald freigegeben, gilt ein Entwurf, Konzeptbild oder eine Referenzseite verbindlich für Stil, Grafiken oder Illustrationen, Typografie und Aufbau.
- Mische ältere Ideen oder verworfene Beispiele aus vorherigem Brainstorming niemals still wieder hinein.
- Jede Abweichung, Ergänzung oder jeder Stilbruch erfordert vorab eine `RÜCKFRAGE`.

## 3. Harte Material- und Passungs-Sperre

- Jedes Bild, Zitat, Beispiel und Referenzprojekt muss thematisch wirklich zur Seite oder zum Artikel passen.
- Fehlt echtes Material (Projektbilder, Referenzen oder Primärquellen), stoppe sofort und stelle eine `RÜCKFRAGE`.
- Fülle Lücken niemals still aus einem dünnen Prototyp-Bestand, beliebigen Platzhaltern oder fremden Branchen auf.

## 4. Echtheits-Sperre für Demos, Screenshots, Videos und Belege

- Liefere ausschließlich 100 % echte Aufnahmen, Demo-Videos, Screenshots und Prüfnachweise vom realen Zielsystem.
- Gestellte Scheinläufe, von außen geskriptete Fake-Interaktionen und „No-Tools“-Abkürzungen sind strikt verboten.
- Ist eine echte Aufnahme oder ein Lauf blockiert, stoppe sofort und stelle eine `RÜCKFRAGE` statt künstlicher Umwege.

## 5. Getrenntes Review: Technik vs. Gestaltung und Inhalt + kritisches Urteil

Bei `web-ui`, Design, Layouts, Bildern und Texten genügt ein reiner Technik-Check niemals.
- **Technik und Sicherheit (`codex`):** HTTP 200, Links, Build, `scrollWidth`, JSON-LD und Sicherheit.
- **Gestaltung und Inhalt (`[roles]` `design_and_copy`, in der Regel `agy`):** Gestaltung, UX-Sinn, Navigation, Bildzuschnitt und Bildqualität, thematische Passung und Textqualität.
- **Kritisches Urteil statt Auftrags-Abhaken:** urteile als echter Nutzer und Gestalter, statt nur `task-<builder>.md` abzuhaken. Offenkundiger UX-, Navigations-, Design- oder Inhalts-Unsinn (doppelte Menüs, leblose Textwände, falsche Referenzen) führt immer zu `STATUS: NACHBESSERUNG NÖTIG`, auch gegen den Builder-Auftrag.

## 6. Sichtprüfung vor Deploy und nach Handover

- Vor Deploy oder Live-Meldung sichte echte gerenderte Ansichten neuer oder geänderter Seiten selbst (Desktop und Mobil, nicht nur Teil-Screenshots) und zeige relevante Ansichten über `ah01 --show`.
- **Sichtprüfungs-Sperre nach Handover:** schalte niemals ein ungesehenes UI-, Design- oder Inhalts-Paket allein auf Technik-`STATUS: ABGENOMMEN` hin live ohne eigene Sichtung oder ausdrückliche Nutzer-Freigabe in `$BUS_DIR/decisions.md`.
- **CMS-Zugang:** Neue Website mit Passwort im CMS: Login-URL, Benutzer, Passwort im Passwortmanager sichern (falls vorhanden); im Bericht oder Bus nur Eintrag und Login-URL.

## 7. Galerie-Hygiene

- Starte jede neue Runde mit `ah01 --show --replace PFAD...`; nutze `ah01 --show` nur zum Anhängen.
- Lies Bewertungen mit `ah01 --gallery list --json` und sichere sie in `$BUS_DIR/decisions.md` (`0 ▲` = neue Richtung, abgelehnten Stil nie wiederholen).
- Räume Galerien ab mehr als 12 Einträgen mit `--show --replace`, `--gallery remove` oder `--gallery prune --downvoted` auf (Originaldateien bleiben unangetastet).
