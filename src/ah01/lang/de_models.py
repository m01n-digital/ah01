"""German texts of models_check.py. Keys are the English source strings, see ah01.i18n."""

MESSAGES = {
    "Error: {path} is no readable model snapshot. Remove it or name another file with --snapshot.":
        "Fehler: {path} ist kein lesbarer Modell-Schnappschuss. Entferne die Datei oder nenne mit --snapshot eine andere.",
    "Error: {path} changed in the meantime. The model snapshot was not written.":
        "Fehler: {path} wurde zwischenzeitlich verändert. Der Modell-Schnappschuss wurde nicht geschrieben.",
    "Error: the model snapshot {path} was not written: {error}":
        "Fehler: Der Modell-Schnappschuss {path} wurde nicht geschrieben: {error}",
    "{setting} names {model}, which is blocked for {agent}": "{setting} nennt {model}, das für {agent} gesperrt ist",
    "{setting} names {model}, which is not in the catalog of {agent}":
        "{setting} nennt {model}, das nicht im Katalog von {agent} steht",
    "{setting} names {model}, an older generation of {agent}": "{setting} nennt {model}, ein Altmodell von {agent}",
    "{agent} (catalog: {source}, {time})": "{agent} (Katalog: {source}, {time})",
    "time unknown": "Zeitpunkt unbekannt",
    "No current catalog: not compared with the snapshot.":
        "Kein aktueller Katalog: kein Vergleich mit dem Schnappschuss.",
    "Current:": "Aktuell:",
    "New:": "Neu:",
    "Removed:": "Entfernt:",
    "Blocked:": "Gesperrt:",
    "Successor available:": "Nachfolger verfügbar:",
    "{successor} (for {blocked})": "{successor} (für {blocked})",
    "Block without a model in the catalog:": "Sperre ohne Modell im Katalog:",
    "Older generation:": "Altmodelle:",
    "Not in the snapshot yet.": "Noch nicht im Schnappschuss.",
    "Conflicts in config.toml:": "Widersprüche in config.toml:",
    "Compared with the snapshot of {time}: {path}": "Verglichen mit dem Schnappschuss vom {time}: {path}",
    "Snapshot saved: {path}": "Schnappschuss gespeichert: {path}",
    "No snapshot yet, so new and removed models are unknown. Save one with: ah01 --models --check --save":
        "Noch kein Schnappschuss, neue und entfernte Modelle sind deshalb unbekannt. Speichern mit: "
        "ah01 --models --check --save",
    "Something needs a look.": "Es gibt etwas zu prüfen.",
    "Nothing new.": "Nichts Neues.",
    "Unknown option for --models: {option} (help: {prog} --models --help)":
        "Unbekannte Option für --models: {option} (Hilfe: {prog} --models --help)",
    "--save, --exit-on-changes and --snapshot only work together with --models --check.":
        "--save, --exit-on-changes und --snapshot gehen nur zusammen mit --models --check.",
    "--snapshot expects the path of a file.": "--snapshot erwartet den Pfad einer Datei.",
    """Usage: {prog} --models [--json]
       {prog} --models --check [--json] [--save] [--exit-on-changes] [--snapshot PATH]

--models lists the usable models and effort levels of the agents as JSON, without the models of
[blocked_models] in config.toml.
--models --check looks at the catalogs of all enabled agents and shows the current models of each family,
new and removed models since the snapshot, successors of blocked models, older generations and settings
in config.toml that name a blocked, missing or older model. It changes nothing without --save.

  --json              The report as JSON.
  --save              Saves the models of today as the snapshot the next check compares with.
  --exit-on-changes   Exit code 3 if there are new or removed models, a successor of a blocked model or a
                      conflict in config.toml, otherwise 0. For cron and scripts.
  --snapshot PATH     Another snapshot file (default: models-snapshot.json in the state directory).
""":
        """Aufruf: {prog} --models [--json]
        {prog} --models --check [--json] [--save] [--exit-on-changes] [--snapshot PFAD]

--models listet die nutzbaren Modelle und Effort-Stufen der Agenten als JSON, ohne die Modelle aus
[blocked_models] in config.toml.
--models --check prüft die Kataloge aller aktivierten Agenten und zeigt die aktuellen Modelle je Familie,
neue und entfernte Modelle seit dem Schnappschuss, Nachfolger gesperrter Modelle, Altmodelle und
Einstellungen in config.toml, die ein gesperrtes, fehlendes oder altes Modell nennen. Ohne --save ändert
der Aufruf nichts.

  --json              Der Bericht als JSON.
  --save              Speichert die heutigen Modelle als Schnappschuss für den nächsten Vergleich.
  --exit-on-changes   Exit-Code 3 bei neuen oder entfernten Modellen, einem Nachfolger eines gesperrten
                      Modells oder einem Widerspruch in config.toml, sonst 0. Für Cron und Skripte.
  --snapshot PFAD     Andere Schnappschuss-Datei (Standard: models-snapshot.json im State-Verzeichnis).
""",
}
