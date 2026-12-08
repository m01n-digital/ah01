"""German texts of worktree.py. Keys are the English source strings, see ah01.i18n."""

MESSAGES = {
    "git was not found on this machine. Install Git to use --worktree.":
        "git wurde auf diesem Rechner nicht gefunden. Installiere Git, um --worktree zu nutzen.",
    "git {command} did not answer within {seconds} seconds.":
        "git {command} hat nicht innerhalb von {seconds} Sekunden geantwortet.",
    "git could not be started: {error}": "git konnte nicht gestartet werden: {error}",
    "git merge-base failed: {error}": "git merge-base ist gescheitert: {error}",
    "git worktree list failed: {error}": "git worktree list ist gescheitert: {error}",
    "git status failed: {error}": "git status ist gescheitert: {error}",
    "git worktree add failed: {error}": "git worktree add ist gescheitert: {error}",
    "git worktree remove failed: {error}": "git worktree remove ist gescheitert: {error}",
    "The worker name {name!r} gives no usable worktree folder name.":
        "Aus dem Worker-Namen {name!r} ergibt sich kein brauchbarer Worktree-Ordnername.",
    "$WORK_DIR {path} is a symlink. Worktrees are only created in and removed from a real folder.":
        "$WORK_DIR {path} ist ein Symlink. Worktrees werden nur in einem echten Ordner angelegt und daraus entfernt.",
    "$WORK_DIR {path} is not a folder.": "$WORK_DIR {path} ist kein Ordner.",
    "$WORK_DIR {path} belongs to another user.": "$WORK_DIR {path} gehört einem anderen Benutzer.",
    "Invalid branch name {branch!r}.": "Ungültiger Branch-Name {branch!r}.",
    "The branch {branch!r} already exists. It is never overwritten: choose another name with --branch, or merge "
    "and delete it first.":
        "Der Branch {branch!r} existiert schon. Er wird nie überschrieben: wähle mit --branch einen anderen Namen "
        "oder merge und lösche ihn zuerst.",
    "Invalid base ref {ref!r}.": "Ungültige Basis-Ref {ref!r}.",
    "The base ref {ref!r} names no commit in {repo}.": "Die Basis-Ref {ref!r} bezeichnet keinen Commit in {repo}.",
    "The repository {repo} has no commit yet. Make a first commit before starting a worker with --worktree.":
        "Das Repository {repo} hat noch keinen Commit. Lege einen ersten Commit an, bevor du einen Worker mit "
        "--worktree startest.",
    "The folder {path} does not exist.": "Der Ordner {path} existiert nicht.",
    "{path} is not inside a Git repository. --worktree needs one: pass the repository with --cwd.":
        "{path} liegt in keinem Git-Repository. --worktree braucht eines: gib das Repository mit --cwd an.",
    "A worktree for worker {name!r} is still noted in this run ({path}). Remove it first with `ah01 --worktree "
    "remove {name}` or choose another name.":
        "Für Worker {name!r} ist in diesem Lauf noch ein Worktree eingetragen ({path}). Entferne ihn zuerst mit "
        "`ah01 --worktree remove {name}` oder wähle einen anderen Namen.",
    "The folder {path} already exists. It is never overwritten: choose another worker name or clean up that "
    "folder first.":
        "Der Ordner {path} existiert schon. Er wird nie überschrieben: wähle einen anderen Worker-Namen oder räume "
        "den Ordner zuerst auf.",
    "The worktree {path} would contain the repository itself.":
        "Der Worktree {path} würde das Repository selbst enthalten.",
    "The new worktree {path} is not a folder directly in $WORK_DIR. It was left as it is; check it by hand.":
        "Der neue Worktree {path} ist kein Ordner direkt in $WORK_DIR. Er bleibt unverändert; prüfe ihn von Hand.",
    "it already has changes or commits": "er hat schon Änderungen oder Commits",
    "repository {repo} is missing": "Repository {repo} fehlt",
    "not a folder directly in $WORK_DIR": "kein Ordner direkt in $WORK_DIR",
    "live workers unknown (Rex query failed)": "lebende Worker unbekannt (Rex-Abfrage gescheitert)",
    "a live worker still works in it": "ein lebender Worker arbeitet noch darin",
    "uncommitted or untracked changes": "uncommittete oder ungetrackte Änderungen",
    "{count} commit(s) not in the repository's HEAD": "{count} Commit(s) nicht im HEAD des Repositorys",
    "the folder is not a worktree that git knows": "der Ordner ist kein Worktree, den git kennt",
    "no worktree of this run is noted under this name": "unter diesem Namen ist kein Worktree dieses Laufs eingetragen",
    "{path} is not a folder directly in $WORK_DIR {work} (or it is a symlink)":
        "{path} ist kein Ordner direkt in $WORK_DIR {work} (oder ein Symlink)",
    "the path is the repository itself": "der Pfad ist das Repository selbst",
    "live workers unknown (Rex query failed); nothing removed":
        "lebende Worker unbekannt (Rex-Abfrage gescheitert); nichts entfernt",
    "a live worker still works in it; close it first with `ah01 --close {name}`":
        "ein lebender Worker arbeitet noch darin; schließe ihn zuerst mit `ah01 --close {name}`",
    "state unknown": "Zustand unbekannt",
    "the folder is not a worktree that git knows; check it by hand":
        "der Ordner ist kein Worktree, den git kennt; prüfe ihn von Hand",
    "uncommitted or untracked changes (use --force to discard them)":
        "uncommittete oder ungetrackte Änderungen (--force verwirft sie)",
    "{count} commit(s) not in the repository's HEAD (merge first, or --force)":
        "{count} Commit(s) nicht im HEAD des Repositorys (erst mergen, oder --force)",
    "dry run: nothing removed": "Dry-Run: nichts entfernt",
    "branch kept: {error}": "Branch bleibt erhalten: {error}",
    "yes": "ja",
    "no": "nein",
    "No worktrees noted in this run.": "In diesem Lauf sind keine Worktrees eingetragen.",
    "exists {exists}, dirty {dirty}, unmerged {unmerged}, active worker {active}, safe to remove {safe}":
        "vorhanden {exists}, geändert {dirty}, ungemergt {unmerged}, aktiver Worker {active}, "
        "sicher entfernbar {safe}",
    "removed: {name} ({path})": "entfernt: {name} ({path})",
    "would remove: {name} ({path})": "würde entfernen: {name} ({path})",
    "kept: {name}: {reason}": "behalten: {name}: {reason}",
    "failed: {name}: {reason}": "gescheitert: {name}: {reason}",
    """Usage: {prog} --worktree list [--json]
       {prog} --worktree remove <NAME...> [--force] [--json]
       {prog} --worktree prune [--force] [--json]
       {prog} --spawn <NAME> --worktree [--base REF] [--branch NAME] [--cwd DIR] ...
       {prog} --close <NAME...> [--remove-worktree] [--force]

Isolated Git worktrees for workers of this run. `--spawn <NAME> --worktree` creates
$WORK_DIR/wt-<NAME> on a new branch ah01/<NAME> (or --branch) from HEAD (or --base) of the repository
around --cwd or the current folder, and starts the worker there, in the same subfolder. Existing
branches and folders are never overwritten. The worktrees are noted in $BUS_DIR/.runtime/worktrees.json
and stay after --close until they are removed.

  list                 All worktrees of the run: branch, path, exists, dirty, unmerged (commits that
                       the repository's HEAD does not contain), active_worker and safe_to_remove.
  remove <NAME...>     Removes worktree and branch. Refused while a live worker works in it, and
                       without --force also with uncommitted or untracked changes or unmerged commits.
  prune                Removes all worktrees of the run that are safe to remove (with --force: all
                       without a live worker) and lists what was skipped and why.
  --force              Also removes dirty or unmerged worktrees and deletes their branch. Never lifts
                       the other checks: only folders directly in $WORK_DIR, never through a symlink,
                       never while a live worker of the run uses it.
  --json               Output as JSON.

AH01_DRY_RUN=1 shows what would happen and changes nothing.
""":
        """Aufruf: {prog} --worktree list [--json]
        {prog} --worktree remove <NAME...> [--force] [--json]
        {prog} --worktree prune [--force] [--json]
        {prog} --spawn <NAME> --worktree [--base REF] [--branch NAME] [--cwd ORDNER] ...
        {prog} --close <NAME...> [--remove-worktree] [--force]

Isolierte Git-Worktrees für Worker dieses Laufs. `--spawn <NAME> --worktree` legt $WORK_DIR/wt-<NAME>
auf einem neuen Branch ah01/<NAME> (oder --branch) ab HEAD (oder --base) des Repositorys um --cwd oder
den aktuellen Ordner an und startet den Worker dort, im selben Unterordner. Bestehende Branches und
Ordner werden nie überschrieben. Die Worktrees stehen in $BUS_DIR/.runtime/worktrees.json und bleiben
nach --close erhalten, bis sie entfernt werden.

  list                 Alle Worktrees des Laufs: Branch, Pfad, exists, dirty, unmerged (Commits, die
                       der HEAD des Repositorys nicht enthält), active_worker und safe_to_remove.
  remove <NAME...>     Entfernt Worktree und Branch. Verweigert, solange ein lebender Worker darin
                       arbeitet, und ohne --force auch bei uncommitteten oder ungetrackten Änderungen
                       oder ungemergten Commits.
  prune                Entfernt alle Worktrees des Laufs, die sicher entfernbar sind (mit --force: alle
                       ohne lebenden Worker), und nennt, was übersprungen wurde und warum.
  --force              Entfernt auch geänderte oder ungemergte Worktrees samt Branch. Hebt die anderen
                       Prüfungen nie auf: nur Ordner direkt in $WORK_DIR, nie über einen Symlink, nie
                       solange ein lebender Worker des Laufs ihn nutzt.
  --json               Ausgabe als JSON.

AH01_DRY_RUN=1 zeigt, was passieren würde, und ändert nichts.
""",
}
