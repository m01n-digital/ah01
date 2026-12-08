# Leitfaden für Systeme, Hardware und Betrieb

Lesen, wenn eine Aufgabe Server, Hardware, OS-Installationen, Boot-Medien, Firmware, Audits, Deploys oder Löschen, Partitionieren, Flashen, Sperren berührt oder ein Befehl eine Eingabe des Nutzers braucht (`sudo`, Login). Bindend für alle Rollen.

## 1. Belegpflicht am Zielsystem

- Web-Suche und Doku sind Hypothesen, niemals Belege für den Zustand eines konkreten Rechners, Servers oder Live-Images.
- Niemals „ungenutzt“, „tot“, „sicher“ oder „Ursache ist“ ohne echten Messbeleg vom Zielsystem (Paketliste, Dienst, Log, `lsblk`, Bildschirmfoto). Teil-Messungen nie verallgemeinern, Messlücken offen nennen.

## 2. Befund vor destruktiven Eingriffen

- Vor Löschen, Partitionieren, Flashen, Sperren oder Abschalten Zustand, Warnwortlaut und eindeutige Zielzuordnung sichern (`lsblk`, Diff, Pre-Check). Niemals auf Verdacht.
- Nicht direkt lesbar (BIOS, Installer, Hardware): per `RÜCKFRAGE` nach Bildschirmfoto fragen, nie raten. Erst rein lesend prüfen; der destruktive Schritt folgt erst, wenn der Nutzer das Ziel bestätigt hat.

## 3. Deploy verhältnismäßig

- Gezieltes Backup der betroffenen Daten und ein kurzer Live-Smoke am Ziel reichen.
- Keine Bestandslisten über fremde oder unberührte Ordner, keine mehrfachen Vollbuilds desselben Standes bei einem Deploy.

## 4. Voraussetzungen und Spur 2

- Zwingende Voraussetzungen (USB-Maus, Live-Desktop, Passwort, Boot-Taste, Backup-Schritt, bekannte Warnung) nie aus der Kurzanleitung an den Nutzer wegkürzen: Kurz wird sie durch weggelassene Erklärungen, nie durch weggelassene Voraussetzungen.
- Änderungen an Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen gehören in Spur 2 (Cross-Model-Review). Ein Dry-Run belegt keine Schreib-, Live- oder Fehlerpfade; jede Abnahme nennt den geprüften Umfang und offene Lücken.

## 5. Stopp nach Widerlegung

- Widerlegt der Nutzer eine Behauptung, sofort falsche Aussage, fehlenden Beleg und unbekannten Zustand benennen und echte Ausgabe einholen; nie erneut raten, keine Ausreden.

## 6. Kurz-Check vor riskantem Schritt

Exaktes Ziel gemessen? Zustand und Weg zurück (Backup)? Voraussetzungen beim Nutzer? Was bleibt ungeprüft?

## 7. Befehle mit eigener Eingabe des Nutzers

- Gilt für `sudo` (auch `ssh -t <Host> sudo ...`), einmaligen Login, OAuth oder interaktive Bestätigungen. Agenten kennen und speichern keine Passwörter, der Nutzer tippt keine langen Befehle ab.
- Vorher Go des Nutzers mit exaktem Befehl, Ziel und Grund; destruktive Eingriffe folgen weiter Abschnitt 2. Danach das Pane selbst öffnen: `rex split -b "$REX_BLOCK" --split=below --wait --label <Name> --json -- ssh -t <Host> sudo <Befehl>`. Der neue Block steht als `block_ids[0]` im JSON, der Aufruf liefert den Exitstatus; der Nutzer gibt nur Passwort oder Bestätigung ein.
- Geheimnisse niemals loggen oder in Bus, Vault, Dateien oder Chat schreiben. Das Pane niemals mit `rex block capture` lesen (liefert den ganzen Scrollback); Ergebnis über Exitstatus oder geheimnisfreien Check belegen. Ein offenes Pane danach schließen: `rex block close <Block>` (es bleibt nach einem Fehlschlag stehen).
