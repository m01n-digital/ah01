"""German texts of park.py (--park and --resume-all)."""

MESSAGES = {
    "Main clients in ah01 Solo: {count}. Solo agents outside ah01 are free clients.":
        "Davon Hauptclients in ah01 Solo: {count}. Solo-Agenten außerhalb von ah01 sind freie Clients.",
    "Run mode conflicts with restore data.":
        "Laufmodus und Wiederherstellungsdaten widersprechen sich.",
    "Cannot restore AH01 Solo without its run.":
        "AH01 Solo kann ohne zugehörigen Lauf nicht wiederhergestellt werden.",
    # Inventory
    "The storage {state} is locked for this process ({error}).":
        "Die Ablage {state} ist für diesen Prozess gesperrt ({error}).",
    "ah01 block without a run it can be assigned to: it will be resumed as a solo session.":
        "ah01-Block ohne zuordenbaren Lauf: Er wird als Solo-Sitzung wieder aufgenommen.",
    "Pi outside a run is never started again automatically: spawn it as a worker (--spawn NAME --kind pi).":
        "Pi außerhalb eines Laufs wird nie automatisch neu gestartet: Starte es als Worker "
        "(--spawn NAME --kind pi).",
    "rex session ls: unexpected answer": "rex session ls: unerwartete Antwort",
    "rex session inspect: unexpected answer": "rex session inspect: unerwartete Antwort",
    "The same conversation id as block {block}: on resume only one of the two opens the conversation.":
        "Dieselbe Gesprächs-ID wie Block {block}: Beim Wiederaufnehmen öffnet nur einer der beiden das Gespräch.",

    # Host guard of --park
    "Refused: {prog} --park cannot be run from an ah01 worker ({worker}). "
    "Only the user or conductor may park and stop the Rex server.":
        "Verweigert: {prog} --park darf nicht aus einem ah01-Worker ({worker}) ausgeführt werden. "
        "Nur der Nutzer oder Dirigent darf den Rex-Server parken und stoppen.",

    # Report of --park
    "conductor": "Dirigent",
    "worker {name}": "Worker {name}",
    "free client": "freier Client",
    "{prog} --park: {sessions} sessions, {windows} windows, {blocks} blocks ({conductors} conductors, "
    "{workers} workers, {solo} solo agents, {boards} boards, {shells} shells/other)":
        "{prog} --park: {sessions} Sessions, {windows} Fenster, {blocks} Blöcke ({conductors} Dirigenten, "
        "{workers} Worker, {solo} Solo-Agenten, {boards} Boards, {shells} Shells/sonstige)",
    "NO conversation id: starts fresh on resume": "KEINE Gesprächs-ID: startet beim Wiederaufnehmen frisch",
    "Note: the agent is the block's own command. Rex restarts it fresh after the restart; --resume-all "
    "replaces a still empty agy block automatically.":
        "Hinweis: Der Agent ist selbst das Kommando des Blocks. Rex startet ihn nach dem Neustart frisch; "
        "--resume-all ersetzt einen noch leeren agy-Block automatisch.",
    "Note: {note}": "Hinweis: {note}",
    "Note: ps could not be run. Model, effort and conversation ids come only from Rex, the runs and the "
    "hook state.":
        "Hinweis: ps war nicht ausführbar. Modell, Effort und Gesprächs-IDs stammen nur aus Rex, den Läufen "
        "und den Hook-Ständen.",
    "Dry run: nothing written, Rex keeps running.": "Probelauf: nichts geschrieben, Rex läuft weiter.",
    "WARNING: work data in a temporary folder, a restart deletes it:":
        "WARNUNG: Arbeitsdaten in einem temporären Ordner, ein Neustart löscht sie:",
    "{path} (entries: {count})": "{path} (Einträge: {count})",
    "Commit or move it before the restart, for example to {target}.":
        "Vor dem Neustart committen oder verschieben, zum Beispiel nach {target}.",
    "Manifest: {path} (copy: {copy})": "Manifest: {path} (Kopie: {copy})",
    "Manifest: {path}": "Manifest: {path}",
    "Attention:": "Achtung:",
    "Rex is NOT stopped:": "Rex wird NICHT gestoppt:",
    "still working: {location} ({agent})": "arbeitet noch: {location} ({agent})",
    "state unclear (query failed): {location}": "Zustand unklar (Abfrage gescheitert): {location}",
    "Wait for the turn to end and park again, or park anyway with --force.":
        "Turn abwarten und erneut parken, oder mit --force trotzdem parken.",
    "Usage: {usage}": "Aufruf: {usage}",
    "The park manifest cannot be written ({error}). Rex was not stopped.":
        "Das Park-Manifest lässt sich nicht schreiben ({error}). Rex wurde nicht gestoppt.",
    "The Rex server is being stopped now. After the restart: {prog} --resume-all":
        "Der Rex-Server wird jetzt gestoppt. Nach dem Neustart: {prog} --resume-all",
    "Rex keeps running (--no-stop). Resume: {prog} --resume-all":
        "Rex läuft weiter (--no-stop). Wiederaufnehmen: {prog} --resume-all",

    # --resume-all
    "The run {run} is missing or has no readable manifest.":
        "Der Lauf {run} fehlt oder hat kein lesbares Manifest.",
    "rex session new for {label!r} returned no session id.":
        "rex session new für {label!r} lieferte keine Session-ID.",
    "rex window new for {label!r} returned no ids.": "rex window new für {label!r} lieferte keine IDs.",
    "rex split for block {label!r} returned no id.": "rex split für Block {label!r} lieferte keine ID.",
    "The park manifest knows no session {session!r}.": "Das Park-Manifest kennt keine Session {session!r}.",
    "Session {session}: {error}": "Session {session}: {error}",
    "no anchor for the missing block": "kein Anker für den fehlenden Block",
    "No replacement block received for the solo autostart.":
        "Kein Ersatz-Block für den Solo-Autostart erhalten.",
    "Rex restarted this block itself. The parked conversation by hand: {command}":
        "Rex hat diesen Block selbst neu gestartet. Das geparkte Gespräch von Hand: {command}",
    "Another program is running in the block. Nothing was sent.":
        "Im Block läuft ein anderes Programm. Es wurde nichts gesendet.",
    "no command known": "kein Kommando bekannt",
    "Just started, the agent is still coming up.": "Eben erst gestartet, der Agent fährt noch hoch.",
    "{location}: the folder {cwd} is missing, the agent starts in the shell's current folder.":
        "{location}: Der Ordner {cwd} fehlt, der Agent startet im aktuellen Ordner der Shell.",
    "{location}: block {old} has no shell any more, the conversation continues in the new block {new}. "
    "The old block stays.":
        "{location}: Block {old} hat keine Shell mehr, das Gespräch läuft im neuen Block {new} weiter. "
        "Der alte Block bleibt stehen.",

    # Report of --resume-all
    "resumed": "wieder aufgenommen",
    "started fresh (no conversation id)": "frisch gestartet (keine Gesprächs-ID)",
    "already running, nothing sent": "läuft schon, nichts gesendet",
    "REFUSED": "VERWEIGERT",
    "skipped": "übersprungen",
    "ERROR": "FEHLER",
    "folder restored": "Ordner nachgezogen",
    "Conductor": "Dirigent",
    "Worker": "Worker",
    "Free client": "Freier Client",
    "Board": "Board",
    "Gallery": "Galerie",
    "Gallery panes: {count}": "Galerie-Panes: {count}",
    "Gallery panes restored: {count}": "Wiederhergestellte Galerie-Panes: {count}",
    "Shell": "Shell",
    "Block": "Block",
    "{prog} --resume-all{dry}: {conductors} conductors, {workers} workers, {solo} solo agents and {boards} "
    "boards resumed, {running} were already running, {skipped} skipped":
        "{prog} --resume-all{dry}: {conductors} Dirigenten, {workers} Worker, {solo} Solo-Agenten und {boards} "
        "Boards aufgenommen, {running} liefen schon, {skipped} übersprungen",
    " (dry run, nothing sent)": " (Probelauf, nichts gesendet)",
    "The park manifest {path} is locked for this process ({error}).":
        "Das Park-Manifest {path} ist für diesen Prozess gesperrt ({error}).",
    "No park manifest at {path}.": "Kein Park-Manifest unter {path}.",
    "No park manifest and Rex is unavailable. A dry run never starts Rex ({error}).":
        "Kein Park-Manifest vorhanden und Rex ist nicht erreichbar. Ein Probelauf startet Rex nie ({error}).",
    "Rex has no session {session!r}.": "Rex kennt keine Session {session!r}.",
    "No known agent for this run block.": "Für diesen Lauf-Block ist kein Agent bekannt.",
    "Source: live Rex blocks": "Quelle: aktuelle Rex-Blöcke",
    "Source: park manifest": "Quelle: Park-Manifest",
    "The park manifest is out of date. Using the current Rex blocks.":
        "Das Park-Manifest ist veraltet. Die Wiederherstellung verwendet die aktuellen Rex-Blöcke.",
    "Cannot identify the Rex server instance for a safe restart.":
        "Die Rex-Serverinstanz für die Wiederaufnahme lässt sich nicht ermitteln.",
    "Could not read the recent block starts.": "Die kürzlich gestarteten Blöcke ließen sich nicht ermitteln.",
    "Could not record the block start ({error}).": "Der Blockstart ließ sich nicht vermerken ({error}).",
    "The park manifest {path} cannot be read ({error}).": "Das Park-Manifest {path} ist nicht lesbar ({error}).",
    "{path} is not a park manifest of version {version}.":
        "{path} ist kein Park-Manifest der Version {version}.",
    "Rex is not running and a dry run never starts it ({error}). The preview lists every parked session as to "
    "be created; what Rex restores by itself at its start is not known yet.":
        "Rex läuft nicht, und ein Probelauf startet es nie ({error}). Die Vorschau führt jede geparkte Session "
        "als neu anzulegen auf; was Rex beim Start selbst wiederherstellt, ist noch nicht bekannt.",
}
