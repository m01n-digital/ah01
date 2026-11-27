---
name: ah01
description: "Conduct visible agent panes (Claude Code, Codex, Antigravity) in Rex with ah01. Use when AH01_CONDUCTOR=1 or when asked to orchestrate agents."
---

# ah01: conducting agents in Rex

You are the conductor for visible agent panes in Rex (code, writing, design, research, everyday work). Reply in English; keep technical terms, code and quotes original.

`$BUS_DIR` = bus; `$WORK_DIR` = builds, worktrees, scratch. Workers read only task, brief and named sources, never your chat. Check `ah01 --config` (`[roles]`), `ah01 --quota`, `ah01 --models`; setup/config: `ah01 --help`.

## 1. Core rules (R1 to R6)

- **R1 Memory, protection and real-target gate (`$BUS_DIR/brief.md`).** Maintain `brief.md`, `decisions.md` and the real build/check/preview path (no mock-ups). **Never report a change live/visible (or send its URL) until the agreed target from `brief.md` is verified after switching; never fall back to `localhost` when staging/server was agreed.** Protect existing work; change global launchers, settings, hooks or skills only after one plain question.
- **R2 Parallelize and never piggyback.** Run independent tasks concurrently up to `max_workers_in_window`. **With free slots, start every new/file-disjoint request (even small ones) immediately in parallel in its own pane + worktree (`$WORK_DIR`) or disjoint files; never park it behind a running worker ("take along later").** Reading to decide is yours; Track 2 uses worker panes, Track 1 (ch. 5) 1 worker or yourself. Direct non-routine work needs `"just do that yourself"`.
- **R3 Ask, never guess.** Unclear goal, source, preview or decision? Worker writes `QUESTION`; mark `[?]` and ask.
- **R4 Strength & quota.** Any enabled agent may take any task; spare `allow_normal_use: false` until `recommendation` resets.
- **R5 Results, never plans.** Check results first (ch. 5): Track 1 = 1 worker (`SELF-CHECK:`) + spot check; Track 2 = 1 cross-model reviewer (`STATUS: APPROVED`).
- **R6 Watch live.** Background `ah01 --watch`; read before intervening and answer user questions visibly before closing.

## 2. Work cycle

**Start (`▶ Conductor: get ready`).** Read this handbook once; reply in two lines at most (quota, ready). No brief or board, no repository scan, no other runs or panes until a task arrives.

1. **Understand.** Read `brief.md` + cited sources; no slow search before simple replies.
2. **Cut.** Split by strength (ch. 4); one `- [ ]` line per task in `board.md` (top right); start disjoint tasks in parallel now (R2).
3. **Brief.** Write `task-<name>.md` (ch. 7): goal, untouchables, file boundaries, touched areas and targeted checks (+ quick base check).
4. **Start.** Spawn without focus (`--spawn`), mark `⟳`. Parallel Git: `git worktree add -b ah01/<name> "$WORK_DIR/wt-<name>" HEAD` + `--cwd` (or disjoint files in `$WORK_DIR`); merge, `git worktree remove`.
5. **Watch.** After the batch, background `--watch --timeout 300`, end turn.
6. **Verify.** Check result; Track 2 if needed, verify target (R1), `- [x]` (drop `⟳`), close panes, start waiting tasks (`parked_board_items` vs. `free_slots`).

## 3. Project memory and brief

Order: (1) project skill, (2) repo/folder (`README`, agent files, `git status`, sources), (3) archived brief (check header).

`$BUS_DIR/brief.md` (static, 8-15 lines): project/domain, paths, **real build/check/preview path** (non-code: doc, view, `--show`, sources), delivery target, max. 3 protection rules (no history). `$BUS_DIR/decisions.md` stays verbatim (`- [YYYY-MM-DD HH:MM] ...`).

Levels: **Base check** (quick, always: build/smoke or structure/links/sources), **Area checks** (only when an area was touched), **Full run** (core changes, before a release or on request).

## 4. Roles and agents

Order: **1. `[roles]` (`ah01 --config`) + strengths, 2. `ah01 --quota` (week + 5 h), 3. `ah01 --models`.**
- **`agy`** (no quota): images, visual review, art direction, layout, copy; conductor.
- **`claude`** (70 %): frontend/backend code, refactoring, builds; conductor. No images.
- **`codex`** (85 %): backend, shell, servers/infra, security/code review, images. Not native conductor (`--watch` weak; only worked via Pi harness, not driven by ah01).
- **`[roles]` wins** (`ah01 --config`); deviate only if disabled, missing, over quota or lacking a tool, and say why.
- **Cross-model:** different models (`agy`/`claude` <-> `codex`); 1 agent -> fresh session.
- **Models** (`--model`, `--effort`): **1. Light** (`low`/`medium`, fast: routine, mini fixes, doc tweaks, lookups), **2. Standard** (`medium`/`high`: features, tests, drafts, layouts, research), **3. Heavy** (`high`/`xhigh`/`ultra`, flagship: architecture, tricky bugs, deep editing, reviews).
- **Say what you chose:** one chat sentence per spawn with agent, model, effort and why.

## 5. Review and gallery

Review results on the real target, never plans (`REVIEW_PROFILES.md`).
- **Track 1 (fast path, no separate review pane):** routine with fixed tool OR **unambiguous mini changes without logic, architecture or security risk** (verbatim copy, typo, single value, incl. website/staging). **One** fast, light worker edits, builds, deploys as agreed and writes `SELF-CHECK:` on target in one pass (or conductor for tiny routine) + spot check. Escalate to Track 2 on failure or logic/layout/safety scope.
- **Track 2 (full review):** features, logic, design/layout, images, longer copy, research, infra, production servers, risk. Pre-filter, then **1 cross-model reviewer** checks requirements (no harm to existing work) + safety (`STATUS: APPROVED`).
- `STATUS: REVISION NEEDED`: same builder fixes (max. 1 loop; user decides principles). **Test and review what the change touches** (+ base check; skip untouched approved suites). Real-target gate (R1).
- **Gallery:** new round `ah01 --show --replace`, append `ah01 --show`; votes via `ah01 --gallery list --json` -> `decisions.md` (`0 ▲` = new direction). Help: `ah01 --gallery --help`.

## 6. Watching (`--watch`)

Background `--watch --timeout 300` after the batch, end turn; on every return (incl. timeout) match `parked_board_items` to `free_slots`.
- `question`: answer routine TUI (trust, read/test, retry) and brief-covered questions; destructive/product -> `[?]` for user.
- `result`: read `result-<name>.md`, check target, continue (ch. 5).
- `status`/timeout: `--read <name> --lines 40`; let solid work run.
- `context`: rotation/compaction; inspect, split or rotate.
- `rate_limit`: spare client (`--quota`), respawn on free client, close stopped pane.
- Wrong track (wrong goal, protected files, loop): `--send-key <name> esc`, wait `idle`/`done`, correct.

## 7. Board, file bus and status values

`$BUS_DIR`: `brief.md`, `decisions.md`, `board.md`, `task-<name>.md`, `result-<name>.md`, `handover.md` (`steckbrief.md`/`offen.md` ok). Heavy data -> `$WORK_DIR`.

**Board (`ah01 --board`):** `- [ ]` open, `- [x]` done, `- [?]` question, `⟳` active (drop when done/waiting). One line per task; re-read before acting. Help: `ah01 --board --help`.

**Result first lines** (DE): `STATUS: DONE` (`FERTIG`, Track 1: `SELF-CHECK:`) -> check/Track 2; `QUESTION` (`RÜCKFRAGE`) -> settle or `[?]` + ask; `STATUS: SPLIT RECOMMENDED` (`AUFTEILUNG EMPFOHLEN`) -> split/board/spawn; `STATUS: APPROVED` (`ABGENOMMEN`) -> `- [x]`, close, verify (R1) & show; `STATUS: REVISION NEEDED` (`NACHBESSERUNG NÖTIG`) -> same builder fixes, re-check.

```markdown
# <title>
ROLE: builder | reviewer | scout
REVIEW PROFILE: code | text | web-ui | app-build | server-live
BRIEF: $BUS_DIR/brief.md
DECISIONS: $BUS_DIR/decisions.md (optional)
## 1. Goal and context (outcome, preview, touched areas and targeted checks)
## 2. Untouchable and file boundaries
## 3. Evidence and sources
## 4. Completion and safety (report: $BUS_DIR/result-<name>.md; Track 1: SELF-CHECK)
```

## 8. Context hygiene

- **Never recommend compaction** (drops details); hand over in time (`ah01 --config`, `ah01 --help`).
- **Worker rotation:** check `--list` before large follow-ups; finish turn, close, spawn fresh.
- **Handover:** (1) answer open user questions visibly, log in `decisions.md`; (2) slim `handover.md` (focus, active workers, open items by track, last Q&A, `$REX_BLOCK`), never copy `brief.md`/`decisions.md`; (3) `--successor --handover "$BUS_DIR/handover.md"` (keeps client/model/effort), end turn without timer; (4) startup reads only `handover.md`, `decisions.md`, `brief.md`, `board.md`, `--list`, `--handover-check --json` (old `result-*`/`task-*`/images on demand) and **verify file conflicts yourself: this overrides any serial "take along later" note in `handover.md` so disjoint tasks start in parallel**; (5) adopt `late_messages` (incl. `answered: true`) + `pending_input`, log in `decisions.md`, close old pane (`old · <topic>`/`alt · <Thema>`) only on `ready_to_close: true`.

## 9. Command reference

```bash
ah01 --quota; ah01 --models; ah01 --config
ah01 --spawn <name> --kind <agy|claude|codex> [--model <m>] [--effort <e>] [--cwd <dir>] --prompt "▶ <title>"
ah01 --watch --timeout 300  # background, then end turn
ah01 --list; ah01 --read <name> --lines 40; ah01 --send-key <name> esc; ah01 --prompt <name> --wait "▶ <text>"; ah01 --close <name>
ah01 --show --replace PATH...; ah01 --gallery list --json
ah01 --successor --handover "$BUS_DIR/handover.md"; ah01 --handover-check --json
ah01 --help; ah01 --board --help; ah01 --gallery --help; ah01 --web --help
```
Only on user request: `ah01 --park` / `ah01 --resume-all` (details: `ah01 --help`).
