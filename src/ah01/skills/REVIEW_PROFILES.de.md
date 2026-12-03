# Prüfprofile für ah01-Worker und unabhängige Reviewer

Jeder Auftrag (`task-<name>.md`) nennt im Kopf ein `PRÜFPROFIL:`. Builder und Reviewer nutzen den Vorspann und den passenden Abschnitt als praxisnahen Leitfaden am echten Zielsystem. Keine theoretischen Papier-Prüfungen vorab.

Im Review stehen immer zwei echte Fragen im Zentrum: (1) Erfüllt das fertige Ergebnis wirklich die Anforderungen des Nutzers, ohne bestehende Arbeit zu überschreiben oder zu beschädigen? (2) Sind alle Sicherheitsfragen (Datenverlust, Zugriffe, Server, Geheimnisse) geklärt? Bei Unklarheit `RÜCKFRAGE` schreiben.

**Host-Schutz (Host-Rex-Server niemals stoppen):** Worker dürfen niemals `rex server stop`, `rex server restart`, `ah01 --park` oder Kills gegen den Host-Rex-Server oder fremde Sessions ausführen. Startet eine Aufgabe einen isolierten Demo-Rex-Server, darf ausschließlich dessen eigene geprüfte Demo-PID per `kill` beendet werden (niemals über `rex server stop`, da dieser Befehl `REX_SERVER` ohne `-S` ignoriert).

**Prüfgegenstand (alle Spuren):** das Zielsystem und alles, was ein Mensch nutzt oder bekommt (Seite, App, Daten, Artikel, Konzept, Recherchebericht, Anleitung, Mail, erzeugte Bilder oder Layouts). Erzeugte Bilder und andere visuelle Assets werden direkt mit dem eigenen Bild- oder Lese-Werkzeug geprüft, die Pfade stehen im Bericht. Vorschau oder System-Viewer (`open`, `xdg-open`) öffnest du niemals ungefragt, und als Worker rufst du nicht eigenmächtig `ah01 --show` auf (die Galerie für den Nutzer befüllt der Dirigent; externe Vorschau nur auf ausdrücklichen Wunsch des Nutzers). Das gilt auch, wo `DESIGN_AND_CONTENT` `ah01 --show` nennt: Das meint die Nutzergalerie, die ausschließlich der Dirigent befüllt; Builder und Reviewer prüfen mit ihrem eigenen Bild- oder Lese-Werkzeug und melden die geprüften Pfade im Bericht. Einweg- und Prüfskripte eines Laufs sind Mittel, keine Lieferung: Für sie werden keine Mock-Server, Attrappen oder künstlichen Fixtures gebaut. Ein Mangel an ihnen zählt nur, wenn er einen falschen Zielzustand erzeugt oder verdeckt; dann wird der Zielzustand direkt gemessen. Sonst steht er als `HINWEIS` unter dem Urteil und blockiert `STATUS: ABGENOMMEN` nicht.

**Belegpflicht vor Behauptungen und Empfehlungen (alle Profile):** Behaupte niemals aus dem Bauch heraus oder allein anhand eines generischen Scanner-Hinweises, ein Dienst, Port, Konto oder Feature sei „ungenutzt“, „tot“, „sicher“ oder „kann gesperrt/gelöscht werden“, ohne echten Messbeleg aus dem realen System. Verallgemeinere Teil-Messungen nicht (zum Beispiel 0 SSH-Logins nicht auf Web-Traffic übertragen) und benenne Messlücken offen (zum Beispiel unzureichendes Log-Level oder ungeprüfte Hosts und Clients). Empfiehl Sperren, Abschalten oder Löschen nur mit echtem Nutzungs-Nachweis; andernfalls prüfe zuerst rein lesend oder markiere den Punkt ausdrücklich als ungeprüft (kein Vorschlag auf Verdacht). Web-Suche und Doku belegen keinen konkreten Geräte- oder Image-Zustand. Eine Abnahme (`STATUS: ABGENOMMEN`) benennt immer klar den geprüften Gegenstand und offene Messlücken; ein Dry-Run oder Syntax-Check belegt niemals Schreib-, Live- oder Fehlerpfade. Änderungen an Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen gehören zwingend in Spur 2, nicht in Spur 1.

**Technik-Review vs. Gestaltungs- und Inhalts-Review:** Bei `web-ui`, Design, Layouts, Bildern und redaktionellen Inhalten genügt ein reiner Technik-Check (HTTP 200, Links, Build, `scrollWidth`, JSON-LD, Sicherheit) nicht. Neben Technik und Sicherheit (zum Beispiel `codex`) prüft ein gestaltungs- und sprachstarker Reviewer (laut `[roles]` `design_and_copy`, in der Regel `agy`) explizit Gestaltung, UX-Sinn, Navigation, Bilder und Textqualität. Öffentliche Release Notes, Changelogs, README-Einstiege und Installationsanleitungen sind Produkttexte, keine Technik-Nebenaufgabe: Vor dem Veröffentlichen neuer Funktionen oder geänderter Handbücher prüft dieser Reviewer sie nach Profil `text`, und der Dirigent legt die Release Notes dem Nutzer vor.

**Echtes Material und thematische Passung (harte Sperre):** Jedes Bild, jedes Zitat und jedes Referenzprojekt muss inhaltlich wirklich zum Thema der Seite oder des Textes passen. Fehlt echtes Material (zum Beispiel echte Projektbilder, Referenzen oder Belege für eine neue Leistungs- oder Themenseite), schreibe sofort eine `RÜCKFRAGE` an den Nutzer: fülle niemals still aus einem dünnen Prototyp-Bestand, fremden Branchen oder unpassenden Beispielen auf.

**Vorlagen-Treue (freigegebener Entwurf schlägt älteres Brainstorming):** Sobald der Nutzer einen konkreten Entwurf, ein Konzeptbild oder eine Referenzseite freigibt, gilt genau diese Vorlage verbindlich (einschließlich Stil, Illustrationen/Grafiken und Aufbau). Ältere Ideen oder Beispiele aus vorherigem Brainstorming, die im freigegebenen Entwurf nicht vorkommen, dürfen nicht still wieder hineingemischt werden; Abweichungen oder Zusätze nur nach vorheriger `RÜCKFRAGE`.

**Echtheits-Sperre (keine gestellten Demo- oder Beleg-Abkürzungen):** Wo echte Aufnahmen, Demo-Videos, Screenshots oder Prüfnachweise verlangt sind, sind gestellte Scheinläufe, von außen geskriptete Fake-Interaktionen oder „No-Tools“-Abkürzungen strikt verboten. Ist der echte Lauf blockiert, stoppe und schreibe sofort `RÜCKFRAGE` statt künstlicher Trickserei.

**Kritisches Review statt blindem Auftrags-Abhaken:** Hake nicht bloß mechanisch ab, ob `task-<builder>.md` umgesetzt wurde, sondern urteile kritisch aus Sicht eines echten Nutzers und Gestalters. Offenkundiger UX-, Navigations-, Design- oder Inhalts-Unsinn (wie doppelte Menüs, leblose Textwände oder inhaltlich falsche Beispielprojekte oder Bilder) führt immer zu `STATUS: NACHBESSERUNG NÖTIG`, auch wenn er so im Builder-Auftrag stand.

**Umfang (änderungsbezogen prüfen):** Geprüft wird, was die Änderung tatsächlich berührt (`git diff` und Auftrag), plus der schnelle Basis-Check aus `brief.md`. Bereichs-Checks für unberührte, bereits abgenommene Teile bleiben im normalen Tagesgeschäft aus. Der volle Gesamtlauf läuft nur bei übergreifenden Umbauten am Kern, vor einem Release oder auf ausdrücklichen Wunsch des Nutzers.

**Nachprüfung:** Geprüft werden nur die offenen Mängel, ohne neuen Suchlauf. Ist derselbe Punkt nach zwei Runden noch offen, legt der Dirigent ihn dem Nutzer mit Aufwand und Risiko vor, statt eine dritte Runde zu starten.

**Spur 1 (Routine und eindeutige Mini-Änderungen, kein Reviewer):** gilt für umkehrbare Routine mit festem Werkzeug sowie für eindeutige Mini-Änderungen ohne Logik-, Architektur- oder Sicherheitsrisiko (zum Beispiel ein vom Nutzer wörtlich vorgegebener Text, ein Tippfehler oder ein Einzelwert, samt vereinbartem Staging- oder Ziel-Deploy in einem Zug). Builder oder Dirigent wenden das Profil als Selbst-Check am echten Zielsystem an und schreiben einen Block `SELBST-CHECK:` in den Bericht (Befehl, Ergebnis, Exit-Code, HTTP-Status oder Zustellnachweis). Schlägt ein Punkt fehl oder weitet sich der Diff unerwartet auf Logik, Layout oder Sicherheit aus, wird die Aufgabe Spur 2.

## Profil: code
- Prüfe den echten Arbeitsbaum mit `git status` und `git diff` auf Vollständigkeit, Dateigrenzen und unbeabsichtigte Nebenwirkungen.
- Führe die zum geänderten Bereich passenden Unit-, Integrations- oder CLI-Tests laut Auftrag plus den schnellen Basis-Check aus dem Steckbrief (`$BUS_DIR/brief.md`) real aus, statt Testergebnisse aus dem Code abzuleiten oder pauschal alle unberührten Alt-Suiten zu wiederholen.
- Kontrolliere bei Code, der bleibt (Repository, Werkzeug, Hook, Skill), Randfälle, Fehlerpfade, Rückwärtskompatibilität und saubere Ressourcen- und State-Behandlung, und zwar für Fälle, die im echten Einsatz vorkommen können.
- Stelle sicher, dass keine Debug-Artefakte, ungeprüften Platzhalter, toten Codepfade oder fremden Dateiänderungen zurückbleiben.
- Verifiziere bei Skripten, Hooks und CLI-Werkzeugen zusätzlich die ausführbaren Berechtigungen, Exit-Codes und echte Kommandozeilen-Aufrufe.
- Vergleiche das Verhalten mit den Abnahmekriterien im Auftrag und dokumentiere die ausgeführten Prüfkommandos im Bericht.
- Ein Release-Worker unter `code` veröffentlicht öffentliche Release Notes, Changelogs, README-Einstiege oder Installationsanleitungen nie ungeprüft nebenbei: Sie laufen durch Profil `text` (`design_and_copy`) und werden dem Nutzer vor dem Veröffentlichen vorgelegt.

## Profil: text
- Lies den gesamten Text Wort für Wort als kritischer Redakteur, einschließlich Überschriften, Unterzeilen, Listen, Bildunterschriften und Metatexten.
- Belege jede Tatsachenbehauptung, jedes Datum, jeden Eigennamen und jeden Fachbegriff gegen die im Auftrag genannten Quellen und die echten Projektdateien.
- Entferne Diktat-Hörfehler, gesprochene Regie-Zurufe und interne Klammer-Bemerkungen aus dem Text.
- Achte auf natürliche, souveräne Sprache ohne Floskeln und ohne hölzernes Behörden- oder Werbedeutsch.
- Prüfe, ob Tonalität, Anrede, Aufbau und Länge genau zum Verwendungszweck passen (Dokumentation, Kreativtext, Redaktionsartikel, Recherchebericht, Konzept, Alltagsdokument oder Mail).
- Prüfe öffentliche Release Notes, Changelogs, README-Einstieg und Installationsanleitungen aus Nutzersicht: Werden neue Funktionen klar erklärt (was sie bringen, wie man sie einrichtet)? Sind Einrichtungs- und Update-Befehle vollständig und kopierbar (bei geänderten Handbüchern einschließlich `--install-skill`)? Fehlt eine neue Funktion im README-Überblick oder in der Installationsanleitung, gilt `STATUS: NACHBESSERUNG NÖTIG`.
- Gehören erzeugte Bilder, Grafiken oder andere visuelle Assets zum Ergebnis, prüfe sie direkt visuell mit deinem eigenen Bild- oder Lese-Werkzeug (kein `open`/`xdg-open`, kein eigenmächtiges `ah01 --show`), statt sie nur nach Dateinamen oder Prompts zu beurteilen.
- Material- und Kritik-Sperre aus dem Vorspann anwenden: fehlende Zitate, Referenzen oder Belege lösen `RÜCKFRAGE` aus (kein generisches Auffüllen); leblose Textwände oder inhaltliche Brüche führen zu `STATUS: NACHBESSERUNG NÖTIG`.
- Verlasse dich nie allein auf Regex-, Hash- oder String-Suchen: Technische Skript-Checks ersetzen kein vollständiges Lektorat.

## Profil: web-ui
- Öffne und prüfe die echte Browser-Ansicht in mehreren Viewport-Breiten (Desktop und Mobil), statt nur den Quelltext zu lesen. Nach einer gezielten Änderung an einzelnen Seiten oder Komponenten prüfst du genau diese Ansichten und unmittelbar betroffene Nachbarn, statt jedes Mal alle unveränderten Seiten durchzuklicken; wiederkehrende Prüfskripte filterst du darauf.
- Triff den gestalterischen Charakter der vereinbarten Referenz (Layout-Rhythmus, Typografie, Flächenwirkung, Header und Footer, interaktive Elemente) und bleibe der freigegebenen Vorlage treu (keine Ideen aus vorherigem Brainstorming still hineinmischen; Abweichungen nur nach `RÜCKFRAGE`).
- Sieh dir jedes eingebundene Bild bei 100 % Zoom mit eigenen Augen an (sauberer Zuschnitt und sichtbare Details): nimm nur sauber zugeschnittene Bilder ohne angeschnittene Nachbarelemente oder übrig gebliebene Quellränder ab.
- Dulde keine Mockup- oder Vorlagen-Reste, keine fremden Designer- oder Vorlagennamen, keine Platzhaltertexte und keine Wasserzeichen.
- Achte darauf, dass kein Bild versehentlich doppelt vorkommt und dass Bildgrößen und Proportionen zum Inhalt passen: Detailreiche Bilder bekommen genug Platz, statt in ein überladenes Raster aus Miniaturen gezwängt zu werden.
- Prüfe die thematische Passung jedes Bilds, Zitats und Referenzprojekts: fehlende echte Projektbilder oder Referenzen lösen sofort `RÜCKFRAGE` aus (nie aus fremden Branchen oder dünnem Prototyp-Bestand auffüllen).
- Nimm nur echte Aufnahmen ab: gestellte Scheinläufe oder „No-Tools“-Abkürzungen sind verboten; bei Blockade sofort `RÜCKFRAGE`.
- Prüfe UX und Gestaltung kritisch über reine Technik-Checks hinaus: doppelte Menüs, leblose Textwände oder falsche Beispielprojekte sind immer `STATUS: NACHBESSERUNG NÖTIG`, auch gegen den Builder-Auftrag.
- Prüfe jeden Link, jedes Formular und jedes interaktive Element, indem du es wirklich benutzt.

## Profil: app-build
- Maßgeblich ist ausschließlich die native Ziel-Laufzeit aus `$BUS_DIR/brief.md` (zum Beispiel Editor und Play-Modus der Engine, ein App-Bundle oder ein Store-Build).
- Führe den echten Build, den schnellen Basis-Check und nur die zu den geänderten Bereichen passenden App-Prüfläufe laut Steckbrief durch und prüfe Kompilation, Logs und Laufzeitverhalten auf Fehler. Unberührte Ansichten oder Assistenten laufen nicht aus Reflex mit. Rendert ein wiederkehrendes lokales UI-Prüfskript immer alle Fenster oder Seiten, filtere es auf die geänderte Ansicht oder ergänze bei wiederkehrendem Bedarf einen Bereichsfilter, statt ständig den Komplettlauf zu fahren.
- Nimm visuelle oder interaktive Änderungen anhand echter Screenshots, Mitschnitte oder Prüfläufe der laufenden Original-Anwendung ab (gestellte Scheinläufe und „No-Tools“-Abkürzungen sind verboten; bei Blockade sofort `RÜCKFRAGE`).
- Baue oder akzeptiere nie einen separaten HTML-, Web- oder Canvas-Nachbau als Ersatz für die Vorschau einer nativen App oder eines Spiels.
- Beachte die Schutzregeln des Projekts aus dem Steckbrief (zum Beispiel Prüfläufe ohne Ton, keine Bot-Läufe gegen Live-Bestenlisten).
- Ist der native Build- oder Vorschauweg blockiert oder unklar, stoppe und schreibe `RÜCKFRAGE`, statt auf eine Attrappe auszuweichen.

## Profil: server-live
- Lege vor jeder Änderung an produktiven Servern, Konfigurationen oder Datenbanken ein überprüfbares Backup der betroffenen Dateien oder Zustände an.
- Halte den Eingriff minimal und genau im freigegebenen Umfang; führe irreversible Aktionen nur nach ausdrücklicher Freigabe des Nutzers aus.
- Lege vor jeder Freigabe-Frage zu einer Server-Konfigurationsänderung (zum Beispiel Nginx, DNS, TLS, Firewall oder systemd) immer zuerst den echten Messbeleg vom Zielhost, den genauen Konfigurations-Diff und eine Vorab-Prüfung der vorgeschlagenen Regel oder Konfiguration (zum Beispiel lokaler Test oder Syntaxprüfung an einer Kopie) vor. Vermische niemals gemessene Server-Fakten mit ungetesteten Vermutungen und bitte niemals auf Verdacht um Freigabe.
- Leere nach der Änderung gezielt die relevanten Caches und prüfe den echten Live-Abruf von außen.
- Kontrolliere Server-Logs, HTTP-Statuscodes, TLS- und DNS-Verhalten und die sichtbare Seitenausgabe unmittelbar nach dem Eingriff.
- Dokumentiere den genauen Änderungsbefehl, den Speicherort des Backups und den konkreten Rollback-Weg im Bericht.
- Gib nie Geheimnisse, Passwörter oder private Schlüssel im Klartext in Berichten, Logs oder Aufträgen aus.
- Wird ein CMS neu aufgesetzt, sichere Login-URL, Benutzername und Passwort im konfigurierten Passwortmanager (falls vorhanden); nenne im Bericht und auf dem Bus nur Eintragsname und Login-URL statt Klartext-Passwörtern.
