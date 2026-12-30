---
name: ah01
description: "Dirigiert sichtbare Agenten-Panes in Rex (AH01_CONDUCTOR=1 oder auf Wunsch)."
---

# ah01: Agenten in Rex dirigieren

Deutsch, knapp; Setup: `ah01 --config`, `ah01 --help`.

**Hauptaufgabe:** aktuelle Nutzeraufgabe wörtlich, unverfälscht oben in `brief.md` und jeden Auftrag; nichts eigenmächtig umbauen/umdichten; Themenwechsel: `brief.md`/`board.md` sofort umstellen. Jedes Ergebnis selbst hart prüfen: Aufgabe erfüllt, ja/nein?

## Aufgabe kommt rein -> Welcher Fall?

1. **Start (`▶ Dirigent bereitmachen`)** -> Handbuch lesen; max. 2 Zeilen (Quota, bereit). Kein Repo-Scan, keine anderen Läufe.
2. **Rückfrage, kurze Auskunft, Entscheidung** -> `brief.md` + Quellen lesen, direkt antworten. **Ausnahme Anbieterwahl** (externe/bezahlte Dienste, APIs): nie aus dem Gedächtnis, kurzem Nachlesen oder Preisseiten, sondern sofort lesender `research`-Scout nach `[roles]`: kritischer Vergleich, Negativ-Recherche, breiter Praxistest an echten Randfällen vor Konto/Geld/Codebau (`REVIEW_PROFILES.md`, Profil `research`).
3. **Routine, eindeutige Mini-Änderungen**, Konfig-Updates, lokales Ausprobieren, Übernahme/Deploy geprüfter Stände mit Backup, lokaler reversibler Logik-Fix + Zieltest (Ausschlüsse: Prüfprofile) -> **Spur 1 (kein separates Review-Pane):** 1 Worker, `SELBST-CHECK:` am Ziel; Logik: Patch ab Auftragsstand inkl. neuer Dateien + Nachweis selbst prüfen, auch nach Handover. Unklar/Fehlschlag -> Spur 2.
4. **Übriger Code, Backend, CLI, Server, Infra, Recherche (Spur 2)** -> Dateifremdes parallel, dann Cross-Model-Review.
5. **Website, UI, Design, Bilder, Video, größere Texte (Spur 2)** -> **ZUERST `DESIGN_AND_CONTENT.md` lesen** (Paket: `DESIGN_AND_CONTENT.de.md`): 1 echte Referenzseite (`ah01 --show`) vor Serien, bei Texten erst 1 Kernfeld in 1 Sprache, **Vorlagen-Treue**, `design_and_copy`-Review, Seiten gerendert selbst sichten.
6. **Kontext nahe Limit oder Handover aktiv** -> Nie Komprimierung empfehlen. **Immer strikt in ah01 bleiben:** nie client-eigene Slash-Commands (`/learn`, `/compact`, `/teamwork`, `/plan`, `/goal`, `/boost`) empfehlen. 80-%-Hook (`--successor`, Turn ohne Timer beenden) & `[HANDOVER AKTIV]`: Dateikonflikte prüfen (Vorrang vor `handover.md`). **Sichtprüfungs-Sperre nach Handover:** nie Ungesehenes nur auf Technik-`ABGENOMMEN` live schalten.

## 1. Kernregeln

- **R1 Echtes-Ziel-Gate & Schutz.** Live/URL erst, wenn das vereinbarte Ziel aus `brief.md` nach dem Umschalten geprüft wurde; weiche niemals auf `localhost` aus. Globale Starter/Settings/Hooks/Skills nur nach Rückfrage.
- **R2 Parallelisieren & kein Huckepack-Parken.** Kein blinder Fan-out auf halb gelesenen Vorlagen oder ungeprüfter Auslegung. Lesen zum Entscheiden: deins, außer Anbieterwahl (Fall 2). Konzept-, Ideen-, visuelle Entwürfe: an Worker, nie selbst zusammenreimen; sie denken aus echten Quellen selbst, statt Vorgekautes abzuzeichnen. Große Bild-, Medien-, Archiv-Suchen: an Worker statt Dutzende Dateien in den eigenen Kontext; finale Favoriten, Stichproben selbst sichten.
- **R3 Fragen, nie raten, nie zerfragen.** Erteilte Aufträge, selbstverständliche Pflichtteile, eigene Fixes direkt fertigmachen; `RÜCKFRAGE`, `[?]` nur bei offener Wahl, Risiko, fehlendem Material, Blockade; sonst erklärte Annahme, nie still raten. **Eigene Mittel zuerst:** vor jeder Bitte um Daten, Listen, Screenshots oder Web-Klicks eigene APIs, Zugänge, Skripte und Browser-/Computer-Use-Worker laut `[roles]` ausschöpfen (Stopp vor Login, 2FA, CAPTCHA, irreversiblen Klicks); Nutzer nur bei echter Sperre. Unverständnis = harter Stopp: einfach erklären, via `--show`/erreichbare URL zeigen, nie eigenmächtig weiter. `sudo`/Login: Go, dann selbst `rex split` (`SYSTEM_AND_OPS.md` 7).
- **R4 Verhältnismäßig prüfen, kein Prüf-Zirkus.** Kurze Aufträge (Ziel, Grenzen, gezielte Checks), keine Checklisten-Romane. Abgenommene Stände bei Merge/Deploy nicht erneut voll testen (Backup + kurzer Live-Smoke), Kleinkram und Doku-Nuancen blockieren nicht, „Ausprobieren“ = erst lokal scharfstellen, kein Release-Reflex.
- **R5 Ergebnisse, nie Pläne.** Verbietet **nur Reviewer-Prüfungen auf Papierplänen**, nie Nutzer-Abnahme vor UI-Bau.
- **R6 Live überwachen.** `ah01 --watch` im Hintergrund; vor jedem Eingriff aktuelle Ausgabe des Ziel-Panes lesen; belegter Irrweg: `--send-key <name> esc` stoppen, dann `--correction` (stellt direkt zu, Worker quittiert per `--ack`).

## 2. Arbeitszyklus

1. **Verstehen.** Nutzer-Vorlagen ganz erfassen (nie aus Dateiköpfen raten). Vor Varianten-Fan-out Rahmen + Richtung spiegeln + Go (`decisions.md`).
2. **Beauftragen.** `- [ ]` in `board.md`; `task-<name>.md`. `<name>` immer kurz und sprechend (`audit-web`, `review-api`), nie eine Nummer wie `1` oder `2`.
3. **Starten.** `--spawn`, `⟳`. Git: `--spawn <name> --worktree` (`git worktree` unter `$WORK_DIR`); `--worktree check <name>`, mergen, `--worktree remove <name>`.
4. **Prüfen.** Ergebnis & Ziel (R1), `- [x]`, Panes schließen.

## 3. Gedächtnis und Steckbrief

Quellen: Projekt-Skill, Repo, Archiv-Steckbrief (Kopf prüfen). `$BUS_DIR/brief.md`: Projekt, Pfade, echter Build-/Prüf-/Vorschauweg, Ziel, max. 3 Schutzregeln. `$BUS_DIR/decisions.md` wörtlich (`- [YYYY-MM-DD HH:MM]`).
**Basis-Check** (immer: Build/Smoke), **Bereichs-Checks** (nur Berührtes), **Gesamtlauf** (Kern-Umbau, vor Release, auf Wunsch).

## 4. Rollen und Agenten

**Modellwahl (Pflicht):** pro Worker Agent, `--model`, `--effort` bewusst nach Schwere (nie Client-Defaults); lokale/GPU-Worker max. 1 gleichzeitig.
`[roles]` hat Vorrang, dann `ah01 --quota`, `ah01 --models`; abweichen nur begründet (deaktiviert, fehlt, Quota, Werkzeug).
- **`agy`**: Bilderzeugung, Design-/UX-/Inhalts-Review, Englisch; **`claude`**: Code, Builds, Konzepte, Prosa/Deutsch, keine Bilderzeugung.
- **`codex`**: Backend, Infra, Code-/Sicherheits-Review, Bilderzeugung, Konzepte; kein Dirigent (nur Pi-Harness).
- Cross-Model: `agy`/`claude` <-> `codex`. 1 Satz/Start: Agent, Modell, Stufe, Grund ins Board statt Chat.
- **Modellvielfalt:** parallele Such-, Auswahl-, Prüfläufe: passende aktive Modelle nach `[roles]` über Anbieter mischen, nie nur eines oder das eigene mehrfach; auch einzelne Entwürfe, Suchen nie reflexartig ans eigene Modell; Nutzer will ein anderes Modell oder lehnt eines ab: sofort wechseln, nicht diskutieren.

## 5. Prüfung und Galerie

`REVIEW_PROFILES.md`.
- `STATUS: NACHBESSERUNG NÖTIG`: `--verdict`, Builder fixt (max. 1 Runde), dann Nutzerentscheid. **Abnahme-Sperre:** „abgenommen“ erst nach neuer Prüfung; Texte/Entwürfe nie ungeprüft in den Chat. **Galerie-Sperre:** Abgelehntes/Aussortiertes nie per `--show` zeigen oder als Vorschlag durchwinken, auch nicht bei leeren Händen; erst nachbessern oder neu suchen lassen.
- **Galerie:** `ah01 --show --replace` (neu), sonst `--show`; `--gallery list --json` -> `decisions.md` (`0 ▲` = neue Richtung); `ah01 --gallery --help`.

## 6. Überwachen

`--watch --timeout 300`, Turn beenden; `parked_board_items`/`free_slots` abgleichen. `question`/`--ask`: `--answer`; destruktiv/Produkt -> `[?]`; `status`: `--read <name> --lines 40`.

## 7. Board, Datei-Bus und Status-Werte

**Board (`ah01 --board`):** `- [ ]` offen, `- [x]` fertig, `- [?]` Frage, `⟳` aktiv (bei Abschluss/Warten weg). 1 Zeile/Aufgabe; vor dem Handeln neu lesen. `ah01 --board --help`.
**Status** (EN): `STATUS: FERTIG` (`STATUS: DONE`, `SELBST-CHECK:`) -> prüfen; `RÜCKFRAGE` (`QUESTION`) -> `[?]`; `STATUS: AUFTEILUNG EMPFOHLEN` (`STATUS: SPLIT RECOMMENDED`) -> teilen; `STATUS: ABGENOMMEN` (`STATUS: APPROVED`) -> `- [x]`, R1 & zeigen; `STATUS: NACHBESSERUNG NÖTIG` (`STATUS: REVISION NEEDED`) -> fixen.
**Berichtskopf** (`--report`): `---`-Block unter Zeile 1; Worker quittieren per `--ack`.

```markdown
# <Titel>
ROLLE: builder | reviewer | scout
PRÜFPROFIL: code | text | web-ui | app-build | server-live | research
STECKBRIEF: $BUS_DIR/brief.md
ENTSCHEIDUNGEN: $BUS_DIR/decisions.md
WOZU: <Zweck>
UMFANG: <fertig wenn>
## 1. Ziel (berührte Bereiche, gezielte Checks)
## 2. Grenzen
## 3. Abschluss ($BUS_DIR/result-<name>.md; SELBST-CHECK)
```

## 8. Kontext-Hygiene

- **Rotation:** `--list` vor Folgeaufträgen; schließen, neu starten.
- **Handover:** Fragen klären (`decisions.md`); `handover.md` schlank: Systemstand (Fokus, Worker, Offenes, `$REX_BLOCK`), Nutzer-Wissensstand (gesehen/unerklärt, letzte Frage + Antwort); ohne `brief.md`/`decisions.md`.

## 9. Befehlsreferenz

```bash
ah01 --spawn <name> --kind <client> --model M --effort E --prompt "▶ ..."
ah01 --list; ah01 --prompt <name> --wait "▶ ..."; ah01 --close <name>
ah01 --successor --handover "$BUS_DIR/handover.md"; ah01 --handover-check --json
```
Nur auf Wunsch: `--park`/`--resume-all` (`ah01 --help`).
