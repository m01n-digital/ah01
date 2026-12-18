"""German texts of host_rex.py."""

MESSAGES = {
    "No active Rex session found.":
        "Keine aktive Rex-Session gefunden.",
    "Timeout after {timeout:g} s: {command}":
        "Timeout nach {timeout:g} s: {command}",
    "{program} cannot be executed: {error}":
        "{program} lässt sich nicht ausführen: {error}",
    "{command}: exit {code}":
        "{command}: Exit {code}",
    "rex {what}: empty answer":
        "rex {what}: leere Antwort",
    "rex {what}: not valid JSON ({excerpt})":
        "rex {what}: kein gültiges JSON ({excerpt})",
    "rex block call {method}: unexpected answer":
        "rex block call {method}: unerwartete Antwort",
    "rex session inspect: unexpected answer":
        "rex session inspect: unerwartete Antwort",
    "Window {window!r} does not exist in the Rex session.":
        "Das Fenster {window!r} gibt es in der Rex-Session nicht.",
    "The run names no Rex session.":
        "Der Lauf nennt keine Rex-Session.",
    "rex ls: unexpected answer":
        "rex ls: unerwartete Antwort",
    "the own conductor block is never closed":
        "der eigene Dirigenten-Block wird nie geschlossen",
    "the block carries a protected ah01 label and is never closed":
        "der Block trägt ein geschütztes ah01-Label und wird nie geschlossen",
    "No active Rex session or window id found.":
        "Keine aktive Rex-Session oder Fenster-ID gefunden.",
    "The name {name!r} is reserved by ah01 and is not available for workers.":
        "Der Name {name!r} ist für ah01 reserviert und ist für Worker gesperrt.",
    "Worker {name!r} is already running as {block}. Run `--close {name}` first or choose another name.":
        "Worker {name!r} läuft bereits als {block}. Erst `--close {name}` ausführen oder einen anderen "
        "Namen wählen.",
    "A block labelled {name!r} already exists ({block}) and is not part of this run. It was left untouched. "
    "Choose another worker name, or rename or close that block yourself.":
        "Ein Block mit dem Label {name!r} existiert bereits ({block}) und gehört nicht zu diesem Lauf. Er "
        "bleibt unangetastet. Wähle einen anderen Worker-Namen oder benenne bzw. schließe den Block selbst.",
    "Adopted the existing block with this label, no new split. Check with --read whether the start "
    "prompt arrived.":
        "Vorhandener Block mit diesem Label übernommen, kein neuer Split. Mit --read prüfen, ob der "
        "Startprompt angekommen ist.",
    "With this split the conductor would fall below 60 % width. The worker was attached to {anchor} instead.":
        "Der Dirigent fiele bei diesem Split unter 60 % Breite. Der Worker wurde stattdessen an {anchor} "
        "angehängt.",
    "rex split for worker {name!r} failed: {error}":
        "rex split für Worker {name!r} ist fehlgeschlagen: {error}",
    "rex split without a clear result ({error}). The new block was found by its label and has reported "
    "itself in this run.":
        "rex split ohne klares Ergebnis ({error}). Der neue Block wurde über sein Label gefunden und hat sich "
        "in diesem Run gemeldet.",
    "New block(s) appeared meanwhile ({blocks}), but none of them has reported itself in this run's "
    "registry. Nothing was taken over or registered. Look at them yourself (--read, or close them in "
    "Rex) before you start worker {name!r} again.":
        "Inzwischen sind neue Blöcke erschienen ({blocks}), aber keiner hat sich in der Registry dieses Runs "
        "gemeldet. Nichts wurde übernommen oder eingetragen. Sieh sie dir selbst an (--read, oder in Rex "
        "schließen), bevor du Worker {name!r} erneut startest.",
    "Worker tab for {name!r} failed: {error}":
        "Worker-Tab für {name!r} ist fehlgeschlagen: {error}",
    "rex without a clear result ({error}). The new block in the worker tab has reported itself in this run.":
        "rex ohne klares Ergebnis ({error}). Der neue Block im Worker-Tab hat sich in diesem Run gemeldet.",
    "Composer not reliably recognisable":
        "Eingabefeld nicht sicher erkennbar",
    "status record changed to working after sending (updated_at {updated_at})":
        "Statusrecord wechselte nach dem Versand auf working (updated_at {updated_at})",
    "working indicator in the terminal after sending":
        "Arbeitsanzeige im Terminal nach dem Versand",
    "new completion after sending: status record done (updated_at {updated_at})":
        "neuer Abschluss nach dem Versand: Statusrecord done (updated_at {updated_at})",
    "question after sending: status record changed to blocked (updated_at {updated_at})":
        "Rückfrage nach dem Versand: Statusrecord wechselte auf blocked (updated_at {updated_at})",
    "rex split for the successor returned no block id.":
        "rex split für den Nachfolger lieferte keine Block-ID.",
    "Error: 'ah01' must be started inside a Rex terminal (REX_SESSION / REX_BLOCK missing).":
        "Fehler: 'ah01' muss in einem Rex-Terminal gestartet werden (REX_SESSION / REX_BLOCK fehlt).",
    "Not sent: the input field of {block} already holds unsent text ({excerpt}). "
    "Read the pane first; send anyway only with force.":
        "Nicht gesendet: Im Eingabefeld von {block} steht schon ungesendeter Text ({excerpt}). "
        "Erst das Pane lesen; nur mit force trotzdem senden.",
}
