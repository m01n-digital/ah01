"""German wiki messages."""
MESSAGES = {
    'Preserve existing custom YAML fields and comments when saving.': 'Erhalte eigene YAML-Felder und Kommentare beim Speichern.',
    'Invalid page {path}: {error}': 'Ungültige Seite {path}: {error}',
    """# Memory

## Pages
All subjects are welcome, including software, abstract problems, ideas, legal and personal matters.
Connect useful insights across subjects. Keep passwords, tokens, API keys and run logs out.
Projects (project) describe current work and cases. Knowledge (knowledge) explains reusable methods,
solutions and facts. Concepts (concept) develop designs and comparisons. Ideas (idea) capture early thoughts.

## Fields
```yaml
---
type: idea
summary: "Compare two routes on foot to see which is quieter at different times of day."
status: draft
updated: 2026-01-01
aliases: ["Quiet routes"]
---
```
Use a plain one-line summary of 40 to 240 characters in one or two sentences.
Status is draft, active, parked, done, superseded or archived. Dates use YYYY-MM-DD.
Optional fields are created, aliases (a list of strings) and superseded_by (a replacement page).
Follow with one H1 and independent prose of at least 100 characters for ideas or 200 for other pages.

## Links
Use an existing file stem in `[[Page]]`, `[[Page|label]]` or `[[Page#Section]]`.
Backlinks are computed automatically. An optional `## Connections` section uses one line per link,
for example `- builds on: [[Page]] - explains how to measure noise`. Give at least 15 characters
of reason after ` - ` or `: `. Relations are solves, builds on, originated in, used in / uses,
contrasts with and supersedes.

## Maintenance
Search and read first. Preserve reasons and sources when updating a page with save --base.
Use move for renames and type changes. After manual edits run lint and reindex.
""": """# Gedächtnis

## Seiten
Alle Themen sind willkommen, auch Software, abstrakte Probleme, Ideen, Rechtliches und Persönliches.
Verknüpfe Erkenntnisse über Fachgrenzen hinweg. Keine Passwörter, Tokens, API-Keys oder Laufprotokolle.
Projekte (project) beschreiben Vorhaben und Fälle mit ihrem Stand. Wissen (knowledge) erklärt
wiederverwendbare Methoden, Lösungen und Grundlagen. Konzepte (concept) enthalten ausgearbeitete
Entwürfe und Vergleiche. Ideen (idea) halten frühe Gedanken fest.

## Felder
```yaml
---
type: idea
summary: "Zwei Fußwege zu verschiedenen Tageszeiten vergleichen, um den ruhigeren zu finden."
status: draft
updated: 2026-01-01
aliases: ["Ruhige Wege"]
---
```
Schreibe die Summary als ein bis zwei Sätze Klartext mit 40 bis 240 Zeichen in einer Zeile.
Status ist draft, active, parked, done, superseded oder archived. Datumsformat YYYY-MM-DD.
Optional sind created, aliases (Liste von Namen) und superseded_by (Nachfolgeseite).
Danach folgen eine H1 und eigenständiger Fließtext mit mindestens 100 Zeichen bei Ideen, sonst 200.

## Verknüpfungen
Nutze den Dateistamm einer bestehenden Seite in `[[Seite]]`, `[[Seite|Lesetext]]` oder `[[Seite#Abschnitt]]`.
Rückverweise werden automatisch berechnet. Der optionale Abschnitt `## Verknüpfungen` enthält
eine Zeile pro Link, etwa `- baut auf: [[Seite]] - erklärt die Messung der Lautstärke`.
Begründe den Link nach ` - ` oder `: ` mit mindestens 15 Zeichen. Relationen sind löst Problem,
baut auf, entstanden aus, genutzt in / nutzt, grenzt ab gegen und ersetzt.

## Pflege
Erst suchen und lesen. Beim Aktualisieren mit save --base Gründe und Quellen erhalten.
Zum Umbenennen und für Typwechsel move verwenden. Nach Handarbeit lint und reindex ausführen.
""",
    'A write lock is required.': 'Eine Schreibsperre ist erforderlich.',
    'Ambiguous name, title or alias on {path}.': 'Mehrdeutiger Name, Titel oder Alias in {path}.',
    'Another process is writing to the vault. Try again in a moment.': 'Ein anderer Prozess schreibt gerade in den Vault. Versuche es gleich noch einmal.',
    'Broken link or heading in {path}.': 'Defekter Link oder Abschnitt in {path}.',
    'Cannot access the vault or input file. Check the path and permissions.': 'Zugriff auf Vault oder Eingabedatei fehlgeschlagen. Prüfe Pfad und Berechtigungen.',
    'Check superseded_by and the superseded status.': 'Prüfe superseded_by und den Status superseded.',
    'Choose a descriptive file name without dates, paths or short tags.': 'Wähle einen aussagekräftigen Dateinamen ohne Datum, Pfad oder Kurztag.',
    'Duplicate or ambiguous YAML field on line {n}.': 'Doppeltes oder mehrdeutiges YAML-Feld in Zeile {n}.',
    'Enter at least one search term.': 'Gib mindestens einen Suchbegriff ein.',
    'Error: {message}': 'Fehler: {message}',
    'Expected YAML front matter between two --- lines.': 'YAML-Kopf zwischen zwei Zeilen mit --- erwartet.',
    'Expected a regular UTF-8 file of at most 2 MiB.': 'Reguläre UTF-8-Datei mit höchstens 2 MiB erwartet.',
    'Git initialization failed.': 'Git konnte nicht initialisiert werden.',
    'Index out of date or modified. Check it before running reindex.': 'Index veraltet oder verändert. Vor reindex prüfen.',
    'Index up to date. Changed paths: {n}': 'Index aktuell. Geänderte Pfade: {n}',
    'current': 'aktuell',
    'out of date': 'veraltet',
    'missing': 'fehlt',
    'manually edited': 'von Hand bearbeitet',
    'Invalid UTF-8.': 'Ungültiges UTF-8.',
    'Invalid YAML string. Quote special characters.': 'Ungültige YAML-Zeichenfolge. Setze Sonderzeichen in Anführungszeichen.',
    'Invalid arguments. See ah01 --memory --help.': 'Ungültige Argumente. Siehe ah01 --memory --help.',
    'Invalid status or date. Use YYYY-MM-DD.': 'Ungültiger Status oder ungültiges Datum. Verwende YYYY-MM-DD.',
    'Invalid type or folder. Use move --type to change the type.': 'Ungültiger Typ oder Ordner. Ändere den Typ mit move --type.',
    'Isolated page: {path}': 'Isolierte Seite: {path}',
    'Language {lang} · Index {state}': 'Sprache {lang} · Index {state}',
    'Malformed wikilink.': 'Ungültiger Wikilink.',
    'Memory is disabled for this run.': 'Das Gedächtnis ist für diesen Lauf deaktiviert.',
    'Migration is not available in this build. The vault was left untouched.': 'Die Migration ist in dieser Version noch nicht verfügbar. Der Vault blieb unverändert.',
    'Missing wiki lock. Run init on this wiki first.': 'Die Sperrdatei fehlt. Führe für dieses Wiki zuerst init aus.',
    'No matches.': 'Keine Treffer.',
    'No memory vault is configured. Create one with: ah01 --memory init PATH --set-config': 'Kein Gedächtnis-Vault konfiguriert. Anlegen mit: ah01 --memory init PFAD --set-config',
    'Page not found.': 'Seite nicht gefunden.',
    'Possible secret detected. Remove it before using the wiki.': 'Mögliches Geheimnis erkannt. Entferne es vor der Nutzung des Wikis.',
    'Preview only. No changes written.': 'Nur Vorschau. Keine Änderungen geschrieben.',
    'Required fields are type, summary, status and updated.': 'Pflichtfelder sind type, summary, status und updated.',
    'Revision: {sha}': 'Revision: {sha}',
    'Rollback incomplete. Check the vault before writing again.': 'Rücknahme unvollständig. Prüfe den Vault vor weiteren Schreibzugriffen.',
    'Section missing or ambiguous.': 'Abschnitt fehlt oder ist mehrdeutig.',
    'Similar page: {name}. Read it first or use --force-new.': 'Ähnliche Seite: {name}. Lies sie zuerst oder nutze --force-new.',
    'Start the page with one H1 title.': 'Beginne die Seite mit genau einem H1-Titel.',
    'The index was edited by hand. Preserve your changes before rebuilding it.': 'Der Index wurde von Hand bearbeitet. Sichere die Änderungen vor dem Neuaufbau.',
    'The project filter requires a project page.': 'Der Projektfilter erfordert eine Projektseite.',
    'The vault changed. Read the page again.': 'Der Vault hat sich geändert. Lies die Seite erneut.',
    'This command was retired. Use search, read and save. See ah01 --memory schema.': 'Dieser Befehl wurde abgelöst. Nutze search, read und save. Siehe ah01 --memory schema.',
    'This name already exists.': 'Dieser Name ist bereits vergeben.',
    'Unexpected wiki folder or Markdown file. Check the layout with schema.': 'Unerwarteter Wiki-Ordner oder unerwartete Markdown-Datei. Prüfe den Aufbau mit schema.',
    'Unknown wiki format. Use an empty folder or migrate the old vault.': 'Unbekanntes Wiki-Format. Nutze einen leeren Ordner oder migriere den alten Vault.',
    'Unsafe vault entry. Check for symlinks or special files.': 'Unsicherer Vault-Eintrag. Prüfe auf Symlinks oder Spezialdateien.',
    'Unsupported YAML on line {n}.': 'Nicht unterstütztes YAML in Zeile {n}.',
    """Usage: ah01 --memory COMMAND [--vault PATH] [--json]
  init [PATH] [--git] [--set-config]
  status | schema | lint [--strict] | reindex
  index [--type T] [--status S] [--all] [--compact] [--limit N]
  search TEXT... [--type T] [--status S] [--project NAME] [--since DATE]
                 [--depth 0..2] [--all] [--limit N]
  read NAME [--section H | --outline | --raw] | links NAME
  recent [--days N] [--type T] [--limit N]
  save NAME (--stdin | --file PATH) (--new | --base SHA256) [--force-new] [--dry-run]
  move OLD NEW [--type T] [--dry-run]

Types: project, knowledge, concept, idea. See schema for the page format.
Search before writing. Use read --raw for the original Markdown and read for the revision.
The vault comes from --vault, AH01_MEMORY_VAULT or memory_vault in config.toml.
""": """Aufruf: ah01 --memory BEFEHL [--vault PFAD] [--json]
  init [PFAD] [--git] [--set-config]
  status | schema | lint [--strict] | reindex
  index [--type T] [--status S] [--all] [--compact] [--limit N]
  search TEXT... [--type T] [--status S] [--project NAME] [--since DATE]
                 [--depth 0..2] [--all] [--limit N]
  read NAME [--section H | --outline | --raw] | links NAME
  recent [--days N] [--type T] [--limit N]
  save NAME (--stdin | --file PFAD) (--new | --base SHA256) [--force-new] [--dry-run]
  move ALT NEU [--type T] [--dry-run]

Typen sind project, knowledge, concept und idea. Das Seitenformat zeigt schema.
Vor dem Schreiben suchen. read --raw liefert das Original, read die Revision.
Der Vault kommt aus --vault, AH01_MEMORY_VAULT oder memory_vault in config.toml.
""",
    'Use a known relation, one wikilink and a reason of at least 15 characters.': 'Verwende eine bekannte Relation, einen Wikilink und eine Begründung mit mindestens 15 Zeichen.',
    'Use a list of strings for aliases.': 'Verwende für aliases eine Liste von Zeichenfolgen.',
    'Vault ready: {path}': 'Vault bereit: {path}',
    'Wiki exceeds 20000 pages or 128 MiB.': 'Das Wiki überschreitet 20000 Seiten oder 128 MiB.',
    'Write a distinct plain summary of 40 to 240 characters in one or two sentences.': 'Schreibe eine eigenständige Summary mit 40 bis 240 Zeichen in ein bis zwei Sätzen Klartext.',
    'Write at least {n} characters of independent prose without run logs.': 'Schreibe mindestens {n} Zeichen eigenständigen Fließtext ohne Laufprotokolle.',
    'memory_vault saved in {path}': 'memory_vault gespeichert in {path}',
    '{path} is not a regular file.': '{path} ist keine normale Datei.',
}
