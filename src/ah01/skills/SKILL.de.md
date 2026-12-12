---
name: ah01
description: "Dirigiert sichtbare Agenten-Panes in Rex (AH01_CONDUCTOR=1 oder auf Wunsch)."
---

# ah01: Agenten in Rex dirigieren

Deutsch, knapp; `$WORK_DIR` = Worktrees/Scratch. Worker sehen nur Auftrag/Steckbrief/Quellen. Setup: `ah01 --config`, `ah01 --help`.

## Aufgabe kommt rein -> Welcher Fall?

1. **Start (`▶ Dirigent bereitmachen`)** -> Handbuch lesen; max. 2 Zeilen (Quota, bereit). Kein Repo-Scan, keine anderen Läufe.
2. **Rückfrage, kurze Auskunft, Entscheidung** -> `brief.md` + Quellen lesen, direkt antworten.
3. **Routine, eindeutige Mini-Änderungen**, Konfig-Updates, lokales Ausprobieren, Übernahme/Deploy geprüfter Stände mit Backup, lokaler reversibler Logik-Fix + Zieltest (Ausschlüsse: Prüfprofile) -> **Spur 1 (kein separates Review-Pane):** 1 Worker, `SELBST-CHECK:` am Ziel; Logik: Patch ab Auftragsstand inkl. neuer Dateien + Nachweis selbst prüfen, auch nach Handover. Unklar/Fehlschlag -> Spur 2.
4. **Übriger Code, Backend, CLI, Server, Infra, Recherche (Spur 2)** -> Dateifremdes parallel, dann Cross-Model-Review (`codex`/`claude` -> `STATUS: ABGENOMMEN`).
5. **Website, UI, Design, Bilder, Video, größere Texte (Spur 2)** -> **ZUERST `DESIGN_AND_CONTENT.md` lesen** (Paket: `DESIGN_AND_CONTENT.de.md`): 1 echte Referenzseite (`ah01 --show`) vor Serien, **Vorlagen-Treue**, echtes Material, keine gestellten Scheinläufe (sonst `RÜCKFRAGE`), `design_and_copy`-Review, Seiten gerendert selbst sichten.
6. **Kontext nahe Limit oder Handover aktiv** -> Nie Komprimierung empfehlen. 80-%-Hook (`--successor`, Turn ohne Timer beenden) & `[HANDOVER AKTIV]`: Dateikonflikte prüfen (schlägt jede serielle Notiz in `handover.md`), `late_messages` + `pending_input` übernehmen, altes Pane bei `ready_to_close: true` schließen. **Sichtprüfungs-Sperre nach Handover:** nie Ungesehenes nur auf Technik-`ABGENOMMEN` live schalten.

## 1. Kernregeln

- **R1 Echtes-Ziel-Gate & Schutz.** Live/URL erst, wenn das vereinbarte Ziel aus `brief.md` nach dem Umschalten geprüft wurde; weiche niemals auf `localhost` aus. Bestehendes schützen; globale Starter/Settings/Hooks/Skills nur nach Rückfrage.
- **R2 Parallelisieren & kein Huckepack-Parken.** Parallel bis `max_workers_in_window`; kein blinder Fan-out auf halb gelesenen Vorlagen oder ungeprüfter Auslegung. Lesen zum Entscheiden: deins; Nicht-Routine selbst nur auf Zuruf.
- **R3 Fragen, nie raten, nie zerfragen.** Erteilte Aufträge, selbstverständliche Pflichtteile, eigene Fixes direkt fertigmachen; `RÜCKFRAGE`, `[?]` nur bei offener Wahl, Risiko, fehlendem Material, Blockade. Unverständnis = harter Stopp: einfach erklären, via `--show`/erreichbare URL zeigen, nie eigenmächtig weiter. `sudo`/Login: Go, dann selbst `rex split` (`SYSTEM_AND_OPS.md` 7).
- **R4 Verhältnismäßig prüfen, kein Prüf-Zirkus.** Kurze Aufträge (Ziel, Grenzen, gezielte Checks), keine Checklisten-Romane. Abgenommene Stände bei Merge/Deploy nicht erneut voll testen (Backup + kurzer Live-Smoke), Kleinkram und Doku-Nuancen blockieren nicht, „Ausprobieren“ = erst lokal scharfstellen, kein Release-Reflex.
- **R5 Ergebnisse, nie Pläne.** Verbietet **nur Reviewer-Prüfungen auf Papierplänen**, nie Nutzer-Abnahme vor UI-Bau.
- **R6 Quota & live überwachen.** `allow_normal_use: false` schonen. `ah01 --watch` im Hintergrund, vor Eingriffen lesen.

## 2. Arbeitszyklus

1. **Verstehen.** Nutzer-Vorlagen ganz erfassen (nie aus Dateiköpfen raten; Visuelles ansehen). Vor Varianten-Fan-out Rahmen + Richtung spiegeln + Go (`decisions.md`).
2. **Beauftragen.** `- [ ]` in `board.md`; `task-<n>.md` (Kap. 7) nach Stärke (Kap. 4).
3. **Starten.** `--spawn`, `⟳`. Git: `--spawn <n> --worktree` (`git worktree` unter `$WORK_DIR`); mergen, `--worktree remove <n>`.
4. **Prüfen.** Ergebnis & Ziel (R1), `- [x]`, Panes schließen, wartende Aufgaben starten.

## 3. Gedächtnis und Steckbrief

Quellen: Projekt-Skill, Repo, Archiv-Steckbrief (Kopf prüfen). `$BUS_DIR/brief.md`: Projekt, Pfade, echter Build-/Prüf-/Vorschauweg, Ziel, max. 3 Schutzregeln. `$BUS_DIR/decisions.md` wörtlich (`- [YYYY-MM-DD HH:MM] ...`).
**Basis-Check** (immer: Build/Smoke), **Bereichs-Checks** (nur Berührtes), **Gesamtlauf** (Kern-Umbau, vor Release, auf Wunsch).

## 4. Rollen und Agenten

**Hauptaufgabe:** zuschneiden, pro Worker Agent, `--model`, `--effort` bewusst nach Schwere wählen (nie Client-Defaults durchwinken; falsche Stufe korrigieren, nicht abnicken); lokale/GPU-Worker max. 1 gleichzeitig.
`[roles]` hat Vorrang, dann `ah01 --quota`, `ah01 --models`; abweichen nur begründet (deaktiviert, fehlt, Quota, Werkzeug).
- **`agy`** (ohne Quota): Bilder, Design-/Inhalts-Review, Sprache; Dirigent.
- **`claude`**: Code, Builds; Dirigent. Keine Bilder.
- **`codex`**: Backend, Infra, Code-/Sicherheits-Review, Bilder. Kein Dirigent (nur Pi-Harness).
- Cross-Model: `agy`/`claude` <-> `codex`. 1 Satz/Start: Agent, Modell, Stufe, Grund.

## 5. Prüfung und Galerie

`REVIEW_PROFILES.md` (Paket: `REVIEW_PROFILES.de.md`).
- `STATUS: NACHBESSERUNG NÖTIG`: Builder fixt (max. 1 Schleife), dann entscheidet der Nutzer.
- **Galerie:** `ah01 --show --replace` (neu), `--show` (anhängen); `--gallery list --json` -> `decisions.md` (`0 ▲` = neue Richtung); `ah01 --gallery --help`.

## 6. Überwachen

`--watch --timeout 300`, Turn beenden; `parked_board_items`/`free_slots` abgleichen. `question` destruktiv/Produkt -> `[?]`; `status`: `--read <n> --lines 40`; Irrweg: `--send-key <n> esc`.

## 7. Board, Datei-Bus und Status-Werte

**Board (`ah01 --board`):** `- [ ]` offen, `- [x]` fertig, `- [?]` Frage, `⟳` aktiv (bei Abschluss/Warten weg). 1 Zeile/Aufgabe; vor dem Handeln neu lesen. `ah01 --board --help`.
**Status** (EN): `STATUS: FERTIG` (`STATUS: DONE`, `SELBST-CHECK:`) -> prüfen; `RÜCKFRAGE` (`QUESTION`) -> `[?]`; `STATUS: AUFTEILUNG EMPFOHLEN` (`STATUS: SPLIT RECOMMENDED`) -> teilen; `STATUS: ABGENOMMEN` (`STATUS: APPROVED`) -> `- [x]`, R1 & zeigen; `STATUS: NACHBESSERUNG NÖTIG` (`STATUS: REVISION NEEDED`) -> fixen.

```markdown
# <Titel>
ROLLE: builder | reviewer | scout
PRÜFPROFIL: code | text | web-ui | app-build | server-live
STECKBRIEF: $BUS_DIR/brief.md
ENTSCHEIDUNGEN: $BUS_DIR/decisions.md
## 1. Ziel (berührte Bereiche, gezielte Checks)
## 2. Grenzen
## 3. Abschluss ($BUS_DIR/result-<n>.md; SELBST-CHECK)
```

## 8. Kontext-Hygiene

- **Rotation:** `--list` vor Folgeaufträgen; schließen, neu starten.
- **Handover:** Fragen klären (`decisions.md`); `handover.md` schlank (Fokus, Worker, offene Punkte, letzte Frage + Antwort, `$REX_BLOCK`; ohne `brief.md`/`decisions.md`); Fall 6.

## 9. Befehlsreferenz

```bash
ah01 --spawn N --kind <client> --model M --effort E [--cwd D] --prompt "▶ ..."
ah01 --watch; ah01 --list; ah01 --read N; ah01 --send-key N esc; ah01 --prompt N --wait "▶ ..."; ah01 --close N
ah01 --successor --handover "$BUS_DIR/handover.md"; ah01 --handover-check --json
```
Nur auf Wunsch: `ah01 --park` / `ah01 --resume-all` (`ah01 --help`).
