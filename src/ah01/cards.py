"""The texts of all role cards and context notices, in English and German. This is the only place
where they are written down.

The hook injects them into the agents (hook.py). When no working hook is registered for a client,
the launcher delivers the same card itself (core.start), so a role is never missing: Claude Code gets
it through --append-system-prompt, agy and codex in front of the first prompt.
Both ways build a worker's card with task_worker_card(): which task file counts, whether the worker
is a reviewer and what the review is checked against is decided here, once.

A card stays short on purpose: role, paths, quota and the core rules. Everything else is in the
handbook (skills/SKILL.md), which the conductor reads once per conversation, and in the on-demand guides
next to it (DESIGN_AND_CONTENT, SYSTEM_AND_OPS). In a normal follow-up turn the conductor only gets the
two line turn card (conductor_turn_card).
"""
import json
import math
import os
import re
import time

from . import agents, config, i18n, protocol, runs

REVIEWER_SUFFIXES = ("-reviewer", "-auditor", "-check")
TASK_REF_RE = re.compile(r"task-[A-Za-z0-9._-]+?\.md")

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_FILES = {
    "en": ("SKILL.md", "DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SYSTEM_AND_OPS.md"),
    "de": ("SKILL.de.md", "DESIGN_AND_CONTENT.de.md", "REVIEW_PROFILES.de.md", "SYSTEM_AND_OPS.de.md"),
}


def _lang(lang=None):
    return lang if lang in i18n.LANGUAGES else i18n.language()


def skill_file(lang=None):
    """The handbook shipped with the package, in the active language."""
    return os.path.join(PACKAGE_DIR, "skills", SKILL_FILES[_lang(lang)][0])


def design_guide_file(lang=None):
    """The on-demand design, UI, media and content guide, in the active language."""
    return os.path.join(PACKAGE_DIR, "skills", SKILL_FILES[_lang(lang)][1])


def review_profiles_file(lang=None):
    return os.path.join(PACKAGE_DIR, "skills", SKILL_FILES[_lang(lang)][2])


def ops_guide_file(lang=None):
    """The on-demand guide for servers, hardware, OS setup, audits and destructive or blocking steps,
    in the active language."""
    return os.path.join(PACKAGE_DIR, "skills", SKILL_FILES[_lang(lang)][3])


def in_bus(path, bus_dir):
    """File name instead of path for files directly in the bus: the bus is already in the card header."""
    return os.path.basename(path) if bus_dir and os.path.dirname(path) == bus_dir.rstrip("/") else path


def brief_name(bus_dir):
    """File name of the brief in this bus: brief.md, or steckbrief.md in a run that already has that
    one (protocol.bus_file). Every card names the file that is really there."""
    return os.path.basename(protocol.bus_file(bus_dir, protocol.BRIEF_FILE)) if bus_dir else protocol.BRIEF_FILE


# ---------------------------------------------------------------------------
# Quota line of the conductor card
# ---------------------------------------------------------------------------

SESSION_HINT_PERCENT = 80  # from here on the 5 hour window is worth a note, also below its limit


def session_hint(info, limit, german=False, now=None):
    """The short note on the 5 hour window and on a limit the client reported, for the quota line of
    one agent, or "".

    The 5 hour window only appears when it matters: its usage is at SESSION_HINT_PERCENT or at the
    configured session limit, or the client reported that very window as full. Its reset time follows
    when the snapshot names it. A window whose reset has passed is no longer mentioned.

    A reported limit is named by what it belongs to (rate_limit_scope) and only ever with the reset of
    that: `weekly limit` with the end of the week, `workspace limit` without a time, because no window
    ends it. It stays in the line until the snapshot's rate_limit_until has passed, whatever the
    5 hour window does in the meantime. A snapshot without these two fields (written by an older
    version) is read as before: the reported limit counts as one of the 5 hour window."""
    now = time.time() if now is None else now
    reset_at = runs.epoch(info.get("session_reset_at"))
    window_open = reset_at is None or now < reset_at
    try:
        percent = float(info.get("session_percent"))
    except (TypeError, ValueError):
        percent = None
    if percent is not None and not math.isfinite(percent):
        percent = None
    reached = info.get("rate_limit_reached") is True
    scope = info.get("rate_limit_scope") if reached else None
    scope = scope if scope in ("week", "5h", "workspace") else ""
    until = runs.epoch(info.get("rate_limit_until"))
    if reached and (now >= until if until is not None else not scope and not window_open):
        reached = False  # the snapshot is from before the end of that limit
    high = percent is not None and percent >= min(SESSION_HINT_PERCENT, limit or SESSION_HINT_PERCENT)
    resets = "Reset" if german else "resets"
    parts = []
    window_named = window_open and percent is not None and (high or (reached and scope in ("5h", "")))
    if window_named:
        parts.append(f"5h {int(round(percent))}%" + (f" {resets} {runs.clock(reset_at, now)}" if reset_at else ""))
    if reached and scope == "workspace":
        parts.append("Workspace-Limit" if german else "workspace limit")
    elif reached and scope == "week":
        week_reset = runs.epoch(info.get("weekly_reset_at"))
        parts.append(("Wochenlimit" if german else "weekly limit")
                     + (f" {resets} {runs.clock(week_reset, now)}" if week_reset and now < week_reset else ""))
    elif reached and not window_named:
        if scope == "5h":
            parts.append("5h-Limit" if german else "5h limit")
        else:
            parts.append("Rate-Limit" if german else "rate limit")
    return ", ".join(parts)


def quota_line(bus_dir, launcher="ah01", cfg=None, lang=None):
    """One line with the weekly usage and the configured limit of every enabled agent, from the quota
    snapshot of the run (.runtime/quota.json). A short note follows where the 5 hour window is high or
    at its limit, or where the client reported a limit (session_hint), for example `claude 37% (limit
    70, 5h 94% resets 16:00)` or `codex 96% (limit 85, workspace limit)`."""
    cfg = config.load() if cfg is None else cfg
    german = _lang(lang) == "de"
    try:
        with open(runs.runtime_path(bus_dir, "quota.json"), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = None
    parts = []
    for kind in agents.VALID_AGENTS:
        if not cfg.is_enabled(kind):
            continue
        limit = cfg.quota_limit(kind)
        info = data.get(kind) if isinstance(data, dict) and isinstance(data.get(kind), dict) else {}
        short = session_hint(info, cfg.session_limit(kind), german)
        if limit is None and not short and kind in agents.WORKER_ONLY_AGENTS:
            continue   # Pi has no usage source: without a limit the line has nothing to say about it
        if limit is None:
            parts.append(f"{kind} {'ohne Grenze' if german else 'no limit'}" + (f" ({short})" if short else ""))
            continue
        try:
            used = str(int(round(float(info.get("weekly_percent"))))) + "%"
        except (TypeError, ValueError):
            used = "?%"
        parts.append(f"{kind} {used} ({'Grenze' if german else 'limit'} {limit}{', ' + short if short else ''})")
    line = " · ".join(parts)
    if data is None:
        line += f" · {'Stand unbekannt' if german else 'usage unknown'} ({launcher} --quota)"
    return line


# ---------------------------------------------------------------------------
# Role cards
# ---------------------------------------------------------------------------

def language_reminder(lang=None):
    if _lang(lang) == "de":
        return "[AH01 | Sprache: Antworte dem Nutzer auf Deutsch.]"
    return "[AH01 | Language: Reply to the user in English.]"


def start_prompt_line(lang=None):
    if _lang(lang) == "de":
        return (f"{protocol.START_PROMPTS['de']}: Handbuch lesen, dann nur 2 Zeilen (Quota, bereit); "
                "noch kein Steckbrief/Projekt-Scan, keine anderen Läufe.")
    return (f"{protocol.START_PROMPTS['en']}: read the handbook, then 2 lines only (quota, ready); "
            "no brief/project scan, no other runs yet.")


def _gallery_status(summary, lang):
    if not summary:
        return ""
    de = lang == "de"
    votes = f"{summary['up']} ▲, {summary['down']} ▼"
    status = ""
    if summary["completed"]:
        status = f"Bewertung fertig ({votes})" if de else f"review done ({votes})"
        notes = summary["notes"]
        if notes:
            unit = ("Notiz" if notes == 1 else "Notizen") if de else ("note" if notes == 1 else "notes")
            status += f" +{notes} {unit}"
    elif summary["up"] or summary["down"] or summary["notes"]:
        status = votes + (" (offen)" if de else " (in progress)")
    total = summary["total"]
    if total > protocol.GALLERY_CROWDED_THRESHOLD:
        advice = (f"{total} Bilder: --show --replace oder --gallery remove nutzen" if de else
                  f"{total} items: use --show --replace or --gallery remove")
        status = f"{status} ({advice})" if status else advice
    return (" · Galerie: " if de else " · Gallery: ") + status if status else ""


# The reply rule of the start card and of every turn anchor, one sentence per language so both stay
# the same: brief without filler and without an unasked tech dump, checked inside, but every concrete
# name, consequence and the next step or the options named, and no announcements about the style.
REPLY_RULE = {
    "de": "Knapp, kein Gelaber, kein ungefragter Technik-Dump: intern prüfen; alle Namen, Folgen, "
          "nächsten Schritt/Optionen nennen, keine Stilansagen.",
    "en": "Brief, no filler, no unasked tech dump: check internally; give all names, consequences, "
          "next step/options; no style remarks.",
}
# The same rule for the German turn anchor with Pi enabled: "kein Gelaber, kein ungefragter Technik-Dump"
# folded into "kein Gelaber/ungefragter Technik-Dump", word for word the same duties.
REPLY_RULE_SHORT_DE = ("Knapp, kein Gelaber/ungefragter Technik-Dump: intern prüfen; alle Namen, Folgen, "
                       "nächsten Schritt/Optionen nennen, keine Stilansagen.")


def _conductor_header(bus_dir, board_file, quota, get_ready, cfg, lang):
    """The live header line of every conductor card: bus, board (with parked items), quota, gallery."""
    board = in_bus(board_file, bus_dir) if board_file else board_file
    if board_file and not get_ready:
        active, parked = protocol.board_counts(board_file)
        if parked:
            board = f"{board} ({active}/{cfg.max_workers_in_window} ⟳, {parked} {'geparkt' if lang == 'de' else 'parked'})"
    gallery_status = ""
    if bus_dir and not get_ready:
        gallery_path = protocol.bus_file(bus_dir, protocol.GALLERY_FILE)
        gallery_status = _gallery_status(protocol.gallery_review_summary(gallery_path), lang)
    return f"[AH01 | Bus: {bus_dir} | Board: {board} | Quota: {quota}{gallery_status}]"


def conductor_card(bus_dir, board_file, quota, first, get_ready=False, launcher="ah01", cfg=None, lang=None):
    """Card of the conductor. `first` gives the full start card (session start, compaction, handover,
    changed handbook); without it only the two line turn card follows (conductor_turn_card), because
    agy repeats the card in every turn and a long one there only turns into noise. `get_ready` adds the
    short start-up instruction of a fresh conductor.

    The start card names the rules that must never slip and points to the handbook and the two
    on-demand guides next to it; everything else is written down there, not here."""
    cfg = config.load() if cfg is None else cfg
    lang = _lang(lang)
    if not first:
        card = conductor_turn_card(bus_dir, board_file, quota, launcher, cfg, lang)
        return card + "\n" + start_prompt_line(lang) if get_ready else card
    header = _conductor_header(bus_dir, board_file, quota, get_ready, cfg, lang)
    brief = brief_name(bus_dir)
    enabled = ", ".join(cfg.enabled_agents)
    # A worker-only agent (pi) lengthens the list: its rule 4 drops the verb to stay within the budget.
    # Without one the card is the same as ever.
    short_pick = any(kind in agents.WORKER_ONLY_AGENTS for kind in cfg.enabled_agents)
    slots = cfg.max_workers_in_window
    design, ops = (os.path.basename(path) for path in (design_guide_file(lang), ops_guide_file(lang)))
    if lang == "de":
        lines = [
            header,
            f"Du bist der Dirigent. Antworte immer auf Deutsch. {REPLY_RULE['de']} "
            f"Handbuch: {skill_file(lang)}. Lies es einmal ganz. UI, Design, Medien, Texte -> "
            f"{design}; Server, Hardware, OS-Setup, Audits, Löschen, Sperren -> {ops}.",
            f"1. Erst Steckbrief ({brief}), echter Build-/Prüf-/Vorschauweg in jeden Auftrag; "
            f"Vorgaben/Korrekturen sofort in {protocol.DECISIONS_FILE}.",
            "2. Aufträge, Pflichtteile, eigene Fixes durchziehen, nicht zerfragen; RÜCKFRAGE nur bei offener Wahl, "
            "Fehlendem, Risiko; Unverständnis = harter Stopp, erst erklären/zeigen. Belegpflicht: nie raten, auch nach "
            "Widerlegung; Web/Doku ≠ Ist; „ungenutzt/tot/sicher“ nur mit Messbeleg, Teil-Messung nie "
            "verallgemeinern, Messlücken nennen; Sperren/Löschen nur mit Nutzungsbeleg. "
            "Kein Nutzer-Test auf Verdacht: selbst belegen/fixen.",
            "3. Code, Builds, Deploys, Bilder delegieren (task-<name>.md), außer auf Zuruf. Vorlagen ganz erfassen, "
            f"vor Varianten-Fan-out Go holen. Freie Plätze (max. {slots}) sofort parallel (--worktree unter "
            "$WORK_DIR), nie hinter laufende Worker.",
            f"4. {enabled}: nach [roles]/Quota{'' if short_pick else ' wählen'}, keine Bilder mit claude.",
            "5. Nutzerarbeit nie ungefragt überschreiben. Spur 1 nur harmlose Routine/Mini-Fixes (SELBST-CHECK: "
            "am Ziel); Logik-/Layout-/Geräte-/Sicherheitsrisiko -> Spur 2 (Cross-Model, STATUS: ABGENOMMEN "
            "nur für Geprüftes, Dry-Run ≠ Live-/Fehlerpfad). Live erst nach Prüfung am echten Ziel "
            f"(kein localhost für Server). Bilder nur via `{launcher} --show`, `open`/`xdg-open` nur auf Zuruf.",
            f"6. Nach dem Batch `{launcher} --watch`, auch bei Timeout Geparktes/freie Plätze prüfen. Lange "
            "Antwort/Krise: unten eigene Zeile `Fazit:`, eigenständig ohne Rückverweis: 1-2 "
            "Sätze Stand + URL, offene Entscheidungen nummeriert im Klartext (Vorschlag nur belegt), "
            "nichts doppeln, kein Datei-/Flag-/Commit-Salat.",
        ]
    else:
        lines = [
            header,
            f"You are the conductor. Always reply in English. {REPLY_RULE['en']} "
            f"Handbook: {skill_file(lang)}. Read it once in full. First: UI, design, media, copy -> {design}; "
            f"servers, hardware, OS setup, audits, deleting, blocking -> {ops}.",
            f"1. Brief ({brief}) first, real build/check/preview path in every task; log instructions/corrections "
            f"in {protocol.DECISIONS_FILE} at once.",
            "2. Finish tasks, required parts, own fixes, don't over-ask; QUESTION only on open choice, missing "
            "input, risk; user confused = hard stop, explain/show first. Evidence first: never guess, not even once "
            "refuted; web/docs ≠ real state; \"unused\"/\"dead\"/\"safe\" only with measured evidence, never "
            "generalize partial measurements, name gaps; block/delete only with usage evidence. No user tests on "
            "guesses: verify, fix yourself first.",
            "3. Delegate code, builds, deploys, images (task-<name>.md) unless asked to build. Capture templates in "
            f"full, get a go before a variant fan-out. Fill free slots (max {slots}) now in parallel (--worktree "
            "under $WORK_DIR), never queue behind workers.",
            f"4. {enabled}: by [roles]/quota; no images with claude." if short_pick else
            f"4. Pick from {enabled} by [roles]/quota; no images with claude.",
            "5. Never overwrite user work unasked. Track 1 only harmless routine/mini fixes (SELF-CHECK: on "
            "target); logic/layout/device/security risk -> Track 2 (cross-model, STATUS: APPROVED only for "
            "checked scope, dry run ≠ live/error path). Live only after checking the real target (no "
            f"localhost for servers). Images only via `{launcher} --show`, `open`/`xdg-open` only when asked.",
            f"6. Run `{launcher} --watch` after the batch, check parked items/free slots even on timeout. Long "
            "answers/incidents: self-contained `Bottom line:` line at the bottom, no pointing back; 1-2 status "
            "sentences + URL, open decisions numbered in plain language (advice only with evidence), no duplicates, "
            "no file/flag/commit clutter.",
        ]
    vault = config.memory_vault_path(cfg)
    if vault:
        lines.append(memory_line(vault, launcher, lang))
    if get_ready:
        lines.append(start_prompt_line(lang))
    return "\n".join(lines)


def conductor_turn_card(bus_dir, board_file, quota, launcher="ah01", cfg=None, lang=None):
    """The two line card of a normal follow-up turn: the live header and one anchor for the rules that
    slip first (brevity, evidence, delegation, images, the bottom line). The full start card returns with every
    session start, compaction, handover and handbook change."""
    cfg = config.load() if cfg is None else cfg
    lang = _lang(lang)
    header = _conductor_header(bus_dir, board_file, quota, False, cfg, lang)
    vault = config.memory_vault_path(cfg)
    # With a worker-only agent (pi) enabled the German anchor folds two of its reply duties into one, so
    # the worst case (64 character bus, ah01-test, quota warnings, 98 character vault) stays within budget.
    # Without one the card is the same as ever.
    short = any(kind in agents.WORKER_ONLY_AGENTS for kind in cfg.enabled_agents)
    if lang == "de":
        reply = REPLY_RULE_SHORT_DE if short else REPLY_RULE["de"]
        anchor = (f"Dirigent, Deutsch. {reply} Durchziehen, nie zerfragen; Unverständnis: Stopp; "
                  f"nie raten, Web ≠ Ist, Lücken nennen; parallel delegieren; Bilder `{launcher} --show`, "
                  "nie ungefragt `open`; lang/Krise: eigenständig `Fazit:` unten.")
        memory = f" Gedächtnis: {vault}." if vault else ""
    else:
        anchor = (f"Conductor, English. {REPLY_RULE['en']} Finish tasks, don't over-ask; confusion = stop; "
                  f"never guess, web ≠ reality, name gaps; delegate, parallel; images `{launcher} --show`, "
                  "never `open` unasked; long/incident: standalone `Bottom line:` last.")
        memory = f" Memory: {vault}." if vault else ""
    return header + "\n" + anchor + memory


def memory_line(vault, launcher="ah01", lang=None):
    """One line about the shared memory, only in the card of a conductor with memory_vault configured."""
    if _lang(lang) == "de":
        return (f"Gedächtnis: {vault}. Vor neuer Arbeit kurz `{launcher} --memory recent` bzw. `search <Begriff>` "
                f"nachschlagen; echte Meilensteine, Entscheidungen und Stolperfallen sofort knapp per "
                f"`{launcher} --memory log --title ... --project ... --kind ...` mit [[Wikilinks]] eintragen "
                "(kein Rauschen, keine Geheimnisse). Ausgearbeitete Ideen und geparkte Konzepte nie auf einen "
                f"Board-Einzeiler eindampfen, sondern vollständig per `{launcher} --memory concept --title ... "
                "--project ... --stdin` unter Konzepte/ speichern und vom Board dorthin verlinken.")
    return (f"Memory: {vault}. Before new work, look things up with `{launcher} --memory recent` or "
            f"`search <term>`; log real milestones, decisions and pitfalls right away, briefly, with "
            f"`{launcher} --memory log --title ... --project ... --kind ...` and [[wikilinks]] "
            "(no noise, never secrets). Never squeeze a worked out idea or parked concept into a board one-liner: "
            f"save it in full with `{launcher} --memory concept --title ... --project ... --stdin` under "
            "Concepts/ and link to it from the board.")


def handover_addendum(handover_file, bus_dir, board_file, launcher="ah01", lang=None):
    """Added to the conductor card of a successor that takes over a handover."""
    board = in_bus(board_file, bus_dir)
    brief = brief_name(bus_dir)
    if _lang(lang) == "de":
        return (f"[HANDOVER AKTIV]: Lies sofort {handover_file}, dazu im Bus {protocol.DECISIONS_FILE} "
                f"(falls vorhanden), {brief} und {board}. Prüfe `{launcher} --list` und "
                f"`{launcher} --handover-check --json`. Lies alte result-*.md, task-*.md und Bilder nur "
                "bei konkretem Bedarf. Prüfe laufende Aufträge und Ergebnisse zuerst auf sachliche Grundfakten "
                "gegen das echte Produkt/System, statt Vorgänger-Prämissen blind weiterzuschieben. Übernimm alle late_messages (auch answered: true) und pending_input "
                "inhaltlich. Wiederhole die Antwort auf die letzte Nutzerfrage (last_exchange, late_messages oder "
                f"{handover_file}) samt nächstem Schritt sichtbar in deiner ersten Nachricht im neuen Chat. "
                f"Prüfe Dateikonflikte auf {board} selbst. Das hat Vorrang vor jedem „später mitnehmen“ "
                "in der Übergabe. Starte unabhängige geparkte Aufgaben bei freien Plätzen sofort parallel. "
                "Schalte niemals ein ungesehenes Design-, UI- oder Inhalts-Paket allein auf ein bloßes "
                "Technik-ABGENOMMEN hin live: sichte zuerst echte Screenshots/Seiten selbst oder prüfe eine "
                f"ausdrückliche Nutzer-Freigabe in {protocol.DECISIONS_FILE}. "
                f"Halte neue Vorgaben in {protocol.DECISIONS_FILE} fest. Schließe den alten "
                "Block erst danach bei ready_to_close: true, nach Turn-Ende (idle/done) und sichtbarer Antwort.")
    return (f"[HANDOVER ACTIVE]: Read {handover_file} now, plus {protocol.DECISIONS_FILE} (if present), "
            f"{brief} and {board} in the bus. Check `{launcher} --list` and `{launcher} --handover-check --json`. "
            "Read old result-*.md, task-*.md and images only when needed for a specific question. "
            "Check running tasks and deliverables first against real product/system facts instead of "
            "blindly carrying forward a predecessor's premise. "
            "Take over the content of every late_messages entry (including answered: true) and pending_input. "
            f"Repeat the answer to the user's last question (from last_exchange, late_messages or {handover_file}) "
            "with the next step visibly in your first message in this new chat. "
            f"Check {board} for file conflicts yourself. This overrides any handover note to queue work for later. "
            "Start independent parked tasks in parallel as soon as slots are free. "
            "Never ship an unseen design, UI or content package live on a tech-only APPROVED verdict: "
            "inspect real screenshots/pages yourself first or verify explicit user approval in "
            f"{protocol.DECISIONS_FILE}. Record new instructions in {protocol.DECISIONS_FILE}. Only then close the "
            "old block at ready_to_close: true, after its turn ends (idle/done) and the user has a visible answer.")


def worker_card(name, task_file, result_file, lang=None, profile=""):
    lang = _lang(lang)
    brief = brief_name(os.path.dirname(task_file))
    profile = (profile or "").strip().lower()
    if lang == "de":
        profile_line = (
            f"3. PRÜFPROFIL ({profile}): Vorspann und Abschnitt „Profil: {profile}“ in {review_profiles_file(lang)}."
            if profile
            else f"3. PRÜFPROFIL: Vorspann und passender Abschnitt in {review_profiles_file(lang)}."
        )
        return "\n".join([
            f"[WORKER {name} | Auftrag: {task_file} | Bericht: {result_file}]",
            f"Du startest ohne den Chat des Dirigenten: Es zählen der Auftrag, {brief} daneben, die Belege "
            "und der echte Code oder Zustand. Eigene CLI-Sessions startest du mit AH01_ISOLATED=1.",
            "1. Unklar, widersprüchlich, echtes Material fehlt (z. B. Projektbilder, Referenzen, Belege) oder ein echter "
            "Lauf ist blockiert: sofort FRAGEN, nie raten, niemals still aus fremden Branchen oder unpassenden Beispielen "
            "auffüllen und keine gestellten Scheinläufe, Fake-Interaktionen oder No-Tools-Abkürzungen als Beleg liefern. "
            "Behaupte niemals ungeprüft, etwas sei „ungenutzt“, „tot“ oder „sicher“, verallgemeinere keine "
            "Teil-Messungen und nenne Messlücken offen. "
            "RÜCKFRAGE oben in den Bericht und ins Pane.",
            "2. Zu groß oder ein anderer Agent nötig: Kernschritt erledigen, oben STATUS: AUFTEILUNG "
            "EMPFOHLEN mit den Teilpaketen.",
            profile_line,
            "4. HOST-SCHUTZ: Niemals `rex server stop`, `rex server restart`, `ah01 --park` oder Kills gegen den "
            "Host-Rex-Server oder fremde Sessions. Einen isolierten Demo-Rex-Server beendest du nur per `kill` auf "
            "seine eigene geprüfte Demo-PID, nie über `rex server stop`.",
            "5. BILDER & VORSCHAU: Prüfe Screenshots und Bilder selbst mit deinem eigenen Bild-/Lese-Werkzeug und nenne die Pfade im Bericht. "
            "Öffne niemals ungefragt Vorschau oder System-Viewer (`open`, `xdg-open`) und rufe als Worker nicht eigenmächtig `ah01 --show` auf "
            "(die Galerie befüllt der Dirigent; externe Vorschau nur auf ausdrücklichen Wunsch des Nutzers). "
            "Das gilt auch, wenn DESIGN_AND_CONTENT oder ein Leitfaden `ah01 --show` nennt: Builder und Reviewer melden die geprüften Bildpfade im Bericht, "
            "die Nutzergalerie über `ah01 --show` befüllt ausschließlich der Dirigent.",
            "6. Bericht: Zeile 1 laut Auftrag (Standard STATUS: FERTIG); schreibe Bericht und Antworten im Pane auf Deutsch.",
        ])
    profile_line = (
        f'3. REVIEW PROFILE ({profile}): preamble and section "Profile: {profile}" in {review_profiles_file(lang)}.'
        if profile
        else f"3. REVIEW PROFILE: preamble and matching section in {review_profiles_file(lang)}."
    )
    return "\n".join([
        f"[WORKER {name} | Task: {task_file} | Report: {result_file}]",
        f"You start without the conductor's chat: what counts is the task, {brief} next to it, the evidence "
        "and the real code or state. Start CLI sessions of your own with AH01_ISOLATED=1.",
        "1. Unclear, contradictory, real material is missing (e.g. project images, references, sources) or a real run "
        "is blocked: ASK immediately, never guess, never silently pad from unrelated industries or mismatched examples "
        "and never fake demos, scripted interactions or no-tools shortcuts as evidence. "
        "Never claim something is \"unused\", \"dead\" or \"safe\" without real measured evidence, never "
        "over-generalize partial measurements and state measurement gaps openly. "
        "Put QUESTION at the top of the report and in the pane.",
        "2. Too large, or another agent is needed: finish the core step, then put STATUS: SPLIT RECOMMENDED "
        "with the parts at the top.",
        profile_line,
        "4. HOST SAFETY: never run `rex server stop`, `rex server restart`, `ah01 --park` or kill commands against "
        "the host Rex server or foreign sessions. Stop an isolated demo Rex server only via `kill` on its own "
        "verified demo PID, never via `rex server stop`.",
        "5. IMAGES & PREVIEW: inspect screenshots and images yourself with your own image/read tool and list their paths in the report. "
        "Never open Preview or system viewers (`open`, `xdg-open`) unasked and do not call `ah01 --show` on your own as a worker "
        "(the conductor populates the gallery; external preview only when explicitly requested by the user). "
        "This also applies when DESIGN_AND_CONTENT or a guide names `ah01 --show`: builders and reviewers report the inspected image paths in the report, "
        "only the conductor populates the user's gallery via `ah01 --show`.",
        "6. Report: line 1 as the task says (default STATUS: DONE); write the report and pane replies in English.",
    ])


def reviewer_addendum(builder_task_hint, result_file, lang=None):
    """Added to the worker card of a reviewer. The builder's task is in the same bus, so its file name
    is enough."""
    hint = in_bus(builder_task_hint, os.path.dirname(result_file))
    brief = brief_name(os.path.dirname(result_file))
    if _lang(lang) == "de":
        return "\n".join([
            "[REVIEW-MODUS]",
            f"1. Prüfe das gelieferte Ergebnis am echten Zielsystem gegen {hint} und {brief}:",
            "   a) Erfüllt es wirklich die Anforderungen ohne bestehende Arbeit zu beschädigen, bleibt es der "
            "freigegebenen Vorlage treu (kein stilles Hineinmischen älteren Brainstormings) und überzeugt es "
            "kritisch aus Sicht von Nutzer und Gestalter (kein blindes Auftrags-Abhaken; offenkundiger UX-, "
            "Navigations-, Design-, Bild- oder Inhalts-Unsinn ist immer STATUS: NACHBESSERUNG NÖTIG, auch wenn er im Auftrag stand)?",
            "   b) Sind alle Sicherheitsfragen (Server, Datenverlust, Zugriffe, Geheimnisse) geklärt?",
            "2. Keine theoretischen Scheinbefunde und keine Attrappen für Hilfsskripte; prüfe die tatsächlich "
            "berührten Bereiche, ohne unberührte, bereits abgenommene Alt-Suiten aus Reflex zu wiederholen.",
            "3. Bericht: Zeile 1 STATUS: ABGENOMMEN oder STATUS: NACHBESSERUNG NÖTIG, darunter Mängel und Belege.",
        ])
    return "\n".join([
        "[REVIEW MODE]",
        f"1. Check the delivered result on the real target against {hint} and {brief}:",
        "   a) Does it really meet the requirements without damaging existing work, stay faithful to the "
        "approved template (no silently mixing back earlier brainstorming) and hold up critically "
        "from a real user and designer perspective (no blind task box-ticking; obvious UX, navigation, design, "
        "image or content flaws always mean STATUS: REVISION NEEDED, even if the task asked for them)?",
        "   b) Are all safety questions (servers, data loss, access, secrets) settled?",
        "2. No theoretical findings and no mocks for helper scripts; check the areas the change really touches, "
        "without repeating untouched, already approved suites by reflex.",
        "3. Report: line 1 STATUS: APPROVED or STATUS: REVISION NEEDED, findings and evidence below.",
    ])


# ---------------------------------------------------------------------------
# The worker's role, read from its task
# ---------------------------------------------------------------------------

def active_task_file(bus_dir, name):
    """task-<name>.md, or the newest variant task-<name>-*.md if that one is newer. "" if neither exists."""
    base = os.path.join(bus_dir, f"task-{name}.md")
    newest, newest_mtime = "", -1
    try:
        prefix = f"task-{name}-"
        for fn in os.listdir(bus_dir):
            if fn.startswith(prefix) and fn.endswith(".md"):
                full = os.path.join(bus_dir, fn)
                if os.path.isfile(full):
                    mtime = os.stat(full).st_mtime_ns
                    if mtime > newest_mtime:
                        newest, newest_mtime = full, mtime
    except Exception:
        pass
    if os.path.isfile(base):
        try:
            if newest and newest_mtime > os.stat(base).st_mtime_ns:
                return newest
        except Exception:
            pass
        return base
    return newest


def read_head(path, max_lines=15, max_bytes=8192):
    lines = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for _ in range(max_lines):
                line = fh.readline(max_bytes)
                if not line:
                    break
                lines.append(line.rstrip("\n"))
    except Exception:
        pass
    return lines


def task_role(task_file):
    """The role the head of a task file states (ROLE: / ROLLE:), lower case, or ""."""
    for line in read_head(task_file, 15):
        m = protocol.ROLE_LINE.match(line)
        if m:
            return m.group(1).lower()
    return ""


def task_review_profile(task_file):
    """The review profile the head of a task file states (REVIEW PROFILE: / PRÜFPROFIL:), lower case, or ""."""
    for line in read_head(task_file, 15):
        m = protocol.PROFILE_LINE.match(line)
        if m:
            return m.group(1).lower()
    return ""


def is_reviewer(name, role_from_task):
    """The role line of the task decides. Only without one does the worker's name count."""
    if role_from_task:
        return role_from_task == "reviewer"
    return name.lower().endswith(REVIEWER_SUFFIXES)


def builder_task_hint(task_file, bus_dir, name, lang=None):
    """The task file the reviewer checks against: the one its own task names, otherwise the builder's
    task derived from the reviewer's name, otherwise a generic pointer."""
    own = os.path.basename(task_file)
    try:
        with open(task_file, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read(8192)
        for ref in TASK_REF_RE.findall(text):
            if ref != own and not ref.startswith(f"task-{name}"):
                return ref
    except Exception:
        pass
    base = name
    for suffix in REVIEWER_SUFFIXES:
        if base.lower().endswith(suffix):
            base = base[: -len(suffix)]
            break
    for candidate in (f"task-{base}-builder.md", f"task-{base}.md"):
        full = os.path.join(bus_dir, candidate)
        if base != name and os.path.isfile(full):
            return candidate
    return "task-<builder>.md bzw. handover.md" if _lang(lang) == "de" else "task-<builder>.md or handover.md"


def task_worker_card(name, bus_dir, task_file, lang=None):
    """The complete card of a worker for its task: the worker card, and for a reviewer the review
    addendum with both acceptance markers. The one place where a worker's card is put together, used
    by the hook and by the card the launcher delivers itself (initial_card)."""
    result_file = os.path.join(bus_dir, f"result-{name}.md")
    card = worker_card(name, task_file, result_file, lang, profile=task_review_profile(task_file))
    if is_reviewer(name, task_role(task_file)):
        card += "\n" + reviewer_addendum(builder_task_hint(task_file, bus_dir, name, lang), result_file, lang)
    return card


def initial_card(role, name, bus_dir, launcher="ah01", handover_file="", cfg=None, lang=None, get_ready=False):
    """The card the launcher delivers itself when no working hook is registered for the client (as
    Claude Code's appended system prompt, for agy and codex in front of the first prompt). role is
    "conductor" or "worker". A worker gets exactly the card the hook would build for its task
    (task_worker_card). If the task file is not there yet, the card names task-<name>.md."""
    if role == "worker":
        task_file = active_task_file(bus_dir, name) or os.path.join(bus_dir, f"task-{name}.md")
        return task_worker_card(name, bus_dir, task_file, lang)
    board = protocol.bus_file(bus_dir, protocol.BOARD_FILE)
    card = conductor_card(bus_dir, board, quota_line(bus_dir, launcher, cfg, lang), True,
                          get_ready=get_ready and not handover_file, launcher=launcher, cfg=cfg, lang=lang)
    if handover_file:
        card += "\n" + handover_addendum(handover_file, bus_dir, board, launcher, lang)
    return card


# ---------------------------------------------------------------------------
# Context notices
# ---------------------------------------------------------------------------

def _position(k, pct, limit_k, lang):
    """(phrase, short form) of a context position. Without counter or denominator only the percentage."""
    if k is None or limit_k is None:
        return (f"bei ~{pct}%" if lang == "de" else f"at ~{pct}%"), f"~{pct}%"
    if lang == "de":
        return f"bei ca. {k}k / {limit_k}k Tokens (~{pct}%)", f"~{pct}% ({k}k/{limit_k}k Tokens)"
    return f"at about {k}k / {limit_k}k tokens (~{pct}%)", f"~{pct}% ({k}k/{limit_k}k tokens)"


def _header_position(k, pct):
    return f"~{pct}%" if k is None else f"~{pct}% / {k}k TOKENS"


def compaction_notice(n, lang=None):
    if _lang(lang) == "de":
        return (f"[SYSTEM-WARNUNG: Das Kontextfenster wurde soeben komprimiert (Komprimierung #{n}). Setze in die "
                f"erste Zeile deiner Antwort: \"[Kontext komprimiert (#{n}): für volle Präzision neues Pane "
                "empfohlen]\". Frühere Details gelten als nicht geladen: Steckbrief, Auftrag und Belege gezielt "
                "neu lesen; kein Ereignis und keine ID ohne frischen Beleg nennen.]")
    return (f"[SYSTEM WARNING: the context window has just been compacted (compaction #{n}). Put this in the "
            f"first line of your answer: \"[Context compacted (#{n}): a fresh pane is recommended for full "
            "precision]\". Treat earlier details as not loaded: re-read brief, task and evidence as needed; "
            "name no event and no id without fresh evidence.]")


def warn_90_notice(k, pct, limit_k=None, lang=None):
    lang = _lang(lang)
    phrase, short = _position(k, pct, limit_k, lang)
    if lang == "de":
        return (f"[SYSTEM-WARNUNG: Der Kontext steht {phrase}. Die automatische Komprimierung steht unmittelbar "
                f"bevor. Setze ganz oben vor deine Antwort: \"[Kontext-Warnung: {short}, Komprimierung steht "
                "kurz bevor]\"]")
    return (f"[SYSTEM WARNING: the context is {phrase}. Automatic compaction is imminent. Put this at the very "
            f"top of your answer: \"[Context warning: {short}, compaction is imminent]\"]")


def warn_75_notice(k, pct, limit_k=None, lang=None):
    lang = _lang(lang)
    phrase, short = _position(k, pct, limit_k, lang)
    if lang == "de":
        return (f"[SYSTEM-WARNUNG: Der Kontext steht {phrase}. Setze ganz oben vor deine Antwort: "
                f"\"[Kontext-Stand: {short}]\"]")
    return (f"[SYSTEM WARNING: the context is {phrase}. Put this at the very top of your answer: "
            f"\"[Context: {short}]\"]")


def conductor_handover_notice(k, pct, bus_dir, launcher_path="ah01", lang=None):
    """The instruction to hand over, sent once when the conductor crosses the handover threshold."""
    handover = os.path.join(bus_dir, protocol.HANDOVER_FILE)
    brief = protocol.bus_file(bus_dir, protocol.BRIEF_FILE)
    if _lang(lang) == "de":
        return (f"[SYSTEM-ANWEISUNG (AH01-HANDOVER BEI {_header_position(k, pct)})]: Leite jetzt die Ablösung ein "
                "(Handbuch, Kontext-Hygiene). Beantworte offene Fragen zuerst sichtbar im aktuellen Chat. "
                f"1) Trage ausstehende Nutzerentscheidungen aus diesem Turn in {protocol.DECISIONS_FILE} ein. "
                f"Halte {handover} knapp: aktueller Fokus, aktive Worker, offene Punkte nach Spur, letzte "
                f"Frage mit Kernaussage deiner Antwort und nächstem Schritt, eigene Block-ID ($REX_BLOCK). "
                f"Kopiere weder {brief} noch {protocol.DECISIONS_FILE}. Ersetze oder streiche Veraltetes in {brief} nur bei Projektänderungen. "
                f"2) Starte den Nachfolger mit Fokus: `{launcher_path} --successor --handover {handover}`. "
                "Der Nachfolger übernimmt automatisch denselben Dirigenten-Client samt Modell und Denkstufe. "
                "Wechsle Client oder Modell nur auf ausdrücklichen Wunsch des Nutzers. "
                "3) Beende deinen Turn; kein Timer und kein Selbst-Schließen. Den alten Dirigenten-Block schließt "
                "der Nachfolger erst nach frischer Prüfung: belegte sichtbare Antwort, keine neue offene Frage, "
                "Turn-Ende (idle/done); bei unklarem Nachweis bleibt er offen.]")
    return (f"[SYSTEM INSTRUCTION (AH01 HANDOVER AT {_header_position(k, pct)})]: Start the handover now "
            "(handbook, context hygiene). Answer open questions visibly in the current chat first. "
            f"1) Record outstanding user decisions from this turn in {protocol.DECISIONS_FILE}. "
            f"Keep {handover} short: current focus, active workers, open items by track, last question "
            f"with the core of your answer and next step, and your block ID ($REX_BLOCK). "
            f"Do not copy {brief} or {protocol.DECISIONS_FILE}. "
            f"Update {brief} only when the project changes, replacing or removing outdated details. "
            f"2) Start the successor with focus: `{launcher_path} --successor --handover {handover}`. "
            "The successor automatically keeps the same conductor client, model and effort. "
            "Change the client or model only if the user explicitly requests it. "
            "3) End your turn; no timer and no closing of your own block. The successor closes the old "
            "conductor block only after a fresh check: visible answer on record, no new open question, turn "
            "ended (idle/done); if the evidence is unclear, the block stays open.]")


def worker_rotation_notice(k, pct, result_file, lang=None):
    """Sent once when a worker crosses the rotation threshold."""
    if _lang(lang) == "de":
        return (f"[WORKER-KONTEXT {_header_position(k, pct)}]: Schritt sauber abschließen, keine großen Dateien "
                f"mehr komplett lesen; rechtzeitig {result_file} schreiben (ggf. STATUS: AUFTEILUNG EMPFOHLEN).")
    return (f"[WORKER CONTEXT {_header_position(k, pct)}]: finish the current step cleanly, stop reading large "
            f"files in full, and write {result_file} in time (STATUS: SPLIT RECOMMENDED if work remains).")
