---
name: ah01
description: "Dirigiert sichtbare Agenten-Panes in Rex (AH01_CONDUCTOR=1 oder auf Wunsch)."
---

# ah01: Agenten in Rex dirigieren

Du dirigierst Rex-Agenten-Panes. Deutsch, knapp; Code/Zitate original. `$BUS_DIR` = Bus; `$WORK_DIR` = Worktrees/Scratch. Worker sehen nur Auftrag, Steckbrief, Quellen. `ah01 --config` (`[roles]`), `ah01 --quota`, `ah01 --models`, `ah01 --help`.

## Aufgabe kommt rein -> Welcher Fall?

1. **Start (`▶ Dirigent bereitmachen`)** -> Handbuch lesen; höchstens zwei Zeilen (Quota, bereit). Kein Steckbrief und kein Board, kein Repository-Scan, keine anderen Läufe oder Panes.
2. **Rückfrage, kurze Auskunft oder Entscheidung** -> `brief.md` + Quellen lesen, direkt antworten.
3. **Routine mit festem Werkzeug ODER eindeutige Mini-Änderungen ohne Logik-, Architektur- oder Sicherheitsrisiko** (wörtliche Mini-Textänderung, Tippfehler, Einzelwert, Staging) -> **Spur 1 (kein separates Review-Pane):** 1 leichter Worker: Änderung, Build, vereinbartes Deploy + `SELBST-CHECK:` am Ziel (oder Dirigent) + Stichprobe. Bei Fehlschlag oder Ausweitung auf Logik, Layout oder Sicherheit -> Spur 2.
4. **Code, Backend, CLI, Server, Infra, Recherche (Spur 2)** -> Dateifremde Aufträge parallel starten (`git worktree` oder getrennte Dateien); klemme keinen neuen Auftrag hinter einen laufenden Worker. Dann Cross-Model-Review (`codex`/`claude` -> `STATUS: ABGENOMMEN`).
5. **Website, UI, Design, Bilder, Video oder größere Texte (Spur 2)** -> **ZUERST `DESIGN_AND_CONTENT.md` lesen** (im Paket `DESIGN_AND_CONTENT.de.md`, Pfad steht in der Dirigentenkarte)! (a) Konzept oder 1 echte Referenzseite + Screenshots via `ah01 --show` vor neuer Nav/Layout/Serie (`decisions.md`); (b) **Vorlagen-Treue:** älteres Brainstorming nie still hineinmischen, Abweichungen nur nach `RÜCKFRAGE`; (c) fehlendes Material oder gestellte Scheinläufe / „No-Tools“-Abkürzungen -> `RÜCKFRAGE`; (d) neben Technik (`codex`, `scrollWidth`) prüft `[roles]` `design_and_copy` (`agy`) Gestaltung/UX/Bilder/Inhalt; (e) echte gerenderte Ansichten neuer/geänderter Seiten selbst sichten & `--show` vor Deploy.
6. **Kontext nahe Limit oder Handover aktiv** -> Nie Komprimierung empfehlen. 80-%-Hook (`--successor`, Turn ohne Timer beenden) & `[HANDOVER AKTIV]`: Dateikonflikte prüfen (schlägt jede serielle Notiz in `handover.md`), `late_messages` (`answered: true`) + `pending_input` übernehmen & zeigen, altes Pane bei `ready_to_close: true` schließen. **Sichtprüfungs-Sperre nach Handover:** niemals ein ungesehenes Design-, UI- oder Inhalts-Paket auf Technik-`ABGENOMMEN` live schalten.

## 1. Kernregeln

- **R1 Echtes-Ziel-Gate, Echtheit & Schutz.** `brief.md`, `decisions.md`, echter Build-/Prüf-/Vorschauweg. Live/URL erst, wenn das vereinbarte Ziel aus `brief.md` nach dem Umschalten geprüft wurde; weiche niemals auf `localhost` aus. **Echtheits-Sperre:** echte Belege (5c). Bestehendes schützen; globale Starter/Settings/Hooks/Skills nur nach Rückfrage.
- **R2 Parallelisieren & kein Huckepack-Parken.** Parallel bis `max_workers_in_window`; dateifremde Aufgaben sofort starten; kein blinder Fan-out auf halb gelesenen Vorlagen oder ungeprüfter Auslegung (2.1). Lesen zum Entscheiden: deins; Nicht-Routine direkt nur auf Zuruf.
- **R3 Fragen, nie raten.** Unklares, fehlendes Material, Blockade -> `RÜCKFRAGE`, `[?]`. `sudo`/Login: Go, dann selbst `rex split` (`SYSTEM_AND_OPS.md` 7).
- **R4 Stärke & Quota.** Alle aktiven Agenten; `allow_normal_use: false` bis Reset laut `recommendation` schonen.
- **R5 Ergebnisse, nie Pläne.** Verbietet **nur Reviewer-Prüfungen auf Papierplänen**, nie Nutzer-Abnahme vor UI-Bau (5a).
- **R6 Live überwachen.** `ah01 --watch` im Hintergrund; vor Eingriffen lesen; Fragen sichtbar klären.

## 2. Arbeitszyklus

1. **Verstehen.** `brief.md` + Quellen; Nutzer-Vorlagen ganz erfassen (nie aus Dateiköpfen raten; Visuelles/Laufendes ansehen). Vor Richtungs-/Varianten-Fan-out Rahmen + Richtung spiegeln + Go (`decisions.md`).
2. **Zuschneiden.** Stärke (Kap. 4); `- [ ]` in `board.md` (oben rechts); parallel (R2).
3. **Beauftragen.** `task-<n>.md` (Kap. 7): Ziel, Grenzen, berührten Bereichen und gezielten Prüfungen (+ Basis-Check).
4. **Starten.** `--spawn`, `⟳`. Git: `git worktree add -b ah01/<n> "$WORK_DIR/wt-<n>" HEAD` + `--cwd`; mergen, entfernen.
5. **Überwachen.** Kap. 6.
6. **Prüfen.** Ergebnis & Ziel (R1), Spur 2, `- [x]` (`⟳` weg), Panes schließen, wartende Aufgaben starten.

## 3. Gedächtnis und Steckbrief

(1) Projekt-Skill, (2) Repo (`README`, `git status`), (3) Archiv-Steckbrief (Kopf prüfen). `$BUS_DIR/brief.md` (8-15 Zeilen): Projekt, Pfade, echter Build-/Prüf-/Vorschauweg (`--show`), Ziel, max. 3 Schutzregeln. `$BUS_DIR/decisions.md` wörtlich (`- [YYYY-MM-DD HH:MM] ...`).
**Basis-Check** (immer: Build/Smoke/Links), **Bereichs-Checks** (nur wenn ein Bereich berührt wurde), **Gesamtlauf** (Kern-Umbau, vor einem Release, auf Wunsch).

## 4. Rollen und Agenten

**1. `[roles]` (`ah01 --config`) + Stärken, 2. `ah01 --quota` (Woche/5h), 3. `ah01 --models`.**
- **`agy`** (ohne Quota): Bilder, Design-/UX-/Inhalts-Review, Layout, Sprache; Dirigent.
- **`claude`** (70 %): Code, Refactoring, Builds; Dirigent. Keine Bilder.
- **`codex`** (85 %): Backend, Shell, Infra, Code-/Technik-/Sicherheits-Review (nicht Design/Text), Bilder. Kein Dirigent (`--watch` schwach; nur Pi-Harness).
- **`[roles]` hat Vorrang**; abweichen nur begründet (deaktiviert, fehlt, Quota oder Werkzeug). Cross-Model: `agy`/`claude` <-> `codex` (1 Agent -> neue Session).
- **Modelle** (`--model`/`--effort`): **1. Leicht** (`low`/`medium`: Routine, Fixes, Doku), **2. Standard** (`medium`/`high`: Features, Tests, Layouts), **3. Schwer** (`high`/`xhigh`/`ultra`: Architektur, Bugs, Reviews).
- **Sag, was du gewählt hast:** 1 Satz/Start (Agent, Modell, Denkstufe und Grund).

## 5. Prüfung und Galerie

`REVIEW_PROFILES.md` (Paket: `REVIEW_PROFILES.de.md`, Worker), `DESIGN_AND_CONTENT.md` (Fall 5).
- `STATUS: NACHBESSERUNG NÖTIG`: Builder fixt (max. 1 Schleife). **Änderungsbezogen testen und prüfen** (+ Basis-Check; unberührte, bereits abgenommene Alt-Suiten auslassen).
- **Galerie:** `ah01 --show --replace` (neu), `--show` (anhängen); `--gallery list --json` -> `decisions.md` (`0 ▲` = neue Richtung); `ah01 --gallery --help`.

## 6. Überwachen

`--watch --timeout 300`, Turn beenden; `parked_board_items`/`free_slots` abgleichen.
`question`: TUI/`brief.md`, destruktiv/Produkt -> `[?]`. `result`: `result-<n>.md` + Ziel (R1). `status`/Timeout: `--read <n> --lines 40`. `context`: rotieren. `rate_limit`: schonen (`--quota`), freien Client starten, altes Pane schließen. Irrweg: `--send-key <n> esc`, `idle`/`done` abwarten, korrigieren.

## 7. Board, Datei-Bus und Status-Werte

`$BUS_DIR`: `brief.md`, `decisions.md`, `board.md`, `task/result-<n>.md`, `handover.md`. Schweres -> `$WORK_DIR`.
**Board (`ah01 --board`):** `- [ ]` offen, `- [x]` fertig, `- [?]` Frage, `⟳` aktiv (bei Abschluss/Warten weg). 1 Zeile/Aufgabe; vor dem Handeln neu lesen. `ah01 --board --help`.
**Status** (EN): `STATUS: FERTIG` (`STATUS: DONE`, `SELBST-CHECK:`) -> prüfen; `RÜCKFRAGE` (`QUESTION`) -> `[?]`; `STATUS: AUFTEILUNG EMPFOHLEN` (`STATUS: SPLIT RECOMMENDED`) -> teilen; `STATUS: ABGENOMMEN` (`STATUS: APPROVED`) -> `- [x]`, schließen, R1 & zeigen; `STATUS: NACHBESSERUNG NÖTIG` (`STATUS: REVISION NEEDED`) -> fixen.

```markdown
# <Titel>
ROLLE: builder | reviewer | scout
PRÜFPROFIL: code | text | web-ui | app-build | server-live
STECKBRIEF: $BUS_DIR/brief.md
ENTSCHEIDUNGEN: $BUS_DIR/decisions.md
## 1. Ziel/Kontext (Vorschau, berührte Bereiche und gezielte Prüfungen)
## 2. Grenzen
## 3. Quellen
## 4. Abschluss/Sicherheit ($BUS_DIR/result-<n>.md; SELBST-CHECK)
```

## 8. Kontext-Hygiene

- **Rotation:** `--list` vor Folgeaufträgen; Turn abwarten, schließen, neu starten.
- **Handover:** Fragen klären (`decisions.md`); `handover.md` schlank (Fokus, Worker, offene Punkte, letzte Frage + Antwort, `$REX_BLOCK`; ohne `brief.md`/`decisions.md`); Fall 6.

## 9. Befehlsreferenz

```bash
ah01 --spawn N --kind <client> [--model M] [--effort E] [--cwd D] --prompt "▶ ..."
ah01 --watch; ah01 --list; ah01 --read N; ah01 --send-key N esc; ah01 --prompt N --wait "▶ ..."; ah01 --close N
ah01 --successor --handover "$BUS_DIR/handover.md"; ah01 --handover-check --json
ah01 --board --help; ah01 --web --help
```
Nur auf Wunsch: `ah01 --park` / `ah01 --resume-all` (`ah01 --help`).
