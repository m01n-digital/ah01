"""German texts of runs.py."""

MESSAGES = {
    "No free run directory found for {name}.": "Kein freier Lauf-Ordner für {name} gefunden.",
    "{path} is not a run ({error}).": "{path} ist kein Lauf ({error}).",
    "{path} is a symlink or not a directory. Symlinks under runs/ are never followed.":
        "{path} ist ein Symlink oder kein Ordner. Symlinks unter runs/ werden nie verfolgt.",
    "{path} is not a run: {root} is a symlink or cannot be read. Symlinks under the state directory are never followed.":
        "{path} ist kein Lauf: {root} ist ein Symlink oder nicht lesbar. Symlinks im Ablageordner werden nie verfolgt.",
    "{path} is not directly under {root}. Only runs there are archived.":
        "{path} liegt nicht direkt unter {root}. Nur Läufe dort werden abgeschlossen.",
    "{path} has no readable manifest ({name}).": "{path} hat kein lesbares Manifest ({name}).",
    "$WORK_DIR {path} is not a real folder.": "$WORK_DIR {path} ist kein echter Ordner.",
    "$WORK_DIR {path} leads through the symlink {link}.": "$WORK_DIR {path} führt über den Symlink {link}.",
    "{path} is not inside $WORK_DIR {work}.": "{path} liegt nicht in $WORK_DIR {work}.",
}
