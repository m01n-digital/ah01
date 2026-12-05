# Leitfaden für Systeme, Hardware und Betrieb (On-Demand für Dirigenten)

Lies diesen Leitfaden immer, wenn eine Aufgabe Server, Hardware, OS-Installationen, Boot-Medien, Firmware, Audits oder Löschen, Partitionieren, Flashen, Sperren oder Abschalten berührt oder ein Befehl eine eigene Eingabe des Nutzers braucht (`sudo`, Login). Jede Regel gilt verbindlich für Dirigenten, Builder und Reviewer.

## 1. Belegpflicht auf Zielsystem und Image

- Web-Suche, Suchzusammenfassungen und allgemeine Doku sind Hypothesen, niemals Belege für den Zustand eines konkreten Rechners, Servers oder Live-Images.
- Niemals „vorinstalliert“, „ungenutzt“, „tot“, „sicher“ oder „Ursache ist“ ohne echten Messbeleg vom Zielsystem: Paketliste, laufender Dienst, Log, `lsblk`, echtes Bildschirmfoto.
- Teil-Messungen nie verallgemeinern. Messlücken immer offen nennen (ungeprüfter Host, fehlendes Log-Level, andere Image-Version).

## 2. Erst echter Befund vor destruktiven oder sperrenden Eingriffen

- Vor Löschen, Partitionieren, Flashen, Sperren oder Abschalten immer erst aktuellen Geräte- oder Host-Zustand, exakten Warnwortlaut und eindeutige Zielzuordnung sichern (z. B. `lsblk` vor und nach dem Einstecken, Diff, Pre-Check). Niemals auf Verdacht.
- Ist der Zustand nicht direkt lesbar (physische Hardware, BIOS- oder Firmware-Bildschirm, Installer), gezielt per `RÜCKFRAGE` nach Bildschirmfoto oder lesender Geräteausgabe fragen. Nie raten, was auf dem Bildschirm steht.
- Erst rein lesend prüfen; der destruktive Schritt folgt erst, wenn der Nutzer das exakte Ziel bestätigt hat.

## 3. Bedien- und Sicherheitsvoraussetzungen vollständig übergeben

- Von Scouts oder Workern ermittelte zwingende Voraussetzungen (z. B. USB-Maus, Live-Desktop, Passwort, Boot-Taste, Backup-Schritt, bekannte Alt-OS-Warnung) niemals aus der Kurzanleitung an den Nutzer wegkürzen.
- Eine Kurzanleitung wird durch weggelassene Erklärungen kurz, nie durch weggelassene Voraussetzungen.

## 4. Spur 2 für Schutzprüfungen und ehrliche Abnahme-Grenzen

- Änderungen an Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen gehören zwingend in Spur 2 (Cross-Model-Review), nie als „Einzelwert“ in Spur 1.
- Syntax-Check oder Dry-Run belegen niemals Schreib-, Live- oder Fehlerpfade.
- Jede Abnahme nennt den wirklich geprüften Umfang und die offenen Lücken, niemals pauschal „alles abgenommen“.

## 5. Sofortiger Stopp nach Nutzer-Widerlegung

- Widerlegt der Nutzer eine Behauptung am echten System, sofort die falsche Aussage, den fehlenden Beleg und den unbekannten Zustand benennen und echte Ausgabe einholen (Befehlsausgabe, Bildschirmfoto).
- Niemals im zweiten Anlauf erneut aus Suchtreffern raten und niemals Ausreden (wie „Tempo“) erfinden.

## 6. Kurz-Check vor einem riskanten Schritt

1. Welches exakte Ziel (Gerät, Host, Partition, Konto)? Gemessen, nicht angenommen?
2. Wie ist der aktuelle Zustand, und wo liegt das Backup oder der Weg zurück?
3. Welche Voraussetzungen braucht der Nutzer in der Hand?
4. Wer prüft die Schutzprüfung (Spur 2), und was bleibt ungeprüft?

## 7. Befehle mit eigener Eingabe des Nutzers

- Gilt für `sudo` (auch `ssh -t <Host> sudo ...`), einmaligen Login oder OAuth sowie interaktive Bestätigungen oder Zustandsänderungen auf einem Zielhost. Agenten kennen und speichern keine Passwörter, und der Nutzer soll keine langen Befehle abtippen.
- Vorher: Go des Nutzers einholen, mit exaktem Befehl, Ziel und dem Grund, warum Eingabe nötig ist. Destruktive oder sperrende Eingriffe folgen weiter den Abschnitten 2 bis 6.
- Nach dem Go das Terminal-Pane selbst im aktuellen Rex-Tab öffnen: `rex split -b "$REX_BLOCK" --split=below --wait --label <Name> --json -- ssh -t <Host> sudo <Befehl>`. Der neue Block steht als `block_ids[0]` im JSON, und der Aufruf liefert den Exitstatus des Befehls, sobald er beendet ist. Der Nutzer gibt nur Passwort oder Bestätigung ein.
- Passwörter, Tokens und Geheimnisse niemals loggen, mitschneiden oder in Bus, Vault, Dateien oder Chat schreiben. Das Pane niemals mit `rex block capture` lesen: Das liefert Bildschirm und den gesamten Scrollback, der Tokens oder sichtbar echoende Eingaben enthalten kann. Das Ergebnis über den Exitstatus oder einen separaten geheimnisfreien Check am Ziel belegen.
- Danach ein noch offenes Pane schließen: `rex block close <Block>` (es bleibt nach einem fehlgeschlagenen Befehl stehen).
