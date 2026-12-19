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
    "git worktree add did not finish: {error}. The folder {path} does not exist, so nothing was taken back or "
    "noted in this run. git may have created the branch {branch} or an entry before it stopped: check `git "
    "worktree list` and `git branch` by hand.":
        "git worktree add wurde nicht fertig: {error}. Der Ordner {path} existiert nicht, deshalb wurde nichts "
        "zurückgenommen und nichts in diesem Lauf vermerkt. git hat vor dem Abbruch vielleicht den Branch {branch} "
        "oder einen Eintrag angelegt: prüfe `git worktree list` und `git branch` von Hand.",
    "the start of its worker is not confirmed yet": "der Start seines Workers ist noch nicht bestätigt",
    "git worktree add failed: {error}. The branch {branch} exists now; whether this add or another git process "
    "created it is unclear, so it was left as it is. Check it with `git branch` and delete it by hand if nobody "
    "needs it.":
        "git worktree add ist gescheitert: {error}. Der Branch {branch} existiert jetzt. Ob ihn dieser Aufruf oder "
        "ein anderer git-Prozess angelegt hat, ist unklar, deshalb blieb er unverändert. Prüfe ihn mit `git branch` "
        "und lösche ihn von Hand, falls ihn niemand braucht.",
    "git worktree remove failed: {error}": "git worktree remove ist gescheitert: {error}",
    "The worker name {name!r} gives no usable worktree folder name.":
        "Aus dem Worker-Namen {name!r} ergibt sich kein brauchbarer Worktree-Ordnername.",
    "{path} leads through the symlink {link}. Worktrees are only created, checked and removed in real folders.":
        "{path} führt über den Symlink {link}. Worktrees werden nur in echten Ordnern angelegt, geprüft und "
        "entfernt.",
    "{path!r} is not an absolute path.": "{path!r} ist kein absoluter Pfad.",
    "{path} cannot be read: {error}": "{path} ist nicht lesbar: {error}",
    "Error: --worktree list: {error}": "Fehler: --worktree list: {error}",
    "git worktree add failed: {error}. What it had already created (folder or branch) was taken back.":
        "git worktree add ist gescheitert: {error}. Was schon angelegt war (Ordner oder Branch), wurde "
        "zurückgenommen.",
    "git worktree add failed: {error}. Left behind: {path} (branch {branch}); it could not be noted in this run "
    "({reason}). Check it by hand.":
        "git worktree add ist gescheitert: {error}. Zurückgeblieben: {path} (Branch {branch}); das ließ sich in "
        "diesem Lauf nicht eintragen ({reason}). Prüfe es von Hand.",
    "git worktree add failed: {error}. Left behind and noted in this run: {path} (branch {branch}). Check it "
    "with `ah01 --worktree list` and remove it with `ah01 --worktree remove {name} --force`.":
        "git worktree add ist gescheitert: {error}. Zurückgeblieben und in diesem Lauf eingetragen: {path} "
        "(Branch {branch}). Prüfe es mit `ah01 --worktree list` und entferne es mit `ah01 --worktree remove "
        "{name} --force`.",
    "git already has a worktree registered at {path} (its folder may be missing). It is never taken over or "
    "removed: check it with `git worktree list` and clean it up by hand, or choose another worker name.":
        "git hat unter {path} bereits einen Worktree eingetragen (sein Ordner fehlt womöglich). Er wird nie "
        "übernommen oder entfernt: prüfe ihn mit `git worktree list` und räume ihn von Hand auf, oder wähle "
        "einen anderen Worker-Namen.",
    "the entries {names} are not records": "die Einträge {names} sind keine Datensätze",
    "the start of its worker was unclear ({error}): a worker may still work in it; check that, then remove it "
    "with --force":
        "der Start seines Workers war unklar ({error}): womöglich arbeitet noch ein Worker darin; prüfe das und "
        "entferne ihn dann mit --force",
    "its creation failed half way ({error}); check it, then remove it with --force":
        "seine Anlage ist auf halbem Weg gescheitert ({error}); prüfe ihn und entferne ihn dann mit --force",
    "Error: --worktree {verb}: {error}": "Fehler: --worktree {verb}: {error}",
    "a live worker may already work in it": "ein lebender Worker arbeitet womöglich schon darin",
    "live workers unknown": "lebende Worker unbekannt",
    "{path} exists again; git's entry was left as it is.":
        "{path} existiert wieder; der Eintrag von git bleibt unverändert.",
    "git rev-parse --git-common-dir failed: {error}": "git rev-parse --git-common-dir ist gescheitert: {error}",
    "git's entry for {path} cannot be found: {error}":
        "Der Eintrag von git für {path} ist nicht auffindbar: {error}",
    "git's entry for {path} could not be identified exactly ({count} found); it was left as it is.":
        "Der Eintrag von git für {path} ließ sich nicht eindeutig bestimmen ({count} gefunden); er bleibt "
        "unverändert.",
    "git's entry for {path} is locked (git worktree lock); it was left as it is.":
        "Der Eintrag von git für {path} ist gesperrt (git worktree lock); er bleibt unverändert.",
    "the worktree's HEAD cannot be read": "der HEAD des Worktrees ist nicht lesbar",
    "the worktree's branch cannot be read": "der Branch des Worktrees ist nicht lesbar",
    "the repository has no HEAD": "das Repository hat keinen HEAD",
    "$WORK_DIR {path} is not a folder.": "$WORK_DIR {path} ist kein Ordner.",
    "$WORK_DIR {path} cannot be created ({error}).": "$WORK_DIR {path} kann nicht angelegt werden ({error}).",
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
    "live workers unknown (Rex query failed or workers.json unreadable)":
        "lebende Worker unbekannt (Rex-Abfrage gescheitert oder workers.json unlesbar)",
    "a live worker still works in it": "ein lebender Worker arbeitet noch darin",
    "uncommitted, untracked or ignored files": "uncommittete, ungetrackte oder ignorierte Dateien",
    "merge state unknown: {reason}": "Merge-Stand unbekannt: {reason}",
    "the branch is checked out in another worktree: {path}":
        "der Branch ist in einem anderen Worktree ausgecheckt: {path}",
    "git's entry of the missing folder is locked (git worktree lock)":
        "der git-Eintrag des fehlenden Ordners ist gesperrt (git worktree lock)",
    "{count} commit(s) not in the repository's HEAD": "{count} Commit(s) nicht im HEAD des Repositorys",
    "the folder is not a worktree that git knows": "der Ordner ist kein Worktree, den git kennt",
    "no worktree of this run is noted under this name": "unter diesem Namen ist kein Worktree dieses Laufs eingetragen",
    "{path} is not a folder directly in $WORK_DIR {work} (or it leads through a symlink)":
        "{path} ist kein Ordner direkt in $WORK_DIR {work} (oder führt über einen Symlink)",
    "the path is the repository itself": "der Pfad ist das Repository selbst",
    "live workers unknown (Rex query failed or workers.json unreadable); nothing removed":
        "lebende Worker unbekannt (Rex-Abfrage gescheitert oder workers.json unlesbar); nichts entfernt",
    "a live worker still works in it ({workers}); close it first with `ah01 --close {targets}`":
        "ein lebender Worker arbeitet noch darin ({workers}); schließe ihn zuerst mit `ah01 --close {targets}`",
    "the branch {branch} is checked out in another worktree ({path}); remove or switch that one first":
        "der Branch {branch} ist in einem anderen Worktree ausgecheckt ({path}); entferne oder wechsle den "
        "zuerst",
    "merge state unknown ({reason}); check it by hand, or --force":
        "Merge-Stand unbekannt ({reason}); prüfe ihn von Hand, oder --force",
    "the folder is gone, but the branch {branch} was kept: {error}. The worktree stays noted; run `ah01 "
    "--worktree remove {name}` again once that is solved.":
        "der Ordner ist weg, aber der Branch {branch} bleibt erhalten: {error}. Der Worktree bleibt eingetragen; "
        "führe `ah01 --worktree remove {name}` erneut aus, sobald das gelöst ist.",
    "state unknown": "Zustand unbekannt",
    "the folder is not a worktree that git knows; check it by hand":
        "der Ordner ist kein Worktree, den git kennt; prüfe ihn von Hand",
    "uncommitted, untracked or ignored files (use --force to discard them)":
        "uncommittete, ungetrackte oder ignorierte Dateien (--force verwirft sie)",
    "{count} commit(s) not in the repository's HEAD (merge first, or --force)":
        "{count} Commit(s) nicht im HEAD des Repositorys (erst mergen, oder --force)",
    "dry run: nothing removed": "Dry-Run: nichts entfernt",
    "branch kept: {error}": "Branch bleibt erhalten: {error}",
    "Missing or invalid worktree: {path}": "Fehlender oder ungültiger Worktree: {path}",
    "Branch {branch!r} is missing or not checked out in this worktree.":
        "Der Branch {branch!r} fehlt oder ist in diesem Worktree nicht ausgecheckt.",
    "git rev-list failed: {error}": "git rev-list ist gescheitert: {error}",
    "git rev-parse failed: {error}": "git rev-parse ist gescheitert: {error}",
    "Worktree check requires Git 2.38 or newer (merge-tree --write-tree).":
        "Die Worktree-Prüfung benötigt Git ab 2.38 (merge-tree --write-tree).",
    "git merge-tree failed: {error}": "git merge-tree ist gescheitert: {error}",
    "{branch} -> {base}: clean {ok}, commits ahead {count}":
        "{branch} -> {base}: sauber {ok}, zusätzliche Commits {count}",
    "Uncommitted: {path}": "Nicht eingecheckt: {path}",
    "Conflict: {path}": "Konflikt: {path}",
    "Test lines modified/deleted: {path} ({detail})": "Testzeilen geändert/gelöscht: {path} ({detail})",
    "deleted": "gelöscht",
    "binary": "binär",
    "git diff failed: {error}": "git diff ist gescheitert: {error}",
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
       {prog} --worktree check <NAME> [--base REF] [--json]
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
  check <NAME>         Test merging the worker branch into HEAD (or --base REF) with Git 2.38+.
                       Exit 1 for conflicts, uncommitted changes or errors. No checkout or index changes.
                       Also lists test files whose existing lines the worker changed or deleted.
  remove <NAME...>     Removes worktree and branch. Refused while a live worker works in it, and
                       without --force also with uncommitted, untracked or ignored files or with
                       commits the repository's HEAD does not contain (also on a detached HEAD).
  prune                Removes all worktrees of the run that are safe to remove (with --force: all
                       without a live worker) and lists what was skipped and why.
  --force              Also removes dirty or unmerged worktrees and deletes their branch. Never lifts
                       the other checks: only folders directly in $WORK_DIR, never through a symlink,
                       never while a live worker of the run uses it.
  --json               Output as JSON.

AH01_DRY_RUN=1 shows what would happen and changes nothing.
""":
        """Aufruf: {prog} --worktree list [--json]
        {prog} --worktree check <NAME> [--base REF] [--json]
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
  check <NAME>         Prüft den Merge des Worker-Branches in HEAD (oder --base REF) mit Git ab 2.38.
                       Exit 1 bei Konflikten, offenen Änderungen oder Fehlern. Index und Dateien bleiben erhalten.
                       Meldet auch Testdateien, deren bestehende Zeilen der Worker geändert oder gelöscht hat.
  remove <NAME...>     Entfernt Worktree und Branch. Verweigert, solange ein lebender Worker darin
                       arbeitet, und ohne --force auch bei uncommitteten, ungetrackten oder ignorierten
                       Dateien oder bei Commits, die der HEAD des Repositorys nicht enthält (auch auf
                       einem detached HEAD).
  prune                Entfernt alle Worktrees des Laufs, die sicher entfernbar sind (mit --force: alle
                       ohne lebenden Worker), und nennt, was übersprungen wurde und warum.
  --force              Entfernt auch geänderte oder ungemergte Worktrees samt Branch. Hebt die anderen
                       Prüfungen nie auf: nur Ordner direkt in $WORK_DIR, nie über einen Symlink, nie
                       solange ein lebender Worker des Laufs ihn nutzt.
  --json               Ausgabe als JSON.

AH01_DRY_RUN=1 zeigt, was passieren würde, und ändert nichts.
""",
}
