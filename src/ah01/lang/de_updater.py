"""German texts of the agent updates: updater.py (ah01 --update-agents and the update before a start)."""

MESSAGES = {
    # Before a start
    "ah01: update of {agent} skipped ({error}).": "ah01: Update von {agent} übersprungen ({error}).",
    "ah01: another update of {agent} takes too long, starting without it.":
        "ah01: Ein anderes Update von {agent} dauert zu lange, Start ohne Update.",
    "ah01: codex {installed} -> {latest} is due, but another Codex session is running "
    "(update postponed: Homebrew would remove files it still uses). Update later with: ah01 --update-agents":
        "ah01: codex {installed} -> {latest} steht an, aber eine andere Codex-Session läuft "
        "(Update verschoben: Homebrew würde Dateien entfernen, die sie noch braucht). Später aktualisieren mit: "
        "ah01 --update-agents",
    "ah01: updating {agent} ({before} -> {latest})...": "ah01: aktualisiere {agent} ({before} -> {latest}) ...",
    "ah01: checking for an update of {agent} ({before})...": "ah01: suche Update für {agent} ({before}) ...",
    "ah01: {agent} updated ({before} -> {after}).": "ah01: {agent} aktualisiert ({before} -> {after}).",
    "ah01: update of {agent} stopped after {seconds} s, starting the installed version. "
    "Next try in {minutes} minutes at the earliest.":
        "ah01: Update von {agent} nach {seconds} s abgebrochen, die installierte Version startet. "
        "Nächster Versuch frühestens in {minutes} Minuten.",
    "ah01: update of {agent} did not work ({outcome}), starting the installed version. "
    "Next try in {minutes} minutes at the earliest.":
        "ah01: Update von {agent} hat nicht geklappt ({outcome}), die installierte Version startet. "
        "Nächster Versuch frühestens in {minutes} Minuten.",
    "ah01: an update of {agent} is running right now, waiting up to {seconds} s before the start ...":
        "ah01: Gerade läuft ein Update von {agent}, der Start wartet bis zu {seconds} s ...",
    "ah01: the update of {agent} still runs after {seconds} s, starting anyway.":
        "ah01: Das Update von {agent} läuft nach {seconds} s noch, Start trotzdem.",
    # Folder, state and lock
    "The update folder {path} leads through the symlink {link}.":
        "Der Update-Ordner {path} führt über den Symlink {link}.",
    "The update folder {path} is not a real folder.": "Der Update-Ordner {path} ist kein echter Ordner.",
    "The update folder {path} belongs to another user.": "Der Update-Ordner {path} gehört einem anderen Benutzer.",
    "state.json is locked by another process.": "state.json ist von einem anderen Prozess gesperrt.",
    "{path} is a symlink.": "{path} ist ein Symlink.",
    # ah01 --update-agents
    "Unknown agent {value!r} (agy, claude, codex, pi or all).":
        "Unbekannter Agent {value!r} (agy, claude, codex, pi oder all).",
    "Usage: {usage}\n\n"
    "Updates the agent CLIs with their own update command (agy update, claude update, codex update).\n"
    "Without --agent: agy, claude and codex, as far as they are enabled and installed. Pi only with\n"
    "--agent pi.\n"
    "  --check    only shows versions, known updates, running sessions and cooldowns\n"
    "  --dry-run  only shows what would run\n"
    "  --force    ignores the retry cooldown and runs a Codex update even while Codex runs\n"
    "  --json     machine readable output\n"
    "Before a start this happens on its own with auto_update = true in [updates] of config.toml\n"
    "(ah01 --init --auto-update on).":
        "Aufruf: {usage}\n\n"
        "Aktualisiert die Agenten-CLIs mit ihrem eigenen Update-Befehl (agy update, claude update, codex update).\n"
        "Ohne --agent: agy, claude und codex, soweit aktiviert und installiert. Pi nur mit --agent pi.\n"
        "  --check    zeigt nur Versionen, bekannte Updates, laufende Sessions und Wartezeiten\n"
        "  --dry-run  zeigt nur, was laufen würde\n"
        "  --force    übergeht die Wartezeit und aktualisiert Codex auch, während Codex läuft\n"
        "  --json     maschinenlesbare Ausgabe\n"
        "Vor einem Start passiert das von selbst mit auto_update = true in [updates] der config.toml\n"
        "(ah01 --init --auto-update on).",
    "{agent}: running {command} ...": "{agent}: führe {command} aus ...",
    "AH01_DRY_RUN=1 or AH01_ISOLATED=1 is set: nothing is updated, only shown.":
        "AH01_DRY_RUN=1 oder AH01_ISOLATED=1 ist gesetzt: Es wird nichts aktualisiert, nur angezeigt.",
    "No enabled agent to update (agy, claude, codex).": "Kein aktivierter Agent zum Aktualisieren (agy, claude, codex).",
    "update available: {latest}": "Update verfügbar: {latest}",
    "no update known": "kein Update bekannt",
    "unknown until checked online": "unbekannt bis zur Online-Prüfung",
    "running: {count}": "laufend: {count}",
    "running: unknown (process list failed)": "laufend: unbekannt (Prozessliste fehlgeschlagen)",
    "cooldown until {until}": "Wartezeit bis {until}",
    "{agent}: {version}, {details}": "{agent}: {version}, {details}",
    "not enabled in config.toml": "in der config.toml nicht aktiviert",
    "not installed": "nicht installiert",
    "would run: {command}": "würde ausführen: {command}",
    "skipped, retry cooldown until {until} (--force ignores it)":
        "übersprungen, Wartezeit nach Fehlschlag bis {until} (--force übergeht sie)",
    "skipped, another Codex session is running (--force updates anyway, which can break it)":
        "übersprungen, eine andere Codex-Session läuft (--force aktualisiert trotzdem, das kann sie stören)",
    "updated {before} -> {after}": "aktualisiert {before} -> {after}",
    "updated meanwhile by another run ({after})": "inzwischen von einem anderen Aufruf aktualisiert ({after})",
    "up to date ({after})": "aktuell ({after})",
    "not updated: the update ran, but the version stayed {after} (newer: {latest}); "
    "next automatic try in {minutes} minutes at the earliest":
        "nicht aktualisiert: Das Update lief, aber die Version blieb {after} (neuer: {latest}); "
        "nächster automatischer Versuch frühestens in {minutes} Minuten",
    "no readable version after the update ({binary} --version)":
        "nach dem Update keine lesbare Version ({binary} --version)",
    "ah01: --force: updating codex although it is unknown whether a Codex session runs "
    "(the process list failed). A running session can break and then needs a restart.":
        "ah01: --force: aktualisiere codex, obwohl unklar ist, ob eine Codex-Session läuft "
        "(die Prozessliste schlug fehl). Eine laufende Session kann dabei kaputtgehen und braucht dann einen Neustart.",
    "ah01: --force: updating codex although {count} Codex process(es) run (PID {pids}). "
    "They can break and then need a restart.":
        "ah01: --force: aktualisiere codex, obwohl {count} Codex-Prozess(e) laufen (PID {pids}). "
        "Sie können dabei kaputtgehen und brauchen dann einen Neustart.",
    "update failed (exit code {code}){error}": "Update fehlgeschlagen (Exit-Code {code}){error}",
    "update stopped after the timeout": "Update nach dem Zeitlimit abgebrochen",
    "another update of this agent is still running": "ein anderes Update dieses Agenten läuft noch",
    " (forced while Codex was running: restart running Codex sessions)":
        " (erzwungen, während Codex lief: laufende Codex-Sessions neu starten)",
}
