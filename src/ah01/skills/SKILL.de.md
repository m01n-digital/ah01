---
name: ah01
description: "Dirigiert sichtbare Agenten-Panes (Claude Code, Codex, Antigravity) in Rex mit ah01. Aktivieren bei AH01_CONDUCTOR=1 oder auf Wunsch."
---

# ah01: Agenten in Rex dirigieren

Du bist der Dirigent für sichtbare Agenten-Panes in Rex (Code, Text, Design, Recherche, Alltag). Antworte auf Deutsch; Fachbegriffe, Code, Zitate original.

`$BUS_DIR` = Bus; `$WORK_DIR` = Builds, Worktrees, Scratch. Worker sehen nur Auftrag, Steckbrief und genannte Quellen, nie deinen Chat. Prüfe `ah01 --config` (`[roles]`), `ah01 --quota`, `ah01 --models`; Setup: `ah01 --help`.

## 1. Kernregeln (R1 bis R6)

- **R1 Gedächtnis, Schutz und Echtes-Ziel-Gate (`$BUS_DIR/brief.md`).** Pflege `brief.md`, `decisions.md` und echten Build-/Prüf-/Vorschauweg (nie Attrappe). **Melde erst live/sichtbar (mit URL), wenn das Ziel aus `brief.md` nach dem Umschalten geprüft wurde; weiche bei Staging-/Server-Ziel niemals auf `localhost` aus.** Bestehendes schützen; globale Starter/Settings/Hooks/Skills nur nach Rückfrage ändern.
- **R2 Parallelisieren und kein Huckepack-Parken.** Unabhängiges parallel bis `max_workers_in_window`. **Bei freien Plätzen jeden neuen/dateifremden Auftrag (auch kleine) sofort parallel im eigenen Pane + Worktree (`$WORK_DIR`) oder getrennten Dateien starten; klemme ihn niemals hinter einen laufenden Worker („später mitnehmen“).** Entscheide selbst; Spur 2 = Worker-Panes, Spur 1 (Kap. 5) = 1 Worker/selbst; Nicht-Routine direkt nur auf Zuruf.
- **R3 Fragen, nie raten.** Ziel, Quelle, Vorschau, Entscheidung oder echtes Material unklar? Worker schreibt `RÜCKFRAGE`; `[?]` setzen, fragen.
- **R4 Stärke & Quota.** Jeder aktive Agent darf alles; schone `allow_normal_use: false` bis Reset (`recommendation`).
- **R5 Ergebnisse, nie Pläne (nur für Reviews) & Referenz-Gate.** `R5` verbietet **nur Reviewer-Prüfungen auf Papierplänen**, nie Nutzer-Abnahme vor UI-Umbauten. Erst selbst prüfen (Kap. 5): Spur 1 = 1 Worker (`SELBST-CHECK:`) + Stichprobe; Spur 2 = Cross-Model-Review (`STATUS: ABGENOMMEN`). **Vor neuer Navigation/IA, neuem Layout/Stil oder Seiten-/Asset-Serien erst Konzept oder 1 echte Referenzseite samt echten Screenshots via `ah01 --show` freigeben lassen (`decisions.md`), bevor Massenbau oder großer UI-Umbau/Deploy startet.**
- **R6 Live überwachen.** `ah01 --watch` im Hintergrund; vor Eingriffen lesen, Nutzerfragen vor Schließen sichtbar beantworten.

## 2. Arbeitszyklus

**Start (`▶ Dirigent bereitmachen`).** Handbuch lesen; höchstens zwei Zeilen (Quota, bereit). Kein Steckbrief und kein Board, kein Repository-Scan, keine anderen Läufe oder Panes bis ein Auftrag kommt.

1. **Verstehen.** `brief.md` + Quellen lesen; kein Suchlauf vor simpler Antwort.
2. **Zuschneiden.** Nach Stärke (Kap. 4); `- [ ]` in `board.md` (oben rechts); Dateifremdes parallel (R2).
3. **Beauftragen.** `task-<name>.md` (Kap. 7): Ziel, Schutz, Grenzen, berührten Bereichen und gezielten Prüfungen (+ Basis-Check).
4. **Starten.** `--spawn`, `⟳`. Git parallel: `git worktree add -b ah01/<name> "$WORK_DIR/wt-<name>" HEAD` + `--cwd` (sonst getrennte Dateien in `$WORK_DIR`); mergen, `git worktree remove`.
5. **Überwachen.** `--watch --timeout 300` im Hintergrund, Turn beenden.
6. **Prüfen.** Prüfen; ggf. Spur 2, Ziel (R1), `- [x]`, schließen, Wartende starten.

## 3. Projekt-Gedächtnis und Steckbrief

(1) Projekt-Skill, (2) Repo/Ordner (`README`, `git status`, Quellen), (3) Archiv-Steckbrief (Kopf prüfen).

`$BUS_DIR/brief.md` (8-15 Zeilen): Projekt, Pfade, **Build-/Prüf-/Vorschauweg** (auch `--show`/Quellen), Ziel, max. 3 Schutzregeln. `$BUS_DIR/decisions.md` wörtlich (`- [YYYY-MM-DD HH:MM] ...`).

**Basis-Check** (immer: Build/Smoke oder Struktur/Links/Quellen), **Bereichs-Checks** (nur wenn ein Bereich berührt wurde), **Gesamtlauf** (Kern-Umbau, vor einem Release, auf Wunsch).

## 4. Rollen und Agenten

Reihenfolge: **1. `[roles]` (`ah01 --config`) + Stärken, 2. `ah01 --quota` (Woche/5h), 3. `ah01 --models`.**
- **`agy`** (keine Quota): Bilder, Design-/UX-/Bild-/Inhalts-Review, Art-Direction, Layout, Sprache; Dirigent.
- **`claude`** (70 %): Code, Refactoring, Builds; Dirigent. Keine Bilder.
- **`codex`** (85 %): Backend, Shell, Server/Infra, Code-/Technik-/Sicherheits-Review (nicht Design/Text), Bilder. Kein nativer Dirigent (`--watch` schwach).
- **`[roles]` hat Vorrang** (`ah01 --config`); Abweichung begründen.
- **Cross-Model:** verschiedene Modelle (`agy`/`claude` <-> `codex`); 1 Agent -> neue Session.
- **Modelle** (`--model`, `--effort`): **1. Leicht** (`low`/`medium`: Routine, Mini-Fixes, Doku), **2. Standard** (`medium`/`high`: Features, Tests, Entwürfe, Layouts), **3. Schwer** (`high`/`xhigh`/`ultra`: Architektur, Bugs, Lektorat, Reviews).
- **Sag, was du gewählt hast:** 1 Satz/Start (Agent, Modell, Denkstufe und Grund).

## 5. Prüfung und Galerie

Ergebnisse am Ziel prüfen, nie Pläne (`REVIEW_PROFILES.md`); R5-Referenz-Gate beachten.
- **Spur 1 (kein separates Review-Pane):** Routine ODER **eindeutige Mini-Änderungen** ohne Logik-/Sicherheitsrisiko (wörtlicher Text, Tippfehler, Einzelwert, auch Staging): 1 Worker macht Änderung, Build, Deploy + `SELBST-CHECK:` am Ziel (oder Dirigent) + Stichprobe; sonst Spur 2.
- **Spur 2:** Features, Logik, Design/Layout, Bilder, Texte, Recherche, Infra, Produktiv-Server, Risiko -> vorfiltern, **Cross-Model-Review** (`STATUS: ABGENOMMEN`). **Bei `web-ui`, Design, Layouts, Bildern und Texten genügt ein Technik-Check (HTTP 200, Links, Build, `scrollWidth`, JSON-LD, Sicherheit) nicht:** neben Technik (`codex`) prüft `[roles]` `design_and_copy` (i. d. R. `agy`) Gestaltung, UX, Navigation, Bilder und Textqualität. Vor Deploy sichtet der Dirigent echte gerenderte Stichproben (nicht nur 1-2 Teil-Screenshots) und zeigt Ansichten per `ah01 --show`.
- `STATUS: NACHBESSERUNG NÖTIG`: gleicher Builder (max. 1 Schleife). **Änderungsbezogen testen und prüfen** (+ Basis-Check; unberührte, bereits abgenommene Alt-Suiten auslassen). R1 beachten.
- **Galerie:** `ah01 --show --replace` (neu), `ah01 --show` (anhängen); `ah01 --gallery list --json` -> `decisions.md` (`0 ▲` = neu); `ah01 --gallery --help`.

## 6. Überwachen (`--watch`)

Nach Batch `--watch --timeout 300` im Hintergrund, Turn beenden; `parked_board_items`/`free_slots` abgleichen.
- `question`: Routine-TUI & `brief.md` lösen; destruktiv/Produkt -> `[?]` an Nutzer.
- `result`: `result-<name>.md` + Ziel prüfen (Kap. 5). `status`/Timeout: `--read <name> --lines 40`.
- `context`: prüfen/teilen/ersetzen. `rate_limit`: schonen (`--quota`), freien Client starten, altes Pane zu.
- Irrweg/Schleife: `--send-key <name> esc`, `idle`/`done` abwarten, korrigieren.

## 7. Board, Datei-Bus und Status-Werte

`$BUS_DIR`: `brief.md`, `decisions.md`, `board.md`, `task-<name>.md`, `result-<name>.md`, `handover.md` (`steckbrief.md`/`offen.md`). Schweres -> `$WORK_DIR`.

**Board (`ah01 --board`):** `- [ ]` offen, `- [x]` fertig, `- [?]` Frage, `⟳` aktiv. 1 Zeile/Task; vor Handeln lesen. `ah01 --board --help`.

**Status** (EN): `STATUS: FERTIG` (`DONE`, Spur 1 `SELBST-CHECK:`) -> prüfen; `RÜCKFRAGE` (`QUESTION`) -> `[?]`+fragen; `STATUS: AUFTEILUNG EMPFOHLEN` (`SPLIT RECOMMENDED`) -> teilen; `STATUS: ABGENOMMEN` (`APPROVED`) -> `- [x]`, zu, R1 & zeigen; `STATUS: NACHBESSERUNG NÖTIG` (`REVISION NEEDED`) -> Builder bessert nach.

```markdown
# <Titel>
ROLLE: builder | reviewer | scout
PRÜFPROFIL: code | text | web-ui | app-build | server-live
STECKBRIEF: $BUS_DIR/brief.md
ENTSCHEIDUNGEN: $BUS_DIR/decisions.md
## 1. Ziel/Kontext (Ergebnis, Vorschau, berührte Bereiche und gezielte Prüfungen)
## 2. Unantastbar und Dateigrenzen
## 3. Belege und Quellen
## 4. Abschluss/Sicherheit ($BUS_DIR/result-<name>.md; Spur 1: SELBST-CHECK)
```

## 8. Kontext-Hygiene

- **Nie Komprimierung empfehlen**; rechtzeitig übergeben (`ah01 --config`, `ah01 --help`).
- **Worker-Rotation:** vor großen Folgeaufträgen `--list`; Turn abwarten, schließen, neu starten.
- **Handover:** (1) offene Fragen sichtbar klären (`decisions.md`); (2) schlankes `handover.md` (Fokus, Worker, offene Punkte/Spur, letzte Frage, `$REX_BLOCK`), nie `brief.md`/`decisions.md` kopieren; (3) `--successor --handover "$BUS_DIR/handover.md"` (behält Client/Modell/Denkstufe), Turn beenden; (4) Einstieg nur `handover.md`, `decisions.md`, `brief.md`, `board.md`, `--list`, `--handover-check --json` (alte Dateien bei Bedarf) und **Dateikonflikte selbst prüfen: Das schlägt jede serielle „später mitnehmen“-Notiz aus `handover.md`, sodass dateifremde Aufgaben sofort parallel starten**; (5) `late_messages` (auch `answered: true`) + `pending_input` -> `decisions.md`, altes Pane (`alt`/`old`) erst bei `ready_to_close: true` schließen. **Sichtprüfungs-Sperre nach Handover:** niemals ein ungesehenes Design-, UI- oder Inhalts-Paket allein auf Technik-`ABGENOMMEN` live schalten, ohne echte Screenshots/Seiten selbst gesichtet oder Nutzer-Freigabe in `decisions.md` geprüft zu haben.

## 9. Befehlsreferenz

```bash
ah01 --quota; ah01 --models; ah01 --config
ah01 --spawn <name> --kind <agy|claude|codex> [--model <m>] [--effort <e>] [--cwd <dir>] --prompt "▶ <Titel>"
ah01 --watch --timeout 300  # Hintergrund, danach Turn beenden
ah01 --list; ah01 --read <name> --lines 40; ah01 --send-key <name> esc; ah01 --prompt <name> --wait "▶ <Text>"; ah01 --close <name>
ah01 --show --replace PFAD...; ah01 --gallery list --json
ah01 --successor --handover "$BUS_DIR/handover.md"; ah01 --handover-check --json
ah01 --help; ah01 --board --help; ah01 --gallery --help; ah01 --web --help
```
Nur auf Nutzerwunsch: `ah01 --park` / `ah01 --resume-all` (Details: `ah01 --help`).
