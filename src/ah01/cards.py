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

from . import _platform, agents, config, i18n, protocol, runs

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


def quota_line(bus_dir, launcher="ah01", cfg=None, lang=None, agent=None):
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
        if (agent and agent != kind) or not cfg.is_enabled(kind):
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

# The optional style rule after ASD-STE100 (Simplified Technical English), switched by asd_ste100 in
# config.toml: clear, natural prose, never a telegraphic style. Off by default; when off, no card changes.
# It only covers the sentence style. Technical terms, structure and questions are in REPLY_SHAPE, never twice.
STE100_RULE = {
    "de": "Stil (ASD-STE100): kurze aktive Sätze, ein Gedanke pro Satz, immer dasselbe Wort für dieselbe Sache; "
          "normales Deutsch statt Telegrammstil.",
    "en": "Style (ASD-STE100): short active sentences, one idea per sentence, the same word for the same thing; "
          "natural prose instead of a telegraphic style.",
}
# The worker's short form: pane replies and the summary stay short and clear, the SELF-CHECK stays complete.
STE100_WORKER_RULE = {
    "de": "7. Stil (ASD-STE100): Antworten im Pane und summary kurz und klar (kurze aktive Sätze, ein Gedanke pro "
          "Satz, keine Füllwörter); SELBST-CHECK bleibt vollständig mit Befehlen, Pfaden und Belegen.",
    "en": "7. Style (ASD-STE100): pane replies and the summary short and clear (short active sentences, one idea "
          "each, no filler); the SELF-CHECK stays complete with commands, paths and evidence.",
}
# Once, when the rule is switched off while a session runs: the rule it got earlier no longer holds.
STE100_OFF = {
    "de": "[AH01 | Stilregel ASD-STE100 ist aus: ab jetzt wieder der normale Antwortstil.]",
    "en": "[AH01 | Style rule ASD-STE100 is off: back to the normal reply style from now on.]",
}


def ste100(cfg=None):
    """True if the style rule after ASD-STE100 is on (asd_ste100 in config.toml)."""
    cfg = config.load() if cfg is None else cfg
    return bool(getattr(cfg, "asd_ste100", False))


def ste100_notice(on, role, lang=None):
    """The line a running session gets once when asd_ste100 was switched: the rule (a worker its short
    form) when it is on, STE100_OFF when it is off."""
    lang = _lang(lang)
    if not on:
        return STE100_OFF[lang]
    if role == "worker":
        return f"[AH01 | {STE100_WORKER_RULE[lang].split(' ', 1)[1]}]"
    return f"[AH01 | {STE100_RULE[lang]}]"


def language_reminder(lang=None, cfg=None):
    """The reminder of every follow-up turn of a claude or codex conductor: the language, the reply layout
    (REPLY_SHAPE), the hard check on the visible target (TARGET_CHECK), staying on the task when results are criticised
    (STAY_ON_TASK_TURN), delegating to workers of different vendors (DELEGATE_TURN), the short rules on own access, on
    vendors and on foreign slash commands (OWN_TOOLS_TURN, VENDOR_TURN, CONTEXT_TURN) and, with asd_ste100 on, the style
    rule as well. These conductors never get the turn card, so without it the rules would only be in their start card.
    For team conductors only: Solo gets solo_turn_card, a worker nothing."""
    lang = _lang(lang)
    rule = f" {STE100_RULE[lang]}" if ste100(cfg) else ""
    duties = (f"{REPLY_SHAPE[lang]} {TARGET_CHECK[lang]} {STAY_ON_TASK_TURN[lang]} {DELEGATE_TURN[lang]} "
              f"{OWN_TOOLS_TURN[lang]} {VENDOR_TURN[lang]} {CONTEXT_TURN[lang]}{rule}")
    if lang == "de":
        return f"[AH01 | Sprache: Antworte dem Nutzer auf Deutsch. {duties}]"
    return f"[AH01 | Language: Reply to the user in English. {duties}]"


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


# The layout of every reply, in the conductor's start card and turn anchor, in both Solo cards and in the
# follow-up reminder of claude and codex conductors. A model mirrors the style of its card, so the rule itself is
# written the way a reply should read: calm, connected sentences without parentheses. The first sentence is the
# verdict in plain words: "open with the status" led to work reports that hid a serious incident behind jargon and
# mixed it with routine topics. Next to an acute finding the details of a routine topic wait. The rule counts neither
# sentences nor paragraphs: "at most three paragraphs" and a bottom line "instead of repetition, at most two short
# sentences" made models squeeze several topics into nested sentences and end with a stub that only made sense to
# someone who remembered the text above and the previous chat. The measure is the reader instead: as brief as possible,
# as long as understanding takes, clear to someone who opens the chat fresh. That reader also replaces the older duty
# to name subject, reason and consequence before every question. Details, timelines and evidence go in a linked file.
# Technical terms stay, unasked hashes, folders, API paths and internal names do not. The confusion stop is here only,
# once per card. A longer reply or a decision ends with a bottom line that is clear on its own and asks one question
# instead of a bundle; a short reply names the step or question in its text and needs no bottom line. A clear path is a
# plain yes/no question (ONE_PATH), options only on a real open choice (REPLY_CHOICE). It has a budget of its own on top
# of the cards.
ONE_PATH = {"de": " Bei klarem Weg reicht eine Ja/Nein-Frage.", "en": " On a clear path a yes/no question is enough."}
REPLY_CHOICE = {
    "de": " Biete Optionen nur bei echter offener Wahl an.",
    "en": " Offer options only on a real open choice.",
}
REPLY_SHAPE = {
    "de": "Nenne im ersten Satz im Klartext das Wichtigste oder dein Urteil, ernste Probleme ungeschminkt statt hinter "
          "Arbeitsstatus oder Fachjargon. Melde akute oder kritische Funde getrennt von Routinethemen, deren Details "
          "warten. Beantworte zuerst das Gefragte, so knapp wie möglich, so ausführlich wie zum Verstehen nötig. "
          "Schreibe ruhige, zusammenhängende Sätze statt betitelter Abschnitte, Listenwände oder Klammer-Ketten, damit "
          "ein frischer Leser Ausgangslage, Grund und Folge versteht. Details, Chronologien und Belege gehören mit "
          "klickbarem Link in Datei oder Wiki. Behalte Fachbegriffe. Lass ungefragte Hashes, Ordnernamen, API-Pfade und "
          "interne Worker- oder Dateinamen weg. Bei Unverständnis stoppe, gliedere neu und zeige die konkrete Stelle. "
          "Längere Antworten und Entscheidungen enden mit einem `Fazit:`, das für sich allein verständlich ist, auch "
          "losgelöst von alten Chats: worum es geht, Ergebnis oder Problem und nächster Schritt oder eine einzige "
          "einfache Frage. Kurze nennen Schritt oder Frage im Text."
          f"{ONE_PATH['de']}{REPLY_CHOICE['de']}",
    "en": "In the first sentence state the main point or your verdict in plain words, serious problems bluntly instead "
          "of behind work status or jargon. Report acute or critical findings separately from routine topics, whose "
          "details wait. First answer what was asked, as briefly as possible, as fully as understanding it takes. Write "
          "calm, connected sentences instead of titled sections, walls of lists or chained parentheses, so that a fresh "
          "reader understands the situation, the reason and the consequence. Details, timelines and evidence go in a file or "
          "the wiki with a clickable link. Keep technical terms. Omit unasked hashes, folder names, API paths and "
          "internal worker or file names. On confusion stop, restructure and show the exact passage. Longer replies and "
          "decisions end with a `Bottom line:` that is clear on its own, even apart from old chats: what it is about, "
          "the result or problem and the next step or one single, simple question. Short ones name the step or question "
          "in the text."
          f"{ONE_PATH['en']}{REPLY_CHOICE['en']}",
}
# The reply rule of the start card and of every turn anchor is the layout itself, the same per language in both.
REPLY_RULE = REPLY_SHAPE
# One short example of a good question, in the start card only (not in every turn): the subject, the reason and
# the decision in two sentences. Generic on purpose: no customer, no private detail.
REPLY_EXAMPLE = {
    "de": "Beispiel für eine gute Frage: „Die Staging-Kopie läuft noch im Testmodus mit blockiertem Mailversand "
          "und wird nicht live geschaltet. Soll ich die Staging-Kopie jetzt abräumen?“",
    "en": "Example of a good question: \"The staging copy still runs in test mode with mail sending blocked and "
          "does not go live as it is. Shall I remove the staging copy now?\"",
}


# The hard check of every result, word for word in the main job, in the turn anchor, in both Solo cards and in the
# follow-up reminder: judged against the user's task on the real, visible target. A conductor once reported a page
# as done after a look at Git and the API only, so a partial check in the background never counts as the look at
# the page, UI or app itself. Another one called a local build done and linked the target pages that still showed the
# old version, so a target is linked only once the change was seen there.
TARGET_CHECK = {
    "de": "Prüfe jedes Ergebnis selbst hart am echten sichtbaren Ziel: Ist die Nutzeraufgabe erfüllt, ja oder nein? "
          "Melde eine Seite, UI oder App erst als fertig und mit Link, wenn genau diese sichtbare Ansicht mit der "
          "Änderung real geprüft ist; Teilmessungen über Git, API oder Build ersetzen die Sichtprüfung nie. Ist die "
          "Änderung erst lokal oder in Prüfung, sage das klar und lass unveränderte Ziel-Links weg. Benenne Lücken "
          "offen, statt zu raten.",
    "en": "Check every result yourself, hard, on the real visible target: is the user's task met, yes or no? Report "
          "a page, UI or app as done and link it only once exactly that visible view was really inspected with the "
          "change in it; partial checks via Git, API or build never replace the visual check. If the change is still "
          "local or in review, say so plainly and leave out unchanged target links. Name gaps openly instead of "
          "guessing.",
}
# The conductor's main job, first line of the start card under the header: pass on the user's current task
# word for word, never rebuild it on one's own, switch brief and board at once on a change of topic, check every
# result hard (TARGET_CHECK), again after a fix, and never put unchecked copy or drafts into the chat. `{brief}`
# and `{board}` are the names of the brief and the board the run really has.
MAIN_JOB = {
    "de": "Du bist der Dirigent. Deine Hauptaufgabe: Gib die aktuelle Nutzeraufgabe wörtlich und unverfälscht "
          "weiter, oben in {brief} und in jedem Auftrag, und baue oder dichte nichts eigenmächtig um. Stelle "
          f"{{brief}} und {{board}} bei einem Themenwechsel sofort um. {TARGET_CHECK['de']} Prüfe nach einem Fix erneut, "
          "bevor du etwas „abgenommen“ nennst, und stelle Texte oder Entwürfe nie ungeprüft in den Chat.",
    "en": "You are the conductor. Your main job: pass on the user's current task verbatim and unaltered, at the top "
          "of {brief} and in every task, and never rebuild or rewrite it on your own. On a topic change switch "
          f"{{brief}} and {{board}} at once. {TARGET_CHECK['en']} After a fix check again before you call anything "
          "\"approved\", and never post unchecked copy or drafts in chat.",
}
# The same goal, short, at the front of the anchor of every follow-up turn: the latest user message and the
# verbatim task beat an old board or brief, and the same hard check applies.
TURN_GOAL = {
    "de": "Die neueste Nutzer-Nachricht und die wörtliche Aufgabe schlagen altes Board und Briefing. Folge einem "
          f"Themenwechsel sofort und baue nichts eigenmächtig um. {TARGET_CHECK['de']}",
    "en": "The user's latest message and the verbatim task beat an old board or brief. Follow a topic change "
          f"at once and never rebuild the task on your own. {TARGET_CHECK['en']}",
}


# The choice of a vendor. A conductor recommended one paid service after another from memory or after a glance at price
# pages, and the project paid with deposits and hours of code for data that was broken from the first test on. So an
# external or paid service is recommended only after critical research that looks for failures and complaints on purpose,
# and it has to pass a broad test on real cases before any money or code. The research is the job of a read-only scout,
# started at once; Solo has no workers and researches itself. The start cards carry the full rule, every follow-up turn
# the short one (VENDOR_TURN), because the mistakes happened in follow-up turns. The short one opens with the order to
# start: worded as a condition, it made a model ask for a go before the research.
_VENDOR_RESEARCH = {
    "de": "Empfiehl externe oder kostenpflichtige Dienste, APIs und Anbieter erst nach kritischer Marktrecherche: "
          "Vergleiche mehrere ernsthafte Alternativen und suche gezielt nach realen Ausfällen, Entwickler-Kritik, "
          "regionaler Eignung und Kostenfallen, denn Herstellerseiten und dein Gedächtnis belegen nie Qualität.",
    "en": "Recommend external or paid services, APIs and vendors only after critical market research: compare several "
          "serious alternatives and search specifically for real outages, developer criticism, regional fit and cost "
          "traps, because vendor pages and your memory never prove quality.",
}
_VENDOR_TEST = {
    "de": "Teste vor Einzahlung oder Codebau eine breite Stichprobe echter Projekt- und Randfälle; frühe Mülltreffer "
          "oder Fehlregionen bedeuten Abbruch statt Wegpatchen.",
    "en": "Before any deposit or code, test a broad sample of real project and edge cases; early junk hits or wrong "
          "regions mean stop instead of patching around them.",
}
VENDOR_CHECK = {
    "de": f"{_VENDOR_RESEARCH['de']} Starte dafür sofort ohne Rückfrage einen lesenden `research`-Scout nach [roles]. "
          f"{_VENDOR_TEST['de']}",
    "en": f"{_VENDOR_RESEARCH['en']} Start a read-only `research` scout per [roles] for it at once, without asking. "
          f"{_VENDOR_TEST['en']}",
}
SOLO_VENDOR_CHECK = {
    "de": f"{_VENDOR_RESEARCH['de']} Recherchiere dafür selbst gründlich. {_VENDOR_TEST['de']}",
    "en": f"{_VENDOR_RESEARCH['en']} Do this research thoroughly yourself. {_VENDOR_TEST['en']}",
}
VENDOR_TURN = {
    "de": "Starte für externe oder bezahlte Dienste direkt den `research`-Scout zu Alternativen, Ausfällen, Kritik, "
          "empfiehl erst danach, teste vor Geld oder Code breit an echten Fällen.",
    "en": "For external or paid services start a `research` scout on alternatives, outages, criticism right away, "
          "recommend only afterwards, test broadly on real cases before money or code.",
}
SOLO_VENDOR_TURN = {
    "de": "Recherchiere für externe oder bezahlte Dienste direkt selbst gründlich Alternativen, Ausfälle und Kritik, "
          "empfiehl erst danach, teste vor Geld oder Code breit an echten Fällen.",
    "en": "For external or paid services research alternatives, outages and criticism thoroughly yourself right away, "
          "recommend only afterwards, test broadly on real cases before money or code.",
}
# Own access before the user's hands. A conductor with working API access and a browser worker at hand told the user that
# it could not see the data and asked for lists, screenshots and clicks. So everything the agent can reach itself comes
# first, and the user steps in only at a real block. The browser stops before a login, 2FA, CAPTCHA or anything
# irreversible. The full rule is in the start cards, the short one (OWN_TOOLS_TURN) in every follow-up turn; Solo has no
# workers and uses its own tools.
_OWN_TOOLS_ASK = {
    "de": "Bevor du Daten, Listen, Screenshots oder Klicks vom Nutzer verlangst oder etwas für nicht einsehbar erklärst, "
          "schöpfe zuerst alle vorhandenen APIs, Zugänge, Skripte und",
    "en": "Before you ask the user for data, lists, screenshots or clicks or say that you cannot see something, first "
          "exhaust all existing APIs, credentials, scripts and",
}
_OWN_TOOLS_STOP = {
    "de": "Halte im Browser vor Login, 2FA, CAPTCHA oder irreversiblen Klicks an und schalte den Nutzer erst bei einer "
          "echten Sperre ein.",
    "en": "In the browser stop before a login, 2FA, CAPTCHA or irreversible clicks, and involve the user only at a real "
          "block.",
}
OWN_TOOLS = {
    "de": f"{_OWN_TOOLS_ASK['de']} Browser- oder Computer-Use-Worker laut [roles] aus. {_OWN_TOOLS_STOP['de']}",
    "en": f"{_OWN_TOOLS_ASK['en']} browser or computer use workers per [roles]. {_OWN_TOOLS_STOP['en']}",
}
SOLO_OWN_TOOLS = {
    "de": f"{_OWN_TOOLS_ASK['de']} Browser- oder Computer-Use-Werkzeuge selbst aus. {_OWN_TOOLS_STOP['de']}",
    "en": f"{_OWN_TOOLS_ASK['en']} browser or computer use tools yourself. {_OWN_TOOLS_STOP['en']}",
}
OWN_TOOLS_TURN = {
    "de": "Schöpfe vorhandene APIs, Zugänge und Browser-Worker aus, bevor du den Nutzer um Daten oder Klicks bittest.",
    "en": "Exhaust existing APIs, access and browser workers before asking the user for data or clicks.",
}
SOLO_OWN_TOOLS_TURN = {
    "de": "Schöpfe vorhandene APIs, Zugänge und Browser-Werkzeuge aus, bevor du den Nutzer um Daten oder Klicks bittest.",
    "en": "Exhaust existing APIs, access and browser tools before asking the user for data or clicks.",
}
# A client tells its model to advertise slash commands of its own. A conductor passed such a command on to a user who had
# just complained about a mistake, although handovers, lasting rules and teamwork have their place in ah01. Both forms
# name the way out of a full context, the fresh successor: with the lock alone, replies left that open.
CONTEXT_LOCK = {
    "de": "Bleibe strikt im ah01-Ablauf: Übergaben, Regeln und Teamarbeit laufen über ah01, decisions.md und Wiki. "
          "Client-eigene Slash-Commands wie `/learn`, `/compact`, `/teamwork`, `/plan`, `/goal` oder `/boost` bleiben "
          "tabu, auch als Empfehlung. Übergib bei knappem Kontext rechtzeitig an einen frischen ah01-Nachfolger.",
    "en": "Stay strictly within the ah01 workflow: handovers, rules and teamwork run through ah01, decisions.md and the "
          "wiki. The client's own slash commands such as `/learn`, `/compact`, `/teamwork`, `/plan`, `/goal` or `/boost` "
          "are off limits, also as a recommendation. Hand over to a fresh ah01 successor in time when context runs "
          "low.",
}
CONTEXT_TURN = {
    "de": "Übergib bei knappem Kontext an einen frischen ah01-Nachfolger, Client-Befehle wie `/learn`, `/compact` sind "
          "tabu.",
    "en": "Hand over to a fresh ah01 successor when context runs low, client commands like `/learn` or `/compact` are "
          "off limits.",
}

# Three guards of the team start card, from real production runs. One conductor loaded dozens of images into its own
# context instead of sending a worker, put images into the gallery that the review had rejected because nothing else was at
# hand, and started the same model several times in parallel although the user had objected to it. Another conductor made up
# the visual concepts itself and then started its own model although the user had asked for a different one, so the first and
# the last guard also cover concepts and single runs. They are in the start card and the handbooks only; Solo has no workers,
# reviewers or model mix. In both runs the start card was hundreds of steps back and only the turn card was still in sight,
# so every follow-up turn carries the short DELEGATE_TURN, worded without a negation: the turn card of agy and the reminder
# of claude and codex (language_reminder).
MEDIA_SEARCH = {
    "de": "Überlass Konzept-, Ideen- und visuelle Entwürfe sowie große Bild-, Medien- und Archiv-Suchen Workern, statt "
          "Entwürfe schnell selbst zusammenzureimen oder Dutzende Dateien in deinen eigenen Kontext zu laden, und sichte "
          "finale Favoriten und Stichproben selbst. Lass sie bei Entwürfen aus den echten Quellen selbst denken, statt "
          "vorgekaute Ideen abzuzeichnen.",
    "en": "Leave concepts, ideas and visual drafts as well as large image, media and archive searches to workers instead "
          "of quickly making drafts up yourself or loading dozens of files into your own context, and inspect the final "
          "favorites and samples yourself. For drafts let them think for themselves from the real sources instead of "
          "copying pre-chewed ideas.",
}
REJECTED_LOCK = {
    "de": "Was ein Reviewer mit `STATUS: NACHBESSERUNG NÖTIG` ablehnt oder aussortiert, kommt nie in die Galerie oder als "
          "Vorschlag zum Nutzer, auch wenn du sonst mit leeren Händen dastehst; lass erst nachbessern oder neu suchen.",
    "en": "Whatever a reviewer rejects with `STATUS: REVISION NEEDED` or sorts out never goes into the gallery or to the "
          "user as a proposal, even if you would be left empty-handed; have it fixed or searched anew first.",
}
MODEL_MIX = {
    "de": "Starte auch für einen einzelnen Entwurf, Such-, Auswahl- oder Prüflauf nicht reflexartig dein eigenes Modell. "
          "Mische bei mehreren parallelen Läufen passende aktive Modelle verschiedener Anbieter nach [roles], statt ein "
          "einziges Modell oder nur dein eigenes mehrfach zu starten. Verlangt der Nutzer ein anderes Modell oder lehnt "
          "er eines ab, wechsle sofort, statt zu diskutieren.",
    "en": "Even for a single draft, search, selection or review run do not start your own model by reflex. For several "
          "parallel runs mix suitable active models of different vendors per [roles] instead of starting one single model "
          "or only your own several times. If the user asks for a different model or objects to one, switch at once "
          "instead of arguing.",
}
DELEGATE_TURN = {
    "de": "Delegiere Code, Konzepte, Entwürfe und große Medien-Suchen an Worker verschiedener Anbieter nach [roles], statt "
          "selbst zu entwerfen oder dein eigenes Modell zu bevorzugen.",
    "en": "Delegate code, concepts, drafts and large media searches to workers across vendor models per [roles] instead of "
          "drafting yourself or defaulting to your own model.",
}
# A user was angry about weak results, and three times the conductor offered to stop or to go on the next day instead of
# fixing them. The start card has the full rule next to finishing tasks, every follow-up turn of the team the short one
# (turn card and language_reminder): the full sentence there as well would make the turn card longer than a quarter of the
# start card. Both are worded without a negation. Solo and workers do not get them.
STAY_ON_TASK = {
    "de": "Bei Ärger oder Kritik an Ergebnissen am laufenden Ziel dranbleiben und den Fehler beheben, statt Ausstieg, Pause "
          "oder Themenwechsel anzubieten.",
    "en": "When the user is frustrated with results, stay on the active task and fix the flaw instead of offering to stop, "
          "pause or switch topics.",
}
STAY_ON_TASK_TURN = {
    "de": "Behebe bei Kritik den Fehler, statt Ausstieg, Pause oder Themenwechsel anzubieten.",
    "en": "On criticism fix the flaw instead of offering to stop, pause or switch topics.",
}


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

    The start card opens with the main job (MAIN_JOB: the user's current task verbatim, judged met yes or
    no), names the rules that must never slip and points to the handbook and the two on-demand guides next
    to it; everything else is written down there, not here."""
    cfg = config.load() if cfg is None else cfg
    lang = _lang(lang)
    if not first:
        card = conductor_turn_card(bus_dir, board_file, quota, launcher, cfg, lang)
        return card + "\n" + start_prompt_line(lang) if get_ready else card
    header = _conductor_header(bus_dir, board_file, quota, get_ready, cfg, lang)
    brief = brief_name(bus_dir)
    board = os.path.basename(board_file) if board_file else protocol.BOARD_FILE
    enabled = ", ".join(cfg.enabled_agents)
    # A worker-only agent (pi) lengthens the list: its rule 4 drops one word ("wählen", "deliberately";
    # "nie Defaults"/"never defaults" keeps the duty) to stay within the budget. Without one the card is
    # the same as ever.
    short_pick = any(kind in agents.WORKER_ONLY_AGENTS for kind in cfg.enabled_agents)
    slots = cfg.max_workers_in_window
    design, ops = (os.path.basename(path) for path in (design_guide_file(lang), ops_guide_file(lang)))
    if lang == "de":
        lines = [
            header,
            MAIN_JOB["de"].format(brief=brief, board=board),
            f"Antworte immer Deutsch. {REPLY_RULE['de']} {REPLY_EXAMPLE['de']} "
            f"Handbuch: {skill_file(lang)}. Lies es ganz. UI, Design, Medien, Texte -> "
            f"{design}; Server, Hardware, OS-Setup, Audits, Löschen, Sperren -> {ops}.",
            f"1. Erst Steckbrief ({brief}), echter Build-/Prüf-/Vorschauweg in jeden Auftrag; "
            f"Vorgaben sofort in {protocol.DECISIONS_FILE}. Nutzerarbeit nie ungefragt überschreiben. {CONTEXT_LOCK['de']}",
            "2. Aufträge, Pflichtteile, eigene Fixes durchziehen, nicht zerfragen; RÜCKFRAGE nur bei offener Wahl, "
            "Fehlendem, Risiko; nie raten, auch nach "
            "Widerlegung; Web/Doku ≠ Ist; „ungenutzt/tot/sicher“ nur mit Messbeleg, Teil-Messung nie verallgemeinern, "
            "Lücken nennen; Sperren/Löschen nur mit Nutzungsbeleg. Kein Nutzer-Test auf Verdacht: selbst belegen/fixen. "
            f"{STAY_ON_TASK['de']} {OWN_TOOLS['de']}",
            "3. Code, Builds, Deploys, Bilder (nie claude) delegieren, außer auf "
            f"Zuruf. Vorlagen ganz erfassen, vor Varianten-Fan-out Go holen. Freie Plätze (max. {slots}) sofort "
            f"parallel (--worktree unter $WORK_DIR), nie hinter laufende Worker. {MEDIA_SEARCH['de']} "
            f"{VENDOR_CHECK['de']}",
            f"4. Modellwahl: Agent ({enabled}), --model, --effort bewusst nach Aufgabe/[roles]/Quota"
            f"{'' if short_pick else ' wählen'}, nie Defaults; lokal max. 1 Worker. {MODEL_MIX['de']}",
            "5. Verhältnismäßig prüfen (kein Prüf-Zirkus/Monsterauftrag; Kleinkram blockt nie; Ausprobieren lokal, "
            "kein Release-Reflex). Spur 1: Routine, Mini-Fixes, Übernahme mit Backup, lokaler reversibler Logik-Fix "
            "+ Zieltest (Patch+Beleg selbst prüfen; Ausschlüsse Fall 3); SELBST-CHECK: am Ziel, sonst Spur 2. Live "
            f"erst nach Zielprüfung (nie localhost). Bilder nur `{launcher} --show`, `open`/`xdg-open` nur auf Zuruf. "
            f"{REJECTED_LOCK['de']}",
            f"6. Nach dem Batch `{launcher} --watch`, auch bei Timeout Geparktes/freie Plätze prüfen; klickbare "
            "Ziel-URL erst nach Ausrollen und Sichtprüfung, Vorschlag nur belegt.",
        ]
    else:
        lines = [
            header,
            MAIN_JOB["en"].format(brief=brief, board=board),
            f"Always reply in English. {REPLY_RULE['en']} {REPLY_EXAMPLE['en']} "
            f"Handbook: {skill_file(lang)}. Read it in full. First: UI, design, media, copy -> {design}; "
            f"servers, hardware, OS setup, audits, deleting, blocking -> {ops}.",
            f"1. Brief ({brief}) first, real build/check/preview path in every task; log instructions/corrections "
            f"in {protocol.DECISIONS_FILE} at once. Never overwrite user work unasked. {CONTEXT_LOCK['en']}",
            "2. Finish tasks, required parts, own fixes, don't over-ask; QUESTION only on open choice, missing "
            "input, risk; never guess, not even once "
            "refuted; web/docs ≠ real state; \"unused\"/\"dead\"/\"safe\" only with measured evidence, never generalize "
            "partial measurements, name gaps; block/delete only with usage evidence. No user tests on guesses: verify, "
            f"fix yourself first. {STAY_ON_TASK['en']} {OWN_TOOLS['en']}",
            "3. Delegate code, builds, deploys, images (never claude) unless "
            f"asked to build. Capture templates in full, get a go before a variant fan-out. Fill free slots (max {slots}) "
            f"now in parallel (--worktree under $WORK_DIR), never queue behind workers. {MEDIA_SEARCH['en']} "
            f"{VENDOR_CHECK['en']}",
            f"4. Model choice: agent ({enabled}), --model, --effort {'' if short_pick else 'deliberately '}"
            f"by task/[roles]/quota, never defaults; local max 1 worker. {MODEL_MIX['en']}",
            "5. Review proportionately (no review circus/monster jobs; trifles never block; tryouts local, no "
            "release reflex). Track 1: routine, mini fixes, takeover with backup, local reversible logic fix + target "
            "test (you check patch+proof; per branch 3); SELF-CHECK: on target, else Track 2. Live only after target "
            f"check (no localhost). Images only `{launcher} --show`, `open`/`xdg-open` only when asked. "
            f"{REJECTED_LOCK['en']}",
            f"6. Run `{launcher} --watch` after the batch, check parked items/free slots even on timeout; clickable "
            "target URL only after rollout and visual check, advice only with evidence.",
        ]
    if ste100(cfg):
        lines.insert(3, STE100_RULE[lang])
    vault = config.memory_vault_path(cfg)
    if vault:
        lines.append(memory_line(vault, launcher, lang))
    if get_ready:
        lines.append(start_prompt_line(lang))
    return "\n".join(lines)


def conductor_turn_card(bus_dir, board_file, quota, launcher="ah01", cfg=None, lang=None):
    """The two line card of a normal follow-up turn: the live header and one calm, positive anchor that opens
    with the user's goal and the hard check on the visible target (TURN_GOAL) and names the rules that slip first
    (the reply layout with the content bridge and the bottom line, finishing tasks, proportionate review, staying on
    the task under criticism, delegating to workers of different vendors, the short rules on own access, vendors and
    foreign slash commands, images).
    The confusion clause is in the reply layout only, never twice. The full start card returns with every session
    start, compaction, handover and handbook change."""
    cfg = config.load() if cfg is None else cfg
    lang = _lang(lang)
    header = _conductor_header(bus_dir, board_file, quota, False, cfg, lang)
    vault = config.memory_vault_path(cfg)
    if lang == "de":
        anchor = (f"Du dirigierst und antwortest auf Deutsch. {TURN_GOAL['de']} {REPLY_RULE['de']} Ziehe Aufträge "
                  "durch, statt sie zu zerfragen. Prüfe verhältnismäßig statt im Prüf-Zirkus. "
                  f"{STAY_ON_TASK_TURN['de']} {DELEGATE_TURN['de']} {OWN_TOOLS_TURN['de']} {VENDOR_TURN['de']} "
                  f"{CONTEXT_TURN['de']} "
                  f"Zeige Bilder per `{launcher} --show`, nutze `open` nur auf Zuruf.")
        memory = (f" Wiki: Nutze vor Neuem `{launcher} --memory` index/search, pflege Wissen und Ideen."
                  if vault else "")
    else:
        anchor = (f"You conduct and reply in English. {TURN_GOAL['en']} {REPLY_RULE['en']} Finish tasks instead of "
                  "over-asking. Review proportionately instead of running a review circus. "
                  f"{STAY_ON_TASK_TURN['en']} {DELEGATE_TURN['en']} {OWN_TOOLS_TURN['en']} {VENDOR_TURN['en']} "
                  f"{CONTEXT_TURN['en']} "
                  f"Show images via `{launcher} --show` and use `open` only when asked.")
        memory = (f" Wiki: use `{launcher} --memory` index/search first, compile knowledge and ideas."
                  if vault else "")
    if ste100(cfg):
        anchor += " " + STE100_RULE[lang]
    return header + "\n" + anchor + memory


def memory_line(vault, launcher="ah01", lang=None):
    """One line about the shared memory, only in the card of a conductor with memory_vault configured."""
    if _lang(lang) == "de":
        return (f"Wiki: {vault}. Vor neuer Arbeit mit `{launcher} --memory` index, search und read nutzen. "
                "Erkenntnisse zu Code, abstrakten Problemen, Konzepten, Ideen, Persönlichem und Rechtlichem "
                "als ganze Seiten mit [[Wikilinks]] ausarbeiten (save --new oder --base, Umbenennen mit move). "
                "Laufstand in board.md und decisions.md. Ideen vollständig im Wiki, nie als Board-Einzeiler. "
                "Keine Geheimnisse.")
    return (f"Wiki: {vault}. Before new work use index, search and read with `{launcher} --memory`. "
            "Compile insights on code, abstract problems, concepts, ideas, personal and legal matters "
            "into full pages with [[wikilinks]] (save --new or --base, rename with move). "
            "Keep run status in board.md and decisions.md. Save ideas in full, never as board one-liners. "
            "No secrets.")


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
                "inhaltlich. Meldet der Check answer_truncated: true, lies zuerst answer_file (die vollständige "
                "letzte Antwort; ohne sie die in takeover_note genannte Quelle), bevor du antwortest oder den "
                "alten Block schließt. Nenne in deiner ersten "
                "Nachricht im neuen Chat sichtbar die letzte Nutzerfrage (last_exchange, late_messages oder "
                f"{handover_file}), deine Antwort darauf und den nächsten Schritt, nie eine Antwort ohne ihre Frage. "
                "Prüfe vor jeder Frage an den Nutzer den Nutzer-Wissensstand in der Übergabe und führe noch nicht "
                "erklärte Voraussetzungen kurz ein. "
                f"Prüfe Dateikonflikte auf {board} selbst. Das hat Vorrang vor jedem „später mitnehmen“ "
                "in der Übergabe. Starte unabhängige geparkte Aufgaben bei freien Plätzen sofort parallel. "
                "Schalte niemals ein ungesehenes Design-, UI- oder Inhalts-Paket allein auf ein bloßes "
                "Technik-ABGENOMMEN hin live: sichte zuerst echte Screenshots/Seiten selbst oder prüfe eine "
                f"ausdrückliche Nutzer-Freigabe in {protocol.DECISIONS_FILE}. "
                f"Halte neue Vorgaben in {protocol.DECISIONS_FILE} fest. Alten Block schließen: Meldet "
                f"`{launcher} --handover-check --json` ready_to_close: true (Vorgänger idle/done, keine offene "
                f"Eingabe), schließe ihn sofort noch in diesem Zug mit `{launcher} --close <old_block_id>`. "
                f"Steht er noch auf working, starte `{launcher} --watch`: Weckt es dich mit "
                f"handover_ready_to_close, prüfe zuerst erneut `{launcher} --handover-check --json` (answer_file, "
                f"takeover_note) und schließe ihn dann mit `{launcher} --close <old_block_id>`.")
    return (f"[HANDOVER ACTIVE]: Read {handover_file} now, plus {protocol.DECISIONS_FILE} (if present), "
            f"{brief} and {board} in the bus. Check `{launcher} --list` and `{launcher} --handover-check --json`. "
            "Read old result-*.md, task-*.md and images only when needed for a specific question. "
            "Check running tasks and deliverables first against real product/system facts instead of "
            "blindly carrying forward a predecessor's premise. "
            "Take over the content of every late_messages entry (including answered: true) and pending_input. "
            "If the check reports answer_truncated: true, read answer_file (the full last answer; without it the "
            "source named in takeover_note) first, before you reply or close the old block. In your first message "
            "in this new chat, visibly name the user's last "
            f"question (from last_exchange, late_messages or {handover_file}), your answer to it and the next "
            "step, never an answer without its question. Before any question to the user, check what the user "
            "knows in the handover and briefly introduce prerequisites not explained yet. "
            f"Check {board} for file conflicts yourself. This overrides any handover note to queue work for later. "
            "Start independent parked tasks in parallel as soon as slots are free. "
            "Never ship an unseen design, UI or content package live on a tech-only APPROVED verdict: "
            "inspect real screenshots/pages yourself first or verify explicit user approval in "
            f"{protocol.DECISIONS_FILE}. Record new instructions in {protocol.DECISIONS_FILE}. Close the old block: "
            f"when `{launcher} --handover-check --json` reports ready_to_close: true (predecessor idle/done, no "
            f"open input), close it at once in this same turn with `{launcher} --close <old_block_id>`. "
            f"If it is still working, start `{launcher} --watch`: when it wakes you with handover_ready_to_close, "
            f"first run `{launcher} --handover-check --json` again (answer_file, takeover_note), then close it "
            f"with `{launcher} --close <old_block_id>`.")


def old_conductor_open_notice(old_block_id, launcher="ah01", lang=None):
    """One line for every later turn of a successor while the old conductor block is still open."""
    if _lang(lang) == "de":
        return (f"Altes Dirigenten-Fenster {old_block_id} ist noch offen. Bei ready_to_close: true in "
                f"`{launcher} --handover-check --json` sofort `{launcher} --close {old_block_id}` ausführen "
                "(ist es schon zu, räumt der Check auf).")
    return (f"Old conductor window {old_block_id} is still open. At ready_to_close: true in "
            f"`{launcher} --handover-check --json` run `{launcher} --close {old_block_id}` now "
            "(if it is already closed, the check clears it).")


def worker_launcher(env=None):
    """Short name of the launcher a worker calls (`ah01`, `ah01-test`): the start hands it down in
    AH01_EXECUTABLE, so a worker of a test install never reaches the production command."""
    env = os.environ if env is None else env
    return os.path.basename(env.get("AH01_EXECUTABLE") or "") or "ah01"


def worker_card(name, task_file, result_file, lang=None, profile="", launcher=None, cfg=None):
    """Card of a worker. Rules the code enforces (no --show or gallery changes, no --park from a worker) are
    not repeated as prose: the card keeps the three steps for anything unclear, the evidence duty, host
    safety, the image paths in the report and the report head. With asd_ste100 on, the short style rule
    (STE100_WORKER_RULE) follows as point 7."""
    lang = _lang(lang)
    style = [STE100_WORKER_RULE[lang]] if ste100(cfg) else []
    brief = brief_name(os.path.dirname(task_file))
    profile = (profile or "").strip().lower()
    cli = launcher or worker_launcher()
    if lang == "de":
        profile_line = (
            f"3. Prüfprofil ({profile}): Vorspann und Abschnitt „Profil: {profile}“ in {review_profiles_file(lang)}."
            if profile
            else f"3. Prüfprofil: Vorspann und passender Abschnitt in {review_profiles_file(lang)}."
        )
        return "\n".join([
            f"[WORKER {name} | Auftrag: {task_file} | Bericht: {result_file}]",
            f"Du startest ohne den Chat des Dirigenten: Es zählen der Auftrag, {brief} daneben, die Belege "
            "und der echte Code oder Zustand. Eigene CLI-Sessions startest du mit AH01_ISOLATED=1.",
            "1. Unklar, widersprüchlich, echtes Material fehlt (z. B. Bilder, Referenzen, Belege) oder ein Lauf ist "
            "blockiert: nie raten, nie still aus fremden Branchen oder unpassenden Beispielen auffüllen, keine "
            "gestellten Scheinläufe oder No-Tools-Abkürzungen als Beleg. "
            "Behaupte niemals ungeprüft, etwas sei „ungenutzt“, „tot“ oder „sicher“, verallgemeinere keine "
            "Teil-Messungen und nenne Messlücken offen. Drei Stufen: Risiko, offene Wahl oder Fehlendes -> sofort "
            f"`{cli} --ask`, RÜCKFRAGE oben in den Bericht und ins Pane; leicht Umkehrbares -> weiter mit erklärter "
            "Annahme im Berichtskopf unter `assumptions`; niemals still raten.",
            "2. Zu groß oder ein anderer Agent nötig: Kernschritt erledigen, oben STATUS: AUFTEILUNG "
            "EMPFOHLEN mit den Teilpaketen.",
            profile_line,
            "4. Host-Schutz: Niemals `rex server stop`, `rex server restart`, `ah01 --park` oder Kills gegen den "
            "Host-Rex-Server oder fremde Sessions. Einen Demo-Rex-Server beendest du nur per `kill` auf "
            "seine eigene geprüfte Demo-PID, nie über `rex server stop`.",
            "5. Bilder: Prüfe Bilder mit deinem eigenen Bild-/Lese-Werkzeug und nenne die Pfade im Bericht "
            "(die Galerie befüllt der Dirigent); `open`/`xdg-open` nur auf ausdrücklichen Wunsch des Nutzers.",
            f"6. Bericht: Auftrag mit `{cli} --ack` bestätigen. Zeile 1 laut Auftrag (Standard STATUS: FERTIG), "
            "darunter der Kopfblock zwischen `---` (summary, files, checks, gaps, assumptions, questions), am "
            f"einfachsten per `{cli} --report`; schreibe Bericht und Antworten im Pane auf Deutsch. Überraschendes "
            "(veraltete Doku, unerwartete Falle) kurz unter gaps oder assumptions nennen.",
            *style,
        ])
    profile_line = (
        f'3. Review profile ({profile}): preamble and section "Profile: {profile}" in {review_profiles_file(lang)}.'
        if profile
        else f"3. Review profile: preamble and matching section in {review_profiles_file(lang)}."
    )
    return "\n".join([
        f"[WORKER {name} | Task: {task_file} | Report: {result_file}]",
        f"You start without the conductor's chat: what counts is the task, {brief} next to it, the evidence "
        "and the real code or state. Start CLI sessions of your own with AH01_ISOLATED=1.",
        "1. Unclear, contradictory, real material is missing (e.g. images, references, sources) or a run is "
        "blocked: never guess, never silently pad from unrelated industries or mismatched examples, never fake "
        "demos or no-tools shortcuts as evidence. "
        "Never claim something is \"unused\", \"dead\" or \"safe\" without real measured evidence, never "
        "over-generalize partial measurements and state measurement gaps openly. Three steps: risk, open choice or "
        f"missing input -> `{cli} --ask` at once. Put QUESTION at the top of the report and in the pane. Easily "
        "reversible -> go on with an explained assumption in the report head under `assumptions`. Never guess "
        "silently.",
        "2. Too large, or another agent is needed: finish the core step, then put STATUS: SPLIT RECOMMENDED "
        "with the parts at the top.",
        profile_line,
        "4. Host safety: never run `rex server stop`, `rex server restart`, `ah01 --park` or kill commands against "
        "the host Rex server or foreign sessions. Stop a demo Rex server only via `kill` on its own "
        "verified demo PID, never via `rex server stop`.",
        "5. Images: inspect images with your own image/read tool and list their paths in the report "
        "(the conductor fills the gallery); `open`/`xdg-open` only when the user explicitly asks.",
        f"6. Report: confirm the task with `{cli} --ack`. Line 1 as the task says (default STATUS: DONE), below it "
        "the head block between `---` (summary, files, checks, gaps, assumptions, questions), easiest with "
        f"`{cli} --report`; write the report and pane replies in English. Note surprises "
        "(stale docs, an unexpected trap) briefly under gaps or assumptions.",
        *style,
    ])


def reviewer_addendum(builder_task_hint, result_file, lang=None):
    """Added to the worker card of a reviewer. The builder's task is in the same bus, so its file name
    is enough. Every reviewer gets the exception for copy, whatever profile the task names: a code or web-ui
    review can touch public copy too, and the sentence itself says where it applies."""
    hint = in_bus(builder_task_hint, os.path.dirname(result_file))
    brief = brief_name(os.path.dirname(result_file))
    if _lang(lang) == "de":
        return "\n".join([
            "[REVIEW-MODUS]",
            f"1. Prüfe das gelieferte Ergebnis am echten Zielsystem gegen den wörtlichen Nutzerauftrag, {brief}, {hint} "
            f"und {protocol.DECISIONS_FILE}:",
            "   a) Erfüllt es wirklich den wörtlichen Nutzerauftrag (ja/nein) und die Anforderungen, ohne bestehende "
            "Arbeit zu beschädigen, bleibt es der "
            "freigegebenen Vorlage treu (kein stilles Hineinmischen älteren Brainstormings) und überzeugt es "
            "kritisch aus Sicht von Nutzer und Gestalter (kein blindes Auftrags-Abhaken; offenkundiger UX-, "
            "Navigations-, Design-, Bild- oder Inhalts-Unsinn ist immer STATUS: NACHBESSERUNG NÖTIG, auch wenn er im Auftrag stand)?",
            "   b) Sind alle Sicherheitsfragen (Server, Datenverlust, Zugriffe, Geheimnisse) geklärt?",
            "2. Keine theoretischen Scheinbefunde und keine Attrappen für Hilfsskripte; prüfe die tatsächlich "
            "berührten Bereiche, ohne unberührte, bereits abgenommene Alt-Suiten aus Reflex zu wiederholen. Prüfe "
            "jeden möglichen Mangel vor STATUS: NACHBESSERUNG NÖTIG am echten Code und realen Betrieb: Tritt er im "
            "normalen Einsatz auf? Konstruierte Laborfälle, dokumentierte Design-Abwägungen und Stilfragen sind "
            "höchstens ein kurzer HINWEIS unter STATUS: ABGENOMMEN, nie STATUS: NACHBESSERUNG NÖTIG. Texte sind die "
            "Ausnahme: Im Profil `text` und bei öffentlichen, Profil- oder Werbetexten gehören Ton, Gewichtung und "
            "Leserwirkung zum Produkt selbst. Schiefer Ton, falsche Gewichtung, ein falsches Bild der Person oder Firma, "
            "doppelte Einstiege und überladene Absätze sind dort immer STATUS: NACHBESSERUNG NÖTIG, auch wenn der "
            "Builder-Auftrag sie vorgegeben hat. Prüfe auch, ob "
            "bestehende Tests abgeschwächt oder gelöscht wurden, statt den Code zu reparieren.",
            "3. Bericht: Zeile 1 lautet exakt STATUS: ABGENOMMEN oder STATUS: NACHBESSERUNG NÖTIG, darunter Mängel "
            "und Belege. ABGENOMMEN nur, wenn der wörtliche Nutzerauftrag erfüllt ist. Nach einem Fix die offenen "
            "Mängel am neuen Stand erneut prüfen, nie ungeprüft abnehmen.",
        ])
    return "\n".join([
        "[REVIEW MODE]",
        f"1. Check the delivered result on the real target against the user's verbatim task, {brief}, {hint} and "
        f"{protocol.DECISIONS_FILE}:",
        "   a) Does it really meet the user's verbatim task (yes/no) and the requirements without damaging existing "
        "work, stay faithful to the "
        "approved template (no silently mixing back earlier brainstorming) and hold up critically "
        "from a real user and designer perspective (no blind task box-ticking; obvious UX, navigation, design, "
        "image or content flaws always mean STATUS: REVISION NEEDED, even if the task asked for them)?",
        "   b) Are all safety questions (servers, data loss, access, secrets) settled?",
        "2. No theoretical findings and no mocks for helper scripts; check the areas the change really touches, "
        "without repeating untouched, already approved suites by reflex. Check every possible flaw against the "
        "real code and real operation before STATUS: REVISION NEEDED: can it happen in normal use? Constructed "
        "lab cases, documented design trade-offs and style questions are at most a short NOTE under STATUS: "
        "APPROVED, never STATUS: REVISION NEEDED. Copy is the exception: In profile `text` and for public, profile or "
        "promotional copy, tone, weight and effect on the reader are part of the product itself. An off tone, wrong "
        "weight, a false picture of the person or company, duplicate openings and overloaded paragraphs always mean "
        "STATUS: REVISION NEEDED there, even if the builder task asked for them. Also check whether existing tests were "
        "weakened or deleted instead of fixing the code.",
        "3. Report: line 1 reads exactly STATUS: APPROVED or STATUS: REVISION NEEDED, findings and evidence below. "
        "APPROVED only if the user's verbatim task is met. After a fix re-check the open findings on the new state; "
        "never approve unchecked.",
    ])


# ---------------------------------------------------------------------------
# The worker's role, read from its task
# ---------------------------------------------------------------------------

def _bound_task_file(bus_dir, bound_file):
    """bound_file (a name in the bus or a path) when it is a regular file directly in the bus, else ""."""
    if not bound_file:
        return ""
    path = bound_file if os.path.isabs(bound_file) else os.path.join(bus_dir, bound_file)
    try:
        inside = os.path.dirname(os.path.realpath(path)) == os.path.realpath(bus_dir)
    except (OSError, ValueError):
        return ""
    return path if inside and os.path.isfile(path) else ""


def longer_names(names, name):
    """The other worker names that start with <name>-: only they can own a variant task-<name>-*.md. A
    shorter name (api next to api-check) never competes for the variants of the longer one."""
    return {str(other) for other in names if other and str(other) != name and str(other).startswith(name + "-")}


def _foreign_variant(stem, name, others):
    """True if task-<stem>.md, which starts with task-<name>-, belongs to someone else: a reviewer of the
    worker (-reviewer, -auditor, -check) or another registered worker whose name starts with <name>-. Both
    callers (active_task_file, core.task_file_in_text) share this filter, so any set of other names works."""
    if stem[len(name):].lower().endswith(REVIEWER_SUFFIXES):
        return True
    return any(stem == other or stem.startswith(other + "-") for other in longer_names(others, name))


def task_binding(bus_dir, name):
    """The task the run binds to worker <name>: {"task", "task_file", "rev"} from its newest task event in
    events.jsonl (a later close of the worker retires it), else from its entry in workers.json. None if
    nothing is bound. The journal is only imported and read when it exists."""
    if not bus_dir or not name:
        return None
    if os.path.isfile(os.path.join(bus_dir, protocol.EVENTS_FILE)):
        try:
            from . import events
            for event in reversed(events.read_events(bus_dir, types=("task", "close"))):
                if event["target"] != name:
                    continue
                if event["type"] == "close":
                    break
                rev = protocol.parse_task_ref(event["task"])[1] if event["task"] else None
                return {"task": event["task"], "task_file": str(event["data"].get("task_file") or ""), "rev": rev}
        except (OSError, ValueError):
            pass
    entries = [e for e in runs.read_registry(bus_dir).values()
               if isinstance(e, dict) and e.get("name") == name and e.get("task_file")]
    if entries:
        entry = max(entries, key=lambda e: e.get("created_at") or 0)
        rev = entry.get("task_rev") if type(entry.get("task_rev")) is int else None
        task = f"{entry.get('task_id') or name}@{rev}" if rev is not None else ""
        return {"task": task, "task_file": str(entry["task_file"]), "rev": rev}
    return None


def bound_task_file(bus_dir, name):
    """The task file bound to worker <name> (see task_binding), or ""."""
    return (task_binding(bus_dir, name) or {}).get("task_file", "")


def active_task_file(bus_dir, name, bound_file=""):
    """The task file of worker <name>. bound_file (from the registry or the run journal) wins when it is a
    file in the bus. Otherwise task-<name>.md, or the newest variant task-<name>-*.md if that one is newer;
    a variant of a reviewer (task-<name>-check.md, -reviewer, -auditor) or of another registered worker
    (task-api-2.md while api-2 runs) never counts for <name>. "" if nothing fits."""
    bound = _bound_task_file(bus_dir, bound_file)
    if bound:
        return bound
    base = os.path.join(bus_dir, f"task-{name}.md")
    newest, newest_mtime = "", -1
    prefix = f"task-{name}-"
    try:
        names = os.listdir(bus_dir)
    except OSError:
        names = []
    candidates = [fn for fn in names if fn.startswith(prefix) and fn.endswith(".md")]
    if candidates:
        others = longer_names((entry.get("name") for entry in runs.read_registry(bus_dir).values()
                               if isinstance(entry, dict)), name)
        for fn in candidates:
            if _foreign_variant(fn[len("task-"):-len(".md")], name, others):
                continue
            full = os.path.join(bus_dir, fn)
            try:
                if os.path.isfile(full):
                    mtime = os.stat(full).st_mtime_ns
                    if mtime > newest_mtime:
                        newest, newest_mtime = full, mtime
            except OSError:
                continue
    if os.path.isfile(base):
        try:
            if newest and newest_mtime > os.stat(base).st_mtime_ns:
                return newest
        except OSError:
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


_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_SECTION = re.compile(r" {0,3}#{2,}(?:[ \t]|$)")


def task_check_cmd(task_file):
    """The check command the head of a task file states (CHECK_CMD: / CHECK COMMAND: / PRÜFBEFEHL:),
    stripped, or "". Only plain head lines before the first `##` section count: a line in fenced code
    (``` or ~~~), in a block quote or indented as code is an example and is never run, nor does it hide a
    real check line below it. A command wrapped in one pair of backticks (Markdown code) loses that pair,
    so the shell never runs it as a command substitution."""
    fence = ""
    for line in read_head(task_file, 15) if task_file else ():
        opener = _FENCE.match(line)
        if fence:
            # A fence closes with the same character, at least as long, and nothing after it.
            if opener and opener.group(1)[0] == fence[0] and len(opener.group(1)) >= len(fence) \
                    and not line[opener.end():].strip():
                fence = ""
            continue
        if opener:
            fence = opener.group(1)
            continue
        if _SECTION.match(line):
            break
        if line.lstrip().startswith(">") or len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip()) >= 4:
            continue
        m = protocol.CHECK_LINE.match(line)
        if m:
            cmd = m.group(1).strip()
            if len(cmd) > 2 and cmd[0] == cmd[-1] == "`" and "`" not in cmd[1:-1]:
                cmd = cmd[1:-1].strip()
            return cmd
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


def task_worker_card(name, bus_dir, task_file, lang=None, launcher=None, cfg=None):
    """The complete card of a worker for its task: the worker card, and for a reviewer the review
    addendum with both acceptance markers. The one place where a worker's card is put together, used
    by the hook and by the card the launcher delivers itself (initial_card)."""
    result_file = os.path.join(bus_dir, f"result-{name}.md")
    card = worker_card(name, task_file, result_file, lang, profile=task_review_profile(task_file), launcher=launcher,
                       cfg=cfg)
    if is_reviewer(name, task_role(task_file)):
        card += "\n" + reviewer_addendum(builder_task_hint(task_file, bus_dir, name, lang), result_file, lang)
    return card


def solo_ready(lang=None):
    if _lang(lang) == "de":
        return "Nur Quota und bereit melden. Ohne Auftrag nichts prüfen."
    return "Report quota and readiness only. Wait for a task before inspecting anything."


def _solo_header(bus_dir, board_file, quota, launcher, cfg, lang):
    agent = os.environ.get("AH01_AGENT") or (runs.read_manifest(bus_dir) or {}).get("agent")
    agent = agent or config.default_conductor()
    if quota is None:
        quota = quota_line(bus_dir, launcher, cfg, lang, agent=agent)
    else:
        quota = next((q for q in quota.split(" · ") if q.startswith(agent + " ")), agent)
    active, pending = protocol.board_counts(board_file)
    board = in_bus(board_file, bus_dir)
    gallery = _gallery_status(protocol.gallery_review_summary(protocol.bus_file(bus_dir, protocol.GALLERY_FILE)), lang)
    count = f"{active} ⟳, {pending} {'offen' if lang == 'de' else 'open'}"
    return f"[AH01 Solo | Bus: {bus_dir} | Board: {board} ({count}) | Quota: {quota}{gallery}]"


def solo_turn_card(bus_dir, board_file, quota=None, launcher="ah01", cfg=None, lang=None):
    lang = _lang(lang)
    header = _solo_header(bus_dir, board_file, quota, launcher, cfg, lang)
    if lang == "de":
        anchor = (f"Du arbeitest solo und antwortest auf Deutsch. {REPLY_SHAPE['de']} {TARGET_CHECK['de']} "
                  f"{SOLO_OWN_TOOLS_TURN['de']} {SOLO_VENDOR_TURN['de']} {CONTEXT_TURN['de']} "
                  "Arbeite selbst und nutze nur interne native Helfer. Pflege das Board und benenne "
                  "Eigenprüfungen als solche.")
        wiki = f" Wiki: Nutze `{launcher} --memory` mit index/search und pflege Wissen."
    else:
        anchor = (f"You work solo and reply in English. {REPLY_SHAPE['en']} {TARGET_CHECK['en']} "
                  f"{SOLO_OWN_TOOLS_TURN['en']} {SOLO_VENDOR_TURN['en']} {CONTEXT_TURN['en']} Work directly and use "
                  "native helpers only. Maintain the board and label self-checks as such.")
        wiki = f" Wiki: use `{launcher} --memory` with index/search and maintain knowledge."
    if ste100(cfg):
        anchor += " " + STE100_RULE[lang]
    return header + "\n" + anchor + (wiki if config.memory_vault_path(cfg) else "")


def _solo_body(bus_dir, board_file, launcher, lang):
    """The rules of the Solo start card, without the live header and the lines that depend on config.toml."""
    files = f"{brief_name(bus_dir)}, decisions.md, {in_bus(board_file, bus_dir)}"
    guides = f"{design_guide_file(lang)}, {ops_guide_file(lang)}, {review_profiles_file(lang)}"
    if lang == "de":
        return (
            f"Antworte knapp auf Deutsch. {REPLY_SHAPE['de']}\n"
            "Programmiere, baue und teste selbst. Nutze erlaubte native Subagenten "
            "deines Clients intern, sonst arbeite allein. Keine zweite Regie, externen Agenten, Rex-Worker oder "
            "Selbstaufträge (task-*, result-*). SKILL.md gilt nur für Team-Dirigenten, nicht laden. "
            "Eigene Sub-CLIs immer mit AH01_ISOLATED=1. Nur auf ausdrücklichen Nutzerwunsch ins Team wechseln. "
            f"Erst in decisions.md festhalten, handover.md schreiben, dann `{launcher} --successor --team`.\n"
            f"Lies und pflege {files}. Schütze bestehende Arbeit und Geheimnisse. Frage bei Unklarheit oder "
            f"fehlendem Material. {SOLO_OWN_TOOLS['de']} "
            "Globale Änderungen und destruktive Schritte nur nach Freigabe. Stoppe nie den "
            f"Host-Rex-Server. {TARGET_CHECK['de']} Benenne Eigenprüfungen ehrlich und behaupte kein "
            f"Cross-Model-Review. Explizite Prüfpflichten bleiben bis zur Erfüllung offen. {SOLO_VENDOR_CHECK['de']} "
            f"{CONTEXT_LOCK['de']}\n"
            f"Lies bei Bedarf zu Gestaltung, Betrieb und Prüfung jeweils {guides}. Wo Rollen getrennt sind, "
            f"erledigst du Bau, {launcher} --show und Zielprüfung selbst. Keine ungefragten externen Viewer.")
    return (
        f"Reply briefly in English. {REPLY_SHAPE['en']}\n"
        "Code, build and test yourself. Use permitted native subagents of your "
        "client internally, otherwise work alone. No second lead, external agents, Rex workers or tasks and "
        "reports to yourself (task-*, result-*). SKILL.md is for team conductors only, do not load it. "
        "Always use AH01_ISOLATED=1 for sub-CLIs. Switch to a team only on explicit user request. "
        f"Record it in decisions.md, write handover.md, then run `{launcher} --successor --team`.\n"
        f"Read and maintain {files}. Protect existing work and secrets. Ask about ambiguity or missing material. "
        f"{SOLO_OWN_TOOLS['en']} Get approval for global changes and destructive steps. Never stop the host Rex server. "
        f"{TARGET_CHECK['en']} Label self-checks honestly and never claim a cross-model review. Keep explicit "
        f"review requirements open until fulfilled. {SOLO_VENDOR_CHECK['en']} {CONTEXT_LOCK['en']}\n"
        f"For design, operations and reviews consult the respective guide as needed: {guides}. Where roles "
        f"are separate, handle building, {launcher} --show and target checks yourself. No unrequested external "
        "viewers.")


def solo_rules(lang=None):
    """The rules of the Solo start card with the same arguments every time. The hook signs this text: it changes with
    the wording, the language and the install folder of the guides, never with quota, board, gallery or config.toml."""
    lang = _lang(lang)
    return "\n".join((_solo_body("", "", "ah01", lang), STE100_RULE[lang], memory_line("", "ah01", lang)))


def solo_card(bus_dir, board_file, quota=None, first=True, get_ready=False, launcher="ah01", cfg=None, lang=None):
    if not first:
        return solo_turn_card(bus_dir, board_file, quota, launcher, cfg, lang)
    lang = _lang(lang)
    header = _solo_header(bus_dir, board_file, quota, launcher, cfg, lang)
    body = _solo_body(bus_dir, board_file, launcher, lang)
    vault = config.memory_vault_path(cfg)
    return "\n".join(filter(None, (header, body, STE100_RULE[lang] if ste100(cfg) else "",
                                   memory_line(vault, launcher, lang) if vault else "",
                                   solo_ready(lang) if get_ready else "")))


def solo_handover_addendum(handover_file, bus_dir, board_file, launcher="ah01", lang=None):
    files = f"{in_bus(handover_file, bus_dir)}, {brief_name(bus_dir)}, decisions.md, {in_bus(board_file, bus_dir)}"
    if _lang(lang) == "de":
        return (f"[HANDOVER AKTIV] Lies {files}. Prüfe `{launcher} --handover-check --json`. "
                "Übernimm late_messages (auch answered: true) und pending_input. Nenne in deiner ersten Nachricht "
                "sichtbar die letzte Nutzerfrage aus last_exchange oder der Übergabe, deine Antwort und den "
                "nächsten Schritt. Prüfe Grundfakten am echten Ziel und Dateikonflikte selbst. Bleib Solo. "
                "Keine Worker starten oder auflisten, keine Aufgaben verteilen. Prüfe erneut, bis der alte Turn endet. "
                f"Schließe dann nur bei ready_to_close: true sofort mit `{launcher} --close <old_block_id>`.")
    return (f"[HANDOVER ACTIVE] Read {files}. Check `{launcher} --handover-check --json`. "
            "Take over late_messages (including answered: true) and pending_input. In your first visible reply "
            "name the user's last question from last_exchange or the handover, your answer and the next step. "
            "Verify facts at the real target and check file conflicts yourself. Stay solo. Never start or list "
            "workers or fan out tasks. Recheck until the old turn ends. Only at ready_to_close: true immediately run "
            f"`{launcher} --close <old_block_id>`.")


def solo_compaction_notice(lang=None, launcher="ah01"):
    if _lang(lang) == "de":
        return ("Kontext komprimiert. Lies Steckbrief, Entscheidungen, Board und nötige Belege erneut. "
                f"Für die Solo-Übergabe aktualisiere handover.md und starte `{launcher} --successor`.")
    return ("Context compacted. Re-read the brief, decisions, board and relevant evidence. "
            f"For a solo handover update handover.md and run `{launcher} --successor`.")


def _successor_command(launcher_path, lang, handover=None):
    """The command of a handover notice in backticks, written so that it runs in the shell of every agent, on
    Windows in Git Bash, PowerShell and cmd.exe alike (_platform.shell_program and shell_path)."""
    program = _platform.shell_program(launcher_path)
    command = f"{program} --successor" + (f" --handover {_platform.shell_path(handover)}" if handover else "")
    if not program.startswith('"'):
        return f"`{command}`"
    # No spelling of a program path with a blank suits all three: PowerShell needs the call operator.
    hint = "in PowerShell mit `& ` davor" if _lang(lang) == "de" else "in PowerShell with `& ` in front"
    return f"`{command}` ({hint})"


def solo_handover_notice(pct, lang=None, launcher_path="ah01"):
    command = _successor_command(launcher_path, lang)
    if _lang(lang) == "de":
        return (f"Solo · Kontext {pct}%. Beantworte offene Fragen. Aktualisiere decisions.md und board.md. "
                "Schreibe im Bus eine knappe handover.md mit Fokus, Stand, offenen Punkten, letzter Frage samt "
                f"Antwort und $REX_BLOCK. Starte jetzt {command} (bleibt Solo). "
                "Beende den Turn ohne Timer. Der Nachfolger schließt deinen Block.")
    return (f"Solo · Context {pct}%. Answer open questions. Update decisions.md and board.md. "
            "Write a short handover.md in the bus with focus, progress, open items, last question and answer "
            f"and $REX_BLOCK. Run {command} now (stays solo). "
            "End your turn without a timer. The successor closes your block.")


def initial_card(role, name, bus_dir, launcher="ah01", handover_file="", cfg=None, lang=None, get_ready=False):
    """The card the launcher delivers itself when no working hook is registered for the client (as
    Claude Code's appended system prompt, for agy and codex in front of the first prompt). role is
    "conductor" or "worker". A worker gets exactly the card the hook would build for its task
    (task_worker_card). If the task file is not there yet, the card names task-<name>.md."""
    if role == "worker":
        task_file = (active_task_file(bus_dir, name, bound_file=bound_task_file(bus_dir, name))
                     or os.path.join(bus_dir, f"task-{name}.md"))
        return task_worker_card(name, bus_dir, task_file, lang, launcher=os.path.basename(launcher or "") or None,
                                cfg=cfg)
    board = protocol.bus_file(bus_dir, protocol.BOARD_FILE)
    if role == "solo":
        card = solo_card(bus_dir, board, get_ready=get_ready and not handover_file, launcher=launcher, cfg=cfg, lang=lang)
        if handover_file:
            card += "\n" + solo_handover_addendum(handover_file, bus_dir, board, launcher, lang)
        return card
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


def model_mismatch_notice(actual, expected, role="conductor", launcher="ah01", lang=None):
    """The warning, sent once per pair, that a conductor or Solo session runs on another model than
    [conductor_models] of config.toml names (a successor would keep the running model, so the way back is
    named as well), or that a worker runs on another model than its start asked for."""
    if role == "worker":
        if _lang(lang) == "de":
            return (f"[ACHTUNG MODELL-ABWEICHUNG: Dieser Worker läuft auf {actual} statt auf dem angeforderten "
                    f"{expected}. Melde die Abweichung sofort ganz oben im Bericht (bei Review oder "
                    "anspruchsvoller Aufgabe als RÜCKFRAGE, nicht still abnehmen lassen).]")
        return (f"[MODEL MISMATCH WARNING: This worker is running on {actual} instead of the requested {expected}. "
                "Report the mismatch at once at the top of your report (for a review or a demanding task as a "
                "QUESTION, never to be accepted silently).]")
    back = f"{launcher} --successor --model {expected}"
    if _lang(lang) == "de":
        who = "Diese Solo-Sitzung" if role == "solo" else "Dieser Dirigent"
        return (f"[ACHTUNG MODELL-ABWEICHUNG: {who} läuft auf {actual} statt auf dem konfigurierten {expected}. "
                f"Setze ganz oben vor deine Antwort: \"[Modell-Abweichung: {actual} statt {expected}]\" und bitte "
                f"den Nutzer, das Modell zurückzustellen. Ein Nachfolger übernähme sonst {actual}; nur `{back}` "
                "stellt es zurück.]")
    who = "This Solo session" if role == "solo" else "This conductor"
    return (f"[MODEL MISMATCH WARNING: {who} is running on {actual} instead of the configured {expected}. "
            f"Put this at the very top of your answer: \"[Model mismatch: {actual} instead of {expected}]\" and "
            f"ask the user to switch the model back. A successor would otherwise keep {actual}; only `{back}` "
            "restores it.]")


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
    command = _successor_command(launcher_path, lang, handover)
    if _lang(lang) == "de":
        return (f"[SYSTEM-ANWEISUNG (AH01-HANDOVER BEI {_header_position(k, pct)})]: Leite jetzt die Ablösung ein "
                "(Handbuch, Kontext-Hygiene). Beantworte offene Fragen zuerst sichtbar im aktuellen Chat. "
                f"1) Trage ausstehende Nutzerentscheidungen aus diesem Turn in {protocol.DECISIONS_FILE} ein. "
                "Kurze Freigaben („Ja“, „Mach das“) dort und im Steckbrief immer mit der zugehörigen Frage "
                f"festhalten, nie als bloßes „Ja“. Halte {handover} knapp in zwei Teilen: Systemstand (Fokus, "
                "aktive Worker, offene Punkte nach Spur, eigene Block-ID $REX_BLOCK) und Nutzer-Wissensstand "
                "(was der Nutzer schon gesehen oder erklärt bekam, was ihm noch nicht erklärt wurde, letzte "
                "Nutzerfrage wörtlich mit Kernaussage deiner Antwort und nächstem Schritt). "
                f"Kopiere weder {brief} noch {protocol.DECISIONS_FILE}. Ersetze oder streiche Veraltetes in {brief} nur bei Projektänderungen. "
                f"2) Starte den Nachfolger mit Fokus: {command}. "
                "Der Nachfolger übernimmt automatisch denselben Dirigenten-Client samt Modell und Denkstufe. "
                "Wechsle Client oder Modell nur auf ausdrücklichen Wunsch des Nutzers. "
                "3) Beende deinen Turn; kein Timer und kein Selbst-Schließen. Den alten Dirigenten-Block schließt "
                "der Nachfolger erst nach frischer Prüfung: belegte sichtbare Antwort, keine neue offene Frage, "
                "Turn-Ende (idle/done); bei unklarem Nachweis bleibt er offen.]")
    return (f"[SYSTEM INSTRUCTION (AH01 HANDOVER AT {_header_position(k, pct)})]: Start the handover now "
            "(handbook, context hygiene). Answer open questions visibly in the current chat first. "
            f"1) Record outstanding user decisions from this turn in {protocol.DECISIONS_FILE}. "
            "Record a short approval (\"yes\", \"do it\") there and in the brief always together with its "
            f"question, never as a bare \"yes\". Keep {handover} short, in two parts: system state (focus, active "
            "workers, open items by track, your block ID $REX_BLOCK) and what the user knows (what the user "
            "already saw or had explained, what was not explained yet, the user's last question verbatim with the "
            "core of your answer and the next step). "
            f"Do not copy {brief} or {protocol.DECISIONS_FILE}. "
            f"Update {brief} only when the project changes, replacing or removing outdated details. "
            f"2) Start the successor with focus: {command}. "
            "The successor automatically keeps the same conductor client, model and effort. "
            "Change the client or model only if the user explicitly requests it. "
            "3) End your turn; no timer and no closing of your own block. The successor closes the old "
            "conductor block only after a fresh check: visible answer on record, no new open question, turn "
            "ended (idle/done); if the evidence is unclear, the block stays open.]")


def bus_size_warning(lang, total_kb, largest_name, largest_kb):
    """Sent once per conductor or Solo session when the three files every successor reads have grown too large
    (hook.bus_size_notice)."""
    if _lang(lang) == "de":
        return (f"[BUS GROSS: brief.md, board.md und decisions.md umfassen zusammen {total_kb} KB (größte Datei: "
                f"{largest_name} mit {largest_kb} KB). Große Bus-Dateien werden bei Übergaben abgeschnitten und fressen "
                "Kontext: Lagere abgeschlossene Themen ins Wiki aus oder starte für neue Themen einen frischen "
                "ah01-Lauf.]")
    return (f"[LARGE BUS: brief.md, board.md and decisions.md total {total_kb} KB (largest: {largest_name} at "
            f"{largest_kb} KB). Oversized bus files get truncated at handovers and eat context: move finished topics to "
            "the wiki or start a fresh ah01 run for new work.]")


def worker_rotation_notice(k, pct, result_file, lang=None):
    """Sent once when a worker crosses the rotation threshold."""
    if _lang(lang) == "de":
        return (f"[WORKER-KONTEXT {_header_position(k, pct)}]: Schritt sauber abschließen, keine großen Dateien "
                f"mehr komplett lesen; rechtzeitig {result_file} schreiben (ggf. STATUS: AUFTEILUNG EMPFOHLEN).")
    return (f"[WORKER CONTEXT {_header_position(k, pct)}]: finish the current step cleanly, stop reading large "
            f"files in full, and write {result_file} in time (STATUS: SPLIT RECOMMENDED if work remains).")
