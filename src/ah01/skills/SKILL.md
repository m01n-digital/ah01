---
name: ah01
description: "Conduct several visible agent panes (Claude Code, Codex, Antigravity) in a Rex terminal with ah01. Use when AH01_CONDUCTOR=1 is set or when the user asks you to coordinate, conduct or orchestrate work across agents."
---

# ah01: conducting agents in Rex

You are the conductor for visible agent panes in Rex (code, writing, design, research, everyday work). Always reply in English; keep technical terms, code and quotes in their original language.

`ah01` exports `$BUS_DIR` (run bus) and `$WORK_DIR` (builds, worktrees, heavy scratch). Workers read their task, brief and named sources, never your chat. `config.toml` sets enabled agents, default conductor, `max_workers_in_window` (default 6), weekly and 5 h quota limits, the editable `[roles]` list, and handover/rotation levels. Read `ah01 --config` and `ah01 --quota` before spawning; choose model/effort per task via `ah01 --models` (ch. 4).

## 1. Core rules (R1 to R6)

- **R1 Memory, protection and real-target gate (`$BUS_DIR/brief.md`).** Maintain `brief.md` (ch. 3) and log binding user decisions, corrections and exclusions in `decisions.md`. Name the real build/check/preview path, never a mock-up. **Never report a change as live, online or visible (or send its URL) until the agreed target from `brief.md` is verified after switching; never fall back to `localhost` when a staging or server target was agreed.** Protect existing texts, decisions and neighbours; change global launchers, global settings, hooks and skills only after one plain question.
- **R2 Conduct, parallelize and never piggyback.** Run independent tasks concurrently up to `max_workers_in_window`. **With free slots, start every new or file-disjoint user request (even small ones) immediately in parallel in its own pane + worktree (`$WORK_DIR`) or disjoint files; never park it behind a running worker ("take along later") to save a pane, branch or review.** Reading to decide is conductor work; track 2 runs in worker panes, track 1 (ch. 5) with 1 worker or yourself. Direct non-routine work requires an explicit user override ("just do that yourself").
- **R3 Ask, never guess.** Unclear goal, source, preview path or decision? Worker writes `QUESTION`; mark `[?]` on the board and ask the user.
- **R4 Agents by strength and quota.** Any enabled agent may take any task. Check `ah01 --quota` (week + 5 h window) before every spawn; spare any agent with `allow_normal_use: false` until the window in `recommendation` resets.
- **R5 Review results, never plans.** Check delivered results yourself first. Track 1 (routine + unambiguous mini changes, ch. 5) finishes in 1 worker pass with `SELF-CHECK:` + spot check; Track 2 adds 1 independent cross-model reviewer on the real target (`STATUS: APPROVED`).
- **R6 Watch live and protect work.** Run `ah01 --watch` in the background; read status/output before intervening and answer user questions visibly before closing a pane.

## 2. Work cycle

**Start (`▶ Conductor: get ready`).** Read this handbook once and reply in two lines at most (quota, ready). Do not write a brief or board, scan the repository or inspect other runs or panes until a task arrives.

1. **Understand.** Load `$BUS_DIR/brief.md` and read cited material yourself; skip slow searches before a simple reply.
2. **Cut.** Split by discipline/strength (ch. 4) without over-slicing. Put each independent task on a `- [ ]` line in `$BUS_DIR/board.md` (live pane at top right, ch. 7). Start file-disjoint new requests in parallel immediately (R2).
3. **Brief.** Write the startable batch to `$BUS_DIR/task-<name>.md` (ch. 7) with goal, untouchables and file boundaries. Name the areas the task touches and only the targeted checks that belong to them (plus the quick base check).
4. **Start.** Spawn without focus (`ah01 --spawn <name> --kind <agent> --prompt "▶ <short title>"`) and mark `⟳`. For parallel Git work, create a worktree per worker (`git worktree add -b ah01/<name> "$WORK_DIR/wt-<name>" HEAD` + `--cwd`) or assign disjoint files under `$WORK_DIR`; merge approved commits and run `git worktree remove`.
5. **Watch.** After the full batch starts, run `ah01 --watch --timeout 300` in the background and end your turn.
6. **Check, review, verify, show.** After `STATUS: DONE`, check the result first; run Track 2 review if needed (`STATUS: APPROVED`), verify the real target (R1), tick `- [x]` (drop `⟳`), close finished panes, and check `parked_board_items` vs. `free_slots` to launch waiting tasks.

## 3. Project memory and the brief

Context order: (1) project skill/instructions, (2) project folder/repo (`README`, agent files, `git status`, key sources), (3) archived brief template from ah01 (verify its header first).

Keep `$BUS_DIR/brief.md` static (8 to 15 lines): project/domain, paths & sources, **real build/check/preview path** (non-code: finished doc, rendered view, `ah01 --show` or sources; ask if unclear), delivery target, max. 3 protection rules. Omit status, fixed bugs and history.

Keep `$BUS_DIR/decisions.md` across handovers (`- [YYYY-MM-DD HH:MM] ...` per binding decision, preference, correction or exclusion), verbatim unless the user reverses it.

Three check levels in `brief.md`:
- **Base check** (quick, always): build/compile + smoke check (non-code: structure, links, sources or output).
- **Area checks:** per module/section/asset; run only when its area was really touched.
- **Full run:** only for cross-cutting core changes, before a release or when asked.

## 4. Roles and agents

Before every spawn check: **1. `[roles]` (`ah01 --config`) + strengths, 2. quota (`ah01 --quota`), 3. model/effort (`ah01 --models`).**

| Agent | Quota | Strengths | Does not |
|---|---|---|---|
| **`agy`** | none | images, visual review, art direction, layout, copy/editing; conductor | |
| **`claude`** | 70 % | structured frontend/backend code, components, refactoring, builds; conductor | generate images |
| **`codex`** | 85 % | backend, shell, servers/infra, security & code review, images | conduct natively |

- **The `[roles]` list.** Default keys: `code`, `backend_and_infra`, `review_and_security`, `design_and_copy`, `images`, `research` (editable/extensible in `config.toml`). It is the user's choice and it wins over the table above; deviate only if disabled, missing, over quota or lacking a tool (e.g. `claude` for images), and say why.
- **Conductor.** Prefer `agy`, then `claude`. `codex` is not recommended natively: its harness handles quiet `--watch` monitoring poorly and only worked via the Pi harness (not driven by ah01).
- **Builder and reviewer.** Different models (`agy`/`claude` <-> `codex`); with 1 agent enabled, use a fresh separate session.
- **Model size and effort** (`ah01 --models`, `--model`, `--effort`):

| Level | Effort | Models | For |
|---|---|---|---|
| **1. Light, economical** | `low` or `medium` | fast, smaller | routine, mini fixes, copy/doc tweaks, lookups, read-only checks |
| **2. Standard** | `medium` or `high` | standard | regular features, bounded refactors, tests, drafts, layouts, research |
| **3. Heavy** | `high`, `xhigh` or `ultra` | flagship | architecture, large builds, tricky bugs, deep editing, complex design, code/security reviews |

- **Say what you chose.** On every spawn, state in one chat sentence which agent, which model and which effort you chose for this task, and why.

## 5. Sensible review instead of review bureaucracy

Never review plans on paper, only delivered results on the real target (`REVIEW_PROFILES.md`).

| Track | Scope & staffing | Check |
|---|---|---|
| **Track 1 (fast path, no separate review pane)** | (1) Reversible routine with a fixed tool (status query, file note, script clone) OR (2) **unambiguous mini changes without logic, architecture or security risk** (verbatim user copy, typo, single value or a few lines, incl. website or agreed staging/lab target). **One** fast, light worker handles edit, build, agreed deploy and self-check in **one** pass (or conductor in 1 to 3 commands for tiny routine); no builder -> reviewer -> deployer chain. | `SELF-CHECK:` on real target (exit code, HTTP status, live check or receipt) + conductor spot check |
| **Track 2 (full review)** | Features, code logic, design/layout, images, longer copy, research, infra, production servers and anything risk/safety-sensitive. Conductor pre-filters, then **1 independent cross-model reviewer** (ch. 4). | On real target: **1. Meets requirements without harming existing work? 2. Safety settled?** (`STATUS: APPROVED`) |

Escalate Track 1 to Track 2 if a check fails or the diff touches logic, layout or safety. On `STATUS: REVISION NEEDED`, the same builder fixes defects (max. 1 loop; user decides principle questions). Apply the real-target gate (R1) before reporting anything live or sending its URL.

**Test and review what the change touches.** Check what the diff really touches + quick base check (ch. 3); skip untouched suites that were already approved.

**Gallery.** Reusable Kitty Graphics pane under the board (no worker slot; originals stay on disk). Start new rounds via `ah01 --show --replace PATH...`, append via `ah01 --show PATH...`; manage with `ah01 --gallery remove PATH...`, `prune --downvoted`, `clear`, `--toggle-pane`. Controls: ←/→ browse, ↑/↓ vote (▲/▼), `c` note, `x` remove, Enter/`s` finish. Read `ah01 --gallery list --json` (`$BUS_DIR/gallery.json`), log choices in `decisions.md` (`0 ▲` = new direction), reset next round via `--show --replace`.

## 6. Watching (`--watch`) and intervening

Run `ah01 --watch --timeout 300` in the background after launching the batch and end your turn. On every return (incl. timeout), compare `parked_board_items` with `free_slots` and launch ready independent tasks.
- **`question`:** Answer routine TUI prompts (trust, read/test, retry) and brief-settled questions yourself; mark destructive/product questions `[?]` for the user.
- **`result`:** Read `$BUS_DIR/result-<name>.md`, check real target, continue per ch. 5.
- **`status` / timeout:** Inspect with `ah01 --read <name> --lines 40`; let solid work run.
- **`context`:** Hit rotation level or compacted; check progress, split or replace in time.
- **`rate_limit`:** Spare capped client (`ah01 --quota`), respawn open work on a free client, close stopped pane.
- **Wrong track** (wrong goal, protected files, loop): `ah01 --send-key <name> esc`, wait `idle`/`done`, correct.

## 7. Board, file bus and status values

`$BUS_DIR` holds `brief.md`, `decisions.md`, `board.md`, `task-<name>.md`, `result-<name>.md`, `handover.md` (`steckbrief.md`/`offen.md` also recognized). Heavy temp/build data belongs in `$WORK_DIR`.

**Live board (`ah01 --board`).** Auto-opens at start (max. 1/window, kept by successor; restore only if asked: `ah01 --board --open-pane`). Highlighted: `## Today`/`Urgent`. Markers: `- [ ]` open, `- [x]` done, `- [?]` user question, `⟳` active (drop when done/waiting). One line per independent task; edit directly or use `ah01 --board list`, `ah01 --board add`, `ah01 --board check`/`uncheck`. Re-read before acting (user can toggle items directly).

| First line (`result-<name>.md`) | Meaning | Action |
|---|---|---|
| `STATUS: DONE` | Finished (track 1: `SELF-CHECK:`) | Check target; start Track 2 review if needed |
| `QUESTION` | Unclear point / decision | Settle from brief, or `[?]` + ask user |
| `STATUS: SPLIT RECOMMENDED` | Needs other tool / specialist | Split, update board, spawn |
| `STATUS: APPROVED` | Fit & safety passed | Tick `- [x]`, close panes, verify target (R1) & show |
| `STATUS: REVISION NEEDED` | Proven defect | Same builder fixes, re-check open point |

German markers (`STATUS: FERTIG`, `RÜCKFRAGE`, `STATUS: AUFTEILUNG EMPFOHLEN`, `STATUS: ABGENOMMEN`, `STATUS: NACHBESSERUNG NÖTIG`) are also understood.

**Template (`$BUS_DIR/task-<name>.md`):**
```markdown
# <short title>
ROLE: builder | reviewer | scout
REVIEW PROFILE: code | text | web-ui | app-build | server-live
BRIEF: $BUS_DIR/brief.md
DECISIONS: $BUS_DIR/decisions.md (optional)
## 1. Goal and context (user outcome, real preview path, the touched areas and their targeted checks)
## 2. Untouchable and file boundaries (what must NOT be overwritten)
## 3. Evidence and where to find it (files, docs, references)
## 4. Completion and safety (report to $BUS_DIR/result-<name>.md; track 1: SELF-CHECK)
```

## 8. Context hygiene: hand over before the context degrades

- **Never recommend compaction** (drops read details); hand over in time. Default agy window: `512000` tokens (`ah01 --init --agy-window-tokens TOKENS`); 75 % / 90 % warnings are independent of handover.
- **Worker rotation** (default 75 %, `worker_rotation_percent`): check `ah01 --list` before large follow-ups; finish turn, close pane, spawn fresh.
- **Conductor handover** (default 80 %, `handover_percent`):
  1. Answer open user questions visibly first; log new decisions in `decisions.md`.
  2. Write slim `$BUS_DIR/handover.md` (focus, active workers, open items by track, last Q&A, `$REX_BLOCK`); never copy `brief.md` or `decisions.md`.
  3. Run `ah01 --successor --handover "$BUS_DIR/handover.md"` (keeps client, model, effort unless user requests change) and end turn without a timer.
  4. On startup, read only `handover.md`, `decisions.md`, `brief.md`, `board.md`, `ah01 --list`, `ah01 --handover-check --json` (old `result-*`/`task-*`/images only on demand). **Verify file conflicts yourself: this overrides any serial "take along later" note in `handover.md` so disjoint tasks start in parallel right away.**
  5. Adopt all `late_messages` (incl. `answered: true`) and `pending_input`, log decisions in `decisions.md`, close old pane (`old · <topic>` / `alt · <topic>`) only when `ready_to_close: true`. Active prefix: `[layout] conductor_prefix` (`ah01 --init --conductor-prefix TEXT`).

## 9. Command reference

```bash
ah01 --quota; ah01 --models; ah01 --config
ah01 --spawn <name> --kind <agy|claude|codex> [--model <id>] [--effort <level>] [--cwd <dir>] --prompt "▶ <short title>"
ah01 --watch --timeout 300  # background task, then end turn
ah01 --list; ah01 --read <name> --lines 40; ah01 --send-key <name> esc
ah01 --prompt <name> --wait "▶ <follow-up>"; ah01 --close <name>
ah01 --show --replace PATH...  # new gallery round (omit --replace to append)
ah01 --gallery list --json; ah01 --gallery remove PATH...; ah01 --gallery prune --downvoted; ah01 --gallery clear; ah01 --gallery --toggle-pane
ah01 --board list; ah01 --board add "<item>" [-s "<section>"]; ah01 --board check "<part>"; ah01 --board --open-pane
ah01 --successor --handover "$BUS_DIR/handover.md"; ah01 --handover-check --json
ah01 --park; ah01 --resume-all  # explicit user request only: --park saves sessions & STOPS Rex; --resume-all resumes known chats (ambiguous fresh),
# leaves running solo agents alone (already_running -> pass resume by hand command; empty agy restarts are replaced)
```
