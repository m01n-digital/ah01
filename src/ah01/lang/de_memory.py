"""German messages for the shared memory (ah01 --memory)."""
MESSAGES = {
    """Usage: ah01 --memory init [PATH] [--git] [--set-config] [--json]
       ah01 --memory log --title TEXT [--project NAME] [--summary TEXT] [--decision TEXT] [--links ...]
                         [--topics ...] [--tags ...] [--kind KIND] [--run ID] [--date D] [--time T] [--json]
       ah01 --memory recent [--days N] [--limit N] [--project NAME] [--json]
       ah01 --memory search QUERY... [--depth N] [--limit N] [--json]
       ah01 --memory links NAME [--json]
       ah01 --memory status [--json]
       ah01 --memory sync [--bus PATH] [--reason handover|archive|manual] [--json]
       ah01 --memory COMMAND --help

A shared memory for all agents and for you: an Obsidian compatible folder of Markdown notes, linked
with [[wikilinks]]. No database, no Rex needed. Every command takes --vault PATH; otherwise
$AH01_MEMORY_VAULT, otherwise memory_vault in config.toml (set it with ah01 --init --memory-vault PATH).

Log real milestones, decisions and pitfalls right away, short and with [[links]]; no noise, never
secrets. Look things up before new work with recent and search.
""": """Aufruf: ah01 --memory init [PFAD] [--git] [--set-config] [--json]
        ah01 --memory log --title TEXT [--project NAME] [--summary TEXT] [--decision TEXT] [--links ...]
                          [--topics ...] [--tags ...] [--kind ART] [--run ID] [--date D] [--time Z] [--json]
        ah01 --memory recent [--days N] [--limit N] [--project NAME] [--json]
        ah01 --memory search SUCHE... [--depth N] [--limit N] [--json]
        ah01 --memory links NAME [--json]
        ah01 --memory status [--json]
        ah01 --memory sync [--bus PFAD] [--reason handover|archive|manual] [--json]
        ah01 --memory BEFEHL --help

Ein gemeinsames Gedächtnis für alle Agenten und für dich: ein Obsidian-kompatibler Ordner mit
Markdown-Notizen, verknüpft über [[Wikilinks]]. Keine Datenbank, kein Rex nötig. Jeder Befehl nimmt
--vault PFAD; sonst $AH01_MEMORY_VAULT, sonst memory_vault in der config.toml (setzen mit
ah01 --init --memory-vault PFAD).

Echte Meilensteine, Entscheidungen und Stolperfallen sofort knapp und mit [[Links]] eintragen; kein
Rauschen, niemals Geheimnisse. Vor neuer Arbeit mit recent und search nachschlagen.
""",
    """Usage: ah01 --memory init [PATH] [--git] [--set-config] [--json]

Creates the vault: Daily/ (German: Tagebuch/), Projects/, Topics/, _Start.md and a minimal
.obsidian/app.json. Existing files are never replaced. PATH defaults to the configured vault.
  --git          also write .gitignore and run git init
  --set-config   store PATH as memory_vault in config.toml
""": """Aufruf: ah01 --memory init [PFAD] [--git] [--set-config] [--json]

Legt den Vault an: Tagebuch/ (Englisch: Daily/), Projekte/, Themen/, _Start.md und eine minimale
.obsidian/app.json. Vorhandene Dateien werden nie ersetzt. Ohne PFAD gilt der konfigurierte Vault.
  --git          zusätzlich .gitignore schreiben und git init ausführen
  --set-config   PFAD als memory_vault in der config.toml speichern
""",
    """Usage: ah01 --memory log --title TEXT [--project NAME] [--summary TEXT] [--decision TEXT]
                        [--links A,B,YYYY-MM-DD] [--topics T1,T2] [--tags t1,t2]
                        [--kind milestone|decision|finding|blocker|handover|note] [--run ID]
                        [--date YYYY-MM-DD] [--time HH:MM] [--json]

Appends a short entry to the daily file and links it both ways: the project and every topic get a
hub note (created if missing) with a back link and their related hubs. [[Links]] in --summary and
--decision count as well. --links, --topics and --tags may repeat or hold a comma separated list.
--run defaults to the run of $BUS_DIR. Entries that look like secrets are refused.
""": """Aufruf: ah01 --memory log --title TEXT [--project NAME] [--summary TEXT] [--decision TEXT]
                         [--links A,B,JJJJ-MM-TT] [--topics T1,T2] [--tags t1,t2]
                         [--kind milestone|decision|finding|blocker|handover|note] [--run ID]
                         [--date JJJJ-MM-TT] [--time HH:MM] [--json]

Hängt einen knappen Eintrag an die Tagesdatei und verlinkt ihn in beide Richtungen: Das Projekt und
jedes Thema bekommen eine Hub-Notiz (wird bei Bedarf angelegt) mit Rückverweis und ihren verwandten
Hubs. [[Links]] in --summary und --decision zählen mit. --links, --topics und --tags dürfen sich
wiederholen oder eine kommagetrennte Liste enthalten. --run ist ohne Angabe der Lauf aus $BUS_DIR.
Einträge, die nach Geheimnissen aussehen, werden abgelehnt.
""",
    """Usage: ah01 --memory recent [--days N] [--limit N] [--project NAME] [--json]

The newest entries, newest first (default 10).
""": """Aufruf: ah01 --memory recent [--days N] [--limit N] [--project NAME] [--json]

Die jüngsten Einträge, neueste zuerst (Standard 10).
""",
    """Usage: ah01 --memory search QUERY... [--depth N] [--limit N] [--json]

Full text and tag search over every note, plus the notes connected to each hit by a [[wikilink]] or a
back link (--depth 1 by default, 0 turns it off), with the reason of every connection.
""": """Aufruf: ah01 --memory search SUCHE... [--depth N] [--limit N] [--json]

Volltext- und Tag-Suche über alle Notizen, dazu die Notizen, die mit einem Treffer über einen
[[Wikilink]] oder Rückverweis verbunden sind (--depth 1 als Standard, 0 schaltet das ab), jeweils
mit dem Grund der Verbindung.
""",
    """Usage: ah01 --memory links NAME [--json]

The outgoing [[wikilinks]] of a note and every note that links to it.
""": """Aufruf: ah01 --memory links NAME [--json]

Die ausgehenden [[Wikilinks]] einer Notiz und alle Notizen, die auf sie verlinken.
""",
    """Usage: ah01 --memory status [--json]

Vault path, number of days, projects, topics and links, and the last change.
""": """Aufruf: ah01 --memory status [--json]

Vault-Pfad, Zahl der Tage, Projekte, Themen und Links sowie die letzte Änderung.
""",
    """Usage: ah01 --memory sync [--bus PATH] [--reason handover|archive|manual] [--project NAME] [--json]

Copies new decisions (decisions.md) and done board items (board.md) of a run into the diary as one
entry with project and date links. Repeating it writes nothing new: {"synced": false}. Handover and
archiving do this on their own when a vault is configured.
""": """Aufruf: ah01 --memory sync [--bus PFAD] [--reason handover|archive|manual] [--project NAME] [--json]

Übernimmt neue Entscheidungen (decisions.md) und erledigte Board-Punkte (board.md) eines Laufs als
einen Eintrag mit Projekt- und Datums-Links ins Tagebuch. Wiederholt schreibt es nichts Neues:
{"synced": false}. Handover und Archivierung tun das selbst, sobald ein Vault konfiguriert ist.
""",
    "Vault ready: {path}": "Vault bereit: {path}",
    "  created {name}": "  angelegt: {name}",
    "  nothing new, existing files left as they are": "  nichts Neues, vorhandene Dateien bleiben unverändert",
    "  git: {state}": "  git: {state}",
    "memory_vault saved in {path}": "memory_vault gespeichert in {path}",
    "Activate it with: ah01 --init --memory-vault {path}": "Aktivieren mit: ah01 --init --memory-vault {path}",
    "✓ Logged in {file}: {title}": "✓ Eingetragen in {file}: {title}",
    "  linked with {hubs}": "  verlinkt mit {hubs}",
    "No entries yet.": "Noch keine Einträge.",
    "Hits for {query!r}: {count}": "Treffer für {query!r}: {count}",
    "Connected by links:": "Über Links verbunden:",
    "links to {name}": "verlinkt auf {name}",
    "linked from {name}": "verlinkt von {name}",
    "No note named {name!r} (yet).": "(Noch) keine Notiz namens {name!r}.",
    "Outgoing ({count}):": "Ausgehend ({count}):",
    "  (no note yet)": "  (noch keine Notiz)",
    "Backlinks ({count}):": "Rückverweise ({count}):",
    "Vault: {path}": "Vault: {path}",
    "  days {days} · projects {projects} · topics {topics} · notes {notes} · entries {entries} · links {links}":
        "  Tage {days} · Projekte {projects} · Themen {topics} · Notizen {notes} · Einträge {entries} · Links {links}",
    "  last change {when} ({file})": "  letzte Änderung {when} ({file})",
    "✓ Synced into {file}: {decisions} decision(s), {done} done item(s).":
        "✓ Übernommen in {file}: {decisions} Entscheidung(en), {done} erledigte(r) Punkt(e).",
    "Nothing new to sync.": "Nichts Neues zu übernehmen.",
    "Skipped {count} item(s) that look like secrets.": "{count} Punkt(e) übersprungen, die nach Geheimnissen aussehen.",
    "{value!r} is not a usable note name.": "{value!r} ist kein brauchbarer Notizname.",
    "The entry looks like it contains a secret ({kind}). Nothing was written. Remove it and log again; secrets "
    "belong in a password manager, never in the vault.":
        "Der Eintrag sieht nach einem Geheimnis aus ({kind}). Nichts wurde geschrieben. Entferne es und trage "
        "erneut ein; Geheimnisse gehören in einen Passwortmanager, nie in den Vault.",
    "No memory vault is configured. Create one with: ah01 --memory init PATH --set-config":
        "Kein Gedächtnis-Vault konfiguriert. Anlegen mit: ah01 --memory init PFAD --set-config",
    "The memory vault {path} does not exist. Create it with: ah01 --memory init {path}":
        "Der Gedächtnis-Vault {path} existiert nicht. Anlegen mit: ah01 --memory init {path}",
    "{name!r} is not allowed as a name in the vault.": "{name!r} ist als Name im Vault nicht erlaubt.",
    "{path} cannot be checked ({error}).": "{path} kann nicht geprüft werden ({error}).",
    "{path} is a symlink. ah01 never follows symlinks inside the vault.":
        "{path} ist ein Symlink. ah01 folgt Symlinks im Vault nie.",
    "{path} is outside of the vault.": "{path} liegt außerhalb des Vaults.",
    "{path} exists and is not a folder.": "{path} existiert und ist kein Ordner.",
    "{path} is not a regular file the vault may read (symlink, folder or too large).":
        "{path} ist keine normale Datei, die der Vault lesen darf (Symlink, Ordner oder zu groß).",
    "The vault lock {path} cannot be opened ({error}).": "Die Vault-Sperre {path} lässt sich nicht öffnen ({error}).",
    "Another process is writing to the vault. Try again in a moment.":
        "Ein anderer Prozess schreibt gerade in den Vault. Versuche es gleich noch einmal.",
    "--date expects YYYY-MM-DD, not {value!r}.": "--date erwartet JJJJ-MM-TT, nicht {value!r}.",
    "--time expects HH:MM, not {value!r}.": "--time erwartet HH:MM, nicht {value!r}.",
    "--title is required and must not be empty.": "--title ist Pflicht und darf nicht leer sein.",
    "--kind expects one of {kinds}, not {value!r}.": "--kind erwartet eins von {kinds}, nicht {value!r}.",
    "--reason expects handover, archive or manual, not {value!r}.":
        "--reason erwartet handover, archive oder manual, nicht {value!r}.",
    "No run: pass --bus PATH or run this inside an ah01 run ($BUS_DIR).":
        "Kein Lauf: --bus PFAD angeben oder innerhalb eines ah01-Laufs ($BUS_DIR) aufrufen.",
    "{path} is not a run directory.": "{path} ist kein Lauf-Ordner.",
    "{path} is damaged (no valid sync state). Nothing was synced. Repair or delete it: entries already in the "
    "diary are recognised either way.":
        "{path} ist beschädigt (kein gültiger Sync-Stand). Nichts wurde übernommen. Repariere oder lösche die "
        "Datei: Einträge, die schon im Tagebuch stehen, werden in jedem Fall erkannt.",
    "Note: the memory sync was skipped ({error}).": "Hinweis: Der Gedächtnis-Sync wurde übersprungen ({error}).",
    "search expects a query.": "search erwartet einen Suchbegriff.",
    "links expects the name of a note.": "links erwartet den Namen einer Notiz.",
    "Unknown option {option}. Help: ah01 --memory {command} --help":
        "Unbekannte Option {option}. Hilfe: ah01 --memory {command} --help",
    "Too many arguments: {args}. Help: ah01 --memory {command} --help":
        "Zu viele Argumente: {args}. Hilfe: ah01 --memory {command} --help",
    "{name} expects a whole number, not {value!r}.": "{name} erwartet eine ganze Zahl, nicht {value!r}.",
    "{name} expects a whole number of at least {low}.": "{name} erwartet eine ganze Zahl von mindestens {low}.",
    "Unknown memory command {command!r}. Help: ah01 --memory --help":
        "Unbekannter Gedächtnis-Befehl {command!r}. Hilfe: ah01 --memory --help",
}
