"""The two conductor cards: the full start card and the two line turn card agy gets in every
follow-up turn. Size budgets, the rules that must never slip and the pointers to the guides."""
import hashlib
import itertools
import json
import os
import re
import time
import types

from tests.helpers import IsolatedCase

from ah01 import cards, config, runs

# The main job of the start card and the goal at the front of the turn anchor have budgets of their own, so do
# the reply layout (REPLY_SHAPE_MAX) and the example question of the start card (REPLY_EXAMPLE_MAX). The rest of
# each card has a budget of its own as well (REST_*, see RestWithinOldBudgetTest). The content bridge made the
# layout longer, so the rest had to shrink: the rests went down from 2420, 600 and 710 to 2200, 480 and 560.
# The calm wording (CalmSentencesTest) raised the budgets of the clauses on purpose, the rests stayed: full
# sentences instead of a telegraphic style with parentheses, the bottom line and the list of unasked details in the
# layout (560 to 820), and the hard check on the visible target in the main job (370 to 700) and the turn goal
# (190 to 480), of which TARGET_CHECK_MAX is the check itself.
# The plain verdict (PlainVerdictTest) raised the layout once more (820 to 1150): the verdict in the first sentence,
# acute findings apart from routine, fact, reason and consequence per key point and a bottom line without repetition
# are new duties, and every older duty stayed. The rests did not change.
# The lock on early target links (TargetLinkTest) raised only the check (320 to 480) and with it the main job (700 to
# 860) and the turn goal (480 to 640): the target URL comes only with the change visible there, and a local or unreviewed
# state is named as such. That is a new duty on top of the visual check, which stayed.
# The selection brake (EssentialsTest) lowered them again: the layout from 1150 to 1100, the check from 480 to 440, the
# main job from 860 to 820 and the turn goal from 640 to 600. Every duty of the check stayed.
# The natural wording (NaturalReplyTest) dropped the counted sentences and paragraphs and kept every budget.
# The rule on vendors and the lock on the client's own slash commands (VendorAndContextTest) are two new duties with
# budgets of their own, a full one for the start cards and a short one for every follow-up turn. The short ones are
# as tight as the unchanged factor 3 comparison of turn and start card asks for. Every older budget (layout, check,
# main job, goal, example and the rests) stayed.
# Own access before the user's hands (OwnToolsTest) is the next duty with budgets of its own: 350 characters for the full
# rule in the start cards, 110 for the short one in every follow-up turn. The factor 3 and factor 4 comparisons of turn
# and start card, the limit on negations and every older budget stayed; factor 4 is what keeps the short one this short.
# The three guards of the team start card (ConductorGuardsTest) have budgets of their own: 190 characters for large media
# searches, 230 for rejected results, 290 for the model mix. They stand in no follow-up card and in no Solo card, so every
# other budget, both factors and the limit on negations are unchanged. Concepts and drafts for workers raised the first from
# 190 to 260, single runs and the user's wish for a different model the last from 290 to 380. Workers who think from the
# real sources raised the first once more, from 260 to 360.
# The short anchor on delegating (DelegateTurnTest) is the one new duty of the follow-up turn: in two failed runs the start
# card was hundreds of steps back. It stands in the turn card and the reminder of the team conductor only, so the turn card
# and the anchor grew by exactly its length and a space; the Solo budgets, the rests, both factors and the limit on negations did not move.
# Staying on the task (StayOnTaskTest) is one more duty of the team conductor, in full in the start card and short in every
# follow-up turn. Each card grew by exactly the longer language and a space. The full sentence in the turn as well would have
# broken factor 4, so the turn has a form of its own; both factors, the rests and the limit on negations did not move.
TARGET_CHECK_MAX = 440          # characters of the hard check on the visible target, in every card and the reminder
MAIN_JOB_MAX = 820              # characters of the main job line, with brief.md and board.md and the check
TURN_GOAL_MAX = 600             # characters of the goal sentences in the turn anchor, with the check
REST_START_CARD_MAX, REST_TURN_CARD_MAX, REST_TURN_CARD_WITH_MEMORY_MAX = 2200, 480, 560
# The reply layout (cards.REPLY_SHAPE: the plain verdict first, acute findings apart, as brief as possible and as full as
# understanding takes, clear to a fresh reader, details as a linked file, technical terms, one stop on confusion, no
# unasked internals, a bottom line that is clear on its own with a single question, the one-path clause
# cards.ONE_PATH and options only on a real open choice cards.REPLY_CHOICE). All
# four cards and the follow-up reminder carry it, so the clauses are in it.
REPLY_CHOICE_MAX = 50           # characters of the options clause inside the reply layout
ONE_PATH_MAX = 50               # characters of the one-path clause inside the reply layout
REPLY_SHAPE_MAX = 1100          # characters of the reply layout, in the start card, the turn anchor and both Solo cards
REPLY_EXAMPLE_MAX = 200         # characters of the example question, in the start card only
VENDOR_CHECK_MAX, CONTEXT_LOCK_MAX = 550, 330   # characters of the two full rules, in the start cards only
VENDOR_TURN_MAX, CONTEXT_TURN_MAX = 190, 120    # characters of their short forms, in the turn cards and the reminder
OWN_TOOLS_MAX, OWN_TOOLS_TURN_MAX = 350, 110    # characters of the rule on own access, full and short
MEDIA_SEARCH_MAX, REJECTED_LOCK_MAX, MODEL_MIX_MAX = 360, 230, 380   # characters of the guards, team start card only
DELEGATE_TURN_MAX = 171         # characters of the anchor on delegating, team turns only: the length of the German one
STAY_ON_TASK_MAX, STAY_ON_TASK_TURN_MAX = 143, 82   # characters of the rule on staying on the task, start card and team turns
GUARDS_MAX = MEDIA_SEARCH_MAX + 1 + REJECTED_LOCK_MAX + 1 + MODEL_MIX_MAX + 1
START_RULES_MAX = VENDOR_CHECK_MAX + 1 + CONTEXT_LOCK_MAX + 1 + OWN_TOOLS_MAX + 1
TURN_RULES_MAX = VENDOR_TURN_MAX + 1 + CONTEXT_TURN_MAX + 1 + OWN_TOOLS_TURN_MAX + 1
START_CARD_MAX = (REST_START_CARD_MAX + MAIN_JOB_MAX + 1 + REPLY_SHAPE_MAX + 1
                  + REPLY_EXAMPLE_MAX + 1 + START_RULES_MAX + GUARDS_MAX + STAY_ON_TASK_MAX + 1)   # no memory/handover
TURN_CARD_MAX = (REST_TURN_CARD_MAX + TURN_GOAL_MAX + 1 + REPLY_SHAPE_MAX + 1 + TURN_RULES_MAX
                 + DELEGATE_TURN_MAX + 1 + STAY_ON_TASK_TURN_MAX + 1)             # no memory note
TURN_CARD_WITH_MEMORY_MAX = TURN_CARD_MAX - REST_TURN_CARD_MAX + REST_TURN_CARD_WITH_MEMORY_MAX
SOLO_CLAUSES_MAX = REPLY_SHAPE_MAX + 1 + TARGET_CHECK_MAX + 1   # the layout and the check, in both Solo cards
SOLO_CARD_MAX = 1900 + SOLO_CLAUSES_MAX + START_RULES_MAX      # Solo start card without memory
SOLO_TURN_MAX = 550 + SOLO_CLAUSES_MAX + TURN_RULES_MAX
SOLO_TURN_WITH_MEMORY_MAX = 660 + SOLO_CLAUSES_MAX + TURN_RULES_MAX
# The turn anchor of 912b090 with the style rule on had 17 negations in German. The calm, positive anchor keeps the
# limit of 4. Its length limit (style rule on, wiki note off) went up from 1100: the bottom line, the unasked details
# and the check on the visible target are new duties, and full sentences are longer than the telegraphic style. It went
# up from 1660 to 1940 with the plain verdict, by the growth of the reply rule only (PlainVerdictTest), and to 2100 with
# the lock on early target links, by the growth of the check (TargetLinkTest). The selection brake brought it down to 2040.
# The short rules on vendors and client commands raised it by their own budget and nothing else (VendorAndContextTest),
# and so did the one on own access (OwnToolsTest), the anchor on delegating (DelegateTurnTest) and the short form of the
# rule on staying on the task (StayOnTaskTest).
TURN_ANCHOR_MAX = 2040 + TURN_RULES_MAX + DELEGATE_TURN_MAX + 1 + STAY_ON_TASK_TURN_MAX + 1
ANCHOR_NEGATIONS_MAX = 4
NEGATIONS = {"de": r"\b(nie|niemals|nicht|nichts|kein|keine|keinen|keiner|null|ohne)\b",
             "en": r"\b(no|never|not|nothing|without|don't|zero)\b"}
# The reply layout and the reply rule, word for word: the rule is the layout, which names the next step
# itself.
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
          " Bei klarem Weg reicht eine Ja/Nein-Frage. Biete Optionen nur bei echter offener Wahl an.",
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
          " On a clear path a yes/no question is enough. Offer options only on a real open choice.",
}
REPLY_RULE = REPLY_SHAPE
# The reply layout and rule of 3e63a0a, before the natural wording (NaturalReplyTest): it counted sentences and paragraphs.
COUNTED_REPLY_SHAPE = {
    "de": "Nenne im ersten Satz im Klartext das Wichtigste oder dein Urteil, ernste Probleme ungeschminkt statt hinter "
          "Arbeitsstatus oder Fachjargon. Melde akute oder kritische Funde getrennt von Routinethemen, deren Details "
          "warten. Halte Antworten auf einen Blick erfassbar: zuerst das Gefragte, nur Wesentliches mit Grund und Folge, "
          "höchstens drei kurze, ruhige Absätze statt betitelter Abschnitte oder Klammer-Ketten. Details, Chronologien "
          "und Belege gehören mit klickbarem Link in Datei oder Wiki. Nenne vor jeder Frage und jedem Rückbezug "
          "Gegenstand, Grund oder konkrete Stelle und Folge; behandle alte Chats und Notizen als unbekannt. Behalte "
          "Fachbegriffe. Bei Unverständnis stoppe, gliedere neu und zeige die konkrete Stelle. Lass ungefragte Hashes, "
          "Ordnernamen, API-Pfade und interne Worker- oder Dateinamen weg. Ab drei Sätzen folgt ein `Fazit:` statt "
          "Wiederholung, höchstens zwei kurze Sätze: Ergebnis und nächster Schritt oder eine kurze, einfache Frage statt "
          "Sammelfrage. Kürzere nennen den nächsten Schritt."
          " Bei klarem Weg reicht eine Ja/Nein-Frage. Biete Optionen nur bei echter offener Wahl an.",
    "en": "In the first sentence state the main point or your verdict in plain words, serious problems bluntly instead "
          "of behind work status or jargon. Report acute or critical findings separately from routine topics, whose "
          "details wait. Keep replies graspable at a glance: first what was asked, only essentials with reason and "
          "consequence, at most three short, calm paragraphs instead of titled sections or chained parentheses. Details, "
          "timelines and evidence go in a file or the wiki with a clickable link. Before every question and reference "
          "back, name the subject, the reason or exact passage and the consequence; treat old chats and notes as unknown. "
          "Keep technical terms. On confusion stop, restructure and show the exact passage. Omit unasked hashes, folder "
          "names, API paths and internal worker or file names. From three sentences on end with `Bottom line:` instead "
          "of repetition, at most two short sentences: result and next step, or one short, simple question instead of a "
          "bundle. Shorter ones name the next step."
          " On a clear path a yes/no question is enough. Offer options only on a real open choice.",
}
COUNTED_REPLY_RULE = COUNTED_REPLY_SHAPE
# The reply layout and rule of 2eb4c3a, before the selection brake (EssentialsTest).
LINK_REPLY_SHAPE = {
    "de": "Nenne im ersten Satz im Klartext das Wichtigste oder dein Urteil, ernste Probleme ungeschminkt statt hinter "
          "Arbeitsstatus oder Fachjargon. Melde akute oder kritische Funde getrennt von Routinethemen. Halte Antworten "
          "kurz und auf einen Blick erfassbar: ruhige, zusammenhängende Sätze statt Aufsatz oder Klammer-Ketten, je "
          "Kernpunkt Fakt, Grund und konkrete Folge in ein bis zwei Sätzen. Details, Listen und Belege gehören in eine "
          "Datei oder ins Wiki mit klickbarem Link. Nenne vor jeder Frage und jedem Rückbezug Gegenstand, Grund oder "
          "konkrete Stelle und Folge; behandle alte Chats und Notizen als unbekannt. Behalte Fachbegriffe. Bei "
          "Unverständnis stoppe, gliedere neu und zeige die konkrete Stelle. Lass ungefragte Hashes, Ordnernamen, "
          "API-Pfade und interne Worker- oder Dateinamen weg. Beende Antworten ab drei Sätzen mit einem `Fazit:` statt "
          "Wiederholung, höchstens zwei kurze Sätze: Ergebnis und nächster Schritt oder je offenem Punkt genau eine "
          "kurze, einfache Frage. Kürzere Antworten nennen einen echten nächsten Schritt im Text. Bei klarem Weg "
          "reicht eine Ja/Nein-Frage. Biete Optionen nur bei echter offener Wahl an.",
    "en": "In the first sentence state the main point or your verdict in plain words, serious problems bluntly instead "
          "of behind work status or jargon. Report acute or critical findings separately from routine topics. Keep "
          "replies short and graspable at a glance: calm, connected sentences instead of an essay or chained "
          "parentheses, for each key point the fact, the reason and the concrete consequence in one or two sentences. "
          "Details, lists and evidence belong in a file or the wiki with a clickable link. Before every question and "
          "reference back, name the subject, the reason or exact passage and the consequence; treat old chats and "
          "notes as unknown to the user. Keep technical terms. On confusion stop, restructure and show the exact "
          "passage. Leave out unasked hashes, folder names, API paths and internal worker or file names. End replies "
          "of three or more sentences with a `Bottom line:` instead of a repetition, at most two short sentences: "
          "result and next step, or exactly one short, simple question per open point. Shorter replies name a real next "
          "step in the text. On a clear path a yes/no question is enough. Offer options only on a real open choice.",
}
LINK_REPLY_RULE = LINK_REPLY_SHAPE
# The reply layout and rule of ebed4bf, before the lock on early target links (TargetLinkTest).
PLAIN_REPLY_SHAPE = {
    "de": "Nenne im ersten Satz im Klartext das Wichtigste oder dein Urteil, ernste Probleme ungeschminkt statt hinter "
          "Arbeitsstatus oder Fachjargon. Melde akute oder kritische Funde getrennt von Routinethemen. Halte Antworten "
          "kurz und auf einen Blick erfassbar: ruhige, zusammenhängende Sätze statt Aufsatz oder Klammer-Ketten, je "
          "Kernpunkt Fakt, Grund und konkrete Folge in ein bis zwei Sätzen. Details, Listen und Belege gehören in eine "
          "Datei oder ins Wiki mit klickbarem Link. Nenne vor jeder Frage und jedem Rückbezug Gegenstand, Grund oder "
          "konkrete Stelle und Folge; behandle alte Chats und Notizen als unbekannt. Behalte Fachbegriffe. Bei "
          "Unverständnis stoppe, gliedere neu und zeige die konkrete Stelle. Lass ungefragte Hashes, Ordnernamen, "
          "API-Pfade und interne Worker- oder Dateinamen weg. Beende Antworten ab drei Sätzen mit einem `Fazit:` ohne "
          "Wiederholung, höchstens zwei kurze Sätze: Ergebnis und nächster Schritt oder je offenem Punkt genau eine "
          "kurze Frage. Kürzere Antworten nennen einen echten nächsten Schritt im Text. Bei klarem Weg reicht eine "
          "Ja/Nein-Frage. Biete Optionen nur bei echter offener Wahl an.",
    "en": "In the first sentence state the main point or your verdict in plain words, serious problems bluntly instead "
          "of behind work status or jargon. Report acute or critical findings separately from routine topics. Keep "
          "replies short and graspable at a glance: calm, connected sentences instead of an essay or chained "
          "parentheses, for each key point the fact, the reason and the concrete consequence in one or two sentences. "
          "Details, lists and evidence belong in a file or the wiki with a clickable link. Before every question and "
          "reference back, name the subject, the reason or exact passage and the consequence; treat old chats and "
          "notes as unknown to the user. Keep technical terms. On confusion stop, restructure and show the exact "
          "passage. Leave out unasked hashes, folder names, API paths and internal worker or file names. End replies "
          "of three or more sentences with a `Bottom line:` instead of a repetition, at most two short sentences: "
          "result and next step, or exactly one short question per open point. Shorter replies name a real next step in "
          "the text. On a clear path a yes/no question is enough. Offer options only on a real open choice.",
}
PLAIN_REPLY_RULE = PLAIN_REPLY_SHAPE
# The calm reply layout and reply rule of e73b544, before the plain verdict (PlainVerdictTest): the status first, short
# sections, a bottom line of status, consequence and next step, and the next step in every reply.
CALM_REPLY_SHAPE = {
    "de": "Schreibe in ruhigen, zusammenhängenden Sätzen ohne Klammer-Ketten. Beginne mit dem Stand in ein bis zwei "
          "Sätzen, danach folgen kurze Abschnitte mit je einem Thema. Nenne vor jeder Frage und jedem Rückbezug in "
          "einem Satz Gegenstand, Grund oder konkrete Stelle und Folge; setze nichts aus alten Chats oder Notizen als "
          "bekannt voraus. Behalte Fachbegriffe. Bei Unverständnis stoppe, gliedere neu und zeige die konkrete "
          "Stelle. Lass ungefragte Hashes, Ordnernamen, API-Pfade und interne Worker- oder Dateinamen weg. Langes "
          "gehört in eine Datei oder ins Wiki mit klickbarem Link. Beende Antworten mit mehr als zwei Sätzen mit "
          "einem eigenen `Fazit:` aus Stand, Folge und nächstem Schritt oder je offenem Punkt einer kurzen Frage. Bei "
          "klarem Weg reicht eine Ja/Nein-Frage. Biete Optionen nur bei echter offener Wahl an.",
    "en": "Write calm, connected sentences instead of chained parentheses. Open with the status in one or two "
          "sentences, then short sections with one topic each. Before every question and reference back, name the "
          "subject, the reason or exact passage and the consequence in one sentence; treat old chats and notes as "
          "unknown to the user. Keep technical terms. On confusion stop, restructure and show the exact passage. "
          "Leave out unasked hashes, folder names, API paths and internal worker or file names. Long content belongs "
          "in a file or the wiki with a clickable link. End replies of more than two sentences with their own `Bottom "
          "line:` giving status, consequence and next step, or one short question per open point. On a clear path a "
          "yes/no question is enough. Offer options only on a real open choice.",
}
CALM_REPLY_RULE = {
    "de": CALM_REPLY_SHAPE["de"] + " Nenne immer den nächsten Schritt.",
    "en": CALM_REPLY_SHAPE["en"] + " Always name the next step.",
}
# The hard check on the visible target, word for word: in the main job, the turn goal, both Solo cards and the
# follow-up reminder.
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
# The check of 2eb4c3a, the same duties in more characters (EssentialsTest).
LINK_TARGET_CHECK = {
    "de": "Prüfe jedes Ergebnis selbst hart am echten sichtbaren Ziel: Ist die Nutzeraufgabe erfüllt, ja oder nein? "
          "Melde eine Seite, UI oder App erst als erledigt oder fertig und verlinke sie erst, wenn genau diese sichtbare "
          "Ansicht mit der Änderung real geprüft wurde; eine Teilmessung über Git, API oder Build ersetzt die "
          "Sichtprüfung nie. Ist die Änderung erst lokal oder in Prüfung, sage das klar und lass unveränderte Ziel-Links "
          "weg. Benenne Lücken offen, statt zu raten.",
    "en": "Check every result yourself, hard, on the real visible target: is the user's task met, yes or no? Report "
          "a page, UI or app as done only once exactly that visible view was really inspected with the change in it, and "
          "link it only then; a partial check via Git, API or build never replaces the visual check. If the change is "
          "still local or in review, say so plainly and leave out unchanged target links. Name gaps openly instead of "
          "guessing.",
}
# The check before the lock on early target links (TargetLinkTest).
OLD_TARGET_CHECK = {
    "de": "Prüfe jedes Ergebnis selbst hart am echten sichtbaren Ziel: Ist die Nutzeraufgabe erfüllt, ja oder nein? "
          "Melde eine Seite, UI oder App erst als erledigt, wenn genau diese sichtbare Ansicht real geprüft wurde; eine "
          "Teilmessung über Git, API oder Build ersetzt die Sichtprüfung nie. Benenne Lücken offen, statt zu raten.",
    "en": "Check every result yourself, hard, on the real visible target: is the user's task met, yes or no? Report a "
          "page, UI or app as done only once exactly that visible view was really inspected; a partial check via Git, "
          "API or build never replaces the visual check. Name gaps openly instead of guessing.",
}
# The reply layout and the reply rule before the calm wording (CalmSentencesTest): telegraphic, with parentheses
# and without a bottom line.
TELEGRAPHIC_REPLY_SHAPE = {
    "de": "Aufbau: Ergebnis zuerst (1-2 Sätze), dann kurze Blöcke mit je 1 Thema. Inhaltsbrücke: Vor jeder Frage und "
          "jedem Rückbezug in 1 Satz Gegenstand, Grund oder konkrete Textstelle und Folge nennen; nichts aus alten "
          "Chats oder Notizen als bekannt voraussetzen. Fachbegriffe behalten. Bei Unverständnis Ausführung stoppen, "
          "neu gliedern, konkret zeigen. Je offenem Punkt 1 kurze Frage (klarer Weg: Ja/Nein). Optionen nur bei "
          "echter offener Wahl. Langes als Datei/Wiki, im Chat Kurzfassung + klickbarer Link; interne Datei-/"
          "Worker-Namen nur, wenn nötig.",
    "en": "Layout: result first (1-2 sentences), then short blocks with 1 topic each. Content bridge: before every "
          "question and reference back, name the subject, the reason or exact passage and the consequence in 1 "
          "sentence; assume nothing from old chats or notes is known. Keep technical terms. On confusion stop the "
          "run, restructure, show it concretely. 1 short question per open point (one clear path: yes/no). Options "
          "only on a real open choice. Long content as a file/wiki page, in chat a summary + clickable link; "
          "internal file/worker names only when needed.",
}
TELEGRAPHIC_REPLY_RULE = {
    "de": TELEGRAPHIC_REPLY_SHAPE["de"] + " Nächsten Schritt nennen.",
    "en": TELEGRAPHIC_REPLY_SHAPE["en"] + " Name the next step.",
}
# The example of a good question, word for word: generic, the reason in the first sentence, then the decision.
REPLY_EXAMPLE = {
    "de": "Beispiel für eine gute Frage: „Die Staging-Kopie läuft noch im Testmodus mit blockiertem Mailversand und "
          "wird nicht live geschaltet. Soll ich die Staging-Kopie jetzt abräumen?“",
    "en": "Example of a good question: \"The staging copy still runs in test mode with mail sending blocked and does "
          "not go live as it is. Shall I remove the staging copy now?\"",
}
# The example in 8052999 bundled removal and mail delivery in one question.
BUNDLED_REPLY_EXAMPLE = {
    "de": "Beispiel für eine gute Frage: „Die Staging-Kopie läuft noch im Testmodus mit blockiertem Mailversand und "
          "wird nicht direkt live geschaltet. Soll ich sie abräumen und den Versand freigeben?“",
    "en": "Example of a good question: \"The staging copy still runs in test mode with mail sending blocked and does "
          "not go live as it is. Shall I remove it and enable sending?\"",
}
# The duties of the layout, each checked on every rendered card that carries it (ReplyShapeTest).
SHAPE_DUTIES = {
    "de": ("Nenne im ersten Satz im Klartext das Wichtigste oder dein Urteil",
           "ernste Probleme ungeschminkt statt hinter Arbeitsstatus oder Fachjargon",
           "akute oder kritische Funde getrennt von Routinethemen, deren Details warten",
           "Beantworte zuerst das Gefragte", "so knapp wie möglich, so ausführlich wie zum Verstehen nötig",
           "ruhige, zusammenhängende Sätze statt betitelter Abschnitte, Listenwände oder Klammer-Ketten",
           "damit ein frischer Leser Ausgangslage, Grund und Folge versteht",
           "Details, Chronologien und Belege gehören mit klickbarem Link in Datei oder Wiki", "Behalte Fachbegriffe",
           "Lass ungefragte Hashes, Ordnernamen, API-Pfade und interne Worker- oder Dateinamen weg",
           "Bei Unverständnis stoppe, gliedere neu und zeige die konkrete Stelle",
           "Längere Antworten und Entscheidungen enden mit einem `Fazit:`",
           "für sich allein verständlich ist, auch losgelöst von alten Chats",
           "worum es geht, Ergebnis oder Problem und nächster Schritt", "eine einzige einfache Frage",
           "Kurze nennen Schritt oder Frage im Text",
           "Bei klarem Weg reicht eine Ja/Nein-Frage", "Optionen nur bei echter offener Wahl"),
    "en": ("In the first sentence state the main point or your verdict in plain words",
           "serious problems bluntly instead of behind work status or jargon",
           "acute or critical findings separately from routine topics, whose details wait",
           "First answer what was asked", "as briefly as possible, as fully as understanding it takes",
           "calm, connected sentences instead of titled sections, walls of lists or chained parentheses",
           "so that a fresh reader understands the situation, the reason and the consequence",
           "Details, timelines and evidence go in a file or the wiki with a clickable link", "Keep technical terms",
           "Omit unasked hashes, folder names, API paths and internal worker or file names",
           "On confusion stop, restructure and show the exact passage",
           "Longer replies and decisions end with a `Bottom line:`",
           "clear on its own, even apart from old chats",
           "what it is about, the result or problem and the next step", "one single, simple question",
           "Short ones name the step or question in the text",
           "On a clear path a yes/no question is enough", "options only on a real open choice"),
}
# The duties inside the rule, each checked on the rendered start card and turn anchor.
REPLY_DUTIES = SHAPE_DUTIES
# The reply layout and the reply rule of 912b090, before the content bridge (ContentBridgeTest): a stack of
# prohibitions that the calm, positive layout replaced.
OLD_REPLY_SHAPE = {
    "de": "Aufbau: Ergebnis zuerst (1-2 Sätze), dann kurze Blöcke, 1 Thema je Block; Langes als Datei/Wiki, im "
          "Chat Kurzfassung + Link. Kein ungefragter Technik-Dump (Code-Dateien, Ordner, Worker-Namen, eigene "
          "Kürzel); relevante Links klickbar. Fachbegriffe behalten, nie Kindergartensprache; Unverständnis: besser "
          "gliedern, nichts streichen. Je offenem Punkt 1 kurze Frage (klarer Weg: nur Ja/Nein), nie gebündelt, kein "
          "Fragenkatalog. Optionen nur bei echter offener Wahl, nie Schein-Alternativen. Keine Stilansagen.",
    "en": "Layout: result first (1-2 sentences), then short blocks, 1 topic each; long content as a file/wiki page, "
          "in chat a summary + link. No unasked tech dump (code files, folders, worker names, own abbreviations); "
          "relevant links clickable. Keep technical terms, never baby talk; confusion: structure better, cut "
          "nothing. 1 short question per open point (one clear path: just yes/no), never bundled, no question list. "
          "Options only on a real open choice, never fake alternatives. No style remarks.",
}
OLD_REPLY_RULE = {
    "de": OLD_REPLY_SHAPE["de"] + " Kein Gelaber, intern prüfen; Folgen, nächsten Schritt nennen.",
    "en": OLD_REPLY_SHAPE["en"] + " No filler, check internally; name consequences, next step.",
}
OLD_BREVITY = {"de": ("Knapp, direkt, klare Optionen.", "Knapp, kein Gelaber."),
               "en": ("Brief, direct, clear options.", "Brief, no filler.")}
# What the reply layout replaced: "all names" and the pile of prohibitions (they led to text walls with an unasked
# dump of files, folders and worker names), the telegraphic clauses in parentheses, which conductors mirrored in
# their replies, the calm clauses that led to work reports, essays and a repeating bottom line, and the counted sentences
# and paragraphs that led to cryptic stubs. None of it may come back in any card.
GONE = {"de": ("alle Namen", "Lang/Krise", "lang: `", "Bei Länge oder Krise", "keine ungefragten Pfade",
               "Kein ungefragter Technik-Dump", "Kindergartensprache", "besser gliedern, nichts streichen",
               "Kein Gelaber", "Keine Stilansagen", "nie Schein-Alternativen", "kein Fragenkatalog",
               "Unverständnis: Stopp", "harter Stopp", "(1-2 Sätze)", "(klarer Weg: Ja/Nein)",
               "(Themenwechsel: sofort umstellen)", "Aufbau: ", "Inhaltsbrücke: ", "Beginne mit dem Stand",
               "kurze Abschnitte mit je einem Thema", "aus Stand, Folge und nächstem Schritt", "Nenne immer den nächsten Schritt",
               "Stand mit klickbarer URL", "je Kernpunkt Fakt, Grund", "je offenem Punkt genau eine", "höchstens drei",
               "höchstens zwei", "Ab drei Sätzen", "statt Wiederholung"),
        "en": ("all names", "Long/incident", "long: `", "For long answers or crises",
               "no unasked paths", "No unasked tech dump", "baby talk", "structure better, cut nothing", "No filler",
               "No style remarks", "never fake alternatives", "no question list", "confusion = stop", "hard stop",
               "(1-2 sentences)", "(one clear path: yes/no)", "(topic change: switch at once)", "Layout: ",
               "Content bridge: ", "Open with the status", "short sections with one topic each",
               "giving status, consequence and next step", "Always name the next step",
               "status with a clickable URL", "for each key point the fact", "question per open point", "at most three",
               "at most two", "From three sentences", "instead of repetition")}
SKILL_PATH_BUDGET = 95          # the handbook path is measured as if it were this long (a typical venv)
# A realistic header: a bus of a real run and the quota of three agents.
BUS = "/home/user/.local/state/ah01/runs/20261130-2044-project-f35b"
QUOTA = "claude 37% (limit 70) · codex 40% (limit 85) · agy 12% (limit 85)"
VAULT = os.path.abspath("/home/user/Documents/ah01-Vault")
# A regular run of a project with the longest slug runs.slug keeps (28 characters) under a long state
# directory: the bus path in the header is 114 characters long.
LONG_SLUG = runs.slug("reviewtools-and-release-checks-for-everyone")
LONG_BUS = "/home/" + "u" * 37 + "/.local/state/ah01/runs/20261130-2044-" + LONG_SLUG + "-f35b"


def start_card(lang, cfg=None, **options):
    return cards.conductor_card(BUS, os.path.join(BUS, "board.md"), QUOTA, True,
                                cfg=cfg or config.Config(path=""), lang=lang, **options)


def turn_card(lang, cfg=None):
    return cards.conductor_card(BUS, os.path.join(BUS, "board.md"), QUOTA, False,
                                cfg=cfg or config.Config(path=""), lang=lang)


def guards():
    """The three guards of the team start card (ConductorGuardsTest)."""
    return cards.MEDIA_SEARCH, cards.REJECTED_LOCK, cards.MODEL_MIX


def later_clauses(lang, start=False):
    """Length of the clauses with budgets of their own that a card carries: the reply layout (REPLY_SHAPE_MAX) in
    the start card and the turn anchor, the example question (REPLY_EXAMPLE_MAX) in the start card only, and the rules
    on vendors, client commands and own access, full in the start card and short in the turn anchor, the three guards of
    the start card, the anchor on delegating in the turn card and the rule on staying on the task in both."""
    rules = ((cards.VENDOR_CHECK, cards.CONTEXT_LOCK, cards.OWN_TOOLS, *guards(), cards.STAY_ON_TASK) if start
             else (cards.VENDOR_TURN, cards.CONTEXT_TURN, cards.OWN_TOOLS_TURN, cards.DELEGATE_TURN,
                   cards.STAY_ON_TASK_TURN))
    return (len(cards.REPLY_SHAPE[lang]) + 1 + (len(cards.REPLY_EXAMPLE[lang]) + 1 if start else 0)
            + sum(len(rule[lang]) + 1 for rule in rules))


def measured(card, lang):
    """Length of a start card with the handbook path normalised to SKILL_PATH_BUDGET characters, so
    the budget does not depend on where the package happens to be installed."""
    return len(card) - len(cards.skill_file(lang)) + SKILL_PATH_BUDGET


class SoloCardsTest(IsolatedCase):
    def test_solo_handover_in_both_languages(self):
        board = os.path.join(LONG_BUS, "board.md")
        path = os.path.join(LONG_BUS, "handover.md")
        for lang in ("de", "en"):
            card = cards.initial_card("solo", "", LONG_BUS, "ah01-test", path, lang=lang)
            extra = cards.solo_handover_addendum(path, LONG_BUS, board, "ah01-test", lang)
            self.assertIn("ah01-test --successor --team", card)
            self.assertTrue(card.endswith(extra))
            self.assertLessEqual(len(extra), 650)
            for word in ("brief.md", "decisions.md", "board.md", "handover.md", "late_messages", "answered: true",
                         "last_exchange", "pending_input", "ready_to_close: true", "ah01-test --handover-check --json",
                         "ah01-test --close <old_block_id>"):
                self.assertIn(word, extra)
            self.assertNotIn("--list", card)
            notice = cards.solo_handover_notice(80, lang, "/bin/ah01-test")
            for word in ("80%", "decisions.md", "board.md", "handover.md", "$REX_BLOCK", "/bin/ah01-test --successor"):
                self.assertIn(word, notice)
            compact = cards.solo_compaction_notice(lang)
            self.assertIn("handover.md", compact)
            self.assertIn("--successor", compact)
            self.assertNotIn("worker", (notice + compact).lower())

    def test_solo_budgets_and_scope(self):
        os.environ["AH01_AGENT"] = "codex"
        for lang in ("de", "en"):
            for vault in ("", VAULT):
                cfg = config.Config(path="", memory_vault=vault)
                args = (LONG_BUS, os.path.join(LONG_BUS, "board.md"), QUOTA)
                card = cards.solo_card(*args, cfg=cfg, lang=lang, get_ready=True)
                turn = cards.solo_turn_card(*args, cfg=cfg, lang=lang)
                self.assertEqual(len(turn.splitlines()), 2)
                self.assertLessEqual(len(turn), SOLO_TURN_WITH_MEMORY_MAX if vault else SOLO_TURN_MAX)
                clauses = len(cards.REPLY_SHAPE[lang]) + 1 + len(cards.TARGET_CHECK[lang]) + 1
                rules = sum(len(rule[lang]) + 1 for rule in (cards.SOLO_VENDOR_TURN, cards.CONTEXT_TURN,
                                                             cards.SOLO_OWN_TOOLS_TURN))
                self.assertLessEqual(len(turn) - clauses - rules, 660 if vault else 550)
                if not vault:
                    self.assertLessEqual(len(card), SOLO_CARD_MAX)
                    rules = sum(len(rule[lang]) + 1 for rule in (cards.SOLO_VENDOR_CHECK, cards.CONTEXT_LOCK,
                                                                 cards.SOLO_OWN_TOOLS))
                    self.assertLessEqual(len(card) - clauses - rules, 1900, "the rest got no room")
                for text in (card, turn):
                    self.assertTrue(text.startswith("[AH01 Solo |"))
                    self.assertIn("codex 40%", text)
                    for token in ("agy 12%", "claude 37%", "/6", "--spawn", "--watch", cards.skill_file(lang)):
                        self.assertNotIn(token, text)
                    self.assertEqual("--memory" in text, bool(vault))
                for token in ("AH01_ISOLATED=1", "--show", "decisions.md", "brief.md", cards.design_guide_file(lang),
                              cards.ops_guide_file(lang), cards.review_profiles_file(lang)):
                    self.assertIn(token, card)

    def test_active_board_and_client_from_environment(self):
        os.environ["AH01_AGENT"] = "claude"
        self.write(os.path.join(self.tmp, "board.md"), "- [ ] ⟳ building\n- [ ] pending\n- [x] done\n")
        card = cards.initial_card("solo", "", self.tmp, lang="de")
        self.assertIn("board.md (1 ⟳, 1 offen) | Quota: claude", card)
        self.assertNotIn("codex", card)


class SizeTest(IsolatedCase):
    def test_start_card_stays_within_its_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                card = start_card(lang)
                self.assertIn(cards.skill_file(lang), card)
                self.assertLessEqual(measured(card, lang), START_CARD_MAX)
                self.assertEqual(len(card.splitlines()), 9, "header, main job, role line and the six rules")

    def test_turn_card_is_two_lines_within_its_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                card = turn_card(lang)
                self.assertLessEqual(len(card), TURN_CARD_MAX)
                self.assertEqual(len(card.splitlines()), 2)
                self.assertEqual(card.splitlines()[0], start_card(lang).splitlines()[0], "the same live header")
                with_memory = turn_card(lang, config.Config(path="", memory_vault=VAULT))
                self.assertLessEqual(len(with_memory), TURN_CARD_WITH_MEMORY_MAX)
                self.assertEqual(len(with_memory.splitlines()), 2)
                self.assertNotIn(VAULT, with_memory)
                self.assertIn("index/search", with_memory.splitlines()[1])
                self.assertNotIn(VAULT, card)

    def test_turn_card_is_much_shorter_than_the_start_card(self):
        """Measured without the reply layout both carry word for word (it has its own budget, REPLY_SHAPE_MAX) and with the
        normalised handbook path, so the result does not depend on the install folder. The second comparison also takes
        out the check on the visible target, the other text both cards share, and asks for factor 4 on what is left."""
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                shared = len(cards.REPLY_SHAPE[lang]) + 1
                self.assertLess((len(turn_card(lang)) - shared) * 3, measured(start_card(lang), lang) - shared)
                shared += len(cards.TARGET_CHECK[lang]) + 1
                self.assertLess((len(turn_card(lang)) - shared) * 4, measured(start_card(lang), lang) - shared)


class QuotaWarningTest(IsolatedCase):
    """Edge cases from the review: the start-up line of a ready start and quota warnings in the header
    (two 5 hour notes and a reported weekly limit) must still fit both budgets."""
    VAULT_98 = "/home/user/Documents/" + "v" * (98 - len("/home/user/Documents/"))

    def warned_quota(self, lang):
        now = time.time()
        snapshot = {
            "claude": {"weekly_percent": 40, "session_percent": 95, "session_reset_at": now + 3600},
            "codex": {"weekly_percent": 100, "session_percent": 95, "session_reset_at": now + 3600,
                      "rate_limit_reached": True, "rate_limit_scope": "week", "weekly_reset_at": now + 3 * 86400},
        }
        path = runs.runtime_path(self.tmp, "quota.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle)
        quota = cards.quota_line(self.tmp, cfg=config.Config(path=""), lang=lang)
        for warning in (("5h 95%", "Wochenlimit") if lang == "de" else ("5h 95%", "weekly limit")):
            self.assertIn(warning, quota)
        self.assertEqual(quota.count("5h 95%"), 2)
        return quota

    def test_ready_start_card_with_quota_warnings_stays_within_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                card = cards.conductor_card(BUS, os.path.join(BUS, "board.md"), quota, True, get_ready=True,
                                            cfg=config.Config(path=""), lang=lang)
                self.assertEqual(card.splitlines()[-1], cards.start_prompt_line(lang))
                self.assertIn(quota, card.splitlines()[0])
                self.assertLessEqual(measured(card, lang), START_CARD_MAX)

    def test_ready_start_card_of_a_long_run_path_with_quota_warnings_stays_within_budget(self):
        self.assertEqual((len(LONG_SLUG), len(LONG_BUS)), (28, 114))
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                card = cards.conductor_card(LONG_BUS, os.path.join(LONG_BUS, "board.md"), quota, True,
                                            get_ready=True, cfg=config.Config(path=""), lang=lang)
                self.assertIn(f"Bus: {LONG_BUS} |", card.splitlines()[0])
                self.assertIn(quota, card.splitlines()[0])
                self.assertEqual(card.splitlines()[-1], cards.start_prompt_line(lang))
                self.assertLessEqual(measured(card, lang), START_CARD_MAX)

    def test_turn_card_with_quota_warnings_stays_within_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                plain = cards.conductor_card(BUS, os.path.join(BUS, "board.md"), quota, False,
                                             cfg=config.Config(path=""), lang=lang)
                self.assertIn(quota, plain.splitlines()[0])
                self.assertEqual(len(plain.splitlines()), 2)
                self.assertLessEqual(len(plain), TURN_CARD_MAX)
                with_memory = cards.conductor_card(BUS, os.path.join(BUS, "board.md"), quota, False,
                                                   cfg=config.Config(path="", memory_vault=self.VAULT_98), lang=lang)
                self.assertEqual(len(self.VAULT_98), 98)
                self.assertIn("ah01 --memory", with_memory.splitlines()[1])
                self.assertEqual(len(with_memory.splitlines()), 2)
                self.assertLessEqual(len(with_memory), TURN_CARD_WITH_MEMORY_MAX)

    def test_turn_card_of_a_64_character_bus_with_quota_warnings_stays_within_budget(self):
        """Review of 978a59a: a 64 character bus with quota warnings broke the 600 character budget. The
        turn card keeps the launcher in its gallery command; a longer launcher only adds its extra name."""
        bus = BUS.replace("project", "ah01-public")
        self.assertEqual(len(bus), 64)
        for lang in ("en", "de"):
            quota = self.warned_quota(lang)
            by_launcher = {}
            for launcher in ("ah01", "ah01-test"):
                with self.subTest(lang=lang, launcher=launcher):
                    card = cards.conductor_card(bus, os.path.join(bus, "board.md"), quota, False,
                                                launcher=launcher, cfg=config.Config(path=""), lang=lang)
                    self.assertIn(quota, card.splitlines()[0])
                    self.assertEqual(len(card.splitlines()), 2)
                    self.assertIn(f"`{launcher} --show`", card.splitlines()[1])
                    by_launcher[launcher] = card
            with self.subTest(lang=lang):
                self.assertLessEqual(len(by_launcher["ah01"]), TURN_CARD_MAX)
                self.assertEqual(len(by_launcher["ah01-test"]) - len(by_launcher["ah01"]), len("-test"))
                if lang == "en":
                    self.assertLessEqual(len(by_launcher["ah01-test"]), TURN_CARD_MAX)

    def test_turn_card_with_a_custom_launcher_stays_within_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                card = cards.conductor_card(BUS, os.path.join(BUS, "board.md"), quota, False, launcher="ah01-test",
                                            cfg=config.Config(path=""), lang=lang)
                self.assertIn("`ah01-test --show`", card)
                self.assertLessEqual(len(card), TURN_CARD_MAX)

    def test_ready_start_card_of_a_long_run_path_with_a_custom_launcher_stays_within_budget(self):
        """Review of 978a59a: the ready start with quota warnings, the 114 character bus and the launcher
        `ah01-test` (named twice: gallery and watch) broke the start budget in English."""
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                card = cards.conductor_card(LONG_BUS, os.path.join(LONG_BUS, "board.md"), quota, True,
                                            get_ready=True, launcher="ah01-test", cfg=config.Config(path=""),
                                            lang=lang)
                self.assertIn(f"Bus: {LONG_BUS} |", card.splitlines()[0])
                self.assertIn("`ah01-test --show`", card)
                self.assertIn("`ah01-test --watch`", card)
                self.assertLessEqual(measured(card, lang), START_CARD_MAX)


FOUR_AGENTS = ("agy", "claude", "codex", "pi")
THREE_AGENTS = ("agy", "claude", "codex")
# The slimmed cards before Pi (skill diet, 174c75d) with the Track 1 gate of v0.3.0 in rule 5 of the start card,
# the main job above the role line, "Modellwahl"/"Model choice" in rule 4 and the goal at the front of the turn
# anchor (MainJobTest), options only on a real open choice and one clear path as yes/no (OnePathNoFakeOptionsTest),
# the reply layout (ReplyShapeTest), the content bridge with the example question (ContentBridgeTest) and the calm
# wording with the bottom line and the check on the visible target (CalmSentencesTest) and the plain verdict first with
# a short bottom line (PlainVerdictTest), the target URL only after the visual check (TargetLinkTest) and only the essentials
# in the chat (EssentialsTest), a single action in the example (ContentBridgeTest) and the natural wording
# (NaturalReplyTest), the rules on vendors and client commands (VendorAndContextTest), own access first (OwnToolsTest) and
# the guards on media searches, rejected results and the model mix (ConductorGuardsTest) with their short anchor in the turn
# card (DelegateTurnTest) and staying on the task (StayOnTaskTest):
# card_digest of every case of CardsWithoutMemoryTest.
CARD_SHA256_WITHOUT_PI = {
    ("en", "default"): "282ed9e3550f579973b214519017c65747603af2f5ca089b0d3e6f31d8e92fb5",
    ("en", "three"): "282ed9e3550f579973b214519017c65747603af2f5ca089b0d3e6f31d8e92fb5",
    ("en", "two"): "2f40154f4bf70119c6e635b71577dfbce3ce1ff3cbc9be2baaeb2c047252392d",
    ("en", "pi table only"): "282ed9e3550f579973b214519017c65747603af2f5ca089b0d3e6f31d8e92fb5",
    ("de", "default"): "ccbf5f1baff75c41e2d134dd8a834e0ab800395183e60cb766f756b9baa04d86",
    ("de", "three"): "ccbf5f1baff75c41e2d134dd8a834e0ab800395183e60cb766f756b9baa04d86",
    ("de", "two"): "ab438fcf3b2c0621c0adcf90855d7a49d8f9be03b06ff8191e18f3e34fb403f4",
    ("de", "pi table only"): "ccbf5f1baff75c41e2d134dd8a834e0ab800395183e60cb766f756b9baa04d86",
}
# The same cards before the rule on staying on the task (afd6591, StayOnTaskTest): only this rule was added.
CARD_SHA256_BEFORE_STAY_ON_TASK = {
    ("en", "default"): "0525ae9a23772738dca57c0e03b9349569d80d9396fdfa8c483d77e8f42d66f4",
    ("en", "three"): "0525ae9a23772738dca57c0e03b9349569d80d9396fdfa8c483d77e8f42d66f4",
    ("en", "two"): "e1d29db63b961b150c34a7d265bc221e42993bfe32899ee78b181eede8952ef3",
    ("en", "pi table only"): "0525ae9a23772738dca57c0e03b9349569d80d9396fdfa8c483d77e8f42d66f4",
    ("de", "default"): "71f8fcbda59d840a8aadd29cc6235571bb73729f218772352384b5d7abf814a3",
    ("de", "three"): "71f8fcbda59d840a8aadd29cc6235571bb73729f218772352384b5d7abf814a3",
    ("de", "two"): "004d89f383315eb83332f9614e9fe7987c2dfb88ffc3f2889baed81cce5f6950",
    ("de", "pi table only"): "71f8fcbda59d840a8aadd29cc6235571bb73729f218772352384b5d7abf814a3",
}
# The same cards before the three guards (eb6d8d9, ConductorGuardsTest): only these rules were added to the start card and
# their short anchor to the turn card.
CARD_SHA256_BEFORE_GUARDS = {
    ("en", "default"): "17dec6a6fc334bb9a81e4add466ef9ddf87a16f2be07d372d9ff7a0b8333ead4",
    ("en", "three"): "17dec6a6fc334bb9a81e4add466ef9ddf87a16f2be07d372d9ff7a0b8333ead4",
    ("en", "two"): "404cd186274a4e426cf6e039cff208f12a2f27198b3ebc36fc526dd1a1a8c7bd",
    ("en", "pi table only"): "17dec6a6fc334bb9a81e4add466ef9ddf87a16f2be07d372d9ff7a0b8333ead4",
    ("de", "default"): "b79d6d5dc1d8686f7e8739a0e4caa831e7ba8057e94b3bd6319633e23a9b5b3c",
    ("de", "three"): "b79d6d5dc1d8686f7e8739a0e4caa831e7ba8057e94b3bd6319633e23a9b5b3c",
    ("de", "two"): "e6f6a190f79729816f440e02619c5df788431ea49f6ea1676587045637e053e5",
    ("de", "pi table only"): "b79d6d5dc1d8686f7e8739a0e4caa831e7ba8057e94b3bd6319633e23a9b5b3c",
}
# The same cards before own access came first (656cf67, OwnToolsTest): only this rule was added.
CARD_SHA256_BEFORE_OWN_TOOLS = {
    ("en", "default"): "a9dbfff3e70426a3e05294c845ed17199d19031bf288911ab1ac57ec21d48133",
    ("en", "three"): "a9dbfff3e70426a3e05294c845ed17199d19031bf288911ab1ac57ec21d48133",
    ("en", "two"): "d1c1305343532769fca323c593817802f0df99686b2e7e30b8cabf9598980049",
    ("en", "pi table only"): "a9dbfff3e70426a3e05294c845ed17199d19031bf288911ab1ac57ec21d48133",
    ("de", "default"): "8f723276301e157d66b6e1e22cb8970ae50fd565d7eb78fd25bee7194282670e",
    ("de", "three"): "8f723276301e157d66b6e1e22cb8970ae50fd565d7eb78fd25bee7194282670e",
    ("de", "two"): "9db26b0e21963bce34010bf866eb83b39dcf7d311c05036f0c37256c871c10e6",
    ("de", "pi table only"): "8f723276301e157d66b6e1e22cb8970ae50fd565d7eb78fd25bee7194282670e",
}
# The same cards before the rules on vendors and client commands (9d6ddfe, VendorAndContextTest): only these rules were added.
CARD_SHA256_BEFORE_VENDOR_RULES = {
    ("en", "default"): "08b6a6739a18deec0a6941b8a06356b50fa14c1a713949c7630e1018713556af",
    ("en", "three"): "08b6a6739a18deec0a6941b8a06356b50fa14c1a713949c7630e1018713556af",
    ("en", "two"): "6d59d7ca0431f8dc2bed64136ce1c0f9a91bfa0fbfd1da12cbc4b3ab06b5e9b9",
    ("en", "pi table only"): "08b6a6739a18deec0a6941b8a06356b50fa14c1a713949c7630e1018713556af",
    ("de", "default"): "8152700ce499fc4a675064047add8d90406b146ac72132736adf85d0fce2737b",
    ("de", "three"): "8152700ce499fc4a675064047add8d90406b146ac72132736adf85d0fce2737b",
    ("de", "two"): "31de052392fc2f2cb090f6c30335f1d8709236946a9463e4b92717b5beed7814",
    ("de", "pi table only"): "8152700ce499fc4a675064047add8d90406b146ac72132736adf85d0fce2737b",
}
# The same cards before the natural wording (3e63a0a, NaturalReplyTest): only the reply rule changed.
CARD_SHA256_BEFORE_NATURAL = {
    ("en", "default"): "22fc79f4993170f0c33d3bbac664baa10289de26fe3981811361af594c65d3c4",
    ("en", "three"): "22fc79f4993170f0c33d3bbac664baa10289de26fe3981811361af594c65d3c4",
    ("en", "two"): "8fc3f3692c351c5f347d2f4c41dbc7af348e2e14e23db6c7ceb4628ca295bb40",
    ("en", "pi table only"): "22fc79f4993170f0c33d3bbac664baa10289de26fe3981811361af594c65d3c4",
    ("de", "default"): "d9cc601d020b8ee347d46f094a277ad354fae2efbc35cf5bc31af83ce06bcab2",
    ("de", "three"): "d9cc601d020b8ee347d46f094a277ad354fae2efbc35cf5bc31af83ce06bcab2",
    ("de", "two"): "665bf99f4489363e78f0ab176e19abf3d39d592085858c9bb936b2d6e0e7c89d",
    ("de", "pi table only"): "d9cc601d020b8ee347d46f094a277ad354fae2efbc35cf5bc31af83ce06bcab2",
}
# The same cards before the single-action question (8052999, ContentBridgeTest).
CARD_SHA256_BEFORE_SINGLE_ACTION = {
    ("en", "default"): "4ec5b12f683f719781c0f6d527d517d1b2eafd0a0396d4c978e110a34512ef91",
    ("en", "three"): "4ec5b12f683f719781c0f6d527d517d1b2eafd0a0396d4c978e110a34512ef91",
    ("en", "two"): "f8554ab3723ffa685ab9883065283a6d7bac4e3e4462bd0dc3d8d06e05e95465",
    ("en", "pi table only"): "4ec5b12f683f719781c0f6d527d517d1b2eafd0a0396d4c978e110a34512ef91",
    ("de", "default"): "7f94c9cef73005ed8413fd4259f9905330c5c77a2f16e4951e124b991fc7329c",
    ("de", "three"): "7f94c9cef73005ed8413fd4259f9905330c5c77a2f16e4951e124b991fc7329c",
    ("de", "two"): "461bf3054e9ca27618df090f6efabc91f6796551534f3b6517626ac1cca9d083",
    ("de", "pi table only"): "7f94c9cef73005ed8413fd4259f9905330c5c77a2f16e4951e124b991fc7329c",
}
# The same cards before the selection brake (2eb4c3a, EssentialsTest): only the reply rule and the check on the visible
# target changed.
CARD_SHA256_BEFORE_ESSENTIALS = {
    ("en", "default"): "b69fc86a73dafd417796436298d4469f043abd5aec8c0c49218c7a62897c6575",
    ("en", "three"): "b69fc86a73dafd417796436298d4469f043abd5aec8c0c49218c7a62897c6575",
    ("en", "two"): "abd4e6b5c270df81a59e0821de789fb3cde216c35d99ccd2db28fa48bc7b6065",
    ("en", "pi table only"): "b69fc86a73dafd417796436298d4469f043abd5aec8c0c49218c7a62897c6575",
    ("de", "default"): "bcbd91e4e9d9e2d1aafb0a57ad4990a42fd2e5b4eec7144cd28f4edae99f10d2",
    ("de", "three"): "bcbd91e4e9d9e2d1aafb0a57ad4990a42fd2e5b4eec7144cd28f4edae99f10d2",
    ("de", "two"): "1648ec7409fef3971b042cc9b0a617c3925ff20e0ff1c405126ec73234401c10",
    ("de", "pi table only"): "bcbd91e4e9d9e2d1aafb0a57ad4990a42fd2e5b4eec7144cd28f4edae99f10d2",
}
# The same cards before the lock on early target links (ebed4bf, TargetLinkTest): only the check on the visible target,
# the bottom line of the reply rule and the end of rule 6 changed.
CARD_SHA256_BEFORE_TARGET_LINK = {
    ("en", "default"): "7d8294d2befb334f1f475a334c73e2ee2b8596e6faa5f7da21bc50d8513f43ef",
    ("en", "three"): "7d8294d2befb334f1f475a334c73e2ee2b8596e6faa5f7da21bc50d8513f43ef",
    ("en", "two"): "356b0b06ff79d663af6f74651c9a7c0ab6c2fc04e48d696160fe2895fb49c4e0",
    ("en", "pi table only"): "7d8294d2befb334f1f475a334c73e2ee2b8596e6faa5f7da21bc50d8513f43ef",
    ("de", "default"): "d6e66da0d80ebc3b3779eb791f9f73d64bf1739d9935c6621abf43b1c7d0d5c9",
    ("de", "three"): "d6e66da0d80ebc3b3779eb791f9f73d64bf1739d9935c6621abf43b1c7d0d5c9",
    ("de", "two"): "2544e1d2aec6597db3746ea8ac355a390d8eb1cb62aed3fefccf9b5bd8fd0184",
    ("de", "pi table only"): "d6e66da0d80ebc3b3779eb791f9f73d64bf1739d9935c6621abf43b1c7d0d5c9",
}
# The same cards before the plain verdict (e73b544, PlainVerdictTest): only the reply rule changed.
CARD_SHA256_BEFORE_PLAIN_VERDICT = {
    ("en", "default"): "f1e304a3be8c5fafccad29b7c3719b765de46589c191e6b1ee7946362ef0983d",
    ("en", "three"): "f1e304a3be8c5fafccad29b7c3719b765de46589c191e6b1ee7946362ef0983d",
    ("en", "two"): "ae6bcdd58e5b66b1609df9de40d85fcd9c15ad0293ac2d6e7ed5d79ea3c4a3e0",
    ("en", "pi table only"): "f1e304a3be8c5fafccad29b7c3719b765de46589c191e6b1ee7946362ef0983d",
    ("de", "default"): "7841b1f91d28c512a2da0cad9f8ad2a96682ee9d5a5dd892e2659e3b164f377d",
    ("de", "three"): "7841b1f91d28c512a2da0cad9f8ad2a96682ee9d5a5dd892e2659e3b164f377d",
    ("de", "two"): "13f833e3e5d2f9d4089d8a70f143faae451f046a02d304a5bd6d5258887b31f3",
    ("de", "pi table only"): "7841b1f91d28c512a2da0cad9f8ad2a96682ee9d5a5dd892e2659e3b164f377d",
}
# The same cards before the calm wording (98f7fad, CalmSentencesTest): only the main job, the reply rule and the turn
# anchor changed.
CARD_SHA256_BEFORE_CALM_SENTENCES = {
    ("en", "default"): "e6acb3c53604ad41a5eaaaa578edfcda65902c694c3343ef2a6502f47faca4ef",
    ("en", "three"): "e6acb3c53604ad41a5eaaaa578edfcda65902c694c3343ef2a6502f47faca4ef",
    ("en", "two"): "d38c6409707793e06eefc5534cf735c5a6899cf7802bbf1e76652e8dabc9b189",
    ("en", "pi table only"): "e6acb3c53604ad41a5eaaaa578edfcda65902c694c3343ef2a6502f47faca4ef",
    ("de", "default"): "897fcfb9fd8712bd2adb4f688e98daa4db16d41464cf75934d8d5d3a82e45b42",
    ("de", "three"): "897fcfb9fd8712bd2adb4f688e98daa4db16d41464cf75934d8d5d3a82e45b42",
    ("de", "two"): "55d850b40b4e1ecbbda9e79093f9973257790ac766a5f3aa980824bc56e72f96",
    ("de", "pi table only"): "897fcfb9fd8712bd2adb4f688e98daa4db16d41464cf75934d8d5d3a82e45b42",
}
# The same cards before the content bridge (912b090, ContentBridgeTest): only the reply rule with the new example
# question, rule 2 and the end of the turn anchor changed.
CARD_SHA256_BEFORE_CONTENT_BRIDGE = {
    ("en", "default"): "a231ec1005501ea3453878000de2d74e16ea566004db6f356f185bf0fd9a7711",
    ("en", "three"): "a231ec1005501ea3453878000de2d74e16ea566004db6f356f185bf0fd9a7711",
    ("en", "two"): "0676ec71e82d4ab857d69200d1204de8f2c5ab1e0c1ea34c6ab070a9ed140fd8",
    ("en", "pi table only"): "a231ec1005501ea3453878000de2d74e16ea566004db6f356f185bf0fd9a7711",
    ("de", "default"): "d3f0b86f76d30acd915e743fdd7ecf341470360fc7f0a003f7a9b87a723d6c39",
    ("de", "three"): "d3f0b86f76d30acd915e743fdd7ecf341470360fc7f0a003f7a9b87a723d6c39",
    ("de", "two"): "8470a74ff7eb57edda74b80c05028be58506053ea6a74a01a1ce7c1d82feeaa4",
    ("de", "pi table only"): "d3f0b86f76d30acd915e743fdd7ecf341470360fc7f0a003f7a9b87a723d6c39",
}
# The same cards before the reply layout (ReplyShapeTest): only the reply rule, the bottom line of rule 6
# and the end of the turn anchor changed.
CARD_SHA256_BEFORE_REPLY_SHAPE = {
    ("en", "default"): "b5cccfc14205f9e9ffd8a81479ed5928905ab58e86248038f715778a72451ba8",
    ("en", "three"): "b5cccfc14205f9e9ffd8a81479ed5928905ab58e86248038f715778a72451ba8",
    ("en", "two"): "2f92e129a5848afe4f5e1db0d777e0e4567b50d6f9b10bde3250ccce167927a9",
    ("en", "pi table only"): "b5cccfc14205f9e9ffd8a81479ed5928905ab58e86248038f715778a72451ba8",
    ("de", "default"): "a42d54a6023f077e0bd89e466746f6a14bbd479e5db6740b91d223d9cd59a250",
    ("de", "three"): "a42d54a6023f077e0bd89e466746f6a14bbd479e5db6740b91d223d9cd59a250",
    ("de", "two"): "a3d322f68fa3de3384d53803c5ccd28dd4e83a801dc1254080f0e89401ae0f83",
    ("de", "pi table only"): "a42d54a6023f077e0bd89e466746f6a14bbd479e5db6740b91d223d9cd59a250",
}
# The same cards before the options clause and the one-path clause (OnePathNoFakeOptionsTest): only
# these two clauses changed.
CARD_SHA256_BEFORE_ONE_PATH = {
    ("en", "default"): "dff011f5c4d319125c5e868a58c6a257ae4bcfd16324305e8111a94010bd8895",
    ("en", "three"): "dff011f5c4d319125c5e868a58c6a257ae4bcfd16324305e8111a94010bd8895",
    ("en", "two"): "3839559006924cda16444a233b4ba47b9e26c7e9a09587a1e74b44e3ffa168aa",
    ("en", "pi table only"): "dff011f5c4d319125c5e868a58c6a257ae4bcfd16324305e8111a94010bd8895",
    ("de", "default"): "8da7d42e71958a7dabbc3babb37ef5e6d1af6d2191fc39d3287f255ca4a8c6fc",
    ("de", "three"): "8da7d42e71958a7dabbc3babb37ef5e6d1af6d2191fc39d3287f255ca4a8c6fc",
    ("de", "two"): "a4a569a5d4718307722464cb8149e6be2a6b4e48b3134f3fd1b2f6c5f1ee98e7",
    ("de", "pi table only"): "8da7d42e71958a7dabbc3babb37ef5e6d1af6d2191fc39d3287f255ca4a8c6fc",
}


class FourAgentBudgetTest(IsolatedCase):
    """Pi enabled as a fourth agent: the worst cases of QuotaWarningTest (quota warnings, a 64 character
    bus, the 114 character bus, the launcher ah01-test, a 98 character vault) still fit every budget, and
    no card with four agents is longer than the same card with three."""

    def warned_quota(self, lang, agents=FOUR_AGENTS):
        QuotaWarningTest.warned_quota(self, lang)   # the snapshot of the three agents with a usage source
        path = runs.runtime_path(self.tmp, "quota.json")
        with open(path, encoding="utf-8") as handle:
            snapshot = json.load(handle)
        snapshot["pi"] = {"enabled": True}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle)
        quota = cards.quota_line(self.tmp, cfg=config.Config(path="", enabled_agents=agents), lang=lang)
        self.assertEqual(quota.count("5h 95%"), 2)
        return quota

    def cases(self):
        """(name, card for agents, budget) of every worst case."""
        bus64 = BUS.replace("project", "ah01-public")
        vault = QuotaWarningTest.VAULT_98

        def card(lang, agents, bus=BUS, first=False, launcher="ah01", vault_path=""):
            quota = self.warned_quota(lang, agents)
            return cards.conductor_card(bus, os.path.join(bus, "board.md"), quota, first, get_ready=first,
                                        launcher=launcher, lang=lang,
                                        cfg=config.Config(path="", enabled_agents=agents, memory_vault=vault_path))

        for lang in ("en", "de"):
            yield lang, "start", lambda a, lang=lang: measured(card(lang, a, first=True), lang), START_CARD_MAX
            yield lang, "start long bus", lambda a, lang=lang: measured(card(lang, a, LONG_BUS, True), lang), \
                START_CARD_MAX
            yield lang, "start long bus ah01-test", \
                lambda a, lang=lang: measured(card(lang, a, LONG_BUS, True, "ah01-test"), lang), START_CARD_MAX
            yield lang, "turn", lambda a, lang=lang: len(card(lang, a)), TURN_CARD_MAX
            yield lang, "turn memory", lambda a, lang=lang: len(card(lang, a, vault_path=vault)), \
                TURN_CARD_WITH_MEMORY_MAX
            yield lang, "turn ah01-test", lambda a, lang=lang: len(card(lang, a, launcher="ah01-test")), TURN_CARD_MAX
            yield lang, "turn bus64", lambda a, lang=lang: len(card(lang, a, bus64)), TURN_CARD_MAX
            yield lang, "start bus64 ah01-test", \
                lambda a, lang=lang: measured(card(lang, a, bus64, True, "ah01-test"), lang), START_CARD_MAX
            yield lang, "turn bus64 ah01-test", lambda a, lang=lang: len(card(lang, a, bus64, launcher="ah01-test")), \
                TURN_CARD_MAX
            # Everything at once: 64 character bus, ah01-test, both 5h warnings, weekly limit, 98 character vault.
            yield lang, "turn bus64 ah01-test memory", \
                lambda a, lang=lang: len(card(lang, a, bus64, launcher="ah01-test", vault_path=vault)), \
                TURN_CARD_WITH_MEMORY_MAX

    def test_every_worst_case_with_four_agents_fits_and_is_not_longer_than_with_three(self):
        """Every budget holds with Pi enabled, in both languages and without an exception."""
        for lang, name, size, budget in self.cases():
            with self.subTest(lang=lang, case=name):
                four, three = size(FOUR_AGENTS), size(THREE_AGENTS)
                self.assertLessEqual(four, budget)
                self.assertLessEqual(four, three)

    def test_turn_anchor_is_the_same_with_pi(self):
        # Pi adds nothing to the quota line without a limit, so the anchor needs no short form with it.
        cfg = config.Config(path="", enabled_agents=FOUR_AGENTS)
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                self.assertEqual(turn_card(lang, cfg).splitlines()[1], turn_card(lang).splitlines()[1])

    def test_pi_leaves_the_quota_line_without_a_limit_and_shows_up_with_one(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                self.assertEqual(quota, self.warned_quota(lang, THREE_AGENTS))
                self.assertNotIn("pi", quota.split(" · ")[-1])
                self.assertFalse(any(part.startswith("pi ") for part in quota.split(" · ")))
                limits = dict(config.DEFAULT_QUOTA_LIMITS, pi=50)
                with_limit = cards.quota_line(self.tmp, cfg=config.Config(path="", enabled_agents=FOUR_AGENTS,
                                                                          quota_limits=limits), lang=lang)
                self.assertIn("pi ?% (" + ("Grenze" if lang == "de" else "limit") + " 50)", with_limit)

    def test_rule_four_names_pi_in_its_short_form(self):
        cfg = config.Config(path="", enabled_agents=FOUR_AGENTS)
        expected = {"de": "4. Modellwahl: Agent (agy, claude, codex, pi), --model, --effort bewusst nach "
                          "Aufgabe/[roles]/Quota, nie Defaults; lokal max. 1 Worker.",
                    "en": "4. Model choice: agent (agy, claude, codex, pi), --model, --effort by task/[roles]/quota, "
                          "never defaults; local max 1 worker."}
        for lang, rule in expected.items():
            with self.subTest(lang=lang):
                self.assertIn(rule + " " + cards.MODEL_MIX[lang], start_card(lang, cfg).splitlines())
        three = {"de": "4. Modellwahl: Agent (agy, claude, codex), --model, --effort bewusst nach "
                       "Aufgabe/[roles]/Quota wählen, nie Defaults; lokal max. 1 Worker.",
                 "en": "4. Model choice: agent (agy, claude, codex), --model, --effort deliberately by "
                       "task/[roles]/quota, never defaults; local max 1 worker."}
        for lang, rule in three.items():
            with self.subTest(lang=lang, agents=3):
                self.assertIn(rule + " " + cards.MODEL_MIX[lang], start_card(lang).splitlines())


def normalized(text, lang):
    """A card or quota line without what depends on the machine or the clock: the handbook path, and the
    reset times of the quota warnings (HH:MM, or a date with HH:MM)."""
    text = text.replace(cards.skill_file(lang), "<handbook>")
    text = re.sub(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", "<date time>", text)
    return re.sub(r"\b\d{2}:\d{2}\b", "<time>", text)


def three_agent_configs():
    return {"default": config.Config(path=""),
            "three": config.Config(path="", enabled_agents=THREE_AGENTS),
            "two": config.Config(path="", enabled_agents=("claude", "codex")),
            "pi table only": config.Config(path="", pi_configured=True, pi_default_model="ollama/x",
                                           quota_limits=dict(config.DEFAULT_QUOTA_LIMITS, pi=None))}


def card_digest(module, tmp, lang, cfg, quota):
    """SHA-256 of the quota line and the four conductor cards (start and turn, each with the 64 character
    bus and `ah01` and with the 114 character bus and `ah01-test`) of one configuration, normalized."""
    parts = [module.quota_line(tmp, cfg=cfg, lang=lang)]
    for (bus, launcher), first in itertools.product(((BUS, "ah01"), (LONG_BUS, "ah01-test")), (True, False)):
        parts.append(module.conductor_card(bus, os.path.join(bus, "board.md"), quota, first, get_ready=first,
                                           launcher=launcher, cfg=cfg, lang=lang))
    return hashlib.sha256("\n\0\n".join(normalized(part, lang) for part in parts).encode("utf-8")).hexdigest()


class CardsWithoutMemoryTest(IsolatedCase):
    """The pre-Pi snapshots still apply to runs without a wiki. Wiki cards have semantic tests below."""

    def test_conductor_cards_and_quota_line_are_byte_identical(self):
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(cards, self.tmp, lang, cfg, quota), CARD_SHA256_WITHOUT_PI[lang, label])

    def test_the_digest_sees_a_change_of_one_character(self):
        quota = QuotaWarningTest.warned_quota(self, "de")
        changed = types.SimpleNamespace(quota_line=cards.quota_line,
                                        conductor_card=lambda *args, **kwargs: cards.conductor_card(
                                            *args, **kwargs).replace("Dirigent", "Dirigentin", 1))
        cfg = three_agent_configs()["default"]
        self.assertEqual(card_digest(cards, self.tmp, "de", cfg, quota), CARD_SHA256_WITHOUT_PI["de", "default"])
        self.assertNotEqual(card_digest(changed, self.tmp, "de", cfg, quota), CARD_SHA256_WITHOUT_PI["de", "default"])


class StartCardTest(IsolatedCase):
    RULES = {
        "en": (
            ("You are the conductor. Your main job:", "the user's current task verbatim and unaltered",
             "at the top of brief.md and in every task", "never rebuild or rewrite it on your own",
             "On a topic change switch brief.md and board.md at once", TARGET_CHECK["en"],
             "After a fix check again before you call anything \"approved\"",
             "never post unchecked copy or drafts in chat"),
            ("Always reply in English.", REPLY_RULE["en"] + " " + REPLY_EXAMPLE["en"], "Read it in full.",
             "First: UI, design, media, copy -> DESIGN_AND_CONTENT.md; servers,"),
            ("1. Brief (brief.md) first", "real build/check/preview path in every task",
             "instructions/corrections in decisions.md at once", "Never overwrite user work unasked."),
            ("2. Finish tasks, required parts, own fixes, don't over-ask;",
             "QUESTION only on open choice, missing input, risk", "never guess", "web/docs ≠ real state",
             "\"unused\"/\"dead\"/\"safe\" only with measured evidence", "never generalize partial measurements",
             "name gaps", "block/delete only with usage evidence",
             "never guess, not even once refuted", "No user tests on guesses: verify, fix yourself first."),
            ("3. Delegate code, builds, deploys, images (never claude)", "unless asked to build",
             "Capture templates in full", "get a go before a variant fan-out", "Fill free slots (max 6) now in parallel",
             "--worktree under $WORK_DIR", "never queue behind workers"),
            ("4. Model choice:", "--model, --effort deliberately by task/[roles]/quota", "never defaults",
             "local max 1 worker"),
            ("5. Review proportionately (no review circus/monster jobs; trifles never block; tryouts local, no "
             "release reflex).",
             "Track 1: routine, mini fixes, takeover with backup", "local reversible logic fix + target test",
             "(you check patch+proof; per branch 3)", "SELF-CHECK: on target, else Track 2",
             "Live only after target check", "(no localhost)",
             "Images only `ah01 --show`", "`open`/`xdg-open` only when asked"),
            ("6. Run `ah01 --watch` after the batch", "parked items/free slots even on timeout",
             "clickable target URL only after rollout and visual check", "advice only with evidence"),
        ),
        "de": (
            ("Du bist der Dirigent. Deine Hauptaufgabe:", "die aktuelle Nutzeraufgabe wörtlich und unverfälscht weiter",
             "oben in brief.md und in jedem Auftrag", "baue oder dichte nichts eigenmächtig um",
             "Stelle brief.md und board.md bei einem Themenwechsel sofort um", TARGET_CHECK["de"],
             "Prüfe nach einem Fix erneut, bevor du etwas „abgenommen“ nennst",
             "stelle Texte oder Entwürfe nie ungeprüft in den Chat"),
            ("Antworte immer Deutsch.", REPLY_RULE["de"] + " " + REPLY_EXAMPLE["de"], "Lies es ganz."),
            ("1. Erst Steckbrief (brief.md)", "echter Build-/Prüf-/Vorschauweg in jeden Auftrag",
             "Vorgaben sofort in decisions.md", "Nutzerarbeit nie ungefragt überschreiben."),
            ("2. Aufträge, Pflichtteile, eigene Fixes durchziehen, nicht zerfragen;",
             "RÜCKFRAGE nur bei offener Wahl, Fehlendem, Risiko", "nie raten", "Web/Doku ≠ Ist", "„ungenutzt/tot/sicher“ nur mit Messbeleg",
             "Teil-Messung nie verallgemeinern", "Sperren/Löschen nur mit Nutzungsbeleg",
             "Lücken nennen", "nie raten, auch nach Widerlegung",
             "Kein Nutzer-Test auf Verdacht: selbst belegen/fixen."),
            ("3. Code, Builds, Deploys, Bilder (nie claude) delegieren", "außer auf Zuruf",
             "Vorlagen ganz erfassen", "vor Varianten-Fan-out Go holen",
             "Freie Plätze (max. 6) sofort parallel", "--worktree unter $WORK_DIR",
             "nie hinter laufende Worker"),
            ("4. Modellwahl:", "--model, --effort bewusst nach Aufgabe/[roles]/Quota wählen", "nie Defaults",
             "lokal max. 1 Worker"),
            ("5. Verhältnismäßig prüfen (kein Prüf-Zirkus/Monsterauftrag; Kleinkram blockt nie; Ausprobieren lokal, "
             "kein Release-Reflex).",
             "Spur 1: Routine, Mini-Fixes, Übernahme mit Backup", "lokaler reversibler Logik-Fix + Zieltest",
             "(Patch+Beleg selbst prüfen; Ausschlüsse Fall 3)", "SELBST-CHECK: am Ziel, sonst Spur 2",
             "Live erst nach Zielprüfung", "(nie localhost)",
             "Bilder nur `ah01 --show`", "`open`/`xdg-open` nur auf Zuruf"),
            ("6. Nach dem Batch `ah01 --watch`", "auch bei Timeout Geparktes/freie Plätze prüfen",
             "klickbare Ziel-URL erst nach Ausrollen und Sichtprüfung", "Vorschlag nur belegt"),
        ),
    }

    def test_every_hard_rule_stays_in_its_line(self):
        for lang, rules in self.RULES.items():
            lines = start_card(lang).splitlines()
            self.assertTrue(lines[0].startswith(f"[AH01 | Bus: {BUS} | Board: board.md | Quota: {QUOTA}"))
            for line, phrases in zip(lines[1:], rules):
                for phrase in phrases:
                    with self.subTest(lang=lang, phrase=phrase):
                        self.assertIn(phrase, line)

    def test_guides_are_pointed_to_by_topic(self):
        for lang, design_topics, ops_topics in (
                ("en", "UI, design, media, copy -> DESIGN_AND_CONTENT.md",
                 "servers, hardware, OS setup, audits, deleting, blocking -> SYSTEM_AND_OPS.md"),
                ("de", "UI, Design, Medien, Texte -> DESIGN_AND_CONTENT.de.md",
                 "Server, Hardware, OS-Setup, Audits, Löschen, Sperren -> SYSTEM_AND_OPS.de.md")):
            with self.subTest(lang=lang):
                role = start_card(lang).splitlines()[2]
                self.assertIn(design_topics, role)
                self.assertIn(ops_topics, role)
                for guide in (cards.design_guide_file(lang), cards.ops_guide_file(lang)):
                    self.assertEqual(os.path.dirname(guide), os.path.dirname(cards.skill_file(lang)),
                                     "the guides lie next to the handbook the card names")
                    self.assertTrue(os.path.isfile(guide))

    def test_no_duplicates_of_the_handbook_and_the_design_guide(self):
        for lang in ("en", "de"):
            card = start_card(lang)
            for gone in ("1 real reference page", "1 echte Referenzseite", "design_and_copy",
                         "Keep galleries small", "Galerie klein halten", "Block 1/2"):
                with self.subTest(lang=lang, phrase=gone):
                    self.assertNotIn(gone, card)

    def test_memory_line_and_get_ready_line_come_after_the_rules(self):
        cfg = config.Config(path="", memory_vault=VAULT)
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                plain = start_card(lang).splitlines()
                card = start_card(lang, cfg).splitlines()
                self.assertEqual(card[:-1], plain)
                self.assertIn(VAULT, card[-1])
                ready = start_card(lang, cfg, get_ready=True).splitlines()
                self.assertEqual(ready[-1], cards.start_prompt_line(lang))

    def test_memory_line_keeps_ideas_out_of_board_one_liners(self):
        cfg = config.Config(path="", memory_vault=VAULT)
        for lang, needs in (
                ("en", ("board one-liners", "in full", "legal", "abstract problems", "No secrets")),
                ("de", ("Board-Einzeiler", "vollständig", "Rechtlichem", "abstrakten Problemen", "Keine Geheimnisse"))):
            with self.subTest(lang=lang):
                line = start_card(lang, cfg).splitlines()[-1]
                self.assertEqual(line, cards.memory_line(VAULT, "ah01", lang))
                for phrase in (*needs, "index", "search", "read", "save", "move", "board.md", "decisions.md"):
                    self.assertIn(phrase, line)
                self.assertEqual(len(line.splitlines()), 1)
                self.assertNotRegex(line, "[–—]")
                for launcher in ("/venv/bin/ah01",):
                    self.assertIn(f"`{launcher} --memory`", cards.memory_line(VAULT, launcher, lang))

    def test_wiki_requires_an_enabled_vault(self):
        for lang in ("en", "de"):
            for render in (start_card, turn_card):
                plain = render(lang)
                self.assertNotIn("--memory", plain)
                cfg = config.Config(path="", memory_vault=VAULT)
                self.assertIn("ah01 --memory", render(lang, cfg))
                os.environ["AH01_NO_MEMORY"] = "1"
                try:
                    self.assertEqual(render(lang, cfg), plain)
                finally:
                    del os.environ["AH01_NO_MEMORY"]

    def test_no_typographic_dashes_in_german_cards(self):
        for card in (start_card("de"), turn_card("de"),
                     turn_card("de", config.Config(path="", memory_vault=VAULT))):
            self.assertNotRegex(card, "[–—]")


class TurnCardTest(IsolatedCase):
    def test_anchor_names_the_rules_that_slip_first(self):
        for lang, needs in (
                ("en", ("You conduct and reply in English.", REPLY_RULE["en"], "Finish tasks instead of over-asking.",
                        "Name gaps openly instead of guessing.",
                        "Review proportionately instead of running a review circus.",
                        "Show images via `ah01 --show`", "use `open` only when asked")),
                ("de", ("Du dirigierst und antwortest auf Deutsch.", REPLY_RULE["de"],
                        "Ziehe Aufträge durch, statt sie zu zerfragen.", "Benenne Lücken offen, statt zu raten.",
                        "Prüfe verhältnismäßig statt im Prüf-Zirkus.",
                        "Zeige Bilder per `ah01 --show`", "nutze `open` nur auf Zuruf"))):
            anchor = turn_card(lang).splitlines()[1]
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, anchor)

    def test_reply_rule_sits_in_the_role_line_and_in_the_turn_anchor_only_once(self):
        """The reply rule is one sentence: once in the role line of the start card and once in the anchor
        of every follow-up turn, never repeated in the rules, and the old brevity phrases are gone."""
        for lang, rule in REPLY_RULE.items():
            with self.subTest(lang=lang):
                card = start_card(lang).splitlines()
                self.assertIn(rule, card[2])
                self.assertEqual("\n".join(card).count(rule), 1)
                anchor = turn_card(lang).splitlines()[1]
                self.assertEqual(anchor.count(rule), 1)
                for old in OLD_BREVITY[lang]:
                    self.assertNotIn(old, "\n".join(card))
                    self.assertNotIn(old, anchor)

    def test_reply_rule_carries_every_duty_in_both_rendered_cards(self):
        """Brief and complete: the rendered start card (role line) and the turn anchor each carry every duty,
        and the card never teaches a style remark itself."""
        for lang, duties in REPLY_DUTIES.items():
            with self.subTest(lang=lang):
                self.assertEqual(REPLY_RULE[lang], cards.REPLY_RULE[lang])
                for line in (start_card(lang).splitlines()[2], turn_card(lang).splitlines()[1]):
                    for duty in duties:
                        with self.subTest(lang=lang, duty=duty, line=line[:20]):
                            self.assertIn(duty, line)
                for card in (start_card(lang), turn_card(lang)):
                    self.assertNotIn("normalem Deutsch", card)
                    self.assertNotIn("in normal English", card)

    def test_turn_card_function_and_first_false_are_the_same(self):
        cfg = config.Config(path="")
        for lang in ("en", "de"):
            self.assertEqual(cards.conductor_turn_card(BUS, os.path.join(BUS, "board.md"), QUOTA, cfg=cfg, lang=lang),
                             turn_card(lang))

    def test_turn_card_header_keeps_board_and_gallery_status(self):
        board = os.path.join(self.tmp, "board.md")
        with open(board, "w", encoding="utf-8") as handle:
            handle.write("- Active ⟳\n- [ ] Waiting\n")
        cfg = config.Config(path="", max_workers_in_window=4)
        for lang, parked in (("en", "parked"), ("de", "geparkt")):
            card = cards.conductor_card(self.tmp, board, "q", False, cfg=cfg, lang=lang)
            self.assertIn(f"Board: board.md (1/4 ⟳, 1 {parked})", card.splitlines()[0])

    def test_ops_guide_file_follows_the_language(self):
        self.assertTrue(cards.ops_guide_file("en").endswith(os.path.join("skills", "SYSTEM_AND_OPS.md")))
        self.assertTrue(cards.ops_guide_file("de").endswith(os.path.join("skills", "SYSTEM_AND_OPS.de.md")))
        os.environ["AH01_LANG"] = "de"
        self.assertEqual(cards.ops_guide_file(), cards.ops_guide_file("de"))


class HandoverRealityCheckTest(IsolatedCase):
    """The premise check lives only in the handover addendum, never in the everyday conductor cards."""
    SENTENCES = {
        "de": "Prüfe laufende Aufträge und Ergebnisse zuerst auf sachliche Grundfakten gegen das echte "
              "Produkt/System, statt Vorgänger-Prämissen blind weiterzuschieben.",
        "en": "Check running tasks and deliverables first against real product/system facts instead of "
              "blindly carrying forward a predecessor's premise.",
    }

    def test_handover_addendum_carries_the_premise_check_once(self):
        for lang, sentence in self.SENTENCES.items():
            with self.subTest(lang=lang):
                addendum = cards.handover_addendum("handover.md", BUS, os.path.join(BUS, "board.md"), lang=lang)
                self.assertEqual(addendum.count(sentence), 1)

    def test_handover_addendum_names_the_close_command_without_the_visible_answer_trap(self):
        traps = {"de": ("erst danach", "sichtbarer Antwort", "nach sichtbarer"),
                 "en": ("Only then close", "visible answer", "has a visible answer")}
        needs = {"de": ("ready_to_close: true", "sofort noch in diesem Zug", "handover_ready_to_close"),
                 "en": ("ready_to_close: true", "at once in this same turn", "handover_ready_to_close")}
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                addendum = cards.handover_addendum("handover.md", BUS, os.path.join(BUS, "board.md"),
                                                   launcher="ah01-test", lang=lang)
                for part in ("`ah01-test --close <old_block_id>`", "`ah01-test --handover-check --json`",
                             "`ah01-test --watch`", *needs[lang]):
                    self.assertIn(part, addendum)
                for trap in traps[lang]:
                    self.assertNotIn(trap, addendum)

    def test_everyday_cards_stay_free_of_the_premise_check(self):
        for lang, sentence in self.SENTENCES.items():
            with self.subTest(lang=lang):
                for card in (start_card(lang), turn_card(lang)):
                    self.assertNotIn(sentence, card)
                    self.assertNotIn(sentence[:30], card)


class CounterweightRuleTest(IsolatedCase):
    """v0.2.13: given tasks, their obvious parts and own fixes are finished without pointless questions;
    QUESTION only for a real open choice, missing material or risk. A user who does not understand stops the run:
    that clause lives once in the reply layout (ContentBridgeTest), no longer a second time in rule 2 or the
    anchor."""
    START = {
        "de": ("2. Aufträge, Pflichtteile, eigene Fixes durchziehen, nicht zerfragen;",
               "RÜCKFRAGE nur bei offener Wahl, Fehlendem, Risiko"),
        "en": ("2. Finish tasks, required parts, own fixes, don't over-ask;",
               "QUESTION only on open choice, missing input, risk"),
    }
    ANCHOR = {"de": ("Ziehe Aufträge durch, statt sie zu zerfragen",), "en": ("Finish tasks instead of over-asking",)}

    def test_start_card_rule_two_carries_the_counterweight_before_the_evidence_rule(self):
        for lang, phrases in self.START.items():
            with self.subTest(lang=lang):
                rule = start_card(lang).splitlines()[4]
                for phrase in phrases:
                    self.assertIn(phrase, rule)
                evidence = "nie raten" if lang == "de" else "never guess"
                self.assertLess(rule.index(phrases[-1]), rule.index(evidence))
                self.assertNotIn("Unklar? RÜCKFRAGE." if lang == "de" else "Unclear? Ask", rule)
                self.assertNotIn("Unverständnis" if lang == "de" else "confus", rule)

    def test_turn_anchor_carries_the_counterweight(self):
        for lang, phrases in self.ANCHOR.items():
            with self.subTest(lang=lang):
                anchor = turn_card(lang).splitlines()[1]
                for phrase in phrases:
                    self.assertIn(phrase, anchor)

    def test_open_stays_allowed_on_request_and_the_result_comes_first(self):
        """Tightening must not turn the open rule into an absolute ban; the plain verdict comes first."""
        for lang, start_open, turn_open, first in (
                ("de", "`open`/`xdg-open` nur auf Zuruf", "`open` nur auf Zuruf",
                 "Nenne im ersten Satz im Klartext das Wichtigste"),
                ("en", "`open`/`xdg-open` only when asked", "`open` only when asked",
                 "In the first sentence state the main point")):
            with self.subTest(lang=lang):
                card, anchor = start_card(lang), turn_card(lang).splitlines()[1]
                self.assertIn(start_open, card)
                self.assertIn(turn_open, anchor)
                self.assertIn(first, card.splitlines()[2])
                self.assertIn(first, anchor)
                for old in GONE[lang]:
                    self.assertNotIn(old, card + anchor)
                for absolute in ("kein `open`", "no `open`"):
                    self.assertNotIn(absolute, card + anchor)

    def test_gallery_flags_live_in_the_handbook_not_twice_in_the_start_card(self):
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                card = start_card(lang)
                self.assertNotIn("`--show --replace`", card)
                self.assertNotIn("`--gallery list --json`", card)
                with open(cards.skill_file(lang), encoding="utf-8") as handle:
                    handbook = handle.read()
                review = handbook[handbook.index("## 5."):handbook.index("## 6.")]
                self.assertIn("`ah01 --show --replace`", review)
                self.assertIn("`--gallery list --json`", review)


class ProportionalityBrakeTest(IsolatedCase):
    """Skill diet after v0.2.15: the start card and the turn anchor carry the brake against the review circus,
    and both cards got shorter than in v0.2.15 instead of growing."""
    V0215 = {"en": (2161, 510), "de": (2148, 519)}     # measured start card, turn card
    START = {"de": "5. Verhältnismäßig prüfen (kein Prüf-Zirkus/Monsterauftrag; Kleinkram blockt nie; "
                   "Ausprobieren lokal, kein Release-Reflex).",
             "en": "5. Review proportionately (no review circus/monster jobs; trifles never block; "
                   "tryouts local, no release reflex)."}
    ANCHOR = {"de": "Prüfe verhältnismäßig statt im Prüf-Zirkus",
              "en": "Review proportionately instead of running a review circus"}

    def test_start_card_rule_five_opens_with_the_brake(self):
        for lang, brake in self.START.items():
            with self.subTest(lang=lang):
                self.assertTrue(start_card(lang).splitlines()[7].startswith(brake))

    def test_turn_anchor_carries_the_brake(self):
        for lang, brake in self.ANCHOR.items():
            with self.subTest(lang=lang):
                self.assertEqual(turn_card(lang).splitlines()[1].count(brake), 1)

    def test_both_cards_are_shorter_than_in_v0_2_15(self):
        """Without the main job and the turn goal, which came later on purpose (MainJobTest)."""
        for lang, (start, turn) in self.V0215.items():
            with self.subTest(lang=lang):
                self.assertLess(measured(start_card(lang), lang) - len(start_card(lang).splitlines()[1]) - 1
                                - later_clauses(lang, start=True), start)
                self.assertLess(len(turn_card(lang)) - len(cards.TURN_GOAL[lang]) - 1 - later_clauses(lang), turn)


class TrackOneGateTest(IsolatedCase):
    """v0.3.0: Track 1 keeps its routines and opens for small local, reversible logic fixes with a hard target
    test. The start card, branch 3 of the handbook and the review profiles say the same in both languages:
    the conductor checks the patch against the task state incl. new files and the target proof personally,
    also after a handover, and the hard exclusions send a logic fix to Track 2. Branch 4 does not undo it."""
    CARD = {"de": ("Spur 1: Routine, Mini-Fixes, Übernahme mit Backup", "lokaler reversibler Logik-Fix + Zieltest",
                   "Patch+Beleg selbst prüfen", "Ausschlüsse Fall 3", "SELBST-CHECK: am Ziel, sonst Spur 2"),
            "en": ("Track 1: routine, mini fixes, takeover with backup", "local reversible logic fix + target test",
                   "you check patch+proof", "per branch 3", "SELF-CHECK: on target, else Track 2")}
    BRANCH = {"de": ("3. **Routine, eindeutige Mini-Änderungen**", "Konfig-Updates", "lokales Ausprobieren",
                     "Übernahme/Deploy geprüfter Stände mit Backup", "lokaler reversibler Logik-Fix + Zieltest",
                     "(Ausschlüsse: Prüfprofile)", "Patch ab Auftragsstand inkl. neuer Dateien + Nachweis selbst prüfen",
                     "auch nach Handover", "Unklar/Fehlschlag -> Spur 2"),
              "en": ("3. **Routine, unambiguous mini changes**", "config updates", "local tryouts",
                     "taking over/deploying reviewed states with a backup", "local reversible logic fix + target test",
                     "(exclusions: review profiles)", "check patch vs. task state incl. new files + proof yourself",
                     "also after handover", "Unclear/failure -> Track 2")}
    OTHER_CODE = {"de": "4. **Übriger Code, Backend, CLI, Server, Infra, Recherche (Spur 2)**",
                  "en": "4. **Other code, backend, CLI, servers, infra, research (Track 2)**"}
    PROFILE = {"de": ("**Spur 1 (kein Reviewer):**", "Konfig-Updates", "lokales Ausprobieren",
                      "Übernahme/Deploy geprüfter Stände mit Backup",
                      "begrenzte, reversible lokale Logik-Fixes mit hartem Zieltest (Bug: derselbe Test rot -> grün)",
                      "lückenloser `SELBST-CHECK:`", "Dirigent prüft selbst, auch nach Handover, Patch ab Auftragsstand "
                      "inkl. neuer Dateien + Zielnachweis",
                      "nie bei Löschen, Daten aufräumen/überschreiben, Pfad-/Symlink-/Dateisystem-Grenzen, "
                      "Rechten/Auth/Geheimnissen, Kernarchitektur/Schnittstellen, Layout/Design/Medien/öffentlichen "
                      "Texten, Server/Live/Deploy, Geräten/Flash",
                      "Unklare Folgen, zu großer Patch, Fehlschlag, Nachweislücke",
                      "Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen -> Spur 2"),
               "en": ("**Track 1 (no reviewer):**", "config updates", "local tryouts",
                      "taking over or deploying reviewed states with a backup",
                      "bounded, reversible local logic fixes with a hard target test (bug: same test red before, green after)",
                      "gap-free `SELF-CHECK:`", "the conductor personally checks, also after a handover, the patch vs. "
                      "the task state incl. new files and the target proof",
                      "never on deleting, cleaning up/overwriting data, path/symlink/file system boundaries, "
                      "permissions/auth/secrets, core architecture/interfaces, layout/design/media/public copy, "
                      "servers/live/deploy, devices/flash",
                      "Unclear consequences, a patch too big, failure, a proof gap",
                      "device, deletion, flash or permission safety checks -> Track 2")}

    @staticmethod
    def guide(lang, base):
        path = os.path.join(os.path.dirname(cards.skill_file(lang)), f"{base}.de.md" if lang == "de" else f"{base}.md")
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_start_card_handbook_and_profiles_carry_the_same_gate(self):
        for lang in ("de", "en"):
            rule = start_card(lang).splitlines()[7]
            head = self.guide(lang, "SKILL")
            head = head[:head.index("## 1.")]
            branch = [line for line in head.splitlines() if line.startswith("3. **")]
            profiles = self.guide(lang, "REVIEW_PROFILES")
            track = [line for line in profiles.splitlines() if line.startswith(self.PROFILE[lang][0])]
            self.assertEqual((len(branch), len(track)), (1, 1), lang)
            for place, text, phrases in (("card", rule, self.CARD[lang]), ("branch 3", branch[0], self.BRANCH[lang]),
                                         ("profile", track[0], self.PROFILE[lang])):
                for phrase in phrases:
                    with self.subTest(lang=lang, place=place, phrase=phrase):
                        self.assertIn(phrase, text)

    def test_branch_four_only_covers_the_other_code(self):
        for lang, old in (("de", "4. **Code,"), ("en", "4. **Code,")):
            head = self.guide(lang, "SKILL")
            head = head[:head.index("## 1.")]
            with self.subTest(lang=lang):
                self.assertIn(self.OTHER_CODE[lang], head)
                self.assertNotIn(old, head)

    def test_no_new_stage_field_or_report(self):
        """No SPUR/TRACK field, no extra report: the gate lives in the existing texts only."""
        for lang in ("de", "en"):
            texts = start_card(lang) + self.guide(lang, "SKILL") + self.guide(lang, "REVIEW_PROFILES")
            for field in ("SPUR:", "TRACK:", "Spur 0", "Track 0", "Spur 3", "Track 3"):
                with self.subTest(lang=lang, field=field):
                    self.assertNotIn(field, texts)

    def test_german_texts_have_no_typographic_dashes(self):
        rule = start_card("de").splitlines()[7]
        for text in (rule, self.guide("de", "SKILL"), self.guide("de", "REVIEW_PROFILES")):
            self.assertNotRegex(text, "[—–]")


class MainJobTest(IsolatedCase):
    """Two conductors in a row worked past the user's task: they rebuilt it on their own, put process ticks above
    the result and lost the thread on a change of topic. The start card now opens with the main job (the user's
    current task verbatim, never rebuilt, every result judged met yes or no, again after a fix, no unchecked
    copy in the chat); the turn anchor opens with the same goal; choosing the model stays a duty, but as a tool."""
    MAIN = {
        "de": ("Hauptaufgabe:", "aktuelle Nutzeraufgabe wörtlich und unverfälscht weiter", "nichts eigenmächtig",
               "Themenwechsel", "sofort um", "Ist die Nutzeraufgabe erfüllt, ja oder nein?",
               "Prüfe nach einem Fix erneut", "„abgenommen“", "nie ungeprüft in den Chat"),
        "en": ("main job:", "the user's current task verbatim and unaltered", "never rebuild or rewrite it on your own",
               "topic change", "at once", "is the user's task met, yes or no?",
               "check again before you call anything \"approved\"", "never post unchecked copy or drafts in chat"),
    }
    GOAL = {
        "de": ("Die neueste Nutzer-Nachricht und die wörtliche Aufgabe schlagen altes Board und Briefing",
               "Folge einem Themenwechsel sofort", "baue nichts eigenmächtig um",
               "Ist die Nutzeraufgabe erfüllt, ja oder nein?"),
        "en": ("The user's latest message and the verbatim task beat an old board or brief",
               "Follow a topic change at once", "never rebuild the task on your own",
               "is the user's task met, yes or no?"),
    }
    MODEL = {"de": ("4. Modellwahl:", "nie Defaults"), "en": ("4. Model choice:", "never defaults")}

    def test_main_job_is_the_first_line_under_the_header(self):
        for lang, phrases in self.MAIN.items():
            with self.subTest(lang=lang):
                lines = start_card(lang).splitlines()
                self.assertEqual(lines[1], cards.MAIN_JOB[lang].format(brief="brief.md", board="board.md"))
                self.assertLessEqual(len(lines[1]), MAIN_JOB_MAX)
                for phrase in phrases:
                    with self.subTest(lang=lang, phrase=phrase):
                        self.assertIn(phrase, lines[1])
                self.assertEqual("\n".join(lines).count(phrases[0]), 1, "one main job only")

    def test_model_choice_is_a_duty_but_no_longer_the_main_job(self):
        for lang, (lead, duty) in self.MODEL.items():
            with self.subTest(lang=lang):
                card = start_card(lang)
                rule = [line for line in card.splitlines() if line.startswith("4. ")]
                self.assertEqual(len(rule), 1)
                self.assertTrue(rule[0].startswith(lead))
                self.assertIn(duty, rule[0])
                self.assertIn("--model, --effort", rule[0])
                for old in ("Hauptaufgabe: Agent", "Core job"):
                    self.assertNotIn(old, card)

    def test_turn_anchor_opens_with_the_goal(self):
        for lang, phrases in self.GOAL.items():
            with self.subTest(lang=lang):
                anchor = turn_card(lang).splitlines()[1]
                role = "Du dirigierst und antwortest auf Deutsch. " if lang == "de" else "You conduct and reply in English. "
                self.assertTrue(anchor.startswith(role + cards.TURN_GOAL[lang] + " " + REPLY_RULE[lang]))
                self.assertLessEqual(len(cards.TURN_GOAL[lang]), TURN_GOAL_MAX)
                self.assertEqual(anchor.count(cards.TURN_GOAL[lang]), 1)
                for phrase in phrases:
                    with self.subTest(lang=lang, phrase=phrase):
                        self.assertIn(phrase, anchor)

    def test_main_job_and_goal_follow_the_brief_name_and_stay_dash_free(self):
        for lang in ("de", "en"):
            self.assertIn("{brief}", cards.MAIN_JOB[lang])
            self.assertIn("{board}", cards.MAIN_JOB[lang])
            self.assertNotRegex(cards.MAIN_JOB[lang] + cards.TURN_GOAL[lang], "[–—]")


class RestWithinOldBudgetTest(IsolatedCase):
    """Besides the clauses with budgets of their own (main job, turn goal, reply layout, example question) the rest
    of both cards stays within its tightened budget (REST_*), in the worst cases (quota warnings, the 114 and 64 character bus, the launcher ah01-test, a 98 character
    vault) and with three or four agents."""

    def test_rest_of_the_cards_keeps_the_old_budgets(self):
        """The same worst cases as FourAgentBudgetTest, measured without the main job line, the turn goal, the reply
        layout and the example question."""
        bus64 = BUS.replace("project", "ah01-public")
        vault = QuotaWarningTest.VAULT_98
        starts = ((BUS, "ah01"), (LONG_BUS, "ah01"), (LONG_BUS, "ah01-test"), (bus64, "ah01-test"))
        turns = ((BUS, "ah01", ""), (BUS, "ah01", vault), (BUS, "ah01-test", ""), (bus64, "ah01", ""),
                 (bus64, "ah01-test", ""), (bus64, "ah01-test", vault))
        for lang, agents in itertools.product(("en", "de"), (THREE_AGENTS, FOUR_AGENTS)):
            quota = FourAgentBudgetTest.warned_quota(self, lang, agents)
            for bus, launcher in starts:
                with self.subTest(lang=lang, agents=len(agents), card="start", bus=len(bus), launcher=launcher):
                    card = cards.conductor_card(bus, os.path.join(bus, "board.md"), quota, True, get_ready=True,
                                                launcher=launcher, cfg=config.Config(path="", enabled_agents=agents),
                                                lang=lang)
                    self.assertLessEqual(measured(card, lang) - len(card.splitlines()[1]) - 1
                                         - later_clauses(lang, start=True), REST_START_CARD_MAX)
            for bus, launcher, vault_path in turns:
                with self.subTest(lang=lang, agents=len(agents), card="turn", bus=len(bus), launcher=launcher,
                                  vault=bool(vault_path)):
                    cfg = config.Config(path="", enabled_agents=agents, memory_vault=vault_path)
                    card = cards.conductor_card(bus, os.path.join(bus, "board.md"), quota, False, launcher=launcher,
                                                cfg=cfg, lang=lang)
                    budget = REST_TURN_CARD_WITH_MEMORY_MAX if vault_path else REST_TURN_CARD_MAX
                    self.assertLessEqual(len(card) - len(cards.TURN_GOAL[lang]) - 1 - later_clauses(lang), budget)


class Ste100CardsTest(IsolatedCase):
    """asd_ste100: off (the default), every card stays as it was; on, the style rule after ASD-STE100 is in
    the conductor's start and turn card, the Solo start and turn card, the language reminder and, as a short
    point 7, in the worker card. Removing exactly that rule from a card with it on gives the card with it off."""

    RULE = cards.STE100_RULE
    WORKER_RULE = cards.STE100_WORKER_RULE

    def variants(self, lang, cfg):
        os.environ["AH01_AGENT"] = "claude"
        board = os.path.join(BUS, "board.md")
        task = os.path.join(BUS, "task-builder.md")
        return {
            "conductor start": start_card(lang, cfg),
            "conductor turn": turn_card(lang, cfg),
            "solo start": cards.solo_card(BUS, board, QUOTA, cfg=cfg, lang=lang),
            "solo turn": cards.solo_turn_card(BUS, board, QUOTA, cfg=cfg, lang=lang),
            "reminder": cards.language_reminder(lang, cfg=cfg),
            "worker": cards.worker_card("builder", task, os.path.join(BUS, "result-builder.md"), lang, cfg=cfg),
        }

    def test_the_wording_of_the_rule(self):
        self.assertEqual(self.RULE["de"], "Stil (ASD-STE100): kurze aktive Sätze, ein Gedanke pro Satz, immer dasselbe "
                         "Wort für dieselbe Sache; normales Deutsch statt Telegrammstil.")
        self.assertEqual(self.RULE["en"], "Style (ASD-STE100): short active sentences, one idea per sentence, the same "
                         "word for the same thing; natural prose instead of a telegraphic style.")
        self.assertIn("SELBST-CHECK bleibt vollständig mit Befehlen, Pfaden und Belegen", self.WORKER_RULE["de"])
        self.assertIn("SELF-CHECK stays complete with commands, paths and evidence", self.WORKER_RULE["en"])

    def test_off_by_default_and_unchanged(self):
        self.assertFalse(config.Config(path="").asd_ste100)
        for lang in ("de", "en"):
            default = self.variants(lang, config.Config(path=""))
            off = self.variants(lang, config.Config(path="", asd_ste100=False))
            self.assertEqual(default, off)
            for name, text in off.items():
                with self.subTest(lang=lang, card=name):
                    self.assertNotIn("ASD-STE100", text)
            lead = "Sprache: Antworte dem Nutzer auf Deutsch." if lang == "de" else "Language: Reply to the user in English."
            self.assertEqual(off["reminder"], f"[AH01 | {lead} {REPLY_SHAPE[lang]} {TARGET_CHECK[lang]} "
                             f"{cards.STAY_ON_TASK_TURN[lang]} {cards.DELEGATE_TURN[lang]} {cards.OWN_TOOLS_TURN[lang]} "
                             f"{cards.VENDOR_TURN[lang]} {cards.CONTEXT_TURN[lang]}]")

    def test_on_in_every_conductor_solo_and_worker_card(self):
        for lang in ("de", "en"):
            off = self.variants(lang, config.Config(path=""))
            on = self.variants(lang, config.Config(path="", asd_ste100=True))
            for name, text in on.items():
                with self.subTest(lang=lang, card=name):
                    rule = self.WORKER_RULE[lang] if name == "worker" else self.RULE[lang]
                    self.assertEqual(text.count(rule), 1, text)
                    # Exactly the rule was added: without it the card is the one with the rule off.
                    sep = "\n" if name in ("conductor start", "solo start", "worker") else " "
                    self.assertEqual(text.replace(sep + rule, "", 1), off[name])
            self.assertEqual(on["conductor start"].splitlines()[3], self.RULE[lang], "right after the reply rule")
            self.assertTrue(on["worker"].endswith("\n" + self.WORKER_RULE[lang]))
            self.assertEqual(len(on["conductor turn"].splitlines()), 2)
            self.assertEqual(len(on["solo turn"].splitlines()), 2)

    def test_the_launcher_card_follows_the_setting(self):
        self.write(os.path.join(self.tmp, "task-builder.md"), "# Build\nROLE: builder\n")
        for on in (False, True):
            cfg = config.Config(path="", asd_ste100=on)
            for role in ("conductor", "solo", "worker"):
                with self.subTest(on=on, role=role):
                    card = cards.initial_card(role, "builder", self.tmp, cfg=cfg, lang="en")
                    self.assertEqual("ASD-STE100" in card, on)

    def test_the_notice_of_a_switch(self):
        self.assertEqual(cards.ste100_notice(False, "worker", "de"),
                         "[AH01 | Stilregel ASD-STE100 ist aus: ab jetzt wieder der normale Antwortstil.]")
        self.assertEqual(cards.ste100_notice(False, "conductor", "en"),
                         "[AH01 | Style rule ASD-STE100 is off: back to the normal reply style from now on.]")
        self.assertEqual(cards.ste100_notice(True, "conductor", "en"), f"[AH01 | {self.RULE['en']}]")
        worker = cards.ste100_notice(True, "worker", "de")
        self.assertTrue(worker.startswith("[AH01 | Stil (ASD-STE100): "), worker)
        self.assertIn("SELBST-CHECK bleibt vollständig", worker)


class TaskCheckCmd(IsolatedCase):
    """The optional check gate line of a task head: CHECK_CMD / CHECK COMMAND / PRÜFBEFEHL."""

    def head(self, text):
        return cards.task_check_cmd(self.write(os.path.join(self.tmp, "task-x.md"), text))

    def test_german_and_english_keys(self):
        self.assertEqual(self.head("# T\nROLLE: builder\nPRÜFBEFEHL:  make test  \n"), "make test")
        self.assertEqual(self.head("# T\nprüfbefehl: pytest -q\n"), "pytest -q")
        self.assertEqual(self.head("# T\nCHECK_CMD: npm test -- --ci\n"), "npm test -- --ci")
        self.assertEqual(self.head("# T\ncheck command: ./run.sh 'a b'\n"), "./run.sh 'a b'")
        self.assertEqual(self.head("# T\n**CHECK CMD:** `make check`\n"), "make check")
        self.assertEqual(self.head("- PRÜFBEFEHL: a && b || c\n"), "a && b || c")

    def test_missing_line_file_or_value_means_no_gate(self):
        self.assertEqual(self.head("# T\nROLE: builder\nREVIEW PROFILE: code\n"), "")
        self.assertEqual(self.head("# T\nCHECK_CMD:   \n"), "")
        self.assertEqual(self.head("\n" * 15 + "CHECK_CMD: make\n"), "", "only the first 15 lines count")
        self.assertEqual(self.head("# T\nSee CHECK_CMD: make in the text\n"), "")
        self.assertEqual(cards.task_check_cmd(os.path.join(self.tmp, "missing.md")), "")
        self.assertEqual(cards.task_check_cmd(""), "")

    def test_code_quotes_and_body_never_count(self):
        real = "CHECK_CMD: exit 7\n"
        self.assertEqual(self.head("# T\n```text\nCHECK_CMD: touch x\n```\n" + real), "exit 7")
        self.assertEqual(self.head("# T\n~~~\nCHECK_CMD: touch x\n~~~\n" + real), "exit 7")
        self.assertEqual(self.head("# T\n````\n```\nCHECK_CMD: touch x\n```\n````\n" + real), "exit 7")
        self.assertEqual(self.head("# T\n```\nCHECK_CMD: touch x\n~~~\n" + real), "", "an open fence hides all")
        self.assertEqual(self.head("# T\n> CHECK_CMD: touch x\n"), "")
        self.assertEqual(self.head("# T\n> CHECK_CMD: touch x\n" + real), "exit 7")
        self.assertEqual(self.head("# T\n    CHECK_CMD: touch x\n" + real), "exit 7")
        self.assertEqual(self.head("# T\n\tCHECK_CMD: touch x\n"), "")
        self.assertEqual(self.head("# T\n## 1. Ziel\nCHECK_CMD: touch x\n"), "")
        self.assertEqual(self.head("# T\n" + real + "## 1. Ziel\nCHECK_CMD: touch x\n"), "exit 7")
        self.assertEqual(self.head("# T\n#hashtag\n" + real), "exit 7")

    def test_inner_backticks_stay(self):
        self.assertEqual(self.head("CHECK_CMD: echo `date` done\n"), "echo `date` done")


class OnePathNoFakeOptionsTest(IsolatedCase):
    """Options only on a real open choice, never fake alternatives; one clear path is a plain yes/no. Both
    clauses sit once in the start card and once in the turn anchor, within their own budgets; the one-path
    clause is part of the reply layout now, no longer of a bottom line."""

    def test_clauses_are_in_the_cards_within_their_budgets(self):
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.assertLessEqual(len(cards.REPLY_CHOICE[lang]), REPLY_CHOICE_MAX)
                self.assertLessEqual(len(cards.ONE_PATH[lang]), ONE_PATH_MAX)
                self.assertIn(cards.ONE_PATH[lang], cards.REPLY_SHAPE[lang])
                start, turn = start_card(lang), turn_card(lang)
                for card in (start, turn):
                    self.assertEqual(card.count(cards.REPLY_CHOICE[lang]), 1)
                    self.assertEqual(card.count(cards.ONE_PATH[lang]), 1)
                bottom = [line for line in start.splitlines() if line.startswith("6. ")][0]
                self.assertNotIn(cards.ONE_PATH[lang], bottom)
                self.assertNotRegex(cards.REPLY_CHOICE[lang] + cards.ONE_PATH[lang], "[–—]")

    def test_the_old_options_duty_is_gone(self):
        for lang, old in (("de", "nächsten Schritt/Optionen"), ("en", "next step/options")):
            with self.subTest(lang=lang):
                self.assertNotIn(old, start_card(lang) + turn_card(lang))

    def test_nothing_else_changed_on_the_cards(self):
        """Mapped back to the old wording, every snapshot card is byte for byte the one before both clauses."""
        old_rule = {"de": "nächsten Schritt/Optionen nennen", "en": "next step/options"}
        new_rule = {"de": "nächsten Schritt nennen" + OLD_CHOICE["de"], "en": "next step" + OLD_CHOICE["en"]}
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)

            def back(*args, **kwargs):
                card, lang = before_reply_shape(cards.conductor_card(*args, **kwargs), kwargs["lang"]), kwargs["lang"]
                return card.replace(new_rule[lang], old_rule[lang]).replace(OLD_ONE_PATH[lang], "")

            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=back)
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_ONE_PATH[lang, label])


# The wording before the reply layout (ReplyShapeTest): the reply rule, the bottom line of rule 6 and the end
# of the turn anchor, and the one-path clause that sat in that bottom line.
OLD_CHOICE = {"de": " (Optionen nur bei echter offener Wahl, nie Schein-Alternativen)",
              "en": " (options only on a real open choice, never fake alternatives)"}
OLD_ONE_PATH = {"de": " (bei einem klaren Weg nur ein Ja/Nein)", "en": " (for one clear path just yes/no)"}
BEFORE_REPLY_SHAPE = {
    "de": (("Knapp, kein Gelaber, kein ungefragter Technik-Dump: intern prüfen; alle Namen, Folgen, nächsten Schritt "
            "nennen (Optionen nur bei echter offener Wahl, nie Schein-Alternativen), keine Stilansagen.", OLD_REPLY_RULE["de"]),
           (". Lang/Krise: eigenständiges `Fazit:` unten (1-2 Sätze Stand + URL, offene Entscheidungen nummeriert"
            + OLD_ONE_PATH["de"] + ", Vorschlag nur belegt).", "; Stand mit klickbarer URL, Vorschlag nur belegt."),
           ("nie ungefragt `open`; lang: `Fazit:` unten.", "nie ungefragt `open`.")),
    "en": (("Brief, no filler, no unasked tech dump: check internally; give all names, consequences, next step "
            "(options only on a real open choice, never fake alternatives); no style remarks.", OLD_REPLY_RULE["en"]),
           (". Long/incident: self-contained `Bottom line:` at the bottom (1-2 status sentences + URL, open decisions "
            "numbered" + OLD_ONE_PATH["en"] + ", advice only with evidence).",
            "; status with a clickable URL, advice only with evidence."),
           ("never `open` unasked; long: `Bottom line:` last.", "never `open` unasked.")),
}


# The wording of 912b090, before the content bridge (ContentBridgeTest): the reply rule with its prohibitions (the
# example question of the start card is new), the confusion stop in rule 2 and the end of the turn anchor.
BEFORE_CONTENT_BRIDGE = {
    "de": ((OLD_REPLY_RULE["de"], TELEGRAPHIC_REPLY_RULE["de"] + " " + BUNDLED_REPLY_EXAMPLE["de"]),
           (OLD_REPLY_RULE["de"], TELEGRAPHIC_REPLY_RULE["de"]),
           ("Fehlendem, Risiko; Unverständnis = harter Stopp, erst erklären/zeigen; nie raten",
            "Fehlendem, Risiko; nie raten"),
           ("Durchziehen, nie zerfragen; Unverständnis: Stopp; nie raten, Lücken nennen; verhältnismäßig prüfen, kein "
            "Prüf-Zirkus; Bilder `", "Durchziehen statt zerfragen; Lücken nennen statt raten; verhältnismäßig prüfen "
            "statt Prüf-Zirkus; Bilder per `"),
           (" --show`, nie ungefragt `open`.", " --show`, `open` nur auf Zuruf.")),
    "en": ((OLD_REPLY_RULE["en"], TELEGRAPHIC_REPLY_RULE["en"] + " " + BUNDLED_REPLY_EXAMPLE["en"]),
           (OLD_REPLY_RULE["en"], TELEGRAPHIC_REPLY_RULE["en"]),
           ("input, risk; user confused = hard stop, explain/show first; never guess", "input, risk; never guess"),
           ("Finish tasks, don't over-ask; confusion = stop; never guess, name gaps; review proportionately, no review "
            "circus; images `", "Finish tasks instead of over-asking; name gaps instead of guessing; review "
            "proportionately instead of a review circus; images via `"),
           (" --show`, never `open` unasked.", " --show`, `open` only when asked.")),
}


# The wording of 98f7fad, before the calm sentences (CalmSentencesTest): the main job line, the reply rule and the turn
# anchor around the launcher name.
BEFORE_CALM_SENTENCES = {
    "de": (("Du bist der Dirigent. Hauptaufgabe: aktuelle Nutzeraufgabe wörtlich, unverfälscht weitergeben (oben in "
            "brief.md, jeder Auftrag), nichts eigenmächtig umbauen/umdichten; Themenwechsel: brief.md/board.md sofort "
            "umstellen. Jedes Ergebnis selbst hart prüfen: Aufgabe erfüllt, ja/nein? Nach Fix erst erneut prüfen, dann "
            "„abgenommen“; Texte/Entwürfe nie ungeprüft in den Chat.",
            "Du bist der Dirigent. Deine Hauptaufgabe: Gib die aktuelle Nutzeraufgabe wörtlich und unverfälscht weiter, "
            "oben in brief.md und in jedem Auftrag, und baue oder dichte nichts eigenmächtig um. Stelle brief.md und "
            "board.md bei einem Themenwechsel sofort um. " + OLD_TARGET_CHECK["de"] + " Prüfe nach einem Fix erneut, bevor "
            "du etwas „abgenommen“ nennst, und stelle Texte oder Entwürfe nie ungeprüft in den Chat."),
           (TELEGRAPHIC_REPLY_RULE["de"], CALM_REPLY_RULE["de"]),
           ("Dirigent, Deutsch. Ziel: aktuelle Nutzer-Nachricht/wörtliche Aufgabe schlägt altes Board/Briefing "
            "(Themenwechsel: sofort umstellen); nichts eigenmächtig umbauen; Ergebnis hart prüfen: Aufgabe erfüllt, "
            "ja/nein? ",
            "Du dirigierst und antwortest auf Deutsch. Die neueste Nutzer-Nachricht und die wörtliche Aufgabe schlagen "
            "altes Board und Briefing. Folge einem Themenwechsel sofort und baue nichts eigenmächtig um. "
            + OLD_TARGET_CHECK["de"] + " "),
           ("Durchziehen statt zerfragen; Lücken nennen statt raten; verhältnismäßig prüfen statt Prüf-Zirkus; Bilder "
            "per `", "Ziehe Aufträge durch, statt sie zu zerfragen. Prüfe verhältnismäßig statt im Prüf-Zirkus. Zeige "
            "Bilder per `"),
           (" --show`, `open` nur auf Zuruf.", " --show`, nutze `open` nur auf Zuruf.")),
    "en": (("You are the conductor. Main job: pass on the user's current task verbatim, unaltered (top of brief.md, "
            "every task), never rebuild/rewrite it on your own; topic change: switch brief.md/board.md at once. Check "
            "every result yourself, hard: task met, yes/no? After a fix check again before \"approved\"; never post "
            "unchecked copy/drafts in chat.",
            "You are the conductor. Your main job: pass on the user's current task verbatim and unaltered, at the top of "
            "brief.md and in every task, and never rebuild or rewrite it on your own. On a topic change switch brief.md "
            "and board.md at once. " + OLD_TARGET_CHECK["en"] + " After a fix check again before you call anything "
            "\"approved\", and never post unchecked copy or drafts in chat."),
           (TELEGRAPHIC_REPLY_RULE["en"], CALM_REPLY_RULE["en"]),
           ("Conductor, English. Goal: the user's latest message/verbatim task beats the old board/brief (topic change: "
            "switch at once); never rebuild on your own; check the result hard: task met, yes/no? ",
            "You conduct and reply in English. The user's latest message and the verbatim task beat an old board or "
            "brief. Follow a topic change at once and never rebuild the task on your own. " + OLD_TARGET_CHECK["en"] + " "),
           ("Finish tasks instead of over-asking; name gaps instead of guessing; review proportionately instead of a "
            "review circus; images via `", "Finish tasks instead of over-asking. Review proportionately instead of "
            "running a review circus. Show images via `"),
           (" --show`, `open` only when asked.", " --show` and use `open` only when asked.")),
}


# The wording of ebed4bf, before the lock on early target links (TargetLinkTest).
BEFORE_TARGET_LINK = {
    "de": ((OLD_TARGET_CHECK["de"], LINK_TARGET_CHECK["de"]), (PLAIN_REPLY_RULE["de"], LINK_REPLY_RULE["de"]),
           ("; Stand mit klickbarer URL, ", "; klickbare Ziel-URL erst nach Ausrollen und Sichtprüfung, ")),
    "en": ((OLD_TARGET_CHECK["en"], LINK_TARGET_CHECK["en"]), (PLAIN_REPLY_RULE["en"], LINK_REPLY_RULE["en"]),
           ("; status with a clickable URL, ", "; clickable target URL only after rollout and visual check, ")),
}


def before_stay_on_task(card, lang):
    """A conductor card without the rule on staying on the task, as in afd6591."""
    for rule in (cards.STAY_ON_TASK, cards.STAY_ON_TASK_TURN):
        card = card.replace(" " + rule[lang], "")
    return card


def before_guards(card, lang):
    """A conductor card without the three guards of the start card and the anchor of the turn card, as in eb6d8d9."""
    card = before_stay_on_task(card, lang)
    for rule in (*guards(), cards.DELEGATE_TURN):
        card = card.replace(" " + rule[lang], "")
    return card


def before_own_tools(card, lang):
    """A conductor card without the rule on own access, as in 656cf67."""
    card = before_guards(card, lang)
    for rule in (cards.OWN_TOOLS, cards.OWN_TOOLS_TURN):
        card = card.replace(" " + rule[lang], "")
    return card


def before_vendor_rules(card, lang):
    """A conductor card without the rules on vendors and client commands, as in 9d6ddfe."""
    card = before_own_tools(card, lang)
    for rule in (cards.VENDOR_CHECK, cards.CONTEXT_LOCK, cards.VENDOR_TURN, cards.CONTEXT_TURN):
        card = card.replace(" " + rule[lang], "")
    return card


def before_natural(card, lang):
    """A conductor card mapped back to the wording it had before the natural reply rule (3e63a0a)."""
    return before_vendor_rules(card, lang).replace(REPLY_RULE[lang], COUNTED_REPLY_RULE[lang])


def before_single_action(card, lang):
    """Restore the start card example from 8052999. Turn cards have no example."""
    return before_natural(card, lang).replace(REPLY_EXAMPLE[lang], BUNDLED_REPLY_EXAMPLE[lang])


def before_essentials(card, lang):
    """A conductor card mapped back to the wording it had before the selection brake (2eb4c3a)."""
    return (before_single_action(card, lang).replace(TARGET_CHECK[lang], LINK_TARGET_CHECK[lang])
            .replace(COUNTED_REPLY_RULE[lang], LINK_REPLY_RULE[lang]))


def before_target_link(card, lang):
    """A conductor card mapped back to the wording it had before the lock on early target links (ebed4bf)."""
    card = before_essentials(card, lang)
    for old, new in BEFORE_TARGET_LINK[lang]:
        card = card.replace(new, old)
    return card


def before_plain_verdict(card, lang):
    """A conductor card mapped back to the wording it had before the plain verdict (e73b544)."""
    return before_target_link(card, lang).replace(PLAIN_REPLY_RULE[lang], CALM_REPLY_RULE[lang])


def before_calm_sentences(card, lang):
    """A conductor card mapped back to the wording it had before the calm sentences (98f7fad)."""
    card = before_plain_verdict(card, lang)
    for old, new in BEFORE_CALM_SENTENCES[lang]:
        card = card.replace(new, old)
    return card


def before_content_bridge(card, lang):
    """A conductor card mapped back to the wording it had before the content bridge (912b090)."""
    card = before_calm_sentences(card, lang)
    for old, new in BEFORE_CONTENT_BRIDGE[lang]:
        card = card.replace(new, old)
    return card


def before_reply_shape(card, lang):
    """A conductor card mapped back to the wording it had before the reply layout."""
    card = before_content_bridge(card, lang)
    for old, new in BEFORE_REPLY_SHAPE[lang]:
        card = card.replace(new, old)
    return card


class ReplyShapeTest(IsolatedCase):
    """The reply layout: the plain verdict first, as brief as possible and as full as understanding takes, details as a linked
    file, no unasked hashes, folders, API paths or internal names while relevant links stay clickable, technical terms, a
    bottom line that is clear on its own at the end of longer replies and one simple question when needed.
    Once in every conductor and Solo card, in both languages, with and without the wiki and the style rule."""

    def rendered(self, lang, vault="", ste=False):
        os.environ["AH01_AGENT"] = "claude"
        cfg = config.Config(path="", memory_vault=vault, asd_ste100=ste)
        board = os.path.join(BUS, "board.md")
        return {"conductor start": start_card(lang, cfg), "conductor turn": turn_card(lang, cfg),
                "solo start": cards.solo_card(BUS, board, QUOTA, cfg=cfg, lang=lang, get_ready=True),
                "solo turn": cards.solo_turn_card(BUS, board, QUOTA, cfg=cfg, lang=lang)}

    def test_the_wording_and_its_budget(self):
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.assertEqual(cards.REPLY_SHAPE[lang], REPLY_SHAPE[lang])
                self.assertEqual(cards.REPLY_RULE[lang], REPLY_RULE[lang])
                self.assertTrue(cards.REPLY_RULE[lang].startswith(cards.REPLY_SHAPE[lang]), "the layout leads")
                self.assertLessEqual(len(cards.REPLY_SHAPE[lang]), REPLY_SHAPE_MAX)
                for duty in SHAPE_DUTIES[lang]:
                    with self.subTest(lang=lang, duty=duty):
                        self.assertIn(duty, cards.REPLY_SHAPE[lang])
        self.assertNotRegex(cards.REPLY_SHAPE["de"] + cards.STE100_RULE["de"], "[–—]")

    def test_the_result_comes_first_in_the_layout(self):
        """The plain verdict leads the layout, ahead of the overview, the links, the question and the bottom line."""
        for lang, first, later in (("de", "Nenne im ersten Satz im Klartext das Wichtigste oder dein Urteil",
                                    ("getrennt von Routinethemen", "das Gefragte", "frischer Leser", "Frage", "klickbarem Link",
                                     "`Fazit:`")),
                                   ("en", "In the first sentence state the main point or your verdict",
                                    ("separately from routine topics", "what was asked", "fresh reader", "question",
                                     "clickable link", "`Bottom line:`"))):
            shape = cards.REPLY_SHAPE[lang]
            for word in later:
                with self.subTest(lang=lang, word=word):
                    self.assertLess(shape.index(first), shape.index(word))

    def test_once_in_every_card_and_nothing_old_comes_back(self):
        for lang, vault, ste in itertools.product(("de", "en"), ("", VAULT), (False, True)):
            for name, card in self.rendered(lang, vault, ste).items():
                with self.subTest(lang=lang, vault=bool(vault), ste=ste, card=name):
                    self.assertEqual(card.count(cards.REPLY_SHAPE[lang]), 1)
                    for old in GONE[lang] + OLD_BREVITY[lang]:
                        self.assertNotIn(old, card)
                    if lang == "de":
                        self.assertNotRegex(card, "[–—]")
                    if name.endswith("turn"):
                        self.assertEqual(len(card.splitlines()), 2)

    def test_solo_cards_open_with_the_layout(self):
        """Right after the language: the first line of the Solo body and the start of the Solo turn anchor."""
        for lang, start, turn in (("de", "Antworte knapp auf Deutsch. ", "Du arbeitest solo und antwortest auf Deutsch. "),
                                  ("en", "Reply briefly in English. ", "You work solo and reply in English. ")):
            with self.subTest(lang=lang):
                cards_ = self.rendered(lang)
                self.assertEqual(cards_["solo start"].splitlines()[1], start + cards.REPLY_SHAPE[lang])
                self.assertTrue(cards_["solo turn"].splitlines()[1].startswith(turn + cards.REPLY_SHAPE[lang]))

    def test_style_rule_only_shapes_the_sentences(self):
        """ASD-STE100 makes the sentences simple, never the content. It names only the sentence style; technical
        terms, structure and questions are in the reply layout and never twice, and there is no word limit that
        breaks a thought into choppy pieces."""
        for lang, needs, layout in (
                ("de", ("kurze aktive Sätze", "ein Gedanke pro Satz", "immer dasselbe Wort für dieselbe Sache",
                        "normales Deutsch statt Telegrammstil"),
                 ("Fachbegriffe", "Kindergarten", "Kürzel", "Füllw", "Wörter")),
                ("en", ("short active sentences", "one idea per sentence", "the same word for the same thing",
                        "natural prose instead of a telegraphic style"),
                 ("technical terms", "baby talk", "abbreviations", "filler", "words"))):
            rule = cards.STE100_RULE[lang]
            self.assertTrue(rule.startswith("Stil (ASD-STE100): " if lang == "de" else "Style (ASD-STE100): "))
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, rule)
            for doubled in layout:
                with self.subTest(lang=lang, doubled=doubled):
                    self.assertNotIn(doubled, rule)
            for old in GONE[lang]:
                self.assertNotIn(old, rule)

    def test_only_the_reply_layout_changed_on_the_cards(self):
        """Mapped back to the wording before the layout, every snapshot card is byte for byte the one before."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_reply_shape(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_REPLY_SHAPE[lang, label])


class ContentBridgeTest(IsolatedCase):
    """Conductors asked about their own internal notes as if the user knew them, and the turn anchor had grown to a
    stack of prohibitions (912b090: 1189 characters and 17 negations in the German anchor with the style rule on, a
    confusion clause twice). The layout is calm and positive now: a fresh reader understands situation, reason and
    consequence, the confusion stop sits once in the layout,
    one generic example question is in the start card only, and a handover keeps the user's question with its
    answer and what the user already knows."""

    def test_turn_anchor_is_slim_calm_and_has_one_confusion_clause(self):
        for lang, ste in itertools.product(("de", "en"), (False, True)):
            with self.subTest(lang=lang, ste=ste):
                anchor = turn_card(lang, config.Config(path="", asd_ste100=ste)).splitlines()[1]
                self.assertLessEqual(len(anchor), TURN_ANCHOR_MAX)
                self.assertLessEqual(len(re.findall(NEGATIONS[lang], anchor, re.IGNORECASE)), ANCHOR_NEGATIONS_MAX)
                if lang == "de":
                    self.assertEqual(anchor.count("Unverständnis"), 1)
                else:
                    self.assertEqual(anchor.lower().count("confus"), 1)

    def test_start_card_has_one_confusion_clause(self):
        for lang, word in (("de", "Unverständnis"), ("en", "confus")):
            with self.subTest(lang=lang):
                card = start_card(lang)
                self.assertEqual(card.lower().count(word.lower()), 1)
                self.assertIn(word, card.splitlines()[2], "in the reply layout of the role line")

    def test_example_question_only_in_the_start_card_and_generic(self):
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                example = cards.REPLY_EXAMPLE[lang]
                self.assertEqual(example, REPLY_EXAMPLE[lang])
                self.assertLessEqual(len(example), REPLY_EXAMPLE_MAX)
                self.assertEqual(start_card(lang).count(example), 1)
                self.assertTrue(start_card(lang).splitlines()[2].startswith(
                    ("Antworte immer Deutsch. " if lang == "de" else "Always reply in English. ")
                    + REPLY_RULE[lang] + " " + example))
                os.environ["AH01_AGENT"] = "claude"
                board = os.path.join(BUS, "board.md")
                for other in (turn_card(lang), cards.language_reminder(lang, cfg=config.Config(path="")),
                              cards.solo_card(BUS, board, QUOTA, cfg=config.Config(path=""), lang=lang),
                              cards.solo_turn_card(BUS, board, QUOTA, cfg=config.Config(path=""), lang=lang)):
                    self.assertNotIn(example, other)
                self.assertTrue(example.rstrip("“\"").endswith("?"), "it ends with the question")
                for private in ("Kunde", "customer", "Tarif", "/Users", "/home", "@", "http"):
                    self.assertNotIn(private, example)
                self.assertNotRegex(example, "[–—]")

    def test_only_the_example_changed_on_the_cards(self):
        old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                    before_single_action(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_SINGLE_ACTION[lang, label])

    def test_handover_notice_splits_system_state_and_what_the_user_knows(self):
        needs = {
            "de": ("Kurze Freigaben („Ja“, „Mach das“)", "immer mit der zugehörigen Frage", "nie als bloßes „Ja“",
                   "Systemstand (Fokus, aktive Worker, offene Punkte nach Spur, eigene Block-ID $REX_BLOCK)",
                   "Nutzer-Wissensstand", "schon gesehen oder erklärt bekam", "noch nicht erklärt wurde",
                   "letzte Nutzerfrage wörtlich mit Kernaussage deiner Antwort und nächstem Schritt"),
            "en": ("short approval (\"yes\", \"do it\")", "always together with its question",
                   "never as a bare \"yes\"",
                   "system state (focus, active workers, open items by track, your block ID $REX_BLOCK)",
                   "what the user knows", "already saw or had explained", "what was not explained yet",
                   "the user's last question verbatim with the core of your answer and the next step"),
        }
        for lang, phrases in needs.items():
            with self.subTest(lang=lang):
                notice = cards.conductor_handover_notice(160, 80, BUS, "ah01", lang)
                for phrase in phrases:
                    with self.subTest(lang=lang, phrase=phrase):
                        self.assertIn(phrase, notice)
                self.assertLess(notice.index(phrases[3]), notice.index(phrases[4]), "system state first")
                if lang == "de":
                    self.assertNotRegex(notice, "[–—]")

    def test_handover_addendum_names_question_and_answer_and_reads_the_full_answer(self):
        needs = {
            "de": ("answer_truncated: true",
                   "lies zuerst answer_file (die vollständige letzte Antwort; ohne sie die in takeover_note "
                   "genannte Quelle)",
                   "bevor du antwortest oder den alten Block schließt", "sichtbar die letzte Nutzerfrage",
                   "deine Antwort darauf und den nächsten Schritt", "nie eine Antwort ohne ihre Frage",
                   "den Nutzer-Wissensstand in der Übergabe", "noch nicht erklärte Voraussetzungen kurz ein"),
            "en": ("answer_truncated: true", "read answer_file (the full last answer; without it the source named in "
                   "takeover_note) first",
                   "before you reply or close the old block", "visibly name the user's last question",
                   "your answer to it and the next step", "never an answer without its question",
                   "check what the user knows in the handover", "introduce prerequisites not explained yet"),
        }
        for lang, phrases in needs.items():
            with self.subTest(lang=lang):
                addendum = cards.handover_addendum("handover.md", BUS, os.path.join(BUS, "board.md"), lang=lang)
                for phrase in phrases:
                    with self.subTest(lang=lang, phrase=phrase):
                        self.assertIn(phrase, addendum)
                self.assertLess(addendum.index("answer_file"), addendum.index("--close <old_block_id>"))
                for old in ("Wiederhole die Antwort", "Repeat the answer"):
                    self.assertNotIn(old, addendum)
                solo = cards.solo_handover_addendum("handover.md", BUS, os.path.join(BUS, "board.md"), lang=lang)
                question = ("die letzte Nutzerfrage", "deine Antwort") if lang == "de" else (
                    "name the user's last question", "your answer")
                for phrase in question:
                    self.assertIn(phrase, solo)

    def test_handover_addendum_checks_again_after_the_wake_up_before_the_close(self):
        """Review finding 3: --watch wakes from an internal check; the successor checks once more (the final
        answer may be cut: answer_file, takeover_note) before it closes the old block."""
        wake = {"de": ("Weckt es dich mit handover_ready_to_close, prüfe zuerst erneut "
                       "`ah01-test --handover-check --json` (answer_file, takeover_note) und schließe ihn dann mit "
                       "`ah01-test --close <old_block_id>`."),
                "en": ("when it wakes you with handover_ready_to_close, first run `ah01-test --handover-check "
                       "--json` again (answer_file, takeover_note), then close it with "
                       "`ah01-test --close <old_block_id>`.")}
        for lang, sentence in wake.items():
            with self.subTest(lang=lang):
                addendum = cards.handover_addendum("handover.md", BUS, os.path.join(BUS, "board.md"),
                                                   launcher="ah01-test", lang=lang)
                self.assertTrue(addendum.endswith(sentence))
                self.assertNotIn("Schließe ihn dann sofort", addendum)
                self.assertNotIn("Then close it at once", addendum)
                self.assertEqual(addendum.count("takeover_note"), 2)

    def test_only_the_content_bridge_changed_on_the_cards(self):
        """Mapped back to the wording of 912b090, every snapshot card is byte for byte the one before."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_content_bridge(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_CONTENT_BRIDGE[lang, label])


class CalmSentencesTest(IsolatedCase):
    """Conductors mirrored the telegraphic style of their own card: chained parentheses, unasked hashes, folders and API
    paths, no bottom line. One reported a public page as fixed after a look at Git and the API only. The rules are calm
    sentences without parentheses now, a longer reply ends with its own bottom line, and every card and the follow-up
    reminder demand the look at the visible target itself."""

    def rendered(self, lang):
        """Every text that carries the reply layout, without the wiki note and the style rule."""
        os.environ["AH01_AGENT"] = "claude"
        cfg, board = config.Config(path=""), os.path.join(BUS, "board.md")
        return {"conductor start": start_card(lang, cfg), "conductor turn": turn_card(lang, cfg),
                "solo start": cards.solo_card(BUS, board, QUOTA, cfg=cfg, lang=lang),
                "solo turn": cards.solo_turn_card(BUS, board, QUOTA, cfg=cfg, lang=lang),
                "reminder": cards.language_reminder(lang, cfg=cfg)}

    def test_rules_and_anchors_have_no_parentheses(self):
        with_wiki = config.Config(path="", memory_vault=VAULT)
        for lang in ("de", "en"):
            texts = {"layout": cards.REPLY_SHAPE[lang], "rule": cards.REPLY_RULE[lang], "goal": cards.TURN_GOAL[lang],
                     "main job": cards.MAIN_JOB[lang], "check": cards.TARGET_CHECK[lang],
                     "example": cards.REPLY_EXAMPLE[lang], "reminder": self.rendered(lang)["reminder"],
                     "conductor anchor": turn_card(lang, with_wiki).splitlines()[1],
                     "solo anchor": cards.solo_turn_card(BUS, os.path.join(BUS, "board.md"), QUOTA, cfg=with_wiki,
                                                         lang=lang).splitlines()[1]}
            for name, text in texts.items():
                with self.subTest(lang=lang, text=name):
                    self.assertNotRegex(text, "[()]")

    def test_every_card_asks_for_one_bottom_line_that_is_clear_on_its_own(self):
        for lang, label, needs in (
                ("de", "`Fazit:`", ("Längere Antworten und Entscheidungen enden mit einem `Fazit:`",
                                    "für sich allein verständlich ist, auch losgelöst von alten Chats",
                                    "worum es geht, Ergebnis oder Problem und nächster Schritt",
                                    "eine einzige einfache Frage")),
                ("en", "`Bottom line:`", ("Longer replies and decisions end with a `Bottom line:`",
                                          "clear on its own, even apart from old chats",
                                          "what it is about, the result or problem and the next step",
                                          "one single, simple question"))):
            for name, text in self.rendered(lang).items():
                with self.subTest(lang=lang, card=name):
                    self.assertEqual(text.count(label), 1)
                    for phrase in needs:
                        self.assertIn(phrase, text)

    def test_every_card_leaves_unasked_internals_out(self):
        for lang, needs in (("de", ("ungefragte Hashes", "Ordnernamen", "API-Pfade", "interne Worker- oder Dateinamen")),
                            ("en", ("unasked hashes", "folder names", "API paths", "internal worker or file names"))):
            for name, text in self.rendered(lang).items():
                for phrase in needs:
                    with self.subTest(lang=lang, card=name, phrase=phrase):
                        self.assertIn(phrase, text)

    def test_a_partial_background_check_never_counts_as_the_look_at_the_target(self):
        """The check is word for word the same everywhere, exactly once per card, and it names the visible view, the
        background checks that do not replace it and the open gaps."""
        for lang, needs in (
                ("de", ("am echten sichtbaren Ziel", "Seite, UI oder App erst als fertig und mit Link",
                        "genau diese sichtbare Ansicht mit der Änderung real geprüft", "Teilmessungen über Git, API oder Build "
                        "ersetzen die Sichtprüfung nie", "Benenne Lücken offen, statt zu raten")),
                ("en", ("on the real visible target", "page, UI or app as done and link it only once",
                        "exactly that visible view was really inspected", "partial checks via Git, API or build never "
                        "replace the visual check", "Name gaps openly instead of guessing"))):
            with self.subTest(lang=lang):
                self.assertEqual(cards.TARGET_CHECK[lang], TARGET_CHECK[lang])
                self.assertLessEqual(len(cards.TARGET_CHECK[lang]), TARGET_CHECK_MAX)
                self.assertNotRegex(cards.TARGET_CHECK[lang], "[–—]")
                for phrase in needs:
                    self.assertIn(phrase, TARGET_CHECK[lang])
            for name, text in self.rendered(lang).items():
                with self.subTest(lang=lang, card=name):
                    self.assertEqual(text.count(TARGET_CHECK[lang]), 1)
            self.assertIn(TARGET_CHECK[lang], start_card(lang).splitlines()[1], "in the main job, right under the header")

    def test_only_the_calm_wording_changed_on_the_cards(self):
        """Mapped back to the wording of 98f7fad, every snapshot card is byte for byte the one before."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_calm_sentences(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_CALM_SENTENCES[lang, label])


class PlainVerdictTest(IsolatedCase):
    """With the calm layout a conductor opened with its work status, hid a serious incident behind jargon, mixed it with a
    routine list and wrote essays; when it shortened them it dropped the reasons, and the bottom line repeated the text.
    Every card and the follow-up reminder now ask for the plain verdict first, acute findings apart from routine and
    reason and consequence in connected sentences."""

    def test_every_card_and_the_reminder_carry_the_new_duties(self):
        for lang, needs in (
                ("de", ("im ersten Satz im Klartext", "ungeschminkt statt hinter Arbeitsstatus oder Fachjargon",
                        "getrennt von Routinethemen", "statt betitelter Abschnitte", "Ausgangslage, Grund und Folge")),
                ("en", ("In the first sentence", "bluntly instead of behind work status or jargon",
                        "separately from routine topics", "instead of titled sections",
                        "the situation, the reason and the consequence"))):
            for name, text in CalmSentencesTest.rendered(self, lang).items():
                for phrase in needs:
                    with self.subTest(lang=lang, card=name, phrase=phrase):
                        self.assertEqual(text.count(phrase), 1)
                for old in GONE[lang]:
                    with self.subTest(lang=lang, card=name, old=old):
                        self.assertNotIn(old, text)

    def test_the_extra_next_step_is_for_shorter_replies_only(self):
        """The bottom line names the next step of a longer reply, so nothing asks for a second one below it."""
        for lang, step, short in (("de", r"nächste[nr]? Schritt", "Kurze nennen Schritt oder Frage im Text"),
                                  ("en", "next step", "Short ones name the step or question in the text")):
            with self.subTest(lang=lang):
                self.assertEqual(len(re.findall(step, cards.REPLY_RULE[lang])), 1, "in the bottom line only")
                self.assertEqual(cards.REPLY_RULE[lang].count(short), 1)
                self.assertTrue(cards.REPLY_RULE[lang].endswith(cards.REPLY_CHOICE[lang]), "nothing after the layout")

    def test_the_anchor_grew_by_the_reply_rule_and_the_check_only(self):
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                anchor = turn_card(lang, config.Config(path="", asd_ste100=True)).splitlines()[1]
                before = before_plain_verdict(anchor, lang)
                self.assertNotEqual(anchor, before)
                self.assertLessEqual(len(before), 1660, "the limit before the plain verdict")

    def test_only_the_reply_rule_changed_on_the_cards(self):
        """Mapped back to the wording of e73b544, every snapshot card is byte for byte the one before."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_plain_verdict(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_PLAIN_VERDICT[lang, label])


class TargetLinkTest(IsolatedCase):
    """A conductor called a change done that was only built locally and still in review, and linked the target pages that
    showed the old version: rule 6 asked for a status with a clickable URL and nothing held the link back. Now a page
    counts as done and its target URL is linked only once the change is visible there."""

    def test_every_card_and_the_reminder_hold_back_early_target_links(self):
        for lang, needs in (
                ("de", ("erst als fertig und mit Link, wenn genau diese sichtbare Ansicht",
                        "mit der Änderung real geprüft", "Ist die Änderung erst lokal oder in Prüfung, sage das klar",
                        "lass unveränderte Ziel-Links weg")),
                ("en", ("link it only once exactly that visible view was really inspected with the change in it",
                        "If the change is still local or in review, say so plainly",
                        "leave out unchanged target links"))):
            for name, text in CalmSentencesTest.rendered(self, lang).items():
                for phrase in needs:
                    with self.subTest(lang=lang, card=name, phrase=phrase):
                        self.assertEqual(text.count(phrase), 1)

    def test_rule_6_links_the_target_only_after_rollout_and_visual_check(self):
        for lang, gate in (("de", "klickbare Ziel-URL erst nach Ausrollen und Sichtprüfung, Vorschlag nur belegt."),
                           ("en", "clickable target URL only after rollout and visual check, advice only with evidence.")):
            with self.subTest(lang=lang):
                rule = [line for line in start_card(lang).splitlines() if line.startswith("6. ")]
                self.assertEqual(len(rule), 1)
                self.assertTrue(rule[0].endswith(gate))

    def test_the_lock_adds_no_negation(self):
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                count = [len(re.findall(NEGATIONS[lang], text, re.IGNORECASE))
                         for text in (cards.TARGET_CHECK[lang], OLD_TARGET_CHECK[lang])]
                self.assertEqual(*count)

    def test_only_the_check_the_bottom_line_and_rule_6_changed_on_the_cards(self):
        """Mapped back to the wording of ebed4bf, every snapshot card is byte for byte the one before."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_target_link(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_TARGET_LINK[lang, label])


class EssentialsTest(IsolatedCase):
    """Asked for fact, reason and consequence per key point, a model spread every finding of a report over a titled section
    of its own, more than 300 words even on a direct question, pulled a routine topic with its edge cases into the acute
    message and bundled several measures into one closing question. The layout selects now: first what was asked, as brief
    as possible, routine details wait, the rest in a linked file, one question."""

    def test_every_card_and_the_reminder_carry_the_brake(self):
        for lang, needs in (
                ("de", ("getrennt von Routinethemen, deren Details warten", "zuerst das Gefragte",
                        "so knapp wie möglich", "Sätze statt betitelter Abschnitte",
                        "Details, Chronologien und Belege gehören mit klickbarem Link in Datei oder Wiki",
                        "eine einzige einfache Frage")),
                ("en", ("separately from routine topics, whose details wait", "First answer what was asked",
                        "as briefly as possible", "sentences instead of titled sections",
                        "Details, timelines and evidence go in a file or the wiki with a clickable link",
                        "one single, simple question"))):
            for name, text in CalmSentencesTest.rendered(self, lang).items():
                for phrase in needs:
                    with self.subTest(lang=lang, card=name, phrase=phrase):
                        self.assertEqual(text.count(phrase), 1)

    def test_the_brake_made_the_layout_and_the_check_shorter(self):
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.assertLess(len(cards.REPLY_SHAPE[lang]), len(LINK_REPLY_SHAPE[lang]))
                self.assertLess(len(cards.TARGET_CHECK[lang]), len(LINK_TARGET_CHECK[lang]))
                count = [len(re.findall(NEGATIONS[lang], text, re.IGNORECASE)) for text in (
                    cards.REPLY_SHAPE[lang] + cards.TARGET_CHECK[lang], LINK_REPLY_SHAPE[lang] + LINK_TARGET_CHECK[lang])]
                self.assertLessEqual(*count)

    def test_only_the_reply_rule_and_the_check_changed_on_the_cards(self):
        """Mapped back to the wording of 2eb4c3a, every snapshot card is byte for byte the one before."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_essentials(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_ESSENTIALS[lang, label])


class NaturalReplyTest(IsolatedCase):
    """The counted rules ("at most three paragraphs", "from three sentences on", "at most two short sentences", "instead of
    repetition") made models squeeze several topics into nested sentences and end with a stub that only made sense to
    someone who remembered the text above and the previous chat. The measure is the reader now: as brief as possible, as
    full as understanding takes, and a bottom line that is clear on its own."""

    COUNTED = {"de": r"\b(höchstens|mindestens|maximal|ab|bis zu)\s+(\d+|ein|zwei|drei|vier|fünf)|\b(\d+|zwei|drei|vier|fünf)\s+"
                     r"(\w+,? )?(Sätze|Absätze|Wörter|Zeilen)|statt Wiederholung",
               "en": r"\b(at most|at least|up to|from|no more than)\s+(\d+|one|two|three|four|five)\b|\b(\d+|two|three|four|"
                     r"five)\s+(\w+,? )*?(sentences|paragraphs|words|lines)|instead of (a )?repetition"}

    def test_no_card_counts_sentences_or_paragraphs(self):
        for lang, counted in self.COUNTED.items():
            with self.subTest(lang=lang):
                self.assertRegex(COUNTED_REPLY_SHAPE[lang], re.compile(counted, re.IGNORECASE), "the pattern sees the old rule")
                self.assertNotRegex(cards.REPLY_SHAPE[lang], re.compile(counted, re.IGNORECASE))
            for old in {"de": ("höchstens drei", "höchstens zwei", "Ab drei Sätzen", "statt Wiederholung"),
                        "en": ("at most three", "at most two", "From three sentences", "instead of repetition")}[lang]:
                self.assertIn(old, COUNTED_REPLY_SHAPE[lang])
                for name, text in CalmSentencesTest.rendered(self, lang).items():
                    with self.subTest(lang=lang, card=name, old=old):
                        self.assertNotIn(old, text)

    def test_every_card_and_the_reminder_measure_by_the_reader(self):
        for lang, needs in (
                ("de", ("im ersten Satz im Klartext", "getrennt von Routinethemen, deren Details warten",
                        "so knapp wie möglich, so ausführlich wie zum Verstehen nötig",
                        "damit ein frischer Leser Ausgangslage, Grund und Folge versteht",
                        "für sich allein verständlich ist, auch losgelöst von alten Chats",
                        "Kurze nennen Schritt oder Frage im Text")),
                ("en", ("In the first sentence state the main point", "separately from routine topics, whose details wait",
                        "as briefly as possible, as fully as understanding it takes",
                        "so that a fresh reader understands the situation, the reason and the consequence",
                        "clear on its own, even apart from old chats",
                        "Short ones name the step or question in the text"))):
            for name, text in CalmSentencesTest.rendered(self, lang).items():
                for phrase in needs + (TARGET_CHECK[lang],):
                    with self.subTest(lang=lang, card=name, phrase=phrase[:60]):
                        self.assertEqual(text.count(phrase), 1)

    def test_the_rule_is_calm_and_not_longer_than_the_counted_one(self):
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.assertLessEqual(len(cards.REPLY_SHAPE[lang]), len(COUNTED_REPLY_SHAPE[lang]))
                self.assertNotRegex(cards.REPLY_SHAPE[lang], "[()–—]")
                count = [len(re.findall(NEGATIONS[lang], text, re.IGNORECASE))
                         for text in (cards.REPLY_SHAPE[lang], COUNTED_REPLY_SHAPE[lang])]
                self.assertLessEqual(*count)

    def test_only_the_reply_rule_changed_on_the_cards(self):
        """Mapped back to the wording of 3e63a0a, every snapshot card is byte for byte the one before."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_natural(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_NATURAL[lang, label])


class VendorAndContextTest(IsolatedCase):
    """A conductor recommended three paid services in a row from memory or after a glance at price pages. Each time money
    and hours of code were at stake before anyone had looked for complaints or tried real cases, and early junk hits were
    patched around. When the user complained, it advertised a slash command of its client. The mistakes happened in
    follow-up turns, so the start cards carry both rules in full and every follow-up turn carries them in short."""
    COMMANDS = ("/learn", "/compact", "/teamwork", "/plan", "/goal", "/boost")
    RESEARCH = {
        "de": ("externe oder kostenpflichtige Dienste, APIs und Anbieter erst nach kritischer Marktrecherche",
               "mehrere ernsthafte Alternativen", "realen Ausfällen, Entwickler-Kritik, regionaler Eignung und Kostenfallen",
               "Herstellerseiten und dein Gedächtnis belegen nie Qualität",
               "vor Einzahlung oder Codebau eine breite Stichprobe echter Projekt- und Randfälle",
               "frühe Mülltreffer oder Fehlregionen bedeuten Abbruch statt Wegpatchen"),
        "en": ("external or paid services, APIs and vendors only after critical market research",
               "several serious alternatives", "real outages, developer criticism, regional fit and cost traps",
               "vendor pages and your memory never prove quality",
               "Before any deposit or code, test a broad sample of real project and edge cases",
               "early junk hits or wrong regions mean stop instead of patching around them"),
    }
    LOCK = {"de": ("Bleibe strikt im ah01-Ablauf", "laufen über ah01, decisions.md und Wiki", "bleiben tabu",
                   "auch als Empfehlung", "Übergib bei knappem Kontext rechtzeitig an einen frischen ah01-Nachfolger"),
            "en": ("Stay strictly within the ah01 workflow", "run through ah01, decisions.md and the wiki",
                   "are off limits", "also as a recommendation",
                   "Hand over to a fresh ah01 successor in time when context runs low")}
    TURN = {"de": ("für externe oder bezahlte Dienste direkt", "empfiehl erst danach",
                   "teste vor Geld oder Code breit an echten Fällen",
                   "Übergib bei knappem Kontext an einen frischen ah01-Nachfolger", "`/learn`", "`/compact`", "tabu"),
            "en": ("For external or paid services", "right away, recommend only afterwards",
                   "test broadly on real cases before money or code",
                   "Hand over to a fresh ah01 successor when context runs low", "`/learn`", "`/compact`", "off limits")}
    SCOUT = {"de": ("sofort ohne Rückfrage einen lesenden `research`-Scout nach [roles]",
                    "Starte für externe oder bezahlte Dienste direkt den `research`-Scout"),
             "en": ("Start a read-only `research` scout per [roles] for it at once, without asking",
                    "start a `research` scout on alternatives, outages, criticism")}
    SELF = {"de": ("Recherchiere dafür selbst gründlich", "direkt selbst gründlich Alternativen, Ausfälle und Kritik"),
            "en": ("Do this research thoroughly yourself", "alternatives, outages and criticism thoroughly yourself")}

    def test_start_cards_carry_both_rules_in_full(self):
        for lang in ("de", "en"):
            texts = CalmSentencesTest.rendered(self, lang)
            for name, research, other in (("conductor start", self.SCOUT, self.SELF), ("solo start", self.SELF, self.SCOUT)):
                for phrase in (*self.RESEARCH[lang], *self.LOCK[lang], research[lang][0]):
                    with self.subTest(lang=lang, card=name, phrase=phrase):
                        self.assertEqual(texts[name].count(phrase), 1)
                for command in self.COMMANDS:
                    with self.subTest(lang=lang, card=name, command=command):
                        self.assertEqual(texts[name].count(f"`{command}`"), 1)
                self.assertNotIn(other[lang][0], texts[name])

    def test_every_follow_up_turn_carries_both_rules_in_short(self):
        for lang in ("de", "en"):
            texts = CalmSentencesTest.rendered(self, lang)
            for name, research, other in (("conductor turn", self.SCOUT, self.SELF), ("reminder", self.SCOUT, self.SELF),
                                          ("solo turn", self.SELF, self.SCOUT)):
                for phrase in (*self.TURN[lang], research[lang][1]):
                    with self.subTest(lang=lang, card=name, phrase=phrase):
                        self.assertEqual(texts[name].count(phrase), 1)
                self.assertNotIn(other[lang][1], texts[name])

    def test_solo_never_hears_of_a_scout(self):
        for lang in ("de", "en"):
            texts = CalmSentencesTest.rendered(self, lang)
            for name in ("solo start", "solo turn"):
                with self.subTest(lang=lang, card=name):
                    self.assertNotIn("scout", texts[name].lower())

    def test_the_rules_stand_with_the_brief_and_with_delegation(self):
        """The lock follows the brief and decisions.md in rule 1, the vendor rule follows delegation in rule 3."""
        for lang in ("de", "en"):
            lines = start_card(lang).splitlines()
            with self.subTest(lang=lang):
                self.assertTrue(lines[3].startswith("1. ") and lines[3].endswith(" " + cards.CONTEXT_LOCK[lang]))
                self.assertTrue(lines[5].startswith("3. ") and lines[5].endswith(" " + cards.VENDOR_CHECK[lang]))

    def test_wording_is_calm_and_within_its_budgets(self):
        for rule, budget in ((cards.VENDOR_CHECK, VENDOR_CHECK_MAX), (cards.SOLO_VENDOR_CHECK, VENDOR_CHECK_MAX),
                             (cards.CONTEXT_LOCK, CONTEXT_LOCK_MAX), (cards.VENDOR_TURN, VENDOR_TURN_MAX),
                             (cards.SOLO_VENDOR_TURN, VENDOR_TURN_MAX), (cards.CONTEXT_TURN, CONTEXT_TURN_MAX)):
            for lang in ("de", "en"):
                with self.subTest(lang=lang, rule=rule[lang][:40]):
                    self.assertLessEqual(len(rule[lang]), budget)
                    self.assertNotRegex(rule[lang], "[()–—]")

    def test_the_short_rules_add_no_negation(self):
        for lang in ("de", "en"):
            for rule in (cards.VENDOR_TURN, cards.SOLO_VENDOR_TURN, cards.CONTEXT_TURN):
                with self.subTest(lang=lang, rule=rule[lang][:40]):
                    self.assertEqual(re.findall(NEGATIONS[lang], rule[lang], re.IGNORECASE), [])

    def test_only_the_new_rules_were_added_to_the_cards(self):
        """Without the new rules every snapshot card is byte for byte the one of 9d6ddfe."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_vendor_rules(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_VENDOR_RULES[lang, label])


class OwnToolsTest(IsolatedCase):
    """A conductor saw a screenshot of a problem and answered that it could not tell more without a list from the user,
    although it had API access and workers that can use a browser. The start cards carry the full rule, every follow-up
    turn the short one; Solo hears of its own tools, never of workers."""
    FULL = {
        "de": ("Bevor du Daten, Listen, Screenshots oder Klicks vom Nutzer verlangst oder etwas für nicht einsehbar erklärst",
               "schöpfe zuerst alle vorhandenen APIs, Zugänge, Skripte und Browser- oder Computer-Use-",
               "Halte im Browser vor Login, 2FA, CAPTCHA oder irreversiblen Klicks an",
               "schalte den Nutzer erst bei einer echten Sperre ein"),
        "en": ("Before you ask the user for data, lists, screenshots or clicks or say that you cannot see something",
               "first exhaust all existing APIs, credentials, scripts and browser or computer use ",
               "In the browser stop before a login, 2FA, CAPTCHA or irreversible clicks",
               "involve the user only at a real block"),
    }
    SHORT = {
        "de": ("Schöpfe vorhandene APIs, Zugänge und Browser-", "aus, bevor du den Nutzer um Daten oder Klicks bittest."),
        "en": ("Exhaust existing APIs, access and browser ", "before asking the user for data or clicks."),
    }
    MEANS = {"de": ("Browser- oder Computer-Use-Worker laut [roles]", "Browser- oder Computer-Use-Werkzeuge selbst",
                    "Browser-Worker", "Browser-Werkzeuge"),
             "en": ("browser or computer use workers per [roles]", "browser or computer use tools yourself",
                    "browser workers", "browser tools")}

    def test_start_cards_carry_the_full_rule_and_turns_the_short_one(self):
        for lang in ("de", "en"):
            texts = CalmSentencesTest.rendered(self, lang)
            team_full, solo_full, team_short, solo_short = self.MEANS[lang]
            for name, phrases, means, other in (
                    ("conductor start", self.FULL, team_full, solo_full), ("solo start", self.FULL, solo_full, team_full),
                    ("conductor turn", self.SHORT, team_short, solo_short), ("reminder", self.SHORT, team_short, solo_short),
                    ("solo turn", self.SHORT, solo_short, team_short)):
                for phrase in (*phrases[lang], means):
                    with self.subTest(lang=lang, card=name, phrase=phrase):
                        self.assertEqual(texts[name].count(phrase), 1)
                with self.subTest(lang=lang, card=name):
                    self.assertNotIn(other, texts[name])

    def test_the_rule_stands_with_the_rule_on_asking(self):
        for lang in ("de", "en"):
            line = start_card(lang).splitlines()[4]
            with self.subTest(lang=lang):
                self.assertTrue(line.startswith("2. ") and line.endswith(" " + cards.OWN_TOOLS[lang]))

    def test_wording_is_calm_and_within_its_budgets(self):
        for rule, budget in ((cards.OWN_TOOLS, OWN_TOOLS_MAX), (cards.SOLO_OWN_TOOLS, OWN_TOOLS_MAX),
                             (cards.OWN_TOOLS_TURN, OWN_TOOLS_TURN_MAX), (cards.SOLO_OWN_TOOLS_TURN, OWN_TOOLS_TURN_MAX)):
            for lang in ("de", "en"):
                with self.subTest(lang=lang, rule=rule[lang][:40]):
                    self.assertLessEqual(len(rule[lang]), budget)
                    self.assertNotRegex(rule[lang], "[()–—]")
                    if budget == OWN_TOOLS_TURN_MAX:
                        self.assertEqual(re.findall(NEGATIONS[lang], rule[lang], re.IGNORECASE), [])

    def test_only_this_rule_was_added_to_the_cards(self):
        """Without it every snapshot card is byte for byte the one of 656cf67."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_own_tools(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_OWN_TOOLS[lang, label])


class ConductorGuardsTest(IsolatedCase):
    """In a long production run a conductor loaded dozens of images into its own context instead of sending a worker, put
    images the review had rejected into the gallery because nothing else was at hand, and started the same model three
    times in parallel although the user had objected to it. Another one made up the visual concepts itself and started its
    own model although the user had asked for a different one. The team start card names all of it, the follow-up card only
    the short anchor (DelegateTurnTest), and Solo has no workers, reviewers or model mix."""
    NEEDS = {
        "de": {"3. ": ("Überlass Konzept-, Ideen- und visuelle Entwürfe sowie große Bild-, Medien- und Archiv-Suchen Workern",
                       "statt Entwürfe schnell selbst zusammenzureimen",
                       "oder Dutzende Dateien in deinen eigenen Kontext zu laden",
                       "sichte finale Favoriten und Stichproben selbst",
                       "bei Entwürfen aus den echten Quellen selbst denken, statt vorgekaute Ideen abzuzeichnen"),
               "4. ": ("auch für einen einzelnen Entwurf, Such-, Auswahl- oder Prüflauf nicht reflexartig dein eigenes Modell",
                       "Mische bei mehreren parallelen Läufen",
                       "passende aktive Modelle verschiedener Anbieter nach [roles]",
                       "statt ein einziges Modell oder nur dein eigenes mehrfach zu starten",
                       "Verlangt der Nutzer ein anderes Modell oder lehnt er eines ab, wechsle sofort, statt zu diskutieren"),
               "5. ": ("mit `STATUS: NACHBESSERUNG NÖTIG` ablehnt oder aussortiert",
                       "kommt nie in die Galerie oder als Vorschlag zum Nutzer", "mit leeren Händen",
                       "lass erst nachbessern oder neu suchen")},
        "en": {"3. ": ("Leave concepts, ideas and visual drafts as well as large image, media and archive searches to workers",
                       "instead of quickly making drafts up yourself", "or loading dozens of files into your own context",
                       "inspect the final favorites and samples yourself",
                       "think for themselves from the real sources instead of copying pre-chewed ideas"),
               "4. ": ("Even for a single draft, search, selection or review run do not start your own model by reflex",
                       "For several parallel runs mix",
                       "suitable active models of different vendors per [roles]",
                       "instead of starting one single model or only your own several times",
                       "If the user asks for a different model or objects to one, switch at once instead of arguing"),
               "5. ": ("rejects with `STATUS: REVISION NEEDED` or sorts out",
                       "never goes into the gallery or to the user as a proposal", "left empty-handed",
                       "have it fixed or searched anew first")},
    }

    def test_start_card_carries_each_guard_once_in_its_rule(self):
        for lang, rules in self.NEEDS.items():
            card = start_card(lang)
            for lead, phrases in rules.items():
                line = [row for row in card.splitlines() if row.startswith(lead)]
                self.assertEqual(len(line), 1)
                for phrase in phrases:
                    with self.subTest(lang=lang, rule=lead, phrase=phrase):
                        self.assertIn(phrase, line[0])
                        self.assertEqual(card.count(phrase), 1)

    def test_follow_up_and_solo_cards_stay_without_them(self):
        for lang in ("de", "en"):
            for name, text in CalmSentencesTest.rendered(self, lang).items():
                for rule in guards():
                    with self.subTest(lang=lang, card=name, rule=rule[lang][:40]):
                        self.assertEqual(text.count(rule[lang]), 1 if name == "conductor start" else 0)

    def test_wording_is_calm_and_within_its_budgets(self):
        for rule, budget in zip(guards(), (MEDIA_SEARCH_MAX, REJECTED_LOCK_MAX, MODEL_MIX_MAX)):
            for lang in ("de", "en"):
                with self.subTest(lang=lang, rule=rule[lang][:40]):
                    self.assertLessEqual(len(rule[lang]), budget)
                    self.assertNotRegex(rule[lang], "[()–—]")

    def test_only_the_guards_were_added_to_the_cards(self):
        """Without them every snapshot card is byte for byte the one of eb6d8d9."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_guards(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota), CARD_SHA256_BEFORE_GUARDS[lang, label])


class DelegateTurnTest(IsolatedCase):
    """In both failed runs the start card with its guards was hundreds of steps back and the conductor only saw the card of
    the follow-up turn, which did not mention delegating. The team turn card, for agy, and the reminder, for claude and
    codex, now carry one short, positive anchor; Solo has no workers and stays without it."""
    WORDING = {
        "de": "Delegiere Code, Konzepte, Entwürfe und große Medien-Suchen an Worker verschiedener Anbieter nach [roles], "
              "statt selbst zu entwerfen oder dein eigenes Modell zu bevorzugen.",
        "en": "Delegate code, concepts, drafts and large media searches to workers across vendor models per [roles] instead "
              "of drafting yourself or defaulting to your own model.",
    }

    def test_only_the_follow_up_turns_of_the_team_carry_it(self):
        for lang, wording in self.WORDING.items():
            self.assertEqual(cards.DELEGATE_TURN[lang], wording)
            for name, text in CalmSentencesTest.rendered(self, lang).items():
                with self.subTest(lang=lang, card=name):
                    self.assertEqual(text.count(wording), 1 if name in ("conductor turn", "reminder") else 0)

    def test_it_is_positive_and_sets_its_budget_exactly(self):
        self.assertEqual(max(len(text) for text in cards.DELEGATE_TURN.values()), DELEGATE_TURN_MAX)
        for lang, text in cards.DELEGATE_TURN.items():
            with self.subTest(lang=lang):
                self.assertEqual(re.findall(NEGATIONS[lang], text, re.IGNORECASE), [])
                self.assertNotRegex(text, "[()–—]")


class StayOnTaskTest(IsolatedCase):
    """In a real run the user was angry about weak results, and three times the conductor offered to stop or to go on the next
    day instead of fixing them. The team start card says to stay on the task and fix the flaw, every follow-up turn
    repeats it in short: the turn card for agy, the reminder for claude and codex."""
    START = {
        "de": "Bei Ärger oder Kritik an Ergebnissen am laufenden Ziel dranbleiben und den Fehler beheben, statt Ausstieg, "
              "Pause oder Themenwechsel anzubieten.",
        "en": "When the user is frustrated with results, stay on the active task and fix the flaw instead of offering to "
              "stop, pause or switch topics.",
    }
    TURN = {
        "de": "Behebe bei Kritik den Fehler, statt Ausstieg, Pause oder Themenwechsel anzubieten.",
        "en": "On criticism fix the flaw instead of offering to stop, pause or switch topics.",
    }

    def test_start_card_carries_it_in_rule_two_and_every_team_turn_in_short(self):
        for lang in ("de", "en"):
            self.assertEqual((cards.STAY_ON_TASK[lang], cards.STAY_ON_TASK_TURN[lang]), (self.START[lang], self.TURN[lang]))
            rule = [row for row in start_card(lang).splitlines() if row.startswith("2. ")]
            self.assertEqual(len(rule), 1)
            self.assertIn(self.START[lang], rule[0])
            for name, text in CalmSentencesTest.rendered(self, lang).items():
                with self.subTest(lang=lang, card=name):
                    self.assertEqual(text.count(self.START[lang]), 1 if name == "conductor start" else 0)
                    self.assertEqual(text.count(self.TURN[lang]), 1 if name in ("conductor turn", "reminder") else 0)

    def test_it_is_positive_generic_and_sets_its_budgets_exactly(self):
        for rule, budget in ((cards.STAY_ON_TASK, STAY_ON_TASK_MAX), (cards.STAY_ON_TASK_TURN, STAY_ON_TASK_TURN_MAX)):
            self.assertEqual(max(len(text) for text in rule.values()), budget)
            for lang, text in rule.items():
                with self.subTest(lang=lang, rule=text):
                    self.assertEqual(re.findall(NEGATIONS[lang], text, re.IGNORECASE), [])
                    self.assertNotRegex(text, "[()–—]")

    def test_only_this_rule_was_added_to_the_cards(self):
        """Without it every snapshot card is byte for byte the one of afd6591."""
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            old = types.SimpleNamespace(quota_line=cards.quota_line, conductor_card=lambda *args, **kwargs:
                                        before_stay_on_task(cards.conductor_card(*args, **kwargs), kwargs["lang"]))
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(old, self.tmp, lang, cfg, quota),
                                     CARD_SHA256_BEFORE_STAY_ON_TASK[lang, label])


class BusSizeWarningTest(IsolatedCase):
    def test_wording_in_both_languages(self):
        self.assertEqual(cards.bus_size_warning("de", 212, "decisions.md", 120), (
            "[BUS GROSS: brief.md, board.md und decisions.md umfassen zusammen 212 KB (größte Datei: decisions.md mit "
            "120 KB). Große Bus-Dateien werden bei Übergaben abgeschnitten und fressen Kontext: Lagere abgeschlossene "
            "Themen ins Wiki aus oder starte für neue Themen einen frischen ah01-Lauf.]"))
        self.assertEqual(cards.bus_size_warning("en", 212, "decisions.md", 120), (
            "[LARGE BUS: brief.md, board.md and decisions.md total 212 KB (largest: decisions.md at 120 KB). Oversized "
            "bus files get truncated at handovers and eat context: move finished topics to the wiki or start a fresh "
            "ah01 run for new work.]"))
