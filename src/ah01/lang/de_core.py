"""German texts of core.py. Keys are the English source strings, see ah01.i18n."""

MESSAGES = {
    "Error: the model {model} is blocked for {agent}: [blocked_models] in {path} lists {entry}. "
    "Choose another one with --model (usable models: `ah01 --models`).":
        "Fehler: Das Modell {model} ist für {agent} gesperrt: [blocked_models] in {path} nennt {entry}. "
        "Wähle mit --model ein anderes (nutzbare Modelle: `ah01 --models`).",
    "--body-file cannot be read: {error}":
        "--body-file ist nicht lesbar: {error}",
    "--body-file is larger than {limit} bytes.":
        "--body-file ist größer als {limit} Bytes.",
    "--since expects a sequence number.":
        "--since erwartet eine Ereignisnummer.",
    "--timeout {value} must be between 0 and 3600 seconds.":
        "--timeout {value} muss zwischen 0 und 3600 Sekunden liegen.",
    "--to expects conductor or user.":
        "--to erwartet conductor oder user.",
    "--verdict needs --status approved or --status revision.":
        "--verdict braucht --status approved oder --status revision.",
    "A revision verdict needs at least one --finding.":
        "Ein Nachbesserungs-Urteil braucht mindestens ein --finding.",
    "A worker cannot judge its own work.":
        "Ein Worker kann seine eigene Arbeit nicht beurteilen.",
    "Answer not recorded: {error}":
        "Antwort nicht festgehalten: {error}",
    "Answer to {id} recorded for {name}.":
        "Antwort auf {id} für {name} festgehalten.",
    "Approved: {builder}.":
        "Abgenommen: {builder}.",
    "Confirmation not recorded: {error}":
        "Bestätigung nicht festgehalten: {error}",
    "Confirmed: {ref}.":
        "Bestätigt: {ref}.",
    "Correction not recorded: {error}":
        "Korrektur nicht festgehalten: {error}",
    "Correction {id} delivered to {name}.":
        "Korrektur {id} an {name} zugestellt.",
    "Correction {id} for {name} recorded only, not delivered.":
        "Korrektur {id} für {name} nur protokolliert, nicht zugestellt.",
    "Delivers directly to the running worker named first, to --targets or, with the text as one quoted "
    "argument, to all running workers. Use --no-deliver to record only.":
        "Stellt direkt an den zuerst genannten laufenden Worker, an --targets oder, mit dem Text als einem Argument "
        "in Anführungszeichen, an alle laufenden Worker zu. Mit --no-deliver wird die Korrektur nur protokolliert.",
    'The text for {name} is missing, nothing was recorded or sent. Usage: {prog} --correction {name} "TEXT"':
        'Der Text für {name} fehlt, es wurde nichts protokolliert oder zugestellt. '
        'Aufruf: {prog} --correction {name} "TEXT"',
    "{name} is not a running worker, nothing was recorded or sent. Running workers: {names}. "
    "To reach all of them, put the whole text in quotes as one argument.":
        "{name} ist kein laufender Worker, es wurde nichts protokolliert oder zugestellt. Laufende Worker: {names}. "
        "Soll der Text an alle gehen, setze ihn als ein einziges Argument in Anführungszeichen.",
    "Use either --deliver or --no-deliver, not both.":
        "Verwende entweder --deliver oder --no-deliver. Beides zusammen ist nicht möglich.",
    "Dry run: would record and try to deliver to {names}.":
        "Trockenlauf: Die Korrektur würde protokolliert und die Zustellung an {names} versucht.",
    "Dry run: would record only for {names}, without delivery.":
        "Trockenlauf: Die Korrektur für {names} würde nur protokolliert, nicht zugestellt.",
    "Confirm pending corrections with --ack before done, approved or revision. You can still report question or split.":
        "Bestätige offene Korrekturen vor done, approved oder revision mit --ack. Frage (question) und "
        "Aufteilung (split) bleiben möglich.",
    "Pending corrections for {name}. Review and apply each one, confirm it with the command shown, then retry --report.\n{details}":
        "Offene Korrekturen für {name}. Prüfe jede Korrektur, arbeite sie ein und bestätige sie mit dem "
        "angegebenen Befehl. Sende erst danach erneut --report.\n{details}",
    "Dry run: nothing recorded.":
        "Trockenlauf: nichts festgehalten.",
    "Dry run: the question would be recorded.":
        "Trockenlauf: Die Frage würde festgehalten.",
    "Dry run: {file} would be written ({line}).":
        "Trockenlauf: {file} würde geschrieben ({line}).",
    "Dry run: the check gate would first run {cmd}.":
        "Trockenlauf: Das Prüf-Gate würde zuerst {cmd} ausführen.",
    "Check gate: when the head of the bound task file has a line CHECK_CMD: <command> (German PRÜFBEFEHL:), "
    "--status done first runs that command in the current directory (at most {seconds} s). Only exit 0 writes "
    "the report, with the command under checks; after {max_attempts} failed attempts report the blocker with "
    "--ask or --status question.":
        "Prüf-Gate: Steht im Kopf der gebundenen Aufgabendatei eine Zeile PRÜFBEFEHL: <befehl> (englisch "
        "CHECK_CMD:), führt --status done diesen Befehl zuerst im aktuellen Ordner aus (höchstens {seconds} s). "
        "Nur Exit 0 schreibt den Bericht, mit dem Befehl unter checks; nach {max_attempts} Fehlversuchen meldest "
        "du die Blockade mit --ask oder --status question.",
    "timeout after {seconds} s":
        "Zeitgrenze nach {seconds} s",
    "Check gate failed (attempt {attempt}/{max_attempts}, exit {code}): {cmd}. Nothing was written.":
        "Prüf-Gate fehlgeschlagen (Versuch {attempt}/{max_attempts}, Exit {code}): {cmd}. Nichts wurde "
        "geschrieben.",
    "Fix the error and call {prog} --report again.":
        "Behebe den Fehler und rufe {prog} --report erneut auf.",
    "Stop the loop: the check failed {max_attempts} times. Report the blocker with {prog} --ask or {prog} "
    "--report --status question.":
        "Beende die Schleife: Der Prüfbefehl ist {max_attempts}-mal fehlgeschlagen. Melde die Blockade mit "
        "{prog} --ask oder {prog} --report --status question.",
    "The task or its check command changed while the check gate ran ({task}). Nothing was written: read the "
    "task again and report anew.":
        "Die Aufgabe oder ihr Prüfbefehl hat sich während des Prüf-Gates geändert ({task}). Nichts wurde "
        "geschrieben: Lies die Aufgabe neu und berichte erneut.",
    "check gate passed":
        "Prüf-Gate bestanden",
    "Invalid worker name(s): {names}":
        "Ungültige Worker-Namen: {names}",
    "Journal up to #{seq}.":
        "Journal bis #{seq}.",
    "Latest events: {count} of {total}":
        "Letzte Ereignisse: {count} von {total}",
    "Name a worker with --name NAME (letters, digits, . _ -); outside a worker AH01_WORKER is not set.":
        "Nenne einen Worker mit --name NAME (Buchstaben, Ziffern, . _ -); außerhalb eines Workers ist AH01_WORKER nicht gesetzt.",
    "No worker to correct: name them with --targets.":
        "Kein Worker zum Korrigieren: Nenne sie mit --targets.",
    "Nothing to confirm: no open task version or correction for {name}.":
        "Nichts zu bestätigen: Für {name} ist keine Auftragsfassung und keine Korrektur offen.",
    "Open confirmations: {count}":
        "Offene Bestätigungen: {count}",
    "Open questions: {count}":
        "Offene Fragen: {count}",
    "Possible secret ({kind}) in the report. Remove it and refer to where it is kept.":
        "Mögliches Geheimnis ({kind}) im Bericht. Entferne es und verweise auf den Ort, an dem es liegt.",
    "Question not recorded: {error}":
        "Frage nicht festgehalten: {error}",
    "Question {id} from {name}: {question}":
        "Frage {id} von {name}: {question}",
    "Question {id} is already answered.":
        "Frage {id} ist bereits beantwortet.",
    "Question {id} is recorded and still open.":
        "Frage {id} ist festgehalten und noch offen.",
    "Refused: {action} is locked for an ah01 worker ({worker}). Only the conductor may do this. Report with --report, ask with --ask.":
        "Abgelehnt: {action} ist für einen ah01-Worker ({worker}) gesperrt. Das darf nur der Dirigent. Berichte mit --report, frage mit --ask.",
    "Refused: an ah01 worker ({worker}) acts only in its own name, not as {name}.":
        "Abgelehnt: Ein ah01-Worker ({worker}) handelt nur im eigenen Namen, nicht als {name}.",
    "Refused: an ah01 worker ({worker}) works only in its own run ({own}), not in {bus}. Nothing was written.":
        "Abgelehnt: Ein ah01-Worker ({worker}) arbeitet nur im eigenen Lauf ({own}), nicht in {bus}. Nichts wurde geschrieben.",
    "Unknown --profile {profile!r} ({profiles} or empty). Nothing was written.":
        "Unbekanntes --profile {profile!r} ({profiles} oder leer). Nichts wurde geschrieben.",
    "Invalid --task {value!r} (expected NAME@REV). Nothing was written.":
        "Ungültiges --task {value!r} (erwartet NAME@FASSUNG). Nichts wurde geschrieben.",
    "--task {value} does not match the bound task {bound}. Nothing was written.":
        "--task {value} passt nicht zum gebundenen Auftrag {bound}. Nichts wurde geschrieben.",
    "Refused: {name} has no reviewer role in its task. Only a reviewer gives a verdict; report with --report.":
        "Abgelehnt: {name} hat in seinem Auftrag keine Reviewer-Rolle. Ein Urteil gibt nur ein Reviewer; berichte mit --report.",
    "Report not written, result-{name}.md stays as it is: {errors}":
        "Bericht nicht geschrieben, result-{name}.md bleibt unverändert: {errors}",
    "Report not written: {error}":
        "Bericht nicht geschrieben: {error}",
    "A worker runs on another model than its start asked for (actual_model, expected_model): never "
    "accept its result silently; repeat a review or a demanding task on the requested model with a "
    "new worker (`{prog} --spawn <name> --model <model>`) or tell the user; then restart "
    "`{prog} --watch`.":
        "Ein Worker läuft auf einem anderen Modell als beim Start angefordert (actual_model, expected_model): "
        "sein Ergebnis nie still abnehmen; ein Review oder eine anspruchsvolle Aufgabe mit einem neuen Worker "
        "auf dem angeforderten Modell wiederholen (`{prog} --spawn <name> --model <model>`) oder dem Nutzer "
        "sagen; danach `{prog} --watch` neu starten.",
    "Model mismatch: {actual} instead of {expected}":
        "Modell-Abweichung: {actual} statt {expected}",
    "Report of {name}: {status}":
        "Bericht von {name}: {status}",
    "Report written: {file} ({line}).":
        "Bericht geschrieben: {file} ({line}).",
    "Revision needed for {builder}: {count} finding(s).":
        "Nachbesserung nötig für {builder}: {count} Befund(e).",
    "The report is larger than {limit} bytes.":
        "Der Bericht ist größer als {limit} Bytes.",
    "The run journal cannot be read: {error}":
        "Das Lauf-Journal ist nicht lesbar: {error}",
    "The run {bus} is archived: nothing is written there any more.":
        "Der Lauf {bus} ist archiviert: Dort wird nichts mehr geschrieben.",
    "There is no open question {id} in this run (see {prog} --events --open).":
        "In diesem Lauf gibt es keine offene Frage {id} (siehe {prog} --events --open).",
    "There is no run here (no --bus, no BUS_DIR, no binding of this window).":
        "Hier gibt es keinen Lauf (kein --bus, kein BUS_DIR, keine Bindung dieses Fensters).",
    "Unknown --status {status!r} (done, approved, revision, split or question).":
        "Unbekannter --status {status!r} (done, approved, revision, split oder question).",
    "Unknown option {option}. {usage}":
        "Unbekannte Option {option}. {usage}",
    "Usage: {prog} --ack [<TASK@REV|C-ID>] [--name NAME] [--note TEXT] [--json]":
        "Aufruf: {prog} --ack [<AUFTRAG@REV|C-ID>] [--name NAME] [--note TEXT] [--json]",
    "Usage: {prog} --answer <QID> <TEXT...> [--json]":
        "Aufruf: {prog} --answer <QID> <TEXT...> [--json]",
    "Usage: {prog} --ask \"QUESTION\" [--option TEXT ...] [--to conductor|user] [--name NAME] [--timeout SECONDS] [--no-wait] [--json]":
        "Aufruf: {prog} --ask \"FRAGE\" [--option TEXT ...] [--to conductor|user] [--name NAME] [--timeout SEKUNDEN] [--no-wait] [--json]",
    "Usage: {prog} --correction [NAME] \"TEXT\" [--targets NAME,...] [--no-deliver] [--dry-run] [--json]":
        "Aufruf: {prog} --correction [NAME] \"TEXT\" [--targets NAME,...] [--no-deliver] [--dry-run] [--json]",
    "Usage: {prog} --events [--since SEQ] [--open] [--json]":
        "Aufruf: {prog} --events [--since SEQ] [--open] [--json]",
    "Usage: {prog} --report [--status done|approved|revision|split|question] [--name NAME] [--task ID@REV] [--summary TEXT] [--file PATH ...] [--check CMD::EXIT::NOTE ...] [--gap TEXT ...] [--assumption TEXT ...] [--question TEXT ...] [--body TEXT | --body-file PATH | --stdin] [--profile P] [--dry-run] [--json]":
        "Aufruf: {prog} --report [--status done|approved|revision|split|question] [--name NAME] [--task ID@REV] [--summary TEXT] [--file PFAD ...] [--check BEFEHL::EXIT::NOTIZ ...] [--gap TEXT ...] [--assumption TEXT ...] [--question TEXT ...] [--body TEXT | --body-file PFAD | --stdin] [--profile P] [--dry-run] [--json]",
    "Usage: {prog} --verdict <BUILDER> --status approved|revision [--finding TEXT ...] [--name NAME] [--summary TEXT] [--file PATH ...] [--check CMD::EXIT::NOTE ...] [--gap TEXT ...] [--body TEXT | --body-file PATH | --stdin] [--deliver] [--json]":
        "Aufruf: {prog} --verdict <BUILDER> --status approved|revision [--finding TEXT ...] [--name NAME] [--summary TEXT] [--file PFAD ...] [--check BEFEHL::EXIT::NOTIZ ...] [--gap TEXT ...] [--body TEXT | --body-file PFAD | --stdin] [--deliver] [--json]",
    "Use only one of --body, --body-file and --stdin.":
        "Nutze nur eines von --body, --body-file und --stdin.",
    "Verdict {id} of {name} on {target}: {status}":
        "Urteil {id} von {name} zu {target}: {status}",
    "Verdict {id} on {builder}: {status}.":
        "Urteil {id} zu {builder}: {status}.",
    "Warning: journal event {kind} not written: {error}":
        "Warnung: Journal-Ereignis {kind} nicht geschrieben: {error}",
    "Warning: the task binding of {name} could not be noted in workers.json: {error}":
        "Warnung: Die Auftragsbindung von {name} konnte nicht in workers.json vermerkt werden: {error}",
    "Warning: {file} not written: {error}":
        "Warnung: {file} nicht geschrieben: {error}",
    "open questions":
        "offene Fragen",
    "review round {round}: only round 1 is delivered directly":
        "Review-Runde {round}: Direkt zugestellt wird nur Runde 1",
    "{file} already exists":
        "{file} existiert bereits",
    "{file} written, but the journal event failed: {error}":
        "{file} geschrieben, aber das Journal-Ereignis ist fehlgeschlagen: {error}",
    "{prog} --ask: question {id} is open. The conductor answers with `{prog} --answer {id} <text>`; look again with `{prog} --events --open`. Do not guess meanwhile.":
        "{prog} --ask: Frage {id} ist offen. Der Dirigent antwortet mit `{prog} --answer {id} <Text>`; erneut nachsehen mit `{prog} --events --open`. Bis dahin nicht raten.",
    "{prog} --correction: {id} recorded in the journal but not delivered to {name} ({reason}). Deliver it once the pane is free.":
        "{prog} --correction: {id} für {name} steht im Journal, wurde aber nicht zugestellt ({reason}). "
        "Zustellen, sobald das Pane frei ist.",
    "{prog} --prompt: not sent, the input field of {target} already holds unsent text. Read it with `{prog} --read {target}` and wait until it is sent or empty; send anyway only with --force.":
        "{prog} --prompt: nicht gesendet, im Eingabefeld von {target} steht bereits ungesendeter Text. Lies ihn mit `{prog} --read {target}` und warte, bis er gesendet oder leer ist; trotzdem senden nur mit --force.",
    "{prog} --verdict: not delivered to {builder} ({reason}). The conductor decides the next step.":
        "{prog} --verdict: nicht an {builder} zugestellt ({reason}). Den nächsten Schritt entscheidet der Dirigent.",
    "{ref} is not open for {name} (see {prog} --events --open).":
        "{ref} ist für {name} nicht offen (siehe {prog} --events --open).",
    "▶ Correction {id}: {text}\nConfirm with `{launcher} --ack {id}`.":
        "▶ Korrektur {id}: {text}\nBestätige mit `{launcher} --ack {id}`.",
    "Error: the handover belongs to a different run.":
        "Fehler: Die Übergabe gehört zu einem anderen Lauf.",
    "Error: --solo cannot be used as an option value.":
        "Fehler: --solo darf keinen Optionswert ersetzen.",
    "Error: no enabled Solo client is installed. Check ah01 --doctor.":
        "Fehler: Kein aktivierter Solo-Client ist installiert. Prüfe ah01 --doctor.",
    "AH01 Solo · {menu} [Enter: {default}] ":
        "AH01 Solo · {menu} [Enter: {default}] ",
    "Solo start cancelled.":
        "Solo-Start abgebrochen.",
    "Error: select a listed client by number or name.":
        "Fehler: Wähle einen angezeigten Client per Nummer oder Name.",
    "Error: this AH01 Solo run already has a live owner.":
        "Fehler: Dieser AH01 Solo-Lauf hat bereits einen aktiven Hauptprozess.",
    "Error: --solo requires a new run or an existing Solo run.":
        "Fehler: --solo erfordert einen neuen Lauf oder einen bestehenden Solo-Lauf.",
    "Error: --solo is a start option and cannot be combined with worker or other commands.":
        "Fehler: --solo ist eine Startoption und lässt sich nicht mit Worker- oder anderen Befehlen kombinieren.",
    "Error: choose only one client for AH01 Solo.":
        "Fehler: Wähle nur einen Client für AH01 Solo.",
    "Error: Pi is a worker only. For literal text use {start} -- pi ...":
        "Fehler: Pi ist ein reiner Worker. Für wörtlichen Text nutze {start} -- pi ...",
    "Error: use {start} --{name} to select the client. For literal text use {start} -- {name} ...":
        "Fehler: Wähle den Client mit {start} --{name}. Für wörtlichen Text nutze {start} -- {name} ...",
    "Error: --resume-all cannot run from an AH01 Solo agent.":
        "Fehler: Ein AH01 Solo-Agent darf --resume-all nicht ausführen.",
    "Error: worker commands are unavailable in AH01 Solo.":
        "Fehler: In AH01 Solo sind Worker-Befehle gesperrt.",
    "Error: AH01 Solo can only close its previous block.":
        "Fehler: AH01 Solo darf nur seinen Vorgänger-Block schließen.",
    "Error: --team is only available with --successor in AH01 Solo.":
        "Fehler: --team ist nur mit --successor in AH01 Solo erlaubt.",
    "Error: only the active AH01 Solo block may start its successor.":
        "Fehler: Nur der aktive AH01 Solo-Block darf seinen Nachfolger starten.",
    "Error: record the user's request to switch to a team in decisions.md first.":
        "Fehler: Halte zuerst den Nutzerwunsch zum Teamwechsel in decisions.md fest.",
    "Error: switching to a team requires a user message after the start prompt.":
        "Fehler: Der Teamwechsel erfordert eine Nutzernachricht nach dem Startprompt.",
    "Error: unreadable run manifest or unknown mode in {bus}.":
        "Fehler: Unlesbares Laufmanifest oder unbekannter Modus in {bus}.",
    "Gallery review completed by the user. Read `{prog} --gallery list --json` (or $BUS_DIR/gallery.json), record preferences in decisions.md and apply them to the next step. Keep watching running workers with `{prog} --watch`.":
        "Der Nutzer hat die Galerie-Bewertung abgeschlossen. Lies `{prog} --gallery list --json` (oder $BUS_DIR/gallery.json), halte die Präferenzen in decisions.md fest und berücksichtige sie beim nächsten Schritt. Beobachte laufende Worker weiter mit `{prog} --watch`.",
    "Gallery review complete: {up} ▲, {down} ▼, {neutral} neutral, {notes} note(s)":
        "Galerie-Bewertung abgeschlossen: {up} ▲, {down} ▼, {neutral} neutral, Notizen: {notes}",
    "FREE (no limit configured)": "FREI (keine Grenze konfiguriert)",
    "UNKNOWN (no current usage data)": "UNBEKANNT (keine aktuellen Nutzungsdaten)",
    "FREE (below {limit}%)": "FREI (unter {limit}%)",
    "FREE (5h below {limit}%)": "FREI (5h unter {limit}%)",
    "FREE (5h limit {limit}%, no current 5h value)": "FREI (5h-Grenze {limit}%, kein aktueller 5h-Messwert)",
    "SPARE ({reasons})": "SCHONEN ({reasons})",
    "week {percent}% >= {limit}%": "Woche {percent}% >= {limit}%",
    "resets {time}": "Reset {time}",
    "rate limit reached": "Rate-Limit erreicht",
    "weekly limit reached": "Wochenlimit erreicht",
    "5h limit reached": "5h-Limit erreicht",
    "workspace limit reached": "Workspace-Limit erreicht",
    "Invalid --effort {effort!r} (allowed: {allowed}).": "Ungültiger --effort {effort!r} (erlaubt: {allowed}).",
    "Error: unknown agent '{agent}' (allowed: agy, claude, codex, pi).":
        "Fehler: Unbekannter Agent '{agent}' (erlaubt: agy, claude, codex, pi).",
    "Error: {agent} only works as a worker (--spawn NAME --kind {agent}). Conductors: {conductors}.":
        "Fehler: {agent} arbeitet nur als Worker (--spawn NAME --kind {agent}). Dirigenten: {conductors}.",
    "Error: Pi needs a model: --model provider/model, or default_model in the [pi] table of {path}.":
        "Fehler: Pi braucht ein Modell: --model provider/modell oder default_model im Abschnitt [pi] von {path}.",
    "A Pi worker resumes no conversation: spawn it fresh.":
        "Ein Pi-Worker setzt kein Gespräch fort: Starte ihn frisch.",
    "Error: a Pi worker resumes no conversation (--resume-session): spawn it fresh.":
        "Fehler: Ein Pi-Worker setzt kein Gespräch fort (--resume-session): Starte ihn frisch.",
    "The folder for the Pi session could not be made safely ({error}).":
        "Der Ordner für die Pi-Sitzung konnte nicht sicher angelegt werden ({error}).",
    "A Pi worker needs its model as provider/model, e.g. ollama/qwen3:32b (got {model!r}).":
        "Ein Pi-Worker braucht sein Modell als provider/modell, z. B. ollama/qwen3:32b (erhalten: {model!r}).",
    "Error: a prompt for Pi must not start with @: Pi would attach a file instead of sending the text. Write it "
    "as '▶ @...' to keep it plain text.":
        "Fehler: Ein Prompt für Pi darf nicht mit @ beginnen: Pi würde eine Datei anhängen, statt den Text zu "
        "senden. Schreibe ihn als '▶ @...', dann bleibt er normaler Text.",
    "Pi already has {count} active worker(s) (limit [pi] max_parallel = {limit}): {names}. Wait until it is "
    "done, use a cloud worker (agy, claude, codex) in parallel, or raise [pi] max_parallel.":
        "Pi hat bereits {count} aktive(n) Worker (Grenze [pi] max_parallel = {limit}): {names}. Warte, bis er "
        "fertig ist, nutze parallel einen Cloud-Worker (agy, claude, codex) oder erhöhe [pi] max_parallel.",
    "[pi] extra_args are not passed on: entry {number} {reason}.":
        "[pi] extra_args werden nicht weitergegeben: Eintrag {number} {reason}.",
    "A Pi worker needs the folder of its run ({path}).": "Ein Pi-Worker braucht den Ordner seines Laufs ({path}).",
    "The run {path} is archived: no Pi worker starts in it. Continue the run first (--continue) or start a new "
    "one.":
        "Der Lauf {path} ist archiviert: Darin startet kein Pi-Worker. Setze den Lauf zuerst fort (--continue) "
        "oder starte einen neuen.",
    "The context entry of the Pi worker could not be written in {path}: it does not start without it.":
        "Der Kontext-Eintrag des Pi-Workers ließ sich in {path} nicht schreiben: Ohne ihn startet er nicht.",
    "Error: {agent} is not enabled in {path} (enabled_agents: {enabled}).":
        "Fehler: {agent} ist in {path} nicht aktiviert (enabled_agents: {enabled}).",
    "The {agent} CLI was not found on this machine. Install it or choose another agent (check with "
    "`ah01 --doctor`).":
        "Die CLI von {agent} wurde auf diesem Rechner nicht gefunden. Installiere sie oder wähle einen anderen "
        "Agenten (Prüfung mit `ah01 --doctor`).",
    "clamped to max": "wird auf max begrenzt",
    "--effort xhigh plus ultracode": "--effort xhigh plus ultracode",
    "only models that offer ultra, otherwise max": "nur Modelle, die ultra anbieten, sonst max",
    "Open question: answer a confirmation dialog with `{prog} --send-key <name> ...` (no new work prompt into a "
    "running turn); answer a QUESTION yourself if the task or the brief settles it, a question with an id (Q1, "
    "from --ask) with `{prog} --answer <ID> <text>`; product and design questions go to the user visibly and at "
    "once; then restart `{prog} --watch`.":
        "Frage offen: Bestätigungsdialog gezielt mit `{prog} --send-key <name> ...` beantworten (kein neuer "
        "Arbeits-Prompt in einen laufenden Turn); eine RÜCKFRAGE selbst beantworten, wenn Auftrag oder "
        "Steckbrief sie klären, eine Frage mit ID (Q1, aus --ask) mit `{prog} --answer <ID> <Text>`; Produkt- "
        "und Gestaltungsfragen sofort sichtbar an den Nutzer; danach `{prog} --watch` neu starten.",
    "A worker ran into the usage or rate limit of its client: spare that client (check `{prog} --quota`), hand "
    "the open task to another free client with `{prog} --spawn` and close the stopped worker once its task is "
    "covered; then restart `{prog} --watch`.":
        "Ein Worker ist ans Nutzungs- oder Rate-Limit seines Clients gestoßen: diesen Client schonen "
        "(`{prog} --quota` prüfen), das offene Paket mit `{prog} --spawn` auf einen anderen freien Client "
        "umhängen und den stehenden Worker schließen, sobald sein Auftrag abgedeckt ist; danach "
        "`{prog} --watch` neu starten.",
    "Worker context is running low or was compacted: check the current step and the result report, split or "
    "rotate the worker in time; then restart `{prog} --watch`.":
        "Worker-Kontext wird knapp oder wurde komprimiert: laufenden Schritt und Ergebnisbericht prüfen, den "
        "Worker rechtzeitig aufteilen oder ablösen; danach `{prog} --watch` neu starten.",
    "Read result-<name>.md and the status, update the board, start the next step (track 2: review or revision; "
    "track 1: read the self-check, spot-check, tell the user); keep watching running workers with "
    "`{prog} --watch`.":
        "result-<name>.md und den Status lesen, das Board pflegen, den nächsten Schritt starten (Spur 2: "
        "Gegenprüfung oder Nachbesserung; Spur 1: Selbst-Check lesen, Stichprobe, dem Nutzer melden); laufende "
        "Worker weiter mit `{prog} --watch` überwachen.",
    "No event: glance at visible_tail for a wrong track, do not disturb meaningful work, start `{prog} --watch` "
    "again.":
        "Kein Ereignis: visible_tail kurz auf einen Irrweg prüfen, sinnvolle Arbeit nicht stören, "
        "`{prog} --watch` erneut starten.",
    " {parked} open board item(s) are parked without ⟳ while {slots} worker slot(s) are free: "
    "start independent tasks on separate files in parallel now. Never queue them behind a running worker. "
    "In one repo use git worktrees (`{prog} --spawn <name> --worktree`) under $WORK_DIR or disjoint file scopes.":
        " Auf dem Board parken {parked} offene Punkte (ohne ⟳) bei {slots} freien Worker-Plätzen: "
        "Starte unabhängige Aufgaben an getrennten Dateien sofort parallel. Nie hinter laufende Worker hängen. "
        "Nutze im selben Repo git worktrees (`{prog} --spawn <name> --worktree`) unter $WORK_DIR oder getrennte "
        "Dateigrenzen.",
    "Usage: {prog} --watch [{target}|NAME ...] [--timeout SECONDS]":
        "Aufruf: {prog} --watch [{target}|NAME ...] [--timeout SEKUNDEN]",
    "--timeout expects seconds.": "--timeout erwartet Sekunden.",
    "Invalid --timeout {value!r} (seconds expected).": "Ungültiger --timeout {value!r} (Sekunden erwartet).",
    "--timeout {value} must be greater than 0 and at most 3600 seconds (seconds, not ms).":
        "--timeout {value} muss größer als 0 und höchstens 3600 Sekunden sein (Sekunden, nicht ms).",
    "Unknown option {option!r}. {usage}": "Unbekannte Option {option!r}. {usage}",
    "rex session inspect is not readable: {error}": "rex session inspect ist nicht lesbar: {error}",
    "No workers in the Rex window: nothing to watch.": "Keine Worker im Rex-Fenster: nichts zu überwachen.",
    "block or worker no longer exists": "Block oder Worker ist nicht mehr vorhanden",
    "QUESTION in {file}: {line}": "RÜCKFRAGE in {file}: {line}",
    "{file} is new: {line}": "{file} ist neu: {line}",
    "No worker with name or {target_id} {target!r} found.":
        "Kein Worker mit Name oder {target_id} {target!r} gefunden.",
    "Error: rex session inspect failed: {error}": "Fehler: rex session inspect ist fehlgeschlagen: {error}",
    "Option {name} expects a value.": "Option {name} erwartet einen Wert.",
    "Block {block} was offered as the already running worker {name!r}, but it has no record in this run's "
    "registry. It was not registered and stays untouched.":
        "Block {block} wurde als bereits laufender Worker {name!r} angeboten, hat aber keinen Eintrag in der "
        "Registry dieses Runs. Er wurde nicht eingetragen und bleibt unberührt.",
    "Unknown option for --spawn: {option}": "Unbekannte Option bei --spawn: {option}",
    "Usage: {prog} --spawn <name> [--kind agy|claude|codex|pi] [--model <m>] [--effort <e>] [--prompt '▶ ...']":
        "Aufruf: {prog} --spawn <name> [--kind agy|claude|codex|pi] [--model <m>] [--effort <e>] "
        "[--prompt '▶ ...']",
    "Invalid agent {agent!r} (allowed: agy, claude, codex, pi).":
        "Ungültiger Agent {agent!r} (erlaubt: agy, claude, codex, pi).",
    "Invalid agent {agent!r} (allowed: agy, claude, codex).":
        "Ungültiger Agent {agent!r} (erlaubt: agy, claude, codex).",
    "The name {name!r} is reserved by ah01 and is not available for workers.":
        "Der Name {name!r} ist für ah01 reserviert und ist für Worker gesperrt.",
    "The worker name {name!r} is just a number. Choose a short descriptive name such as audit-web or review-api: "
    "it labels the pane and names the task and result files.":
        "Der Worker-Name {name!r} ist nur eine Nummer. Nimm einen kurzen, sprechenden Namen wie audit-web oder "
        "review-api: Er beschriftet das Fenster und benennt Auftrags- und Berichtsdatei.",
    "There is no run for this window (no BUS_DIR, no binding in bindings/). Start `{prog}` as conductor first "
    "or pass the bus through the environment.":
        "Für dieses Fenster gibt es keinen Lauf (kein BUS_DIR, keine Zuordnung in bindings/). Erst `{prog}` als "
        "Dirigent starten oder den Bus über die Umgebung setzen.",
    "Usage: {prog} --prompt <name|{target_id}> [--wait] [--timeout SECONDS] [--force] [--] <text>":
        "Aufruf: {prog} --prompt <name|{target_id}> [--wait] [--timeout SEKUNDEN] [--force] [--] <text>",
    "--timeout {value} must be greater than 0 and at most 600 seconds.":
        "--timeout {value} muss größer als 0 und höchstens 600 Sekunden sein.",
    "Unknown option for --prompt: {option}. {usage}": "Unbekannte Option bei --prompt: {option}. {usage}",
    "State before the send not readable ({error}): acceptance cannot be proven":
        "Zustand vor dem Versand nicht lesbar ({error}): Annahme nicht belegbar",
    "State after the send not readable ({error})": "Zustand nach dem Versand nicht lesbar ({error})",
    "The worker was already {status} before the send and shows no new transition until the deadline":
        "Der Worker war schon vor dem Versand {status} und zeigt bis zum Ablauf der Frist keinen neuen Übergang",
    "The worker was {status} before the send, came to rest and has not started a new turn since":
        "Der Worker war vor dem Versand {status}, kam zur Ruhe und hat danach keinen neuen Turn begonnen",
    "no fresh transition within the deadline (status {status})":
        "kein frischer Übergang innerhalb der Frist (Status {status})",
    "{reason}. The prompt was sent exactly once and nothing was repeated.":
        "{reason}. Es wurde genau einmal gesendet und nichts wiederholt.",
    "{prog} --prompt --wait: acceptance not confirmed: {reason} Check with `{prog} --read {target}` first. A "
    "timeout is not a success and not a reason to close the worker.":
        "{prog} --prompt --wait: Annahme nicht bestätigt: {reason} Erst mit `{prog} --read {target}` prüfen. Ein "
        "Timeout ist kein Erfolg und kein Grund, den Worker zu schließen.",
    "Usage: {prog} --send-key <name|{target_id}> <key...>": "Aufruf: {prog} --send-key <name|{target_id}> <taste...>",
    "Usage: {prog} --read <name|{target_id}> [--lines N]": "Aufruf: {prog} --read <name|{target_id}> [--lines N]",
    "--lines expects a number, not {value!r}.": "--lines erwartet eine Zahl, nicht {value!r}.",
    "Transcript line {number} is incomplete or invalid": "Transcript-Zeile {number} ist unvollständig oder ungültig",
    "User input without a timestamp in line {number}": "Nutzereingabe ohne Zeitstempel in Zeile {number}",
    "Before closing, take over all input received after handover.md was written: late_messages (including answered messages) and pending_input. Record new user decisions in decisions.md.":
        "Übernimm vor dem Schließen alle Eingaben seit dem Schreiben von handover.md: late_messages "
        "(auch bereits beantwortete Nachrichten) und pending_input. Halte neue Nutzervorgaben in decisions.md fest.",
    "No stored predecessor for this run": "Für diesen Lauf ist kein Vorgänger gespeichert",
    "Last answer of the previous conductor": "Letzte Antwort des vorherigen Dirigenten",
    "Question": "Frage",
    "Answer": "Antwort",
    "The last answer of the previous conductor is cut to {limit} of {chars} characters in last_exchange: read it in full in {file} before you answer.":
        "Die letzte Antwort des vorherigen Dirigenten ist in last_exchange auf {limit} von {chars} Zeichen "
        "gekürzt: Lies sie vollständig in {file}, bevor du antwortest.",
    "Report not written, {file} stays as it is: it cannot be read ({error}). Pass the text with --body-file.":
        "Bericht nicht geschrieben, {file} bleibt unverändert: Die Datei ist nicht lesbar ({error}). Übergib "
        "den Text mit --body-file.",
    "Report not written, {file} stays as it is: it is larger than {limit} bytes. Pass the text with --body-file.":
        "Bericht nicht geschrieben, {file} bleibt unverändert: Die Datei ist größer als {limit} Bytes. Übergib "
        "den Text mit --body-file.",
    "Report not written, {file} stays as it is: its head has no closing ---. Pass the text with --body-file.":
        "Bericht nicht geschrieben, {file} bleibt unverändert: Dem Kopfblock fehlt das schließende ---. "
        "Übergib den Text mit --body-file.",
    "Report not written, {file} stays as it is: its head between the --- lines is not valid ({error}). Pass "
    "the text with --body-file.":
        "Bericht nicht geschrieben, {file} bleibt unverändert: Der Kopfblock zwischen den Zeilen mit --- "
        "ist ungültig ({error}). Übergib den Text mit --body-file.",
    "The existing report text was kept; only the status and the head are new.":
        "Der vorhandene Berichtstext bleibt erhalten; nur Status und Kopfblock sind neu.",
    "The previous conductor block no longer exists: nothing left to close":
        "Der alte Dirigenten-Block existiert nicht mehr: Es gibt nichts mehr zu schließen",
    "The previous conductor block {block} is ready to close: first run `{prog} --handover-check --json` once "
    "more and take over late_messages and pending_input; with answer_truncated: true read answer_file first "
    "(without it the source named in takeover_note); then close it with `{prog} --close {block}`.":
        "Der alte Dirigenten-Block {block} ist bereit zum Schließen: Führe zuerst noch einmal "
        "`{prog} --handover-check --json` aus und übernimm late_messages und pending_input; bei "
        "answer_truncated: true lies zuerst answer_file (ohne sie die in takeover_note genannte Quelle); "
        "schließe ihn dann mit `{prog} --close {block}`.",
    "The last answer is cut; it is whole in {file}.":
        "Die letzte Antwort ist gekürzt; vollständig steht sie in {file}.",
    "The last answer is cut; takeover_note names its source.":
        "Die letzte Antwort ist gekürzt; takeover_note nennt ihre Quelle.",
    "The previous conductor block {block} is still open: close it with `{prog} --close {block}` as soon as "
    "`{prog} --handover-check --json` reports ready_to_close: true.":
        "Der alte Dirigenten-Block {block} ist noch offen: Schließe ihn mit `{prog} --close {block}`, sobald "
        "`{prog} --handover-check --json` ready_to_close: true meldet.",
    " Then restart `{prog} --watch` for the running workers.":
        " Starte danach `{prog} --watch` für die laufenden Worker neu.",
    "Previous conductor {block} has stopped without open input: run `{prog} --handover-check --json` once "
    "more, then close it with `{prog} --close {block}`.":
        "Der alte Dirigent {block} hat ohne offene Eingabe aufgehört: Führe noch einmal "
        "`{prog} --handover-check --json` aus und schließe ihn erst dann mit `{prog} --close {block}`.",
    "The state of the previous conductor block {block} is unclear (Rex did not answer): check it with "
    "`{prog} --handover-check --json`.":
        "Der Zustand des alten Dirigenten-Blocks {block} ist unklar (Rex hat nicht geantwortet): Prüfe ihn mit "
        "`{prog} --handover-check --json`.",
    "Previous conductor {block} was closed by hand, but user messages arrived after the handover: take them "
    "over with `{prog} --handover-check --json`.":
        "Der alte Dirigent {block} wurde von Hand geschlossen, aber nach der Übergabe kamen noch "
        "Nutzernachrichten: Übernimm sie mit `{prog} --handover-check --json`.",
    "The previous conductor block {block} is already closed, but user messages arrived after the handover: "
    "run `{prog} --handover-check --json` and take them over.":
        "Der alte Dirigenten-Block {block} ist schon geschlossen, aber nach der Übergabe kamen noch "
        "Nutzernachrichten: Führe `{prog} --handover-check --json` aus und übernimm sie.",
    "The previous conductor block is already closed: take over all input received after handover.md was "
    "written: late_messages (including answered messages). Record new user decisions in decisions.md.":
        "Der alte Dirigenten-Block ist schon geschlossen: Übernimm alle Eingaben seit dem Schreiben von "
        "handover.md: late_messages (auch bereits beantwortete Nachrichten). Halte neue Nutzervorgaben in "
        "decisions.md fest.",
    "Run `{prog} --handover-check --json` and take over the late messages.":
        "Führe `{prog} --handover-check --json` aus und übernimm die späten Nachrichten.",
    "Predecessor is not safely idle or done": "Vorgänger ist nicht sicher idle oder done",
    "The predecessor block now belongs to a different session":
        "Der Vorgänger-Block gehört inzwischen zu einer anderen Sitzung",
    "Session file or handover time is missing": "Sitzungsdatei oder Handover-Zeitpunkt fehlt",
    "Unknown transcript format": "Unbekanntes Transcript-Format",
    "Session file not readable: {error}": "Sitzungsdatei nicht lesbar: {error}",
    "The session file of the previous conductor could not be read completely: late messages may be missing. "
    "Run --handover-check again later; the record stays until then.":
        "Die Sitzungsdatei des alten Dirigenten ließ sich nicht vollständig lesen: Späte Nachrichten können "
        "fehlen. Führe --handover-check später erneut aus; der Eintrag bleibt bis dahin erhalten.",
    "Usage: {prog} --handover-check [--json]": "Aufruf: {prog} --handover-check [--json]",
    "Usage: {prog} --close <name|{target_id}...> [--remove-worktree] [--force]":
        "Aufruf: {prog} --close <name|{target_id}...> [--remove-worktree] [--force]",
    "--base and --branch only work together with --worktree.":
        "--base und --branch wirken nur zusammen mit --worktree.",
    "--worktree: {error}": "--worktree: {error}",
    "Warning: the worktree {path} (branch {branch}) of this spawn was kept: {reason}":
        "Warnung: Der Worktree {path} (Branch {branch}) dieses Spawns bleibt erhalten: {reason}",
    "Warning: the worktree {path} (branch {branch}) was kept, because the worker may already work in it "
    "({error}). It stays noted: check it with `{prog} --worktree list` and remove it with `{prog} --worktree "
    "remove {name} --force` once nobody works in it.":
        "Warnung: Der Worktree {path} (Branch {branch}) bleibt erhalten, weil der Worker womöglich schon darin "
        "arbeitet ({error}). Er bleibt eingetragen: prüfe ihn mit `{prog} --worktree list` und entferne ihn mit "
        "`{prog} --worktree remove {name} --force`, sobald niemand mehr darin arbeitet.",
    "Warning: the error of the unclear start could not be added to the note of the worktree {path} ({error}). "
    "The note was marked as an unclear start before Rex was asked, so the worktree stays protected until "
    "--force. Do not remove it before you have checked that no worker works in it.":
        "Warnung: Der Fehler des unklaren Starts ließ sich im Eintrag des Worktrees {path} nicht nachtragen "
        "({error}). Der Eintrag war schon vor der Übergabe an Rex als unklarer Start markiert, der Worktree "
        "bleibt also bis --force geschützt. Entferne ihn nicht, bevor du geprüft hast, dass kein Worker darin "
        "arbeitet.",
    "Warning: the start of the worker in the worktree {path} could not be confirmed in its note ({error}). It "
    "stays protected as an unclear start: once its worker is done, remove it with `{prog} --worktree remove "
    "{name} --force`.":
        "Warnung: Der Start des Workers im Worktree {path} ließ sich in dessen Eintrag nicht bestätigen ({error}). "
        "Er bleibt als unklarer Start geschützt: Sobald sein Worker fertig ist, entferne ihn mit `{prog} "
        "--worktree remove {name} --force`.",
    "The run lock on {path} cannot be taken: {error}. Nothing is created or removed without it.":
        "Die Laufsperre auf {path} lässt sich nicht setzen: {error}. Ohne sie wird nichts angelegt oder entfernt.",
    "a live block of the run cannot be assigned to a folder":
        "ein lebender Block des Laufs lässt sich keinem Ordner zuordnen",
    "The worktree was not used because an already running worker was adopted: {state}":
        "Der Worktree wurde nicht genutzt, weil ein bereits laufender Worker übernommen wurde: {state}",
    "removed again": "wieder entfernt",
    "kept at {path} ({reason})": "erhalten unter {path} ({reason})",
    "worktree kept: {reason}": "Worktree bleibt erhalten: {reason}",
    "worktree kept; remove it with `ah01 --worktree remove {name}`":
        "Worktree bleibt erhalten; entferne ihn mit `ah01 --worktree remove {name}`",
    "Warning: live workers unknown ({error}); nothing is removed.":
        "Warnung: lebende Worker unbekannt ({error}); es wird nichts entfernt.",
    "the own conductor block or a different session is protected":
        "der eigene Dirigenten-Block oder eine andere Sitzung ist geschützt",
    "handover still open; run --handover-check": "Handover noch offen; --handover-check ausführen",
    "not provably part of this run (not in workers.json, no task-/result-<name>.md in the bus)":
        "gehört nicht nachweislich zu diesem Lauf (nicht in workers.json, kein task-/result-<name>.md im Bus)",
    "not a worker of this run": "kein Worker dieses Laufs",
    "protection check failed: {error}": "Schutzprüfung gescheitert: {error}",
    "dry run: nothing closed": "Probelauf: nichts geschlossen",
    "Error: --close {target}: {error}": "Fehler: --close {target}: {error}",
    "Unknown option for --successor: {option}": "Unbekannte Option bei --successor: {option}",
    "There is no run for this window that a successor could take over.":
        "Für dieses Fenster gibt es keinen Lauf, den ein Nachfolger übernehmen könnte.",
    "Only the current conductor may start a successor.": "Nur der aktuelle Dirigent darf einen Nachfolger starten.",
    "The run lock could not be taken: the handover was not recorded and no successor was started.":
        "Die Laufsperre ließ sich nicht setzen: Die Übergabe wurde nicht eingetragen und kein Nachfolger "
        "gestartet.",
    "Handover file not readable: {error}": "Handover-Datei nicht lesbar: {error}",
    "{prog}: {agent} could not start: {error}": "{prog}: {agent} konnte nicht starten: {error}",
    "Error: --worker expects a worker name.": "Fehler: --worker erwartet einen Worker-Namen.",
    "Error: option '{option}' expects an agent name (agy, claude, codex, pi).":
        "Fehler: Option '{option}' erwartet einen Agenten-Namen (agy, claude, codex, pi).",
    "Error: option '--resume-session' expects a conversation id.":
        "Fehler: Option '--resume-session' erwartet eine Gesprächs-ID.",
    "Error: invalid conversation id {value!r} for --resume-session.":
        "Fehler: Ungültige Gesprächs-ID {value!r} für --resume-session.",
    "Error: --name needs a real name, not {value!r}.":
        "Fehler: --name braucht einen echten Namen, nicht {value!r}.",
    "Error: --name names a run, so it belongs to a conductor start, not to --worker.":
        "Fehler: --name benennt einen Lauf und gehört deshalb zum Dirigenten-Start, nicht zu --worker.",
    "{prog}: --name only names a new run, the existing run keeps its name.":
        "{prog}: --name benennt nur einen neuen Lauf, der bestehende Lauf behält seinen Namen.",
    "Error: unknown option '{option}'. Use '{prog} --help' for help.":
        "Fehler: Unbekannte Option '{option}'. Hilfe mit '{prog} --help'.",
    "Error: --continue finds no run for this window (no binding in {folder}). For a new piece of work start "
    "without --continue.":
        "Fehler: --continue findet für dieses Fenster keinen Lauf (keine Zuordnung in {folder}). Für ein neues "
        "Vorhaben ohne --continue starten.",
    "Error: --worker needs a run. --bus <path> is missing and there is no binding for this window.":
        "Fehler: --worker braucht einen Lauf. --bus <pfad> fehlt, und für dieses Fenster gibt es keine Zuordnung.",
    "process {pid} is alive": "Prozess {pid} lebt",
    "Rex query failed: {error}": "Rex-Abfrage gescheitert: {error}",
    "{block} still exists in Rex": "{block} existiert noch in Rex",
    "no process and no block of the run is alive": "kein Prozess und kein Block des Laufs lebt",
    "{prog}: the previous conductor process {pid} is still alive, the conversation {conversation} is not opened "
    "a second time. To force it: --resume-session {conversation}":
        "{prog}: Der vorige Dirigenten-Prozess {pid} lebt noch, das Gespräch {conversation} wird nicht ein "
        "zweites Mal geöffnet. Erzwingen: --resume-session {conversation}",
    "{prog}: --continue resumes the conversation {conversation} (start empty: --fresh).":
        "{prog}: --continue nimmt das Gespräch {conversation} wieder auf (leer starten: --fresh).",
    "{prog}: this block was parked, the conversation {conversation} is resumed (start empty: --fresh).":
        "{prog}: Dieser Block war geparkt, das Gespräch {conversation} wird wieder aufgenommen (leer starten: "
        "--fresh).",
    "{prog}: old run not archived ({error})": "{prog}: alter Lauf nicht abgeschlossen ({error})",
    "Error: --resume-session resumes a conversation, --handover begins a new one. Pass only one of them.":
        "Fehler: --resume-session nimmt ein Gespräch wieder auf, --handover beginnt ein neues. Nur eines von "
        "beiden angeben.",
    "{prog}: archiving old runs skipped ({error})": "{prog}: Abschließen alter Läufe übersprungen ({error})",
    "Usage: {prog} --archive [<run-id-or-directory>] [--force]":
        "Aufruf: {prog} --archive [<lauf-id-oder-ordner>] [--force]",
    "Error: --archive: {error}": "Fehler: --archive: {error}",
    "There is no run for this window. Pass a run id or a directory.":
        "Für dieses Fenster gibt es keinen Lauf. Lauf-ID oder Ordner angeben.",
    "{run_dir} has no readable manifest.": "{run_dir} hat kein lesbares Manifest.",
    "The run is not archived: it still notes worktrees ({names}). Remove them first with `{prog} --worktree "
    "remove <NAME>` or `{prog} --worktree prune` (see `{prog} --worktree list`), or archive with --force and "
    "clean them up by hand.":
        "Der Lauf wird nicht abgeschlossen: Er führt noch Worktrees ({names}). Entferne sie zuerst mit "
        "`{prog} --worktree remove <NAME>` oder `{prog} --worktree prune` (siehe `{prog} --worktree list`), oder "
        "schließe ihn mit --force ab und räume sie von Hand auf.",
    "worktrees.json unreadable": "worktrees.json unlesbar",
    "The run is not archived: {reason}. Only when no process and no block of the run is alive any more (or with "
    "--force).":
        "Der Lauf wird nicht abgeschlossen: {reason}. Erst wenn kein Prozess und kein Block des Laufs mehr lebt "
        "(oder mit --force).",
    "Error: {message}": "Fehler: {message}",
    """Usage: {prog} [--solo] [--agy|--claude|--codex|--agent NAME] [--model M] [--effort E] [--handover [PATH] | --continue] [--fresh] [--no-memory]
            [--resume-session ID] [--name TEXT] [PROMPT...]
       {prog} --spawn <NAME> [--kind agy|claude|codex|pi] [--model M] [--effort E]
            [--direction right|below|left|above] [--block BLOCK_ID] [--cwd DIR] [--prompt TEXT]
            [--worktree [--base REF] [--branch NAME]]
       {prog} --list | --workers
       {prog} --watch [NAME|BLOCK_ID ...] [--timeout SECONDS]
       {prog} --read <NAME|BLOCK_ID> [--lines N]
       {prog} --prompt <NAME|BLOCK_ID> [--wait] [--timeout SECONDS] [--force] [--] <TEXT>
       {prog} --send-key <NAME|BLOCK_ID> <KEY...>
       {prog} --close <NAME|BLOCK_ID...> [--remove-worktree] [--force]
       {prog} --worktree list|check <NAME> [--base REF]|remove <NAME...>|prune [--force] [--json] | --worktree --help
       {prog} --report [--status done|approved|revision|split|question] [--summary TEXT] [--check CMD::EXIT::NOTE ...]
       {prog} --ask "QUESTION" [--option TEXT ...] [--no-wait] | --answer <QID> <TEXT> | --ack [TASK@REV|C-ID]
       {prog} --correction [NAME] "TEXT" [--targets NAME,...] [--no-deliver] | --verdict <BUILDER> --status approved|revision
       {prog} --events [--since SEQ] [--open] [--json]
       {prog} --successor [--team] [--agent agy|claude|codex] [--model M] [--effort E] [--handover PATH]
       {prog} --handover-check [--json]
       {prog} --quota | --models [--check [--json] [--save] [--exit-on-changes]]
       {prog} --archive [RUN_ID|DIR] [--force]
       {prog} --park [--no-stop] [--force] [--dry-run] [--file PATH] [--json]
       {prog} --resume-all [--file PATH] [--session LABEL|ID] [--dry-run] [--json]
       {prog} --board [FILE] | --board --open-pane|--toggle-pane|--path [FILE]
       {prog} --board list [FILE] | add [-s SECTION] TEXT | check QUERY | uncheck QUERY | edit | --help
       {prog} --memory init|index|search|read|links|recent|save|move|schema|lint|reindex|status|migrate ... | --memory --help
       {prog} --update-agents [--agent agy|claude|codex|pi|all] [--check] [--dry-run] [--force] [--json]
       {prog} --doctor | --init | --config | --install-skill | --uninstall-skill | --install-hooks
       {prog} --uninstall-hooks | --version | --help

Without a command, {prog} starts the conductor in the current Rex block. Every fresh start creates a new
run in the state directory (default ~/.local/state/ah01/runs/<run-id>/). That directory is the bus: it is
exported as $BUS_DIR and holds brief.md, decisions.md, board.md, task-<name>.md, result-<name>.md and handover.md.
$WORK_DIR (~/.local/state/ah01/work/<run-id>, next to runs/, survives a restart) is for builds, clones and
other scratch material.
--handover, --successor and --continue go on with the same run.

Solo: one client does the work. Codex is fully supported in Solo. Use -- before literal client names.
  {prog} --solo
  {prog} --solo --codex "Fix bug"
  {prog} --solo --agy --model MODEL --effort high

Agent (default: default_conductor from config.toml, or the first installed of agy, claude, codex):
  --agy | --claude | --codex   Antigravity, Claude Code or Codex
  --agent <NAME>, --kind <NAME>  the same, as an option with a value
  --model <NAME>               model for conductor, --spawn and --successor (list: {prog} --models)
                               a conductor without it: [conductor_models] of config.toml
  --effort <LEVEL>             low, medium, high, xhigh, max or ultra. ultra means xhigh plus ultracode for
                               claude, max for agy and pi, and ultra for codex where the model offers it.
  Recommended conductors are agy and claude. Codex is a strong worker and reviewer (backend, shell,
  security and code review) but is not recommended as a native conductor.
  Only agents listed in enabled_agents of config.toml can be started.
  Pi (--pi, --kind pi) is optional and only works as a worker for local or own models: enable it in
  enabled_agents, then --spawn NAME --kind pi --model provider/model (or default_model in [pi]).
  It never conducts and is no successor.

Workers:
  --spawn <NAME>             Opens a visible worker block without taking focus, starts the agent there and
                             enters it in the registry of the run. The conductor keeps at least 60 % width.
                             By default six workers form a 2x3 grid below the board. Beyond the configured
                             limit, workers go to a tab "<topic> workers".
                             NAME is short and descriptive (audit-web, review-api); a bare number is refused.
                             --worktree starts it in its own Git worktree $WORK_DIR/wt-<NAME> on the new
                             branch ah01/<NAME> (or --branch) from HEAD (or --base) of the repository
                             around --cwd. Existing branches and folders are never overwritten.
  --list, --workers          All workers with status, model, effort and context as JSON. Read only.
                             Status: working, idle, done, blocked, unknown or error (query failed or client error).
                             context_percent is measured, never estimated; context_status is ok or unknown.
  --watch [TARGET ...]       Watches workers (without TARGET: all workers of the run) and returns at once with
                             exit 0 and a JSON overview on: a question or confirmation dialog in the visible
                             text, QUESTION (in the block or as first line of result-<name>.md), done or
                             blocked, working -> idle, a new result-<name>.md (stable for 2 s), worker
                             context at the rotation threshold from config.toml, a new compaction, an
                             error the client itself reports (not a failed query), or a
                             usage or rate limit message of the client on the screen of a stopped worker
                             (rate_limit: hand its task to another free client).
                             Reports free worker slots in this window and parked board items, including on timeout.
                             --timeout SECONDS (default 300, at most 3600); on expiry: exit 124.
  --read <TARGET> [--lines N]  The last N visible lines of a worker (default 40).
  --prompt <TARGET> <TEXT>   Sends text and Enter to a worker. Multi-line text goes as one paste.
                             --wait confirms acceptance: success (exit 0, accepted true) is only a fresh
                             transition after the send, for example idle -> working. If it does not come
                             (--timeout SECONDS, default 10): exit 1. The text is never sent a second time.
                             Put text that starts with -- behind a separate --.
                             If the target's input field holds unsent text, nothing is sent (exit 3,
                             reason composer_busy); --force sends anyway.
  --send-key <TARGET> <KEY...>  Sends keys (for example esc, enter, y, ctrl+c) to a worker.
  --close <TARGET...>        Closes workers of this run. Board and conductor blocks are never closed.
                             A worker's worktree stays and is reported under "worktrees";
                             --remove-worktree removes it with the checks of --worktree remove.
  --worktree list|check|remove|prune
                             The worktrees of this run: state, a read-only trial merge of a worker's branch
                             (check <NAME>), safe removal (refused while a live worker
                             uses it, and without --force with uncommitted changes or unmerged commits).
                             Help: {prog} --worktree --help

Run journal (events.jsonl in the bus, append only):
  --report                   A worker's report: result-<NAME>.md with the status line, a checked head
                             (summary, files, checks, gaps, assumptions, questions) and the body, plus a
                             journal event. A missing summary, missing checks for a code profile or a
                             secret refuse it (exit 2) and leave the file as it was.
  --ask "QUESTION"           Records a question (Q1, Q2, ...) and waits for the answer (--timeout SECONDS,
                             default 120): exit 0 with the answer, exit 3 while it is open (--no-wait).
  --answer <QID> <TEXT>      Conductor only: answers an open question; a waiting --ask wakes up at once.
  --ack [TASK@REV|C-ID]      A worker confirms that it took over its task version or a correction.
  --correction [NAME] "TEXT" Conductor only. Delivers directly to the running worker named first, to --targets
                             or, with "TEXT" as the only argument, to all running workers, never over unsent
                             input. A NAME that is not running is refused (exit 2). --no-deliver records only.
                             Confirm corrections with --ack before --report --status done, approved or revision.
  --verdict <BUILDER> --status approved|revision [--finding TEXT ...]
                             A reviewer's report and verdict. --deliver hands a revision of review round 1
                             to the builder as task-<BUILDER>-fix-r1.md; later rounds or open questions
                             go to the conductor.
  --events [--open]          Open questions, open confirmations and the latest journal events.
  A worker cannot run --spawn, --close, --prompt, --successor, --archive, --correction or --answer.

Conductor chat:
  --web                      Open the conductor chat server. See {prog} --web --help

Gallery:
  --show [--replace] [--caption TEXT] [--no-open] PATH...
                             Append media and jump to the first named item in the gallery.
  --gallery [FILE]           Browse media here. Use list --json, remove or prune. See {prog} --gallery --help

Board:
  --board [FILE]             The live board in this terminal: the Markdown checklist of the run (board.md)
                             in up to three columns. It reloads when the file changes, follows the item
                             marked with ⟳ and ticks items off with Space or a click. `- [ ]` is open,
                             `- [x]` done (hidden until you press x), `- [?]` a question for the user.
  --board --open-pane [FILE] Opens the board block at the top right of this Rex window, or points the one
                             that is there at FILE. A conductor does this itself when it starts (auto_open
                             under [board] in config.toml). --toggle-pane shows or hides the block.
  --board list | add [-s SECTION] TEXT | check QUERY | uncheck QUERY | edit | --path
                             Read and change the board from the command line. All keys and the file
                             lookup: {prog} --board --help

Memory (optional, memory_vault in config.toml):
  --memory COMMAND           Shared Markdown wiki for projects, knowledge, concepts and ideas. Use index,
                             search and read before save or move. Check with lint. For a v0.2 vault,
                             start with {prog} --memory migrate --plan. Works without Rex.
  --no-memory                Disable wiki access for the entire run, including workers and handovers.
                             Help: {prog} --memory --help

Context handover:
  --successor                Opens the successor block with focus and starts {prog} --handover there in the
                             same run. By default it reads $BUS_DIR/handover.md and keeps the same conductor
                             client, model and effort. Use --agent, --model or --effort only for an explicit change.
                             The model is the one the conductor really ran last (its transcript), a switch by
                             hand included; otherwise $AH01_MODEL, the run, then [conductor_models].
                             Aliases: --nachfolger; for the file option --handoff.
                             A Solo handover stays Solo.
  --successor --team         Only from Solo, on explicit user request recorded in decisions.md.
                             Codex Solo switches to the default available team conductor (agy or claude).
                             Use --codex to keep Codex. It also stays if neither is enabled and installed.
  --handover [PATH]          Takes over as conductor from PATH (default $BUS_DIR/handover.md). Alias: --handoff.
                             The previous pane becomes "old · <topic>" (German: "alt · <topic>").
  --handover-check [--json]  Checks the predecessor: still working, unsent input, late user messages.
                             needs_takeover flags input to carry forward, even if already answered.
                             --close <old conductor block> stays locked until ready_to_close; --force skips
                             that lock only for a team predecessor. Alias: --handoff-check.
  --continue                 After a crash or a closed block: attaches to the last run of this window and
                             resumes the stored conversation of the conductor. --fresh starts an empty
                             conversation in the same run instead. Alias: --weiter.
  --resume-session <ID>      Resumes exactly this conversation (agy --conversation, claude --resume,
                             codex resume). Without PROMPT nothing is sent.
  --name <TEXT>              Names a new run (conductor start only). The name goes into the run id (up to 28
                             characters). Without it a start at home or in a folder of several projects uses
                             the name of the Rex tab, unless that is a shell or window default, and then the
                             folder name. <state>/projects/ holds readable links to the runs for the file
                             manager, named after the heading of brief.md (which wins), else the project name,
                             the heading of board.md or the topic; a run with none of these gets no link.

Sessions and runs:
  --park                     Before shutting down: saves all Rex sessions, windows, blocks, directories and
                             the conversation ids of all agents to park/rex-park.json in the state directory
                             and then stops the Rex server. If an agent is still working, Rex is not stopped
                             (exit 1) unless --force is given. --no-stop only saves, --dry-run changes nothing.
  --resume-all               After a Rex restart or update, resume agents in their blocks. A current park
                             manifest also restores missing layout. Without a prior --park, or with a stale
                             manifest, use the blocks Rex restored and the saved run and hook records.
                             --file selects one manifest explicitly. --dry-run previews without starting Rex.
                             A parked direct agent may report already_running with a command to resume that
                             conversation by hand. Only provably empty agy restarts can be replaced.
  --archive [TARGET]         Archives a run: only the protocol files stay, everything else moves to $WORK_DIR,
                             and the run is listed in index.md. Refused while anything of the run is alive.
  --bus <PATH>               Sets the bus directory explicitly (--spawn and --successor always pass it).
  --quota, --status          Weekly and 5 hour usage, the configured limits and a recommendation per agent
                             (JSON). An agent at one of its limits is spared until that window resets.
  --models                   Models and effort levels of the agents (JSON; Pi only once enabled or configured).
                             Models of [blocked_models] in config.toml are left out and cannot be started.
  --models --check           What changed: new and removed models since the last --save, successors of blocked
                             models, older generations, conflicts in config.toml. Help: {prog} --models --help

Setup:
  --doctor [--json]          Checks Rex, Python, the agent CLIs, config, skill and hooks.
  --init [--lang en|de] [--agents a,b] [--conductor auto|agy|claude|codex]
         [--quota-limit AGENT=PERCENT|none ...] [--session-limit AGENT=PERCENT|none ...]
         [--handover-threshold PERCENT] [--worker-rotation PERCENT] [--agy-window-tokens TOKENS]
         [--max-workers-in-window N] [--conductor-prefix TEXT] [--memory-vault PATH|none]
         [--auto-update on|off] [--asd-ste100 on|off] [--install-skill] [--install-hooks]
                             Writes config.toml without asking anything. --quota-limit is the weekly
                             limit, --session-limit the limit of the rolling 5 hour window.
                             --asd-ste100 switches the style rule after ASD-STE100 (short, active,
                             clear answers) for conductor, Solo and workers from the next turn.
  --config [--json]          Shows the active configuration, including the editable [roles] list
                             (which agent is preferred for which kind of task).
  --update-agents [--agent agy|claude|codex|pi|all] [--check] [--dry-run] [--force] [--json]
                             Updates the agent CLIs with their own update command, one at a time, with a
                             timeout and a retry cooldown. Codex waits while another Codex session runs
                             (--force overrides). --check only shows versions. Works without Rex. With
                             auto_update = true in [updates] of config.toml it also runs before each start.
  --install-skill [--target claude|codex|agy|all] [--dir PATH] [--lang en|de]
                             Installs the handbook (SKILL.md, DESIGN_AND_CONTENT.md, REVIEW_PROFILES.md,
                             SYSTEM_AND_OPS.md) as a skill.
  --uninstall-skill [--target claude|codex|agy|all]
                             Removes the installed handbook again: only where --install-skill put it,
                             and only files that still are the packaged handbook. Files of your own
                             and edited ones stay. --target names an agent yourself.
  --install-hooks [--target claude|codex|agy|all]
                             Registers the role and context hook with the agent CLIs.
  --uninstall-hooks [--target claude|codex|agy|all]
                             Removes only ah01's own hook command, other hooks stay.
  --lang en|de               Language of this call (otherwise config.toml, default English).
  --version, --help

Examples:
  Conductor (team):
    {prog}
    {prog} --claude --model opus --effort high
    {prog} --agy --model MODEL --effort high "Coordinate the release"

  Solo (one agent, no workers):
    {prog} --solo
    {prog} --solo --codex
    {prog} --solo --codex --model MODEL --effort high
    {prog} --solo --claude --model opus --effort high "Fix bug"
    {prog} --solo --agy --effort high

  Models, resume and parking:
    {prog} --models
    {prog} --continue
    {prog} --park
    {prog} --resume-all
""":
        """Aufruf: {prog} [--solo] [--agy|--claude|--codex|--agent NAME] [--model M] [--effort E] [--handover [PFAD] | --continue] [--fresh] [--no-memory]
            [--resume-session ID] [--name TEXT] [PROMPT...]
       {prog} --spawn <NAME> [--kind agy|claude|codex|pi] [--model M] [--effort E]
            [--direction right|below|left|above] [--block BLOCK_ID] [--cwd ORDNER] [--prompt TEXT]
            [--worktree [--base REF] [--branch NAME]]
       {prog} --list | --workers
       {prog} --watch [NAME|BLOCK_ID ...] [--timeout SEKUNDEN]
       {prog} --read <NAME|BLOCK_ID> [--lines N]
       {prog} --prompt <NAME|BLOCK_ID> [--wait] [--timeout SEKUNDEN] [--force] [--] <TEXT>
       {prog} --send-key <NAME|BLOCK_ID> <TASTE...>
       {prog} --close <NAME|BLOCK_ID...> [--remove-worktree] [--force]
       {prog} --worktree list|check <NAME> [--base REF]|remove <NAME...>|prune [--force] [--json] | --worktree --help
       {prog} --report [--status done|approved|revision|split|question] [--summary TEXT] [--check BEFEHL::EXIT::NOTIZ ...]
       {prog} --ask "FRAGE" [--option TEXT ...] [--no-wait] | --answer <QID> <TEXT> | --ack [AUFTRAG@REV|C-ID]
       {prog} --correction [NAME] "TEXT" [--targets NAME,...] [--no-deliver] | --verdict <BUILDER> --status approved|revision
       {prog} --events [--since SEQ] [--open] [--json]
       {prog} --successor [--team] [--agent agy|claude|codex] [--model M] [--effort E] [--handover PFAD]
       {prog} --handover-check [--json]
       {prog} --quota | --models [--check [--json] [--save] [--exit-on-changes]]
       {prog} --archive [LAUF_ID|ORDNER] [--force]
       {prog} --park [--no-stop] [--force] [--dry-run] [--file PFAD] [--json]
       {prog} --resume-all [--file PFAD] [--session LABEL|ID] [--dry-run] [--json]
       {prog} --board [DATEI] | --board --open-pane|--toggle-pane|--path [DATEI]
       {prog} --board list [DATEI] | add [-s ABSCHNITT] TEXT | check SUCHTEXT | uncheck SUCHTEXT | edit | --help
       {prog} --memory init|index|search|read|links|recent|save|move|schema|lint|reindex|status|migrate ... | --memory --help
       {prog} --update-agents [--agent agy|claude|codex|pi|all] [--check] [--dry-run] [--force] [--json]
       {prog} --doctor | --init | --config | --install-skill | --uninstall-skill | --install-hooks
       {prog} --uninstall-hooks | --version | --help

Ohne Befehl startet {prog} den Dirigenten im aktuellen Rex-Block. Jeder frische Start legt einen neuen Lauf
in der Ablage an (Standard ~/.local/state/ah01/runs/<lauf-id>/). Dieser Ordner ist der Bus: Er wird als
$BUS_DIR exportiert und enthält brief.md, decisions.md, board.md, task-<name>.md, result-<name>.md und handover.md.
$WORK_DIR (~/.local/state/ah01/work/<lauf-id>, neben runs/, übersteht einen Neustart) ist für Builds, Klone
und anderes Arbeitsmaterial.
--handover, --successor und --continue führen denselben Lauf weiter.

Solo: Ein Client arbeitet selbst. Codex eignet sich uneingeschränkt für Solo. Vor wörtlichen Clientnamen steht --.
  {prog} --solo
  {prog} --solo --codex "Fehler beheben"
  {prog} --solo --agy --model MODELL --effort high

Agent (Standard: default_conductor aus config.toml, sonst der erste installierte aus agy, claude, codex):
  --agy | --claude | --codex   Antigravity, Claude Code oder Codex
  --agent <NAME>, --kind <NAME>  dasselbe als Option mit Wert
  --model <NAME>               Modell für Dirigent, --spawn und --successor (Liste: {prog} --models)
                               ein Dirigent ohne --model: [conductor_models] der config.toml
  --effort <STUFE>             low, medium, high, xhigh, max oder ultra. ultra heißt bei claude xhigh plus
                               ultracode, bei agy und pi max und bei codex ultra, wenn das Modell es anbietet.
  Empfohlene Dirigenten sind agy und claude. Codex ist ein starker Worker und Reviewer (Backend, Shell,
  Sicherheits- und Code-Review), aber als nativer Dirigent nicht empfohlen.
  Gestartet werden nur Agenten, die in enabled_agents der config.toml stehen.
  Pi (--pi, --kind pi) ist optional und arbeitet nur als Worker für lokale oder eigene Modelle: in
  enabled_agents einschalten, dann --spawn NAME --kind pi --model provider/modell (oder default_model in
  [pi]). Pi dirigiert nie und ist kein Nachfolger.

Worker:
  --spawn <NAME>             Öffnet einen sichtbaren Worker-Block ohne Fokuswechsel, startet dort den Agenten
                             und trägt ihn in die Registry des Laufs ein. Der Dirigent behält mindestens 60 %
                             Breite. Standardmäßig bilden sechs Worker ein 2×3-Raster unter dem Board. Weitere
                             Worker öffnen sich ab der eingestellten Grenze im Tab "<Thema> workers".
                             NAME ist kurz und sprechend (audit-web, review-api); eine bloße Nummer wird abgelehnt.
                             --worktree startet ihn in einem eigenen Git-Worktree $WORK_DIR/wt-<NAME> auf
                             dem neuen Branch ah01/<NAME> (oder --branch) ab HEAD (oder --base) des
                             Repositorys um --cwd. Bestehende Branches und Ordner werden nie überschrieben.
  --list, --workers          Alle Worker mit Status, Modell, Effort und Kontext als JSON. Rein lesend.
                             Status: working, idle, done, blocked, unknown oder error (Abfrage gescheitert
                             oder Client-Fehler).
                             context_percent ist gemessen, nie geschätzt; context_status ist ok oder unknown.
  --watch [ZIEL ...]         Überwacht Worker (ohne ZIEL: alle Worker des Laufs) und kehrt sofort mit Exit 0
                             und einer JSON-Übersicht zurück bei: Frage oder Bestätigungsdialog im sichtbaren
                             Text, RÜCKFRAGE (im Block oder als erste Zeile von result-<name>.md), done oder
                             blocked, working -> idle, neuem result-<name>.md (2 s stabil), Worker-Kontext an
                             der Rotations-Schwelle aus config.toml, einer neuen Komprimierung, einem
                             Fehler, den der Client selbst meldet (keine gescheiterte Abfrage), oder einer
                             Nutzungs- oder Rate-Limit-Meldung des Clients auf dem Bildschirm eines
                             stehenden Workers (rate_limit: sein Paket auf einen anderen freien Client
                             umhängen).
                             Meldet freie Worker-Plätze in diesem Fenster und geparkte Board-Punkte, auch bei Timeout.
                             --timeout SEKUNDEN (Standard 300, höchstens 3600); bei Ablauf: Exit 124.
  --read <ZIEL> [--lines N]  Die letzten N sichtbaren Zeilen eines Workers (Standard 40).
  --prompt <ZIEL> <TEXT>     Sendet Text und Enter an einen Worker. Mehrzeiler gehen in einem Stück als Paste.
                             --wait bestätigt die Annahme: Erfolg (Exit 0, accepted true) ist nur ein frischer
                             Übergang nach dem Versand, etwa idle -> working. Bleibt er aus (--timeout
                             SEKUNDEN, Standard 10): Exit 1. Der Text wird nie ein zweites Mal gesendet.
                             Text, der mit -- beginnt, hinter ein eigenes -- setzen.
                             Steht im Eingabefeld des Ziels ungesendeter Text, wird nichts gesendet (Exit 3,
                             reason composer_busy); --force sendet trotzdem.
  --send-key <ZIEL> <TASTE...>  Sendet Tasten (etwa esc, enter, y, ctrl+c) an einen Worker.
  --close <ZIEL...>          Schließt Worker dieses Laufs. Board- und Dirigenten-Blöcke werden nie geschlossen.
                             Der Worktree eines Workers bleibt und wird unter "worktrees" gemeldet;
                             --remove-worktree entfernt ihn mit den Prüfungen von --worktree remove.
  --worktree list|check|remove|prune
                             Die Worktrees dieses Laufs: Zustand, rein lesender Probe-Merge des Worker-Branches
                             (check <NAME>), sicheres Entfernen (verweigert, solange ein
                             lebender Worker ihn nutzt, und ohne --force bei uncommitteten Änderungen oder
                             ungemergten Commits). Hilfe: {prog} --worktree --help

Lauf-Journal (events.jsonl im Bus, nur anhängend):
  --report                   Bericht eines Workers: result-<NAME>.md mit Statuszeile, geprüftem Kopf
                             (summary, files, checks, gaps, assumptions, questions) und Text, dazu ein
                             Journal-Ereignis. Fehlende Zusammenfassung, fehlende Checks bei einem Code-Profil
                             oder ein Geheimnis lehnen ihn ab (Exit 2), die Datei bleibt dann unverändert.
  --ask "FRAGE"              Hält eine Frage fest (Q1, Q2, ...) und wartet auf die Antwort (--timeout SEKUNDEN,
                             Standard 120): Exit 0 mit der Antwort, Exit 3, solange sie offen ist (--no-wait).
  --answer <QID> <TEXT>      Nur Dirigent: beantwortet eine offene Frage; ein wartendes --ask wacht sofort auf.
  --ack [AUFTRAG@REV|C-ID]   Ein Worker bestätigt, dass er seine Auftragsfassung oder eine Korrektur übernommen hat.
  --correction [NAME] "TEXT" Nur Dirigent. Stellt direkt an den zuerst genannten laufenden Worker, an --targets
                             oder, mit "TEXT" als einzigem Argument, an alle laufenden Worker zu. Schützt
                             ungesendete Eingaben. Läuft NAME nicht, bricht der Befehl ab (Exit 2).
                             --no-deliver protokolliert nur.
                             Vor --report --status done, approved oder revision Korrekturen mit --ack bestätigen.
  --verdict <BUILDER> --status approved|revision [--finding TEXT ...]
                             Bericht und Urteil eines Reviewers. --deliver gibt eine Nachbesserung der Review-Runde 1
                             als task-<BUILDER>-fix-r1.md direkt an den Builder; spätere Runden oder offene
                             Fragen gehen an den Dirigenten.
  --events [--open]          Offene Fragen, offene Bestätigungen und die letzten Journal-Ereignisse.
  Ein Worker darf --spawn, --close, --prompt, --successor, --archive, --correction und --answer nicht ausführen.

Dirigenten-Chat:
  --web                      Chatserver für aktive Dirigenten starten. Hilfe unter {prog} --web --help

Galerie:
  --show [--replace] [--caption TEXT] [--no-open] PFAD...
                             Medien anhängen und zum ersten genannten Eintrag springen.
  --gallery [DATEI]          Medien hier ansehen. Befehle: list --json, remove, prune. Hilfe: {prog} --gallery --help

Board:
  --board [DATEI]            Das Live-Board in diesem Terminal: die Markdown-Checkliste des Laufs (board.md)
                             in bis zu drei Spalten. Es lädt neu, sobald sich die Datei ändert, folgt dem
                             mit ⟳ markierten Punkt und hakt Punkte mit Leertaste oder Klick ab. `- [ ]` ist
                             offen, `- [x]` erledigt (ausgeblendet, bis du x drückst), `- [?]` eine
                             Rückfrage an den Nutzer.
  --board --open-pane [DATEI]  Öffnet den Board-Block oben rechts in diesem Rex-Fenster oder stellt den
                             vorhandenen auf DATEI um. Ein Dirigent tut das beim Start selbst (auto_open
                             unter [board] in der config.toml). --toggle-pane blendet den Block ein oder aus.
  --board list | add [-s ABSCHNITT] TEXT | check SUCHTEXT | uncheck SUCHTEXT | edit | --path
                             Das Board von der Kommandozeile lesen und ändern. Alle Tasten und die
                             Dateisuche: {prog} --board --help

Gedächtnis (optional, memory_vault in der config.toml):
  --memory BEFEHL            Gemeinsames Markdown-Wiki für Projekte, Wissen, Konzepte und Ideen.
                             Vor save oder move mit index, search und read nachschlagen. Mit lint prüfen.
                             Bei v0.2 zuerst {prog} --memory migrate --plan ausführen. Läuft ohne Rex.
  --no-memory                Wiki-Zugriff für den ganzen Lauf samt Workern und Übergaben deaktivieren.
                             Hilfe: {prog} --memory --help

Kontext-Handover:
  --successor                Öffnet den Nachfolger-Block mit Fokus und startet dort {prog} --handover im
                             selben Lauf. Standardmäßig liest er $BUS_DIR/handover.md und übernimmt Dirigenten-Client,
                             Modell und Denkstufe. Nutze --agent, --model oder --effort nur für einen
                             ausdrücklichen Wechsel.
                             Das Modell ist das zuletzt wirklich gelaufene (aus dem Transkript), auch nach einem
                             Wechsel von Hand; sonst $AH01_MODEL, der Lauf, dann [conductor_models].
                             Aliase: --nachfolger; für die Datei-Option --handoff.
                             Eine Solo-Übergabe bleibt Solo.
  --successor --team         Nur aus Solo auf ausdrücklichen, in decisions.md vermerkten Nutzerwunsch.
                             Codex Solo wechselt zum verfügbaren Standard-Team-Dirigenten (agy oder claude).
                             Mit --codex oder ohne aktivierte und installierte Alternative bleibt Codex.
  --handover [PFAD]          Übernimmt als Dirigent aus PFAD (Standard $BUS_DIR/handover.md). Alias: --handoff.
                             Das bisherige Pane heißt danach "alt · <Thema>" (Englisch: "old · <Thema>").
  --handover-check [--json]  Prüft den Vorgänger: arbeitet noch, ungesendete Eingabe, späte Nutzernachrichten.
                             needs_takeover meldet zu übernehmende Eingaben, auch bereits beantwortete.
                             --close <alter Dirigenten-Block> bleibt bis ready_to_close gesperrt; --force
                             umgeht diese Sperre nur bei einem Team-Vorgänger. Alias: --handoff-check.
  --continue                 Nach Absturz oder geschlossenem Block: hängt sich an den letzten Lauf dieses
                             Fensters und nimmt das gespeicherte Gespräch des Dirigenten wieder auf. --fresh
                             startet stattdessen ein leeres Gespräch im selben Lauf. Alias: --weiter.
  --resume-session <ID>      Nimmt genau dieses Gespräch wieder auf (agy --conversation, claude --resume,
                             codex resume). Ohne PROMPT wird nichts gesendet.
  --name <TEXT>              Benennt einen neuen Lauf (nur beim Dirigenten-Start). Der Name steckt in der Lauf-ID
                             (bis 28 Zeichen). Ohne ihn nimmt ein Start im Home-Ordner oder in einem Ordner mit
                             mehreren Projekten den Namen des Rex-Tabs, außer er ist eine Shell oder ein
                             Fenster-Standardname, dann den Ordnernamen. <Ablage>/projects/ enthält lesbare Links
                             auf die Läufe für den Dateimanager, benannt nach der Überschrift der brief.md (hat
                             Vorrang), sonst nach Projektname, Board-Überschrift oder Thema; ein Lauf ohne
                             all das bekommt keinen Link.

Sessions und Läufe:
  --park                     Vor dem Herunterfahren: sichert alle Rex-Sessions, Fenster, Blöcke, Ordner und
                             die Gesprächs-IDs aller Agenten nach park/rex-park.json in der Ablage und stoppt
                             danach den Rex-Server. Arbeitet noch ein Agent, wird Rex nicht gestoppt (Exit 1),
                             außer mit --force. --no-stop sichert nur, --dry-run ändert nichts.
  --resume-all               Nach Rex-Neustart oder Update Agenten in ihren Blöcken fortsetzen. Ein aktuelles
                             Park-Manifest stellt auch fehlende Fenster und Blöcke wieder her. Ohne vorheriges
                             --park oder bei veraltetem Manifest nutzt ah01 die von Rex wiederhergestellten
                             Blöcke und die Lauf- und Hook-Daten. --file wählt ein bestimmtes Manifest aus.
                             --dry-run zeigt die Vorschau, ohne Rex zu starten. Bei einem direkt gestarteten
                             geparkten Agenten kann already_running einen Befehl zum Fortsetzen von Hand
                             enthalten. Nur nachweislich leere agy-Neustarts können ersetzt werden.
  --archive [ZIEL]           Schließt einen Lauf ab: Nur die Protokolldateien bleiben, alles andere wandert
                             nach $WORK_DIR, und der Lauf steht in index.md. Abgelehnt, solange etwas lebt.
  --bus <PFAD>               Setzt den Bus-Ordner ausdrücklich (--spawn und --successor übergeben ihn immer).
  --quota, --status          Wochen- und 5-Stunden-Nutzung, die konfigurierten Grenzen und eine Empfehlung
                             je Agent (JSON). Ein Agent an einer seiner Grenzen wird geschont, bis das
                             Fenster zurückgesetzt ist.
  --models                   Modelle und Effort-Stufen der Agenten (JSON; Pi erst, wenn aktiviert oder konfiguriert).
                             Modelle aus [blocked_models] in config.toml fehlen hier und lassen sich nicht starten.
  --models --check           Was sich geändert hat: neue und entfernte Modelle seit dem letzten --save, Nachfolger
                             gesperrter Modelle, ältere Generationen, Widersprüche in config.toml.
                             Hilfe: {prog} --models --help

Einrichtung:
  --doctor [--json]          Prüft Rex, Python, die Agenten-CLIs, Config, Skill und Hooks.
  --init [--lang en|de] [--agents a,b] [--conductor auto|agy|claude|codex]
         [--quota-limit AGENT=PROZENT|none ...] [--session-limit AGENT=PROZENT|none ...]
         [--handover-threshold PROZENT] [--worker-rotation PROZENT] [--agy-window-tokens TOKENS]
         [--max-workers-in-window N] [--conductor-prefix TEXT] [--memory-vault PFAD|none]
         [--auto-update on|off] [--asd-ste100 on|off] [--install-skill] [--install-hooks]
                             Schreibt die config.toml ohne Rückfragen. --quota-limit ist die
                             Wochengrenze, --session-limit die Grenze des rollierenden 5-Stunden-Fensters.
                             --asd-ste100 schaltet die Stilregel nach ASD-STE100 (kurze, aktive, klare
                             Antworten) für Dirigent, Solo und Worker ab dem nächsten Turn.
  --config [--json]          Zeigt die aktive Konfiguration, einschließlich der editierbaren
                             [roles]-Liste (welcher Agent für welche Aufgabenart bevorzugt wird).
  --update-agents [--agent agy|claude|codex|pi|all] [--check] [--dry-run] [--force] [--json]
                             Aktualisiert die Agenten-CLIs nacheinander mit ihrem eigenen Update-Befehl,
                             mit Zeitlimit und Wartezeit nach Fehlschlägen. Codex wartet, solange eine
                             andere Codex-Session läuft (--force übergeht das). --check zeigt nur
                             Versionen. Geht auch ohne Rex. Mit auto_update = true in [updates] der
                             config.toml läuft es auch vor jedem Start.
  --install-skill [--target claude|codex|agy|all] [--dir PFAD] [--lang en|de]
                             Installiert das Handbuch (SKILL.md, DESIGN_AND_CONTENT.md, REVIEW_PROFILES.md,
                             SYSTEM_AND_OPS.md) als Skill.
  --uninstall-skill [--target claude|codex|agy|all]
                             Entfernt das installierte Handbuch wieder: nur dort, wohin --install-skill
                             es gelegt hat, und nur Dateien, die noch das mitgelieferte Handbuch sind.
                             Eigene und bearbeitete Dateien bleiben. Mit --target nennst du einen
                             Agenten selbst.
  --install-hooks [--target claude|codex|agy|all]
                             Registriert den Rollen- und Kontext-Hook bei den Agenten-CLIs.
  --uninstall-hooks [--target claude|codex|agy|all]
                             Entfernt nur den eigenen Hook-Befehl von ah01, andere Hooks bleiben.
  --lang en|de               Sprache dieses Aufrufs (sonst config.toml, Standard Englisch).
  --version, --help

Beispiele:
  Dirigent (Team):
    {prog}
    {prog} --claude --model opus --effort high
    {prog} --agy --model MODELL --effort high "Koordiniere das Release"

  Solo (ein Agent, ohne Worker):
    {prog} --solo
    {prog} --solo --codex
    {prog} --solo --codex --model MODELL --effort high
    {prog} --solo --claude --model opus --effort high "Fehler beheben"
    {prog} --solo --agy --effort high

  Modelle, Fortsetzen und Parken:
    {prog} --models
    {prog} --continue
    {prog} --park
    {prog} --resume-all
""",
}
