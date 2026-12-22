"""German texts of board.py (the live board, `ah01 --board`)."""

MESSAGES = {
    "Board · Solo":
        "Board · Solo",
    # The view
    "The live board on Windows follows in the next step. Until then: ah01 --board list":
        "Das Live-Board unter Windows folgt im nächsten Schritt. Bis dahin: ah01 --board list",
    "Cannot read {path}: {error}": "{path} ist nicht lesbar: {error}",
    "Open": "Offen",
    "(empty)": "(leer)",
    " (CONT.)": " (WEITER)",
    "No open items (e = edit)": "Keine offenen Punkte (e = bearbeiten)",
    "%m-%d %H:%M": "%d.%m. %H:%M",
    "{count} open · updated {stamp}": "{count} offen · Stand {stamp}",
    # A narrow header of a run: the time of the last change alone, or no stamp at all
    "%H:%M": "%H:%M",
    "{count} open": "{count} offen",
    "[incl. done]": "[inkl. erledigt]",
    # The run time in the header: since the start, and the time the run was active
    "up {total} · active {active}": "läuft {total} · aktiv {active}",
    "{total} ({active})": "{total} ({active})",
    "up {total}": "läuft {total}",
    # The legend in the header: the labels apart with |, the short form with shorter words
    "active|question|open|done (x)": "aktiv|Rückfrage|offen|erledigt (x)",
    "active|question|open|done": "aktiv|Rückfrage|offen|erledigt",
    "active|question|open": "aktiv|Frage|offen",
    "(Space: check · u: undo · e: edit · Esc)": "(Leertaste: abhaken · u: rückgängig · e: bearbeiten · Esc)",
    "↺ Open again": "↺ Wieder offen",
    "✓ Checked (u = undo)": "✓ Abgehakt (u = rückgängig)",
    "✗ The file could not be changed": "✗ Die Datei ließ sich nicht ändern",
    "✗ Not changed: the item was changed in the meantime": "✗ Nicht geändert: Der Punkt wurde inzwischen geändert",
    "another process is changing the board": "ein anderer Prozess ändert das Board gerade",
    "↺ Undone": "↺ Rückgängig gemacht",
    "✗ Not undone: the line has changed since": "✗ Nicht rückgängig gemacht: Die Zeile wurde inzwischen geändert",
    "↗ Opened in the editor": "↗ Im Editor geöffnet",
    "✗ No editor: set editor_command under [board] or $EDITOR":
        "✗ Kein Editor: editor_command unter [board] oder $EDITOR setzen",
    "✗ Editor failed: {error}": "✗ Editor gescheitert: {error}",

    # Live lines of the workers (progress.py)
    "LIVE": "LIVE",
    "blocked": "blockiert",
    "finished": "fertig",
    "quiet {age}": "ruhig {age}",
    "waiting": "wartet",
    "starting…": "startet…",
    "working": "arbeitet",
    "read {name}": "liest {name}",
    "edit {name}": "ändert {name}",
    "write {name}": "schreibt {name}",
    "search: {query}": "sucht: {query}",
    "files: {query}": "Dateien: {query}",

    # The board block in Rex
    "rex split for the board returned no block id.": "rex split für das Board lieferte keine Block-ID.",
    "No active Rex window found. Open the board here with: ah01 --board":
        "Kein aktives Rex-Fenster gefunden. Das Board hier öffnen mit: ah01 --board",
    "The Rex window could not be read ({error}).": "Das Rex-Fenster ließ sich nicht lesen ({error}).",
    "The board block {block} could not be closed ({error}).":
        "Der Board-Block {block} ließ sich nicht schließen ({error}).",
    "The board file cannot be created ({error}).": "Die Board-Datei lässt sich nicht anlegen ({error}).",
    "This block itself carries the board label. Start the board in it with: ah01 --board":
        "Dieser Block trägt selbst das Board-Label. Das Board darin starten mit: ah01 --board",
    "The board in {block} has an editor open. Close the editor, then try again.":
        "Das Board in {block} hat einen Editor offen. Den Editor schließen und es dann erneut versuchen.",
    "The board block {block} could not be replaced ({error}).":
        "Der Board-Block {block} ließ sich nicht ersetzen ({error}).",
    "The Rex window has no block to put the board next to.":
        "Das Rex-Fenster hat keinen Block, neben den das Board gesetzt werden kann.",
    "The board block could not be opened ({error}).": "Der Board-Block ließ sich nicht öffnen ({error}).",

    # Command line
    "✓ checked [x]: {text}": "✓ abgehakt [x]: {text}",
    "✓ reopened [ ]: {text}": "✓ wieder geöffnet [ ]: {text}",
    "No matching item for {query!r} in {path}.": "Kein passender Punkt für {query!r} in {path}.",
    "✓ Added to {path}: - [ ] {text}": "✓ Eingetragen in {path}: - [ ] {text}",
    "Unknown option {option}. Help: ah01 --board --help": "Unbekannte Option {option}. Hilfe: ah01 --board --help",
    """Usage: ah01 --board [FILE]                       the live board in this terminal
       ah01 --board --open-pane [FILE]           open the board block of this Rex window, or point it
                                                 at FILE (safe to repeat)
       ah01 --board --toggle-pane [FILE]         show or hide the board block of this Rex window
       ah01 --board --path [FILE]                print the path of the board file
       ah01 --board list [FILE]                  print the open items as Markdown (also: --print, ls)
       ah01 --board add [-s SECTION] TEXT...     add an open item: - [ ] TEXT
       ah01 --board check QUERY...               tick off the first open item that contains QUERY
                                                 (also: done)
       ah01 --board uncheck QUERY...             reopen the first done item that contains QUERY
                                                 (also: reopen)
       ah01 --board edit [FILE]                  open the file in your Markdown editor
       ah01 --board --help

add, check and uncheck take -f FILE (or --file FILE) before the text to name the file.

The board is a Markdown file: `## Section`, `- [ ] open`, `- [x] done`, `- [?] question for the user`.
Sections named `## Today` or `Urgent` (`## Heute`/`Dringend`) are highlighted. Done items are hidden
until you press x. The view follows open items marked with ⟳. These items appear in yellow, while
[?] questions stay red and done items get a green tick. A legend in the header names the marks.
In the board of a run, a worker shows one live line under its item: what it does right now, for how
long, how full its context is, and a step bar where the client keeps a real step list. Workers that no
item names are listed under LIVE. The header shows how long the run has been up and how long it was
active (in days, hours and minutes; gaps over 5 minutes such as breaks and nights don't count).

Which file: FILE, otherwise $AH01_BOARD_FILE, otherwise the board of the run in this window, otherwise
board.md, BOARD.md, TODO.md or offen.md in the working directory, otherwise boards/default.md in the
state directory.

Keys in the board:
  j k or ↓ ↑        select an item (the view moves along)
  h l or ← →        change the column
  Space or Enter    tick the selected item off ([ ] or [?] -> [x]); again to reopen it
  u                 undo the last tick
  x                 show or hide done items
  e                 open the file in the Markdown editor: editor_command under [board] in config.toml,
                    otherwise $VISUAL or $EDITOR, otherwise the system's default program
  PgUp PgDn         scroll by a page         g or Home, G or End   to the top, to the end
  Mouse             wheel scrolls, a click selects, a second click (or one on the box) ticks off
  Esc               clear the selection      r   reload      q or Ctrl-C   quit
""":
        """Aufruf: ah01 --board [DATEI]                     das Live-Board in diesem Terminal
       ah01 --board --open-pane [DATEI]          den Board-Block dieses Rex-Fensters öffnen oder auf
                                                 DATEI umstellen (beliebig oft wiederholbar)
       ah01 --board --toggle-pane [DATEI]        den Board-Block dieses Rex-Fensters ein- oder ausblenden
       ah01 --board --path [DATEI]               den Pfad der Board-Datei ausgeben
       ah01 --board list [DATEI]                 die offenen Punkte als Markdown ausgeben (auch: --print, ls)
       ah01 --board add [-s ABSCHNITT] TEXT...   einen offenen Punkt eintragen: - [ ] TEXT
       ah01 --board check SUCHTEXT...            den ersten offenen Punkt abhaken, der SUCHTEXT enthält
                                                 (auch: done)
       ah01 --board uncheck SUCHTEXT...          den ersten erledigten Punkt wieder öffnen, der SUCHTEXT
                                                 enthält (auch: reopen)
       ah01 --board edit [DATEI]                 die Datei im Markdown-Editor öffnen
       ah01 --board --help

add, check und uncheck nehmen vor dem Text -f DATEI (oder --file DATEI), um die Datei zu nennen.

Das Board ist eine Markdown-Datei: `## Abschnitt`, `- [ ] offen`, `- [x] erledigt`,
`- [?] Rückfrage an den Nutzer`. Abschnitte mit `## Heute` oder `Dringend` (`## Today`/`Urgent`)
werden hervorgehoben. Erledigte Punkte sind ausgeblendet, bis du x drückst. Die Ansicht folgt
offenen Punkten mit ⟳. Diese Punkte erscheinen gelb, Rückfragen mit [?] bleiben rot, erledigte
Punkte bekommen einen grünen Haken. Eine Legende in der Kopfzeile nennt die Zeichen.
Im Board eines Laufs zeigt ein Worker unter seinem Punkt eine Live-Zeile: was er gerade tut, wie lange
schon, wie voll sein Kontext ist und einen Schrittbalken, wo der Client eine echte Schrittliste führt.
Worker, die kein Punkt nennt, stehen unter LIVE. Die Kopfzeile zeigt, wie lange der Lauf schon läuft
und wie lange er aktiv war (in Tagen, Stunden und Minuten; Lücken über 5 Minuten wie Pausen und Nächte
zählen nicht).

Welche Datei: DATEI, sonst $AH01_BOARD_FILE, sonst das Board des Laufs in diesem Fenster, sonst board.md,
BOARD.md, TODO.md oder offen.md im Arbeitsverzeichnis, sonst boards/default.md in der Ablage.

Tasten im Board:
  j k oder ↓ ↑      Punkt auswählen (die Ansicht zieht mit)
  h l oder ← →      Spalte wechseln
  Leertaste, Enter  den ausgewählten Punkt abhaken ([ ] oder [?] -> [x]); noch einmal öffnet ihn wieder
  u                 das letzte Abhaken rückgängig machen
  x                 erledigte Punkte ein- oder ausblenden
  e                 die Datei im Markdown-Editor öffnen: editor_command unter [board] in der config.toml,
                    sonst $VISUAL oder $EDITOR, sonst das Standardprogramm des Systems
  PgUp PgDn         seitenweise blättern     g oder Home, G oder End   zum Anfang, zum Ende
  Maus              das Rad scrollt, ein Klick wählt aus, ein zweiter Klick (oder einer auf das
                    Kästchen) hakt ab
  Esc               Auswahl aufheben         r   neu laden   q oder Ctrl-C   beenden
""",
}
