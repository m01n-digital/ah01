"""German texts of the setup commands: cli.py, doctor.py, installer.py, config.py."""

MESSAGES = {
    "Choose a conductor prefix of 1 to 16 characters without controls or ·. "
    "The names old, alt, board and gallery are reserved.":
        "Das Dirigenten-Präfix muss 1 bis 16 Zeichen lang sein und darf weder Steuerzeichen noch · enthalten. "
        "Die Namen old, alt, board und gallery sind reserviert.",
    "  conductor prefix:        {value}": "  Dirigenten-Präfix:       {value}",
    "  agent updates:           {value}": "  Agenten-Updates:         {value}",
    "before each start (checks every {hours} h, timeout {seconds} s)":
        "vor jedem Start (Prüfung alle {hours} h, Zeitlimit {seconds} s)",
    "off, by hand with ah01 --update-agents (on: ah01 --init --auto-update on)":
        "aus, von Hand mit ah01 --update-agents (an: ah01 --init --auto-update on)",
    "--auto-update expects on or off.": "--auto-update erwartet on oder off.",
    "--asd-ste100 expects on or off.": "--asd-ste100 erwartet on oder off.",
    "  ASD-STE100 style:        {value}": "  ASD-STE100-Stil:         {value}",
    "on, short and clear answers (off: ah01 --init --asd-ste100 off)":
        "an, kurze und klare Antworten (aus: ah01 --init --asd-ste100 off)",
    "off (on: ah01 --init --asd-ste100 on)": "aus (an: ah01 --init --asd-ste100 on)",
    # cli.py
    "unchanged": "unverändert",
    "created": "angelegt",
    "updated": "aktualisiert",
    "Config {state}: {path}": "Config {state}: {path}",
    "Check the setup with: ah01 --doctor": "Einrichtung prüfen mit: ah01 --doctor",
    "Setup incomplete, not installed: {targets}. The config itself was written.":
        "Einrichtung unvollständig, nicht installiert: {targets}. Die Config selbst wurde geschrieben.",
    "Note: Codex is a strong worker and reviewer, but it is not recommended as a native conductor (in practice "
    "it only conducted well together with the Pi harness). Recommended conductors: agy or claude.":
        "Hinweis: Codex ist ein starker Worker und Reviewer, als nativer Dirigent aber nicht empfohlen (in der "
        "Praxis hat er nur im Verbund mit dem Pi-Harness gut dirigiert). Empfohlene Dirigenten: agy oder claude.",
    "Enabled but not installed on this machine: {kinds}.":
        "Aktiviert, aber auf diesem Rechner nicht installiert: {kinds}.",
    "Fewer than two usable agents: cross-model review needs two.":
        "Weniger als zwei nutzbare Agenten: Die Cross-Model-Gegenprüfung braucht zwei.",
    "Previous version kept as {path}": "Vorherige Fassung gesichert als {path}",
    "Skill:": "Skill:",
    "Hooks:": "Hooks:",
    "  language:                {value}": "  Sprache:                 {value}",
    "  enabled agents:          {value}": "  aktive Agenten:          {value}",
    "  default conductor:       {value} ({mode})": "  Standard-Dirigent:       {value} ({mode})",
    "  quota limits (%):        {value}": "  Quota-Grenzen (%):       {value}",
    "  5h session limits (%):   {value}": "  5h-Grenzen (%):          {value}",
    "  conductor models:        {value}": "  Dirigenten-Modelle:      {value}",
    "  blocked models:          {value}": "  Gesperrte Modelle:       {value}",
    "  conductor efforts:       {value}": "  Dirigenten-Denkstufen:   {value}",
    "  handover threshold:      {value}%": "  Handover-Schwelle:       {value}%",
    "--agy-window-tokens expects a whole number of at least 1000, got {value!r}.":
        "--agy-window-tokens erwartet eine ganze Zahl ab 1000, erhalten: {value!r}.",
    "  agy context window:      {value} tokens": "  agy-Kontextfenster:      {value} Tokens",
    "  worker rotation:         {value}%": "  Worker-Rotation:         {value}%",
    "  workers in window:       {value}": "  Worker im Fenster:       {value}",
    "--max-workers-in-window expects a whole number from 1 to 12, got {value!r}.":
        "--max-workers-in-window erwartet eine ganze Zahl von 1 bis 12, angegeben wurde {value!r}.",
    "  live board:              {value}": "  Live-Board:              {value}",
    "  board editor:            {value}": "  Board-Editor:            {value}",
    "  memory vault:            {value}": "  Gedächtnis-Vault:        {value}",
    "disabled for this run (--no-memory)": "für diesen Lauf deaktiviert (--no-memory)",
    "off (ah01 --init --memory-vault PATH)": "aus (ah01 --init --memory-vault PFAD)",
    "{path} (missing, create it with ah01 --memory init)": "{path} (fehlt, anlegen mit ah01 --memory init)",
    "--memory-vault expects a folder path.": "--memory-vault erwartet einen Ordnerpfad.",
    "  roles (preferred agent per kind of task, edit [roles] in config.toml):":
        "  Rollen (bevorzugter Agent je Aufgabenart, [roles] in config.toml bearbeiten):",
    "$VISUAL or $EDITOR, otherwise the system default": "$VISUAL oder $EDITOR, sonst das Standardprogramm des Systems",
    "own viewer: {command}": "eigener Viewer: {command}",
    "built in, opens when a conductor starts": "eingebaut, öffnet sich beim Start eines Dirigenten",
    "built in, opened by hand (ah01 --board --open-pane)":
        "eingebaut, von Hand zu öffnen (ah01 --board --open-pane)",
    "Config file: {path}": "Config-Datei: {path}",
    "No config file at {path}, defaults in use. Create one with `ah01 --init`.":
        "Keine Config-Datei unter {path}, es gelten die Standardwerte. Anlegen mit `ah01 --init`.",
    "Warning: {text}": "Warnung: {text}",
    "{name} expects a whole percentage, not {value!r}.": "{name} erwartet einen ganzen Prozentwert, nicht {value!r}.",
    "{option} expects AGENT=PERCENT or AGENT=none, not {value!r}.":
        "{option} erwartet AGENT=PROZENT oder AGENT=none, nicht {value!r}.",
    "Unknown language {value!r} (en or de).": "Unbekannte Sprache {value!r} (en oder de).",
    "Unknown option {arg}. Usage: {usage}": "Unbekannte Option {arg}. Aufruf: {usage}",
    "--lang expects en or de.": "--lang erwartet en oder de.",
    "Option {name} expects a value.": "Option {name} erwartet einen Wert.",

    # doctor.py
    "ah01 {version} doctor": "ah01 {version} Diagnose",
    "Python {version} ({path})": "Python {version} ({path})",
    "State directory: {path}": "Ablage: {path}",
    "Result: {count} check(s) failed.": "Ergebnis: {count} Prüfung(en) fehlgeschlagen.",
    "ah01 needs Python 3.10 or newer.": "ah01 braucht Python 3.10 oder neuer.",
    "rex found: {path}": "rex gefunden: {path}",
    "rex is not on PATH.": "rex liegt nicht im PATH.",
    "Install Rex and make sure `rex` is on PATH. ah01 only runs inside a Rex terminal.":
        "Rex installieren und dafür sorgen, dass `rex` im PATH liegt. ah01 läuft nur in einem Rex-Terminal.",
    "Running inside a Rex session.": "Läuft in einer Rex-Session.",
    "Not inside a Rex session (start ah01 from a Rex terminal to conduct).":
        "Nicht in einer Rex-Session (zum Dirigieren ah01 aus einem Rex-Terminal starten).",
    "The Rex variables of this terminal are set, but the running Rex server does not know its block.":
        "Die Rex-Variablen dieses Terminals sind gesetzt, aber der laufende Rex-Server kennt seinen Block nicht.",
    "The Rex variables of this terminal are set, but no running Rex server confirmed them (not verified).":
        "Die Rex-Variablen dieses Terminals sind gesetzt, aber kein laufender Rex-Server hat sie bestätigt "
        "(nicht verifiziert).",
    "Start ah01 from a pane of the running Rex terminal to conduct.":
        "Zum Dirigieren ah01 aus einem Pane des laufenden Rex-Terminals starten.",
    "No enabled agent CLI is installed.": "Keine CLI eines aktiven Agenten ist installiert.",
    "Install at least one of claude, codex, agy. Two are needed for cross-model review.":
        "Mindestens eine der CLIs claude, codex, agy installieren. Für die Cross-Model-Gegenprüfung braucht es zwei.",
    "Default conductor: codex.": "Standard-Dirigent: codex.",
    "Codex is a strong worker and reviewer but not recommended as a native conductor. Recommended conductors: "
    "agy or claude.":
        "Codex ist ein starker Worker und Reviewer, als nativer Dirigent aber nicht empfohlen. Empfohlene "
        "Dirigenten: agy oder claude.",
    "Default conductor: {kind} ({mode}).": "Standard-Dirigent: {kind} ({mode}).",
    "Config {path}: {count} problem(s).": "Config {path}: {count} Problem(e).",
    "The state directory cannot be written to.": "Die Ablage ist nicht beschreibbar.",
    "Result: usable, with {count} warning(s).": "Ergebnis: nutzbar, mit {count} Warnung(en).",
    "Result: everything is in place.": "Ergebnis: alles ist eingerichtet.",
    "Usage: ah01 --doctor [--json]": "Aufruf: ah01 --doctor [--json]",
    "{kind} found: {path}": "{kind} gefunden: {path}",
    "Only one agent is usable ({kind}). Cross-model review needs two.":
        "Nur ein Agent ist nutzbar ({kind}). Die Cross-Model-Gegenprüfung braucht zwei.",
    "ah01 is built for at least two of the three agents.": "ah01 ist für mindestens zwei der drei Agenten gebaut.",
    "Usable agents: {kinds}": "Nutzbare Agenten: {kinds}",
    "The conductor's CLI is not installed.": "Die CLI des Dirigenten ist nicht installiert.",
    "Config: {path}": "Config: {path}",
    "No config file, defaults in use ({path}).": "Keine Config-Datei, es gelten die Standardwerte ({path}).",
    "Create one with `ah01 --init`.": "Anlegen mit `ah01 --init`.",
    "Skill for {kind}: {path}": "Skill für {kind}: {path}",
    "Hook for {kind}: registered in {path}": "Hook für {kind}: eingetragen in {path}",
    "Hook for {kind}: not registered.": "Hook für {kind}: nicht eingetragen.",
    "Without the hook {kind} still gets its role card from the launcher at its start, but no context warnings "
    "and no handover instruction. Register it with `ah01 --install-hooks --target {kind}`.":
        "Ohne den Hook bekommt {kind} seine Rollenkarte beim Start trotzdem vom Launcher, aber keine "
        "Kontext-Warnungen und keine Handover-Anweisung. Eintragen mit `ah01 --install-hooks --target {kind}`.",
    "{title}: autonomous permissions (YOLO) are enabled ({path}).":
        "{title}: Der autonome Modus (YOLO) ist eingeschaltet ({path}).",
    "{title}: autonomous permissions (YOLO) are not enabled.":
        "{title}: Der autonome Modus (YOLO) ist nicht eingeschaltet.",
    "Parallel workers can stall on approval prompts. Missing in {path}: {missing}. With these settings the client "
    "runs commands and changes files without asking: set them only if you want that, and keep a backup of the file.":
        "Parallele Worker können an Bestätigungsdialogen hängenbleiben. In {path} fehlt: {missing}. Mit diesen "
        "Einstellungen führt der Client Befehle aus und ändert Dateien, ohne zu fragen: nur eintragen, wenn du das "
        "willst, und vorher die Datei sichern.",
    "Recommended guards under permissions.deny: {rules}.":
        "Empfohlene Schutzsperren unter permissions.deny: {rules}.",
    "Claude Code's status line does not run through `ah01 --statusline`.":
        "Die Statuszeile von Claude Code läuft nicht über `ah01 --statusline`.",
    "The context level of Claude sessions stays unknown. `ah01 --install-hooks --target claude` sets it; add "
    "--wrap-statusline to keep an existing status line.":
        "Der Kontext-Stand von Claude-Sitzungen bleibt unbekannt. `ah01 --install-hooks --target claude` richtet "
        "sie ein; mit --wrap-statusline bleibt eine vorhandene Statuszeile erhalten.",
    "Codex's config.toml does not say `hooks = true` under [features].":
        "In der config.toml von Codex steht kein `hooks = true` unter [features].",
    "Codex only runs hooks when that feature is switched on.":
        "Codex führt Hooks nur aus, wenn diese Funktion eingeschaltet ist.",
    "{kind} found ({path}) but not in enabled_agents.": "{kind} gefunden ({path}), aber nicht in enabled_agents.",
    "Skill for {kind} at {path} differs from the packaged handbook.":
        "Der Skill für {kind} unter {path} weicht vom mitgelieferten Handbuch ab.",
    "Update it with `ah01 --install-skill --target {kind}` if it is ah01's own copy.":
        "Mit `ah01 --install-skill --target {kind}` aktualisieren, falls es die eigene Kopie von ah01 ist.",
    "Skill for {kind}: not installed.": "Skill für {kind}: nicht installiert.",
    "Optional: `ah01 --install-skill --target {kind}`. The cards point to the handbook inside the package "
    "either way.":
        "Optional: `ah01 --install-skill --target {kind}`. Die Karten verweisen so oder so auf das Handbuch im "
        "Paket.",
    "{kind} is enabled but its CLI was not found.": "{kind} ist aktiviert, aber seine CLI wurde nicht gefunden.",
    "Install the {title} CLI or remove {kind} from enabled_agents (ah01 --init --agents ...).":
        "Die CLI von {title} installieren oder {kind} aus enabled_agents entfernen (ah01 --init --agents ...).",
    "{kind} not installed, not enabled.": "{kind} nicht installiert, nicht aktiviert.",

    # installer.py
    "{path} is a symlink to {target}. Left untouched (use --force to write through it).":
        "{path} ist ein Symlink auf {target}. Nicht angefasst (mit --force wird hindurchgeschrieben).",
    "{path} exists and is not a directory.": "{path} existiert und ist kein Ordner.",
    "The existing status line now runs through `ah01 --statusline --pass-to`.":
        "Die vorhandene Statuszeile läuft jetzt über `ah01 --statusline --pass-to`.",
    "Unknown target {names} (allowed: claude, codex, agy, all).":
        "Unbekanntes Ziel {names} (erlaubt: claude, codex, agy, all).",
    "The packaged file {path} is missing.": "Die mitgelieferte Datei {path} fehlt.",
    "{path} exists and is not a regular file. Left untouched.":
        "{path} existiert und ist keine normale Datei. Nicht angefasst.",
    "{path} exists and cannot be read ({error}). Left untouched.":
        "{path} existiert und ist nicht lesbar ({error}). Nicht angefasst.",
    "The config file was not written: {error}": "Die Config-Datei wurde nicht geschrieben: {error}",
    "{path} cannot be kept as {backup} ({error}). Left untouched.":
        "{path} lässt sich nicht als {backup} sichern ({error}). Nicht angefasst.",
    "The installation could not be noted in {path} ({error}). To remove this skill later, name the agent: "
    "ah01 --uninstall-skill --target {kind}":
        "Die Installation ließ sich nicht in {path} vermerken ({error}). Um diesen Skill später zu entfernen, "
        "nenne den Agenten: ah01 --uninstall-skill --target {kind}",
    "{path} is a symlink to {target}. Left untouched: that skill is maintained elsewhere.":
        "{path} ist ein Symlink auf {target}. Nicht angefasst: Dieser Skill wird an anderer Stelle gepflegt.",
    "Kept, because it is not the packaged handbook: {names}":
        "Behalten, weil es nicht das mitgelieferte Handbuch ist: {names}",
    "No skill installation is noted in {path}: nothing was removed. If a handbook that ah01 installed is still "
    "there, name the agent: ah01 --uninstall-skill --target claude|codex|agy":
        "In {path} ist keine Skill-Installation vermerkt: Es wurde nichts entfernt. Liegt noch ein Handbuch, "
        "das ah01 installiert hat, nenne den Agenten: ah01 --uninstall-skill --target claude|codex|agy",
    "The existing backup {path} was readable by others. It is now readable by you only "
    "(mode 0600), its content is unchanged.":
        "Die vorhandene Sicherung {path} war für andere lesbar. Sie ist jetzt nur noch für dich lesbar "
        "(Modus 0600), ihr Inhalt ist unverändert.",
    "{path} could not be parsed ({error}). Left untouched.":
        "{path} ließ sich nicht lesen ({error}). Nicht angefasst.",
    "Claude Code already has a status line. It was left as it is, so the context level of Claude sessions stays "
    "unknown. To keep your status line and measure the context, run "
    "`ah01 --install-hooks --target claude --wrap-statusline`.":
        "Claude Code hat schon eine Statuszeile. Sie bleibt, wie sie ist, deshalb bleibt der Kontext-Stand von "
        "Claude-Sitzungen unbekannt. Um die Statuszeile zu behalten und den Kontext zu messen: "
        "`ah01 --install-hooks --target claude --wrap-statusline`.",
    "Codex runs hooks only when its config.toml has `hooks = true` under [features]. Codex also asks once to "
    "trust a new hook.":
        "Codex führt Hooks nur aus, wenn in seiner config.toml `hooks = true` unter [features] steht. Außerdem "
        "fragt Codex einmal, ob dem neuen Hook vertraut werden soll.",

    # config.py
    "The handover threshold must be between 1 and 99 percent.":
        "Die Handover-Schwelle muss zwischen 1 und 99 Prozent liegen.",
    "The worker rotation threshold must be between 1 and 99 percent.":
        "Die Schwelle der Worker-Rotation muss zwischen 1 und 99 Prozent liegen.",
    "Unknown agent(s) {names} (allowed: agy, claude, codex, pi).":
        "Unbekannte(r) Agent(en) {names} (erlaubt: agy, claude, codex, pi).",
    "Pi only works as a worker: enable at least one agent that can conduct as well (agy, claude, codex).":
        "Pi arbeitet nur als Worker: Aktiviere zusätzlich mindestens einen Agenten, der dirigieren kann "
        "(agy, claude, codex).",
    "{value!r} only works as a worker and cannot conduct (auto, agy, claude, codex).":
        "{value!r} arbeitet nur als Worker und kann nicht dirigieren (auto, agy, claude, codex).",
    "Unknown conductor {value!r} (auto, agy, claude, codex).":
        "Unbekannter Dirigent {value!r} (auto, agy, claude, codex).",
    "The conductor {value!r} is not among the enabled agents ({names}).":
        "Der Dirigent {value!r} gehört nicht zu den aktiven Agenten ({names}).",
    "Unknown agent {value!r} in a quota limit.": "Unbekannter Agent {value!r} in einer Quota-Grenze.",
    "The quota limit for {kind} must be between 1 and 100, or none.":
        "Die Quota-Grenze für {kind} muss zwischen 1 und 100 liegen oder none sein.",
    "Unknown agent {value!r} in a session limit.": "Unbekannter Agent {value!r} in einer 5h-Grenze.",
    "The session limit for {kind} must be between 1 and 100, or none.":
        "Die 5h-Grenze für {kind} muss zwischen 1 und 100 liegen oder none sein.",
    # Pi (cli.py, doctor.py, installer.py, pi_agent.py)
    "No agent that can conduct is enabled (only workers: {kinds}).":
        "Kein Agent aktiviert, der dirigieren kann (nur Worker: {kinds}).",
    "Enable at least one of agy, claude, codex in enabled_agents (ah01 --init --agents ...).":
        "Aktiviere mindestens einen von agy, claude, codex in enabled_agents (ah01 --init --agents ...).",
    "No enabled agent that can conduct is installed (usable: {kinds}).":
        "Kein aktivierter Agent, der dirigieren kann, ist installiert (nutzbar: {kinds}).",
    "Install the CLI of an enabled conductor (agy, claude, codex) or enable an installed one.":
        "Installiere die CLI eines aktivierten Dirigenten (agy, claude, codex) oder aktiviere einen installierten.",
    "  pi worker:               model {model}, effort {effort}, offline {offline}, "
    "max parallel {parallel}, extra args {extra}":
        "  Pi-Worker:               Modell {model}, Effort {effort}, offline {offline}, "
        "max. parallel {parallel}, weitere Optionen {extra}",
    "none (--model provider/model at the spawn)": "keins (--model provider/modell beim Spawn)",
    "Pi: no models.json at {path}.": "Pi: keine models.json unter {path}.",
    "Only Pi's built-in providers are known. Name models as provider/model.":
        "Bekannt sind nur Pis eingebaute Anbieter. Modelle als provider/modell angeben.",
    "Pi: {path} cannot be read as a model list.": "Pi: {path} lässt sich nicht als Modell-Liste lesen.",
    "Check the file. Name models as provider/model until it can be read.":
        "Datei prüfen. Bis sie lesbar ist, Modelle als provider/modell angeben.",
    "Pi: {count} model(s) in {path}.": "Pi: {count} Modell(e) in {path}.",
    "Pi: no default model ([pi] default_model).": "Pi: kein Standardmodell ([pi] default_model).",
    "Name the model at the spawn: --kind pi --model provider/model.":
        "Das Modell beim Spawn angeben: --kind pi --model provider/modell.",
    "Pi workers without --model do not start until [pi] default_model is fixed.":
        "Pi-Worker ohne --model starten erst, wenn [pi] default_model korrigiert ist.",
    "Pi default model: {model} ({window} tokens context).": "Pi-Standardmodell: {model} ({window} Token Kontext).",
    "Pi default model: {model}.": "Pi-Standardmodell: {model}.",
    "models.json states no context window for it: the context level of its workers stays unknown.":
        "models.json nennt dafür kein Kontextfenster: Der Kontextstand seiner Worker bleibt unbekannt.",
    "{kind} has no skill and no hook: ah01 gives it its role card at the start (skill and hooks: {allowed}).":
        "{kind} hat weder Skill noch Hook: ah01 gibt ihm seine Rollenkarte beim Start (Skill und Hooks: "
        "{allowed}).",
    "{model!r} is no Pi model name. Name it as provider/model, e.g. ollama/qwen3:32b.":
        "{model!r} ist kein Pi-Modellname. Gib es als provider/modell an, z. B. ollama/qwen3:32b.",
    "The Pi model {model!r} is in several providers of {path} ({providers}). Name it as provider/model.":
        "Das Pi-Modell {model!r} steht bei mehreren Anbietern in {path} ({providers}). Gib es als "
        "provider/modell an.",
    "The Pi model {model!r} names no provider and is not in {path}. Name it as provider/model, e.g. "
    "ollama/{model}.":
        "Das Pi-Modell {model!r} nennt keinen Anbieter und steht nicht in {path}. Gib es als provider/modell "
        "an, z. B. ollama/{model}.",
}
