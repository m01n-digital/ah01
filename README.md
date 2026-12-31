# ah01 (pronounced "ahoy")

**ah01 turns a Rex window into a visible multi-agent team: Claude Code, Codex, and Antigravity working side by side over a plain file bus for software, writing, design, research, and everyday projects.**

**[Website & live walkthrough: ah01.m01n.com](https://ah01.m01n.com)**

Hidden subagents run inside a black box, and manual copy-paste between terminal tabs breaks down as soon as a project gets real. **ah01** gives one agent the conductor's seat inside Rex (the terminal workspace by Superlogical) while specialists work in visible panes beside it, backed by a plain Markdown file bus, a live checklist board, an inline gallery, independent cross-model review, plus optional Obsidian-compatible shared memory and a mobile PWA.

`Rex-native (public CLI only)` · `Claude Code + Codex + Antigravity` · `Python 3.10+` · `Zero dependencies` · `MIT` · `EN / DE`

[At a glance](#at-a-glance) · [What you can run](#what-you-can-run-with-it) · [How a run feels](#how-a-run-feels) · [Solo mode](#solo-mode) · [Install by prompt](#install-by-prompt-recommended) · [Update](#updating) · [The live board](#the-live-board) · [Shared memory](#shared-memory-optional) · [Mobile web interface](#mobile-web-interface) · [Configuration](#configuration) · [Commands](#commands) · [What ah01 reads](#what-ah01-reads)

https://github.com/user-attachments/assets/878ab578-d634-48d1-a42e-250520c1bf39

*29-second walkthrough of ah01 in Rex: live board, parallel Claude and Codex workers, inline Kitty Graphics gallery with voting, cross-model approval, and the mobile PWA (live conductor chat plus gallery).*

## At a glance

| Capability | What you get |
|---|---|
| **Visible multi-agent panes** | Claude Code, Codex, and Antigravity run side by side in native Rex panes, never inside a black box. Add `pi` as an [optional fourth worker](#optional-pi-worker-local-or-own-models) for local or own models. |
| **Plain Markdown file bus** | Every run is a folder of readable files (`brief.md`, `decisions.md`, `board.md`, `task-*.md`, `result-*.md`, `handover.md`), browsable by project name in `projects/` on macOS and Linux, directly in `runs/` on Windows. |
| **Built-in live checklist board** | Opens at the top right, follows active work (`⟳`), shows live worker progress (activity, elapsed time, context `%`, real step bars) and the run's uptime and active time in its header, highlights questions (`[?]`), and ticks off by key or mouse. |
| **Solo mode (`ah01 --solo`)** | One visible agent works alone on the full ah01 infrastructure (board, gallery, optional wiki, context handover), with full Codex support. Ask for a team at any time and the agent switches with `ah01 --successor --team`. |
| **Stack tasks & walk away** | Drop new ideas into the conductor chat mid-run; independent tasks run in parallel and dependent ones queue on the board. |
| **Inline Kitty Graphics gallery** | Browse UI screenshots, layouts, and generated images right in Rex (`ah01 --show`) with arrow keys, voting, and notes. |
| **Shared memory vault (`ah01 --memory`)** | Optional Obsidian-compatible Markdown folder with `[[wikilinks]]` and ranked search with up to two link hops across Claude, Codex, and Antigravity; works standalone without Rex, no vector DB. |
| **Mobile-first PWA** | Chat with running conductors, attach photos or screenshots, review galleries, and launch runs from your phone (`ah01 --web`, loopback + Tailscale Serve). |
| **Cross-model review on real targets** | Another model family checks real code, builds, UI, or copy before sign-off, never paper plans or mock-ups. |
| **Handover, `--resume-all` & existing plans** | Clean context handover at 80 %, restart recovery (`--park`/`--resume-all`), and zero API keys: runs on your existing agent subscriptions. |

```text
Rex window
+-------------------------------+-----------------------+
| conductor (agy or claude)     | board (board.md)      |
| 65% width                     | [ ] open   [?] ask    |
|                               +-----------------------+
| brief.md, decisions.md,       | worker: builder       |
| task-*.md, --watch,           | (claude)              |
| cross-model review, handover  +-----------------------+
|                               | worker: reviewer      |
|                               | (codex)               |
+-------------------------------+-----------------------+
       |              file bus: $BUS_DIR               |
       +-- brief.md  decisions.md  board.md  task-*.md
           result-*.md  handover.md  gallery.json
```

## Built for real work, not black-box prompting

ah01 does not promise that you can stop looking. It brings the discipline of a real team to multi-agent work, whether you are building software or working on writing, design, visual media, research, or multi-step everyday projects:

- **Visible panes, zero black box.** Every worker runs in its own Rex block with its native CLI (`claude`, `codex`, `agy`, and optionally `pi` as a worker for local or own models). You watch every tool call in real time, scroll any pane, or type straight into it whenever you want.
- **Structured briefings over a plain file bus.** A run is a directory of plain Markdown files (`brief.md`, `decisions.md`, `board.md`, `task-*.md`, `result-*.md`, `handover.md`). The brief describes the project in 8 to 15 lines and changes only when the project facts change. Binding user decisions, preferences, corrections and exclusions go straight into `decisions.md` as `- [YYYY-MM-DD HH:MM] ...`. Entries carry across handovers verbatim until the user explicitly changes them. Every task states the goal, the real build, check, or preview path, file boundaries, and what must not be touched. `--name` (or, for a start at home or in a folder of several projects, the name of your Rex tab) names the run. On macOS and Linux, `~/.local/state/ah01/projects/` keeps readable links to the stable folders in `runs/` up to date on its own. On Windows there are no such links: open the run folders directly in `runs/`.
- **A local event journal.** Alongside the Markdown files, `events.jsonl` records task assignments, questions, answers, reports and review decisions. Use `ah01 --events --open` to see which questions and acknowledgements still need attention.
- **A live board instead of a hidden plan.** The run's checklist is a plain Markdown file that opens automatically in the top-right pane, follows the active item (`⟳`), shows a live read-only progress line under each running worker and how long the run has been up and active, highlights open questions for you (`[?]`), and lets you tick items off with keys or the mouse. See [The live board](#the-live-board).
- **Stack tasks mid-run and walk away.** Because workers run in their own panes and `ah01 --watch` waits in the background, your conductor chat stays open at all times (at your desk or on your phone via `ah01 --web`). Whenever another idea comes up mid-run, just drop it in: independent work starts in parallel as soon as a slot is free, dependent items stack cleanly on the live board (`board.md`), and the conductor keeps working through the queue on its own even after you walk away, including across 80 % handovers.
- **Optional shared memory across tabs, agents, and solo sessions.** Use a linked Markdown wiki to keep projects, knowledge, concepts and ideas available across runs. See [Shared memory](#shared-memory-optional).
- **A calm mobile web app instead of phone terminal scrolling.** `ah01 --web` serves a mobile-first PWA for Android, iOS, and desktop browsers: every running conductor shows up as a clean messenger thread instead of raw terminal noise, picks up your active Rex theme on macOS, keeps the conversation continuous across handovers, includes a swipeable fullscreen gallery for voting and notes, and launches new conductors in one tap. See [Mobile web interface](#mobile-web-interface).
- **Independent cross-model review on the real target (and early sign-off for big UI changes).** Reviewers never review paper plans, only real deliverables, while new navigation, layouts, or multi-page series still get user sign-off on a brief concept or one real reference page via `ah01 --show` before mass-building. Reviewers also check the whole picture and the basic facts against the real product, not just against the builder's task. What one model builds, another model family inspects on the actual target: `codex` for code, technical checks, and security, and a design- and copy-strong reviewer (`agy`, `claude`, or `codex` via `[roles]` `design_and_copy`, mixed across vendors instead of always the same one) for visual craft, UX, navigation, images, and editorial quality. Mock-ups do not count as a delivery.
- **Context handover instead of lossy compaction.** Hooks track context usage across all three clients. At a configurable threshold (default 80 %), the conductor writes `handover.md` and boots a fresh successor in the same run before compaction erases details you already verified.
- **Editable `[roles]` and transparent model sizing.** `config.toml` ships with a practical `[roles]` map that belongs to you: edit, remove, or add any discipline you want. Model size and effort are not hard-wired; the conductor picks per task from 3 clear tiers via `ah01 --models` and states its reasoning in chat before spawning.
- **Survives a Rex restart.** After an unexpected update or restart, run `ah01 --resume-all`. It uses the blocks Rex restored and ah01’s run records to restart conductors, workers, boards and galleries. A free client running outside ah01 needs a matching hook record from the last 24 hours. Live recovery leaves ordinary shells and occupied blocks alone. For a planned shutdown, `ah01 --park` saves the layout and identified conversations before stopping Rex. A current park manifest can also rebuild missing sessions, windows and blocks. If an agent is already running in a block without confirming its parked conversation, `--resume-all` leaves it alone, reports `already_running`, and prints the command to resume that conversation by hand (only a provably empty `agy` restart is replaced automatically).

## What you can run with it

The same visible panes, file bus, live checklist, and cross-model review work in any directory, with or without a Git repository:

- **Software & agentic engineering:** Features, refactoring, debugging, servers, and infrastructure with real build and test paths plus independent cross-model code and security reviews.
- **Writing, editing & editorial work:** Draft long-form articles, books, documentation, proposals, or translations in one pane while a different model edits word for word for tone, structure, and factual accuracy.
- **Design, layout & visual media:** Art direction, web and UI concepts, logos, and illustrations (Antigravity and Codex image generation), inspected and browsed with the arrow keys in the built-in Kitty Graphics gallery (`ah01 --show`).
- **Research & analysis:** Parallel scouts reading primary sources, weighing options, or verifying claims against real files before anything is compiled into a decision brief.
- **Everyday projects & knowledge work:** Larger personal or operational projects, talk preparation, document sorting, and structured planning backed by the live checklist (`ah01 --board`, also standalone) and clean context handovers across long sessions.

## How a run feels

What actually happens in the 60 seconds after you type `ah01` in a Rex terminal:

1. **Context and plan in plain sight.** The conductor (`agy` or `claude`) launches on the left (65 % width), captures the project facts, real build, check, or preview path, and protection rules in `$BUS_DIR/brief.md`, reads your `[roles]` (`ah01 --config`) and your weekly and 5-hour headroom (`ah01 --quota`), and writes the work packages to `$BUS_DIR/board.md`. The live board opens at the top right without stealing focus. If the job builds on your existing templates or asks for a design or concept interpretation, the conductor reads those templates in full (never only the file heads) and mirrors frame and direction back to you in a few lines for a go before several workers start in parallel.
2. **Briefing and transparent model choice.** For each package, the conductor writes `$BUS_DIR/task-<name>.md` with explicit boundaries, picks the specialist from your `[roles]` and quota, chooses model size and effort across 3 tiers via `ah01 --models`, and tells you in one sentence before spawning:
   > *Starting `claude` with its standard model at `medium` for the importer refactor, and `codex` with its flagship model at `high` afterwards for the cross-model security review.*

   The same flow works across disciplines: for example, building a new web page or layout with `claude`, running technical and security checks with `codex`, having `agy` (`design_and_copy`) review visual craft, UX, images, and copy, and inspecting rendered samples in `ah01 --show` before anything goes live.
3. **Uninterrupted worker panes, non-blocking watch.** The conductor starts independent tasks in parallel, each in its own pane below the board without taking focus. Workers sharing a Git repo get their own isolated `git worktree` under `$WORK_DIR` with `ah01 --spawn NAME --worktree`: a fresh branch `ah01/NAME`, no manual `git worktree add`, and `ah01 --worktree remove NAME` cleans up only once the work is merged. Once the batch has started, the conductor runs `ah01 --watch` in the background and ends its turn so your chat stays responsive. Each event or timeout reports free worker slots and parked board items, so the conductor can start the next independent tasks.
4. **Target verification, then cross-model sign-off.** When the worker writes `STATUS: DONE` in `result-<name>.md`, the conductor inspects the real output first. For real deliveries, an independent reviewer from another model family checks fit and safety against the real target (`STATUS: APPROVED`). For web UI, design, images, and editorial copy, technical checks alone are not enough: a design- and copy-strong reviewer judges UX, visuals, and content critically, and the conductor inspects real rendered samples (never shipping unseen visual work after a handover on a tech-only approval) before ticking off the board, closing finished panes, and showing you the result.
5. **Clean baton pass before context degrades.** At 80 % context by default, the conductor answers open questions, writes a short `handover.md` and starts its successor in the same run (`ah01 --successor`). The successor reads the handover, `decisions.md` if present, the brief and the board, then checks `ah01 --list` and `ah01 --handover-check --json`. It takes over all late messages (even answered ones) and pending input, recording new instructions in `decisions.md`, and at `ready_to_close: true` closes the old pane in the same turn with `ah01 --close <old_block_id>`. If the old pane is still working, `ah01 --watch` wakes the successor with a `handover_ready_to_close` event. The successor runs `ah01 --handover-check --json` again before closing it. A pane the user already closed by hand is reported as `already_closed`; late messages sent to it after the handover are never dropped: `ah01 --watch` wakes the successor once with a `handover_late_messages` event, and `ah01 --handover-check --json` delivers them before the record is cleared. The successor first checks open tasks and results against the real product and system facts instead of passing on the predecessor's premises unseen. Historical tasks, results and images are read only as needed.

## Install by prompt (recommended)

Paste this into Claude Code, Codex or Antigravity, inside a Rex terminal. Edit the wish list first. The agent installs, configures and verifies everything with non-interactive commands.

```text
Install and configure ah01 (pronounced "ahoy") on this machine. It coordinates multiple agents in the Rex terminal.

Source: https://github.com/m01n-digital/ah01   (clone it to ~/src/ah01 unless it is already there)

My wishes (use the default where I wrote "default"):
- Agents to enable: default            (default: every one of claude, codex, agy that is installed)
- Conductor: default                   (default: auto = agy, else claude. Do not pick codex unless I say so.)
- Weekly quota limits: default         (default: claude 70, codex 85, agy none)
- 5-hour session limits: default       (default: claude 90, codex 90, agy none)
- Handover threshold: default          (default: 80 percent context)
- Worker rotation threshold: default   (default: 75 percent context)
- agy context window: default          (default: 512000 tokens)
- Language: en                         (en or de)
- Autonomous permissions (YOLO mode): ask  (strongly recommended: without it, parallel workers stall on approval prompts; ask = ask me before changing client settings, yes = set it with a backup, no = skip)
- Mobile web app (PWA): optional       (ask me after setup; can set up ah01 --web, Tailscale Serve, and a background service)
- Shared memory vault: optional        (ask me after setup; can create an Obsidian-compatible Markdown vault with ah01 --memory init)
- Pi worker for local models: no       (optional 4th agent, only a worker, off by default; yes = add pi to the agents)

Steps:
1. Check the prerequisites and tell me what is missing: `rex` on PATH, Python 3.10 or newer,
   `git` (only needed for isolated worker worktrees, `ah01 --spawn NAME --worktree`),
   and which of the CLIs `claude`, `codex`, `agy` are installed (and `pi`, only if I asked for the Pi worker). If I left the conductor on
   "default" and neither `agy` nor `claude` is installed and enabled (only `codex` is), the
   automatic choice would fall on codex: stop and ask me first, and tell me that agy or claude
   is the recommended conductor. Pass `--conductor codex` in step 4 only after I agreed. If I
   do not agree, do not configure anything.
2. Install from the checkout with `./install.sh`, on native Windows with `.\install.ps1` in
   PowerShell. Both use uv, pipx or a private venv. If Windows does not allow scripts, run
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1`.
3. If the installer stops with exit code 1 because a command named `ah01` already exists, stop and
   ask me. Do not judge that command by what it prints, and never pass `--force` on your own
   (`-Force` for `install.ps1`). Use it only after I agreed.
4. Configure in one call on a single line, with my wishes as flags. Keep the quotes around the
   agent list, PowerShell would split it at the comma. For example:
   ah01 --init --lang en --agents "claude,codex" --conductor claude --quota-limit claude=75 --quota-limit codex=85 --session-limit claude=85 --handover-threshold 80 --worker-rotation 75 --agy-window-tokens 512000 --install-skill --install-hooks
   Leave out every flag where I wrote "default". If the call ends with exit code 1, a skill or hook
   target was not installed: tell me which one (add `--json` and read "failed") and do not go on.
   Only if I asked for the Pi worker: name every agent in `--agents` and add pi, for example
   `--agents "agy,claude,codex,pi"`. Pi only works as a worker, never as conductor, and gets no skill
   and no hook. `ah01 --init` has no flags for the optional `[pi]` table: show me the example from
   the README (default_model, default_effort, offline, max_parallel, extra_args) and add it to the config file only
   after I agree. Never open or change anything in Pi's own folder, and never read its auth.json.
5. If step 4 reports that Claude Code already has a status line of its own (a note in its output,
   with `--json` under "hooks" -> "claude" -> "notes"), ah01 has left it alone and cannot measure
   the context of Claude sessions: the context warnings and the handover at the threshold would be
   missing without any notice. Ask me whether ah01 may wrap my status line. Only if I agree, run
   ah01 --install-hooks --target claude --wrap-statusline
   It keeps my status line and runs it through `ah01 --statusline --pass-to`.
6. Run `ah01 --doctor --json` and fix what it reports as failed. Report warnings to me. If
   "warnings" names `codex_hooks_feature`, the Codex hook is registered but Codex does not run
   it, because `hooks = true` is missing under `[features]` in `~/.codex/config.toml`: Codex
   sessions then get no context warnings and no handover instruction, and their role card only
   arrives with the first prompt. Explain that to me and ask before you touch that file. Only
   if I agree, set `hooks = true` under `[features]` there, leave everything else in the file as
   it is, and run the doctor again.
7. Autonomous permissions (YOLO mode). Skip this step if my wish "Autonomous permissions (YOLO
   mode)" says "no", or if "warnings" in step 6 names none of `permissions_claude`,
   `permissions_codex` and `permissions_agy`. Otherwise tell me openly what is at stake. Without
   this mode, parallel workers and the conductor stop at approval prompts for shell commands and
   file changes until I confirm each one. With it, the client runs commands and changes files
   without asking me, in all its sessions, not only under ah01. Then show me the exact change for
   each client that is named, and only for those. The doctor reports the path of each file under
   "permissions" -> client -> "file". On Windows, `~` is `%USERPROFILE%`.
   a) Claude Code, `~/.claude/settings.json`:
      "permissions": {
        "defaultMode": "bypassPermissions",
        "deny": ["Bash(rex server stop*)", "Bash(rex server restart*)", "Bash(ah01 --park*)"]
      },
      "skipDangerousModePermissionPrompt": true
      `Bash(...)` rules only cover the Bash tool. On native Windows, Claude Code can also use
      PowerShell, so add these entries to the same "deny" list there:
      "PowerShell(rex server stop*)", "PowerShell(rex server restart*)", "PowerShell(ah01 --park*)"
   b) Codex, `~/.codex/config.toml`, at the top of the file before the first `[section]`. If one of
      the keys is already there, change its value instead of adding the key a second time:
      approval_policy = "never"
      sandbox_mode = "danger-full-access"
   c) Antigravity, `~/.gemini/antigravity-cli/settings.json`:
      "toolPermission": "always-proceed",
      "permissions": {
        "deny": ["command(rex server stop)", "command(rex server restart)", "command(ah01 --park)"]
      }
   The deny entries are guards against commands that would end the Rex server and with it every
   running session. They catch accidents and are no sandbox. The two Codex settings contain no
   such guard: tell me that too.
   If my wish says "ask", change nothing until I clearly say yes. I may agree for single clients
   only. If it says "yes", go ahead once you have shown me the changes.
   If a file does not exist yet, create it with only the settings above. Otherwise copy it to
   `<file>.bak-ah01-yolo` before you change it, readable by me only, and never overwrite a copy
   that is already there: use the next free name instead, `<file>.bak-ah01-yolo.1` and so on.
   Keep all existing settings, hooks and permission entries and only add or change what is listed
   above. If a file cannot be parsed, leave it alone and tell me. Then run `ah01 --doctor --json` again and tell me if one of the three warnings is
   still there.
8. Tell me exactly which files you created or changed (config, skills, hook entries in the agents'
   config files, Codex's config.toml if I agreed to that), which client configs you changed for
   autonomous permissions, which of them are new and where the backups are, and that Codex will
   ask once to trust the new hook. If you switched Claude Code to autonomous permissions, also tell me that it may ask
   once at its next start "Make auto mode your default permission mode?", and that "No, keep
   bypass permissions" keeps the mode I agreed to.
9. Mobile web app (PWA). Skip this step if my wish "Mobile web app (PWA)" says "no". If it says
   "yes" or "optional", ask me after step 8 whether you should now also set up the mobile web app
   (`ah01 --web`). Do nothing of the following without my clear yes. If I say no, continue with step 10. If I
   say yes, go through it one part at a time and wait for me whenever I have to do something myself:
   a) Run `tailscale status`. If `tailscale` is not installed, or I am not signed in, guide me step
      by step through installing it and signing in, on this computer and on my phone, with the same
      account on both. Do not go on until `tailscale status` shows this machine online.
   b) Start `ah01 --web` only on 127.0.0.1:8787 (the default). It has no login of its own: never
      pass `--host 0.0.0.0` and never open a router port. First ask me whether it should simply
      run in its own Rex tab or as a background service (a launchd LaunchAgent on macOS, a
      `systemd --user` unit on Linux). For a service, show me the file and its path first and
      create it only after I agree.
   c) Before `tailscale serve --bg 8787`, ask me, and tell me that every device my tailnet ACLs
      allow can then read chats, send messages and images, and start conductors. Tell me how to stop
      sharing again: `tailscale serve --https=443 --set-path=/ off`. If Tailscale asks on the
      first run to enable MagicDNS or HTTPS certificates, it prints a link to the Tailscale admin
      console: pass that link on to me, wait until I say it is enabled, then run the command again.
   d) Finish by telling me the exact address `https://<machine>.<tailnet>.ts.net/` with the
      `https://` typed out, and the phone steps: on Android in Chrome, menu -> Install app (or Add
      to Home screen); on iOS in Safari, Share -> Add to Home Screen. Also tell me to switch off
      battery optimisation for the Tailscale app on my phone, so the connection does not fall
      asleep overnight.
10. Shared memory vault (optional). Skip this step if my wish "Shared memory vault" says "no". If
   it says "yes" or "optional", ask me after step 9 whether you should set up a shared Markdown
   memory vault (`ah01 --memory`) for all agents (works with Obsidian and outside Rex, no vector
   database). Do nothing without my clear yes. If I say no, stop here. If I say yes:
   a) Ask me for the target folder (suggest `~/Documents/ah01-Vault`) and whether to initialise a
      local Git repository in it (`--git`). Never touch any existing Obsidian vault of mine unless
      I explicitly name that path.
   b) For a new or empty folder, run `ah01 --memory init <path> --set-config` (add `--git` if
      agreed). Verify with `ah01 --memory status` and `ah01 --config`. Show me the wiki index
      and schema. Explain that `ah01 --no-memory` disables the wiki for a run.
   c) For a v0.2 vault, run only `ah01 --memory migrate --plan --vault <path>` first. Review
      the plan with me and agree on separate stage and backup paths before using
      `migrate --stage <target> --backup <backup> --vault <path>`. Show me the migration prompt
      and lint results. Before switching, run `ah01 --memory migrate --diff --backup <backup>
      --vault <path>` to check the source against the backup. Review any changes with me and
      reconcile them in the staged wiki. Stop on errors. Switch only after I approve the compiled wiki.

Do not start a conductor and do not run `ah01 --park`. Ask me before anything that is not on this list.
```

The same prompt with full explanations is in [docs/INSTALL_PROMPT.md](docs/INSTALL_PROMPT.md).

### What setup touches (and how cleanly it comes off)

Full setup (`--install-skill --install-hooks`, plus Claude's status line measurement) is the standard, complete installation: ah01 relies on role cards, context warnings, handover triggers, and the live board working together. Every change is isolated, backed up, and cleanly reversible:

| Step | Files touched | Safety & rollback |
|---|---|---|
| `./install.sh` | `ah01` command via `uv tool`, `pipx`, or `~/.local/share/ah01-venv` + link in `~/.local/bin` | Refuses to overwrite any foreign or modified `ah01` binary unless you explicitly pass `--force`. |
| `ah01 --init` | `~/.config/ah01/config.toml` (or `$XDG_CONFIG_HOME` / `$AH01_CONFIG`) | Non-interactive; preserves unpassed values and backs up changes to `config.toml.bak`, byte for byte. On macOS and Linux, the rewritten file keeps the config's permission bits and the backup is readable by you only (at most `0600`): a private config stays private under any umask. On Windows, the access rights (ACLs) of your user profile or the target folder apply instead. |
| `--install-skill` | `SKILL.md`, `DESIGN_AND_CONTENT.md`, `REVIEW_PROFILES.md`, and `SYSTEM_AND_OPS.md` in `~/.claude/skills/ah01/`, `~/.codex/skills/ah01/`, `~/.gemini/config/skills/ah01/`, plus a receipt of those folders in `~/.local/state/ah01/installed-skills.json` (mode `0600` on macOS and Linux) | Skips symlinked skill directories unless `--force`. A file that is already there is kept byte for byte as `<name>.bak`, whatever its encoding, and is never replaced if it cannot be read or backed up. A `<name>.bak` of your own is never overwritten: further local copies land atomically as `<name>.bak.1`, `<name>.bak.2`, and so on. `ah01 --uninstall-skill` looks only at the folders in the receipt and deletes only byte-identical packaged copies, never your own files, and leaves every `.bak` and `.bak.N` copy in place. |
| `--install-hooks` | One hook entry each in `~/.claude/settings.json`, `~/.codex/hooks.json`, `~/.gemini/config/hooks.json` (+ Claude status line) | First edit saves `<file>.bak-ah01` (mode `0600` on macOS and Linux; on Windows the ACLs of the folder apply). Other hooks are never touched. Existing Claude status lines are left alone unless you approve `--wrap-statusline`. `ah01 --uninstall-hooks` removes only ah01's own command. |

**Autonomous permissions (YOLO mode).** Parallel workers only run without interruption if their client does not stop at approval prompts. `ah01 --doctor` checks this for Claude Code, Codex and Antigravity and warns if it is not set up, but no ah01 command ever changes it. The install prompt shows you the settings, asks for your consent, keeps a backup of existing files (`<file>.bak-ah01-yolo`) and, for Claude Code and Antigravity, adds guards against `rex server stop`, `rex server restart` and `ah01 --park` (for Claude Code on native Windows in Bash and PowerShell). In this mode a client runs commands and changes files without asking, in all its sessions. [How to undo it](docs/INSTALL_PROMPT.md#removing-it-again).

To remove everything cleanly later, run the three tested commands in [Removing it again](docs/INSTALL_PROMPT.md#removing-it-again): `ah01 --uninstall-hooks`, `ah01 --uninstall-skill`, then the uninstall of the package.

## Quickstart (manual)

```bash
git clone https://github.com/m01n-digital/ah01
cd ah01
./install.sh                 # on native Windows, in PowerShell: .\install.ps1
                             # or: uv tool install .   or: pipx install .   or: pip install -e .
                             # stops if another program called ah01 exists, or if the launcher of an
                             # earlier installation was changed (--force installs anyway)
ah01 --init --install-skill --install-hooks
ah01 --doctor
```

Then, in a Rex terminal inside your project directory:

```bash
ah01                         # start the conductor (agy or claude, see config)
ah01 --claude "Plan the release and split it into worker tasks"
ah01 --name "Shop relaunch"  # name the run, so it is easy to find (projects/, on Windows runs/)
ah01 --solo --codex "Fix the failing test"   # one agent alone, see Solo mode
```

From here the conductor runs the workflow using the commands below. You can invoke any of them directly as well.

### Updating

**On Windows, first finish your running ah01 work and close every running ah01**, including the board, the gallery and the web app (`ah01 --web`). Windows cannot replace a program that is in use, so `.\install.ps1` stops otherwise. Rex itself can stay open. Run the steps in a plain PowerShell, not from an agent that ah01 started.

In your existing ah01 clone, run these steps in order. Stop if a command fails.

```bash
git pull --ff-only
./install.sh                 # on native Windows, in PowerShell: .\install.ps1
ah01 --version
ah01 --install-skill
ah01 --doctor
```

**If `git pull --ff-only` stops because it cannot fast-forward,** your clone probably predates a cleanup of the repository history. Keep that clone with all your local changes. Do not reset it or force a merge. Make a fresh clone next to it instead:

```bash
cd ..
git clone https://github.com/m01n-digital/ah01.git ah01-fresh
cd ah01-fresh
```

Then continue with your usual installer step and the commands after it, without the pull. On Windows, every running ah01 must be closed here as well. Use the fresh clone for later updates.

For v0.5.2, check that the version reads `0.5.2`. The skill step refreshes the agent handbooks separately from the program. If you use the web app, start `ah01 --web` again after the update (on macOS and Linux, restart it if it is still running) and reload the page.

Native Windows 11 support is an [early preview](#requirements). `ah01 --doctor` also warns if Claude Code, Codex or Antigravity still stops at approval prompts, which would stall parallel workers. See **Autonomous permissions** under [What setup touches](#what-setup-touches-and-how-cleanly-it-comes-off) before you change those settings.

Installed manually? Replace only the installer step with the command for your original installer (`uv tool install --force .`, `pipx install --force .` or `pip install --upgrade .`).

## Solo mode

Run `ah01 --solo` to work with one visible agent. Pick a client with `--agy`, `--claude` or `--codex`; Codex is fully supported in Solo. You can also set the model and reasoning effort, for example `ah01 --solo --claude --model opus --effort high "Fix the failing test"`. The agent does the work and verifies it directly. It can use its client's native subagents internally without opening extra agent windows. Plain `ah01` still starts a team.

Solo shares the live board, gallery, optional wiki and context monitoring. At 80% context by default, the agent writes a short handover and runs `ah01 --successor`. A fresh Solo agent takes over in a focused pane, checks for late messages and pending input, then closes the old pane once the previous turn has ended and the handover is clear.

To switch to a team, ask the Solo agent explicitly. It records your request in `decisions.md` and runs `ah01 --successor --team` in the same project, keeping the decisions, open tasks and working files. From Codex Solo, ah01 prefers your configured team conductor if it is an enabled, installed agy or claude, then tries agy and claude in that order. It keeps Codex if neither is available or you specify `--codex`. A client change drops the previous model and effort settings.

## Requirements

- Rex (the terminal workspace by Superlogical) with `rex` on `PATH`. ah01 runs inside a Rex terminal.
- Python 3.10 or newer. Zero third-party packages.
- At least one of the agent CLIs `claude`, `codex`, `agy` (two or more for cross-model review).
- macOS, native Windows 11 with the Rex preview for Windows, or Linux as a Rex server host (without a native Rex desktop app).
  - **Windows 11 support is an early preview.** So far it has only been tested sporadically. Full testing under day-to-day working conditions is planned for 2027.
- Optional: `git`, only for isolated worker worktrees (`--spawn NAME --worktree`).
- Optional: `pi` (the Pi coding agent) as an extra worker for local or own models, off until you enable it. See [Optional Pi worker](#optional-pi-worker-local-or-own-models).

## Who this is for (subscription note)

ah01 is built for anyone working inside Rex with the three major CLI agents: `claude` (Claude Code), `codex` (Codex), and `agy` (Antigravity), and through the [optional Pi worker](#optional-pi-worker-local-or-own-models) you can add local or own models as well. You do not need a software repository to benefit from it: writers, editors, designers, researchers, founders, and everyday Rex users get the same visible team, live board, terminal gallery, and independent review as software engineers. What it needs is **two or more paid plans**, so that one model produces and another one reviews. How large those plans have to be depends on how hard you drive them:

- **Regular paid plans are a good start.** Two or three Pro or Plus tiers (for example Claude Pro, ChatGPT Plus, Google AI Pro) are enough to get to know ah01 and to run regular projects with it. ah01 is built to make them last: it spreads the load across providers, puts small packages on economical models and effort levels (such as `sonnet`, `haiku`, `flash`, or `luna` at `low` or `medium`), reviews what a change really touches instead of everything, and routes around bottlenecks by itself. `[quota_limits]` watches the week and `[session_limits]` the rolling 5-hour window with its reset time: an agent at its limit is spared until that window resets, and the work goes to a free one.
- **Large plans pay off for heavy all-day sessions.** Claude Max, ChatGPT Pro, or Google AI Ultra are worth it when the flagship models work for you all day and the 5-hour window should never slow you down.
- **Not a fit:** free tiers and pure one-shot prompting. A visible multi-agent run with independent review needs room for several sessions.

With a single agent ah01 still works (using a separate fresh session for review), but cross-model review, which is the point, is gone.

**Conductor recommendation.** Let `agy` or `claude` conduct. `codex` is an outstanding worker and reviewer (backend, shell, infrastructure, security and code review, image generation), but it is not recommended as a native conductor: its native harness handles quiet background-process monitoring (`ah01 --watch` and waiting reactively on worker panes) poorly; in practice it only conducted well together with the Pi harness, which took over that part. ah01 never runs Pi as a conductor (only as an [optional worker](#optional-pi-worker-local-or-own-models)). Automatic selection therefore prefers `agy`, then `claude`. `ah01 --init --conductor codex` is accepted and prints a note.

## Terminal image gallery

Show UI screenshots, design drafts, logos, illustrations, image series, or a directory of media with `ah01 --show PATH...`. Rex opens one gallery pane under the board and reuses it without taking focus or a worker slot, keeping creative reviews and visual checks right beside your panes. Browse with ←/→, vote with ↑/↓, add a note with `c` and remove an entry with `x`. Enter or `s` hands the review to the conductor, including a round with zero upvotes. Use `o` to open the original and `q` to close the viewer. Start each new selection with `ah01 --show --replace PATH...`. Use `ah01 --gallery prune` to remove missing entries, or add `--downvoted` to clear rejected entries too. Cleanup preserves the original files. PNG display uses the Kitty Graphics Protocol directly. Other images use an available converter, and videos show a poster when FFmpeg is available.

## The live board

The board of a run is a single Markdown file, `board.md` in `$BUS_DIR`. The conductor records work packages in it, every agent can read and update it with ordinary file tools, and `ah01 --board` renders it as a live TUI. No hooks, no extra protocol: what is on the board is what is in the file.

```markdown
# Release 1.4

## Today
- [ ] Importer: read the new export format ⟳
- [?] Keep the old CSV columns, or drop them?
- [x] Brief written

## Later
- [ ] Changelog
```

- **`- [ ]` open, `- [x]` done, `- [?]` a question for you.** Done items disappear from the live view while staying in the file as history (`x` toggles them back, struck through). Questions are highlighted and stay open until ticked off. Plain bullets (`- item`) count as open too, and a list without any `## Section` renders directly.
- **The view follows active work.** An agent marks the current item with `⟳`. Whenever that mark moves, the view scrolls to it automatically. If you navigate yourself, the viewport stays put until `⟳` moves again.
- **Live worker progress without touching the file.** Inside a run, `ah01 --board` shows one read-only live line under each matching `⟳` item (or under a virtual `LIVE` section at the top for workers that no item names): the current activity, elapsed time, context `%`, a factual `quiet` notice after 2 minutes without a sign of life, and blocked or finished states. Where a client keeps a real step list (`agy` `update_steps`, `claude` `TodoWrite`/`TaskCreate`/`TaskUpdate`, `codex` `update_plan`), the line shows a compact step bar (`done/total`) instead of a made-up percentage. `board.md` is never written for this, and a standalone checklist outside a run does no polling. The header of a run also shows its time since the start and its active time (`up 8d 20h 31m · active 1h 12m`; gaps over 5 minutes, such as breaks and nights, don't count).
- **Responsive 1, 2, or 3 columns.** Sections flow across the pane width: 1 column below 50 chars, 2 columns from 50, 3 columns from 150. Long sections continue cleanly in the next column without splitting a wrapped item, while the header and open-item counter stay pinned.
- **Priority highlighting.** Sections named `Urgent` or `Today` (and German `Heute`, `Dringend`) get the highlight colour.
- **Automatic placement & survival.** When a conductor starts, the board opens at the top right (25 % height) without taking focus. The conductor keeps 65 % width; workers stack below the board. There is at most one board block per window: a successor keeps it (and respects it if you closed it), a new run in the same window switches the existing board to the new file, and `ah01 --park` / `ah01 --resume-all` restore the board with the same file before the agents.

| Key or action | What it does |
|---|---|
| `j` `k` or `↓` `↑` | Select an item, the view moves along |
| `h` `l` or `←` `→` | Jump to the neighbouring column |
| `Space` or `Enter` | Tick the selected item off (`[ ]` or `[?]` becomes `[x]`), written to the file atomically |
| `u` | Undo the last tick |
| `x` | Show or hide done items |
| `e` | Open the file in your Markdown editor |
| `PgUp` `PgDn`, `g` or `Home`, `G` or `End` | Scroll by a page, to the top, to the end |
| Mouse | The wheel scrolls. A click selects an item, a second click (or a click on its box) ticks it off, a click into empty space clears the selection |
| `Esc`, `r`, `q` or `Ctrl-C` | Clear the selection, reload, quit |

Agents and scripts manipulate the exact same file from the command line:

```bash
ah01 --board                    # the live board in this terminal
ah01 --board TODO.md            # ... for any Markdown checklist
ah01 --board --open-pane        # open the board block of this Rex window, or point it at the current run
ah01 --board --toggle-pane      # show or hide it
ah01 --board --path             # which file is the board here?
ah01 --board list               # the open items as Markdown
ah01 --board add "Write the changelog"          # a new open item
ah01 --board add -s Later "Write the changelog" # ... in the section "Later" (created if missing)
ah01 --board check changelog    # tick off the first open item that contains the text
ah01 --board uncheck changelog  # reopen it
ah01 --board edit               # open the file in your Markdown editor
ah01 --board --help
```

**Which file.** A path passed on the command line, otherwise `$AH01_BOARD_FILE`, otherwise the board of the run bound to this window, otherwise `board.md`, `BOARD.md`, `TODO.md`, or `offen.md` in the working directory, otherwise `~/.local/state/ah01/boards/default.md`. That makes `ah01 --board` a handy standalone checklist viewer outside any run too.

**Which editor.** Pressing `e` or running `ah01 --board edit` uses `editor_command` under `[board]` in `config.toml`, otherwise `$VISUAL` or `$EDITOR`, otherwise the system Markdown opener (`open` on macOS, `xdg-open` on Linux). Terminal editors such as `vim`, `nvim`, `nano`, `hx`, or `emacs -nw` take the pane until you exit, then the board returns and reloads. GUI editors launch in the background next to the board.

**An own viewer.** Set `viewer_command` under `[board]` to swap in another program instead of the built-in viewer. Setting `auto_open = false` keeps the board closed until you run `ah01 --board --open-pane`.

## Shared memory (optional)

A shared [Obsidian](https://obsidian.md)-compatible Markdown wiki keeps what you learn across runs. It works outside Rex with no background service or vector database. Keep current tasks in `board.md` and run decisions in `decisions.md`. Handover and archive never copy them to the wiki.

```bash
ah01 --memory init ~/Documents/ah01-Vault --git --set-config
ah01 --memory schema
ah01 --memory index --compact
ah01 --memory search "quiet routes" --depth 2
```

Choose a new or empty folder. `--git` initializes a local repository and `--set-config` saves the vault path. Read `_Schema.md` for the page format. The generated `_Index.md` lists pages and link counts. Use the same four sections for software, abstract questions, personal notes or legal research.

| English / German folder | Type | What belongs here |
|---|---|---|
| Projects / Projekte | `project` | Current work, cases, decisions and their context |
| Knowledge / Wissen | `knowledge` | Reusable facts, methods and solutions |
| Concepts / Konzepte | `concept` | Developed designs, comparisons and trade-offs |
| Ideas / Ideen | `idea` | Early thoughts worth revisiting, including the reasoning behind them |

Search ranks text matches and optionally follows one or two hops of `[[wikilinks]]`. Read before updating. For example, after preparing a Markdown page according to the schema, use the following commands.

```bash
ah01 --memory save "Quiet routes" --new --file routes.md
ah01 --memory read "Quiet routes"                 # includes the revision hash
ah01 --memory read "Quiet routes" --raw > edit.md
# Edit the copy, then use the hash printed by read in place of SHA256.
ah01 --memory save "Quiet routes" --base SHA256 --file edit.md
ah01 --memory move "Quiet routes" "Quiet walks"   # updates links too
ah01 --memory links "Quiet walks"
ah01 --memory recent --days 7
ah01 --memory lint
ah01 --memory reindex
```

Use `--dry-run` with save or move to inspect the diff. A changed revision stops the save. Read the new version and merge your changes. After direct edits, run lint and reindex. Keep secrets out of notes and attachments. The CLI checks Markdown for common secret patterns and cannot detect every sensitive detail.

Start with `ah01 --no-memory` to disable wiki commands and card hints for the run, including workers, successors and resumed blocks. This sets `AH01_NO_MEMORY=1`, which also blocks an explicit `--vault`. It does not restrict direct filesystem access. To disable the default across runs use `ah01 --init --memory-vault none` and unset any `AH01_MEMORY_VAULT` override.

### Migrating a v0.2 vault to v0.3

Keep the old vault configured or pass `--vault PATH` to each migration command. The old layout remains readable with status, recent, search and links. Start with the read-only plan. Run `ah01 --memory migrate --plan --details` to see the full lists. Stop editing the source before staging. Choose two separate, new or empty folders outside the source.

```bash
STAGE="$HOME/Documents/ah01-Wiki"
BACKUP="$HOME/Documents/ah01-Backup"
ah01 --memory migrate --plan
ah01 --memory migrate --stage "$STAGE" --backup "$BACKUP"
ah01 --memory migrate --prompt --stage "$STAGE" --backup "$BACKUP"
```

The backup contains a SHA-256-verified copy under `vault/`, including Git and Obsidian files. Symlinks and special files stop migration. Keep this folder private. Staging imports concepts, handwritten project and topic sections, and attachments. Check `migration-manifest.json` in the backup for hashes, substantive diary entries, project variants, imported pages and unresolved links. Automatic sync entries and empty hubs stay out of the wiki. Give your agent the printed prompt or the backup's `migration-prompt.md` to compile the remaining material. Review the result before switching.

Run these checks before switching. The comparison returns exit code 0 if the source is unchanged or 3 if it changed. Review any changes and reconcile them in the staged wiki. Stop if lint fails or the comparison returns an error.

```bash
ah01 --memory lint --vault "$STAGE"
ah01 --memory migrate --diff --backup "$BACKUP"
```

Once you have reviewed the staged wiki and accounted for any source changes, switch to it.

```bash
ah01 --init --memory-vault "$STAGE"
unset AH01_MEMORY_VAULT
ah01 --memory status
```

## Mobile web interface

Mobile terminal apps are built for raw shell output: narrow wrapped lines, ANSI redraws, and walls of tool calls. `ah01 --web` gives you a calm, mobile-first messenger PWA for Android, iOS, and desktop browsers that talks directly to every running conductor in your local Rex server:

<table>
  <tr>
    <td align="center">
      <img src="docs/media/ah01-web-mobile-chat.png" width="260" alt="ah01 mobile web interface: conductor chat thread in Rex theme"><br>
      <sub>Conductor chat in your active Rex theme</sub>
    </td>
    <td align="center">
      <img src="docs/media/ah01-web-mobile-gallery.png" width="260" alt="ah01 mobile web interface: fullscreen gallery with voting and notes"><br>
      <sub>Fullscreen gallery with voting and notes</sub>
    </td>
  </tr>
</table>

- **Focused chat, not terminal scrollback.** Reads the recent conductor transcript messages (up to 80 by default), strips internal system messages and tool-call noise, and gives you a clean input box for typing or voice dictation, plus four adjustable text sizes (`Aa`) and an EN/DE toggle. If no transcript exists yet, it falls back to the last 120 lines of terminal output with ANSI escape sequences stripped (unfiltered tool output may remain visible in that fallback view).
- **Send a screenshot or photo.** Tap the picture icon (**Add images**) in a chat to attach up to 10 images per message (20 MiB each). The app saves them in the run’s `uploads/` folder and sends their paths to the conductor. If your computer cannot convert HEIC, send JPEG or PNG instead.
- **Continuous recent history across handovers.** When the current transcript does not yet fill that 80-message window, earlier conductor rounds from the same run stitch in seamlessly with a clear handover divider between rounds.
- **Live Rex theme on macOS.** Reads your active Rex theme (light or dark, built-in or custom) and mirrors its palette in the app. On Linux or without Rex preferences, it uses a clean dark default.
- **Fullscreen mobile gallery.** Open a run's `gallery.json` right from the chat header, swipe through images and videos, vote with `▲` / `▼`, attach notes per item, and tap **Finish review** to save the review and wake an idle conductor immediately.
- **One-tap conductor launch.** Tap **New conductor** to start `agy` or `claude` in an existing or new Rex session from your phone, with recent project directories plus model and effort pickers (following the same conductor recommendation as the CLI, without suggesting `codex`).

### Step 1: Start locally

```bash
ah01 --web                      # listens on 127.0.0.1:8787
ah01 --web --port 8787          # custom port (0 picks a free port)
```

> **Security note:** `ah01 --web` binds exclusively to `127.0.0.1` by default and deliberately has **no built-in authentication**. Never expose it directly to the public internet (do not pass `--host 0.0.0.0` on an untrusted network or open a router port). Reach it from your phone only through a private VPN or tunnel such as Tailscale.

By default, `ah01 --web` discovers runs stored in `~/.local/state/ah01/` (or `$XDG_STATE_HOME/ah01/`). Pass `--state-dir PATH` (repeatable, or set `AH01_WEB_EXTRA_STATE_DIRS`) to include additional run state directories.

### Step 2: Reach it securely from your phone (Tailscale Serve, recommended)

With [Tailscale](https://tailscale.com/) installed on your machine and phone, one command puts the local server behind automatic Let's Encrypt HTTPS inside your private tailnet:

```bash
tailscale serve --bg 8787
```

> **First time on a fresh Tailscale account:** on the very first call, `tailscale serve` asks once to enable MagicDNS and HTTPS certificates, and prints the matching link to the Tailscale admin console right in the terminal. Open that link, switch the feature on, then run the command again.

- Reachable only by devices allowed by your Tailscale tailnet ACLs at `https://<machine>.<tailnet>.ts.net/`. Because `ah01 --web` has no extra login, any client permitted by your tailnet rules can read chats, send messages and images, review galleries, and start new conductors.
- Automatic HTTPS, no open firewall ports, no passwords to manage.
- Stop sharing this path again at any time with `tailscale serve --https=443 --set-path=/ off`.

> **Important:** Type **`https://`** explicitly in your phone's browser (`https://<machine>.<tailnet>.ts.net/`). Mobile browsers often try `http://` first for bare hostnames without a scheme, which Tailscale Serve does not serve.

> **Tip:** If the web app suddenly stops connecting on your phone (for example overnight or after switching networks), check the Tailscale app on your phone first: Android and iOS sometimes pause the background VPN to save battery, and re-enabling Tailscale restores the connection immediately. Disabling battery optimisation for Tailscale (or enabling Always-on VPN) helps avoid drops.

**Install as an app (PWA):**
- **Android (Chrome):** open the page, tap the menu, and choose **Install app** (or **Add to Home screen**).
- **iOS (Safari):** open the page, tap **Share**, and choose **Add to Home Screen**.

Once added, `ah01` launches fullscreen from your home screen with its own app icon.

### Step 3: Keep it running in the background (optional)

- **Simplest way:** start `ah01 --web` in its own Rex tab. Rex keeps the server alive alongside your sessions without extra setup.
- **Always on without a tab:** run the full path from `command -v ah01` with `--web` as a user background service: a `launchd` `LaunchAgent` plist in `~/Library/LaunchAgents/` (`RunAtLoad` + `KeepAlive`) on macOS, or a `systemd --user` service unit (`Restart=on-failure`) on Linux.

## Configuration

`~/.config/ah01/config.toml` (or `$XDG_CONFIG_HOME/ah01/config.toml`, or `$AH01_CONFIG`). `ah01 --init` writes it; `ah01 --config` prints the active values.

```toml
language = "en"                                # "en" or "de": CLI output, hook cards, installed skill
enabled_agents = ["agy", "claude", "codex"]    # which agent CLIs ah01 may start ("pi": optional worker)
default_conductor = "auto"                     # "auto" (agy, then claude, then codex) or one agent
memory_vault = ""                              # shared memory folder, e.g. "~/Documents/ah01-Vault"; empty = off
asd_ste100 = false                             # true: style rule after ASD-STE100 (see below)

[quota_limits]                                 # weekly usage in percent above which an agent is spared
claude = 70
codex = 85
agy = "none"

[session_limits]                               # usage of the rolling 5-hour window in percent above which
claude = 90                                    # an agent is spared until that window resets
codex = 90
agy = "none"                                   # Antigravity reports no usage

[roles]                                        # which agent is preferred for which kind of task: yours to
                                               # edit, with any role names; the conductor follows it
code = "claude (large structured code, components, refactoring, build pipelines)"
backend_and_infra = "codex (backend, shell, servers, DNS, infrastructure)"
review_and_security = "codex (cross-model code, tech & security review only; not design/copy; claude or agy when codex built)"
design_and_copy = "agy, claude, codex (design, UX, image & content review, art direction, layout, natural writing, editing; mix vendors instead of always the same model)"
images = "agy, codex (claude does not generate images)"
research = "any enabled agent with free quota"

[context]
handover_percent = 80                          # the conductor hands over at this context level
worker_rotation_percent = 75                   # a worker is told to finish up at this level
agy_window_tokens = 512000                     # context window of the Antigravity model

[quota]
fetch_claude_usage = true                      # see "What ah01 reads" below

[layout]
conductor_prefix = "ah01"                      # text or symbol before the active conductor topic
max_workers_in_window = 6                      # simultaneous workers beside the conductor, from 1 to 12

[board]
auto_open = true                               # open the live board when a conductor starts
editor_command = []                            # the editor behind the key e, e.g. ["code", "{file}"];
                                               # empty: $VISUAL or $EDITOR, then the system default
viewer_command = []                            # an own viewer instead of the built-in board,
                                               # e.g. ["glow", "{file}"]

[updates]                                      # optional, see "Agent CLI updates" below
auto_update = false                            # true: update agy, claude, codex before each start
check_interval_hours = 6                       # hours between two update checks (1 to 168)
timeout_seconds = 120                          # one update may take this long (15 to 600)
```

### Conductor model and effort

To give a client defaults for both team and Solo runs, edit these optional tables in `config.toml`. For example, to start Claude with Opus at high effort, use the following settings.

```toml
[conductor_models]
claude = "opus"

[conductor_efforts]
claude = "high"
```

Explicit `--model` and `--effort` flags take priority. On handover, a successor using the same client inherits the last model recorded in the transcript when available. These settings do not apply to workers.

### Blocked models and the model check

To take a model out of use that its vendor still offers, name it in the optional `[blocked_models]` table, per agent, as a list of exact names:

```toml
[blocked_models]
claude = ["model-name-1-0"]
```

`ah01 --models` then leaves it out, together with every alias that stands for it today, and `--spawn`, `--successor` and a conductor or Solo start refuse it with exit code 2, also when it comes from `[conductor_models]` or a predecessor. Only the exact version is blocked: a successor with a new number is usable at once, and the alias comes back when it points to it. For agy a name without its level blocks all levels. A start without any model is not checked: the client then uses its own default. Nothing is blocked by default.

`ah01 --models --check` shows the current models of each family, older generations, successors of blocked models, blocks that match nothing any more, and conflicts in `config.toml`: `[conductor_models]` entries that name a blocked or missing model, and `[roles]` entries that recommend a blocked or older one. An older model in `[conductor_models]` is not a conflict. `--save` stores the models of today in `models-snapshot.json` in the state directory; later checks then also name new and removed models. With `--exit-on-changes` the exit code is 3 if there are new or removed models, a successor of a blocked model or a conflict in `config.toml`, otherwise 0, for cron and scripts; `--json` prints the full report. A successor counts until you remove the old block. A catalog that cannot be read is reported as such and never counts as removed models.

### Style rule after ASD-STE100

`asd_ste100 = true` (or `ah01 --init --asd-ste100 on`) adds a style rule after ASD-STE100 (Simplified Technical English) to the cards of conductor, Solo and workers: short active sentences, one idea per sentence, the same word for the same thing, no filler and no unasked paths, hashes or tech dumps, in natural prose, never telegraphic. A worker keeps its SELF-CHECK complete with commands, paths and evidence. It is off by default; then every card stays as it was. The hook reads `config.toml` at every call, so switching it (`ah01 --init --asd-ste100 off`) counts from the next turn on, also in running sessions, without a restart. `ah01 --config` shows the setting.

### Weekly and 5-hour limits

`ah01 --quota` reports two windows per agent: the week (`weekly_percent` against `[quota_limits]`, with `weekly_reset_at`) and the rolling 5-hour window (`session_percent` against `[session_limits]`, with `session_reset_at`). As soon as one of them is at its limit, or the client itself reported a limit as reached, `allow_normal_use` turns `false` and `recommendation` names every window that triggers, each with its own local reset time where the client reports one, for example `SPARE (5h 94% >= 90%, resets 16:00)` or `SPARE (week 96% >= 85%, resets 2026-01-12 09:00)`. A limit of a workspace (credits or usage that no window ends) is named as `workspace limit reached`, without a reset time; `rate_limit_scope` says which kind of limit the client reported. The conductor then gives the package to another free agent and comes back after the reset. A plan without a 5-hour window, or a window that has already reset, never blocks: then the week decides alone. Both limits take a whole percentage from 1 to 100 or `"none"`; a `config.toml` from before `[session_limits]` existed simply gets the defaults.

If a worker runs into a hard limit in the middle of a task anyway (the usual case for `agy`, which reports no usage), `ah01 --watch` recognises the client's own limit message on the stopped worker's screen and returns a `rate_limit` event, so the conductor can move the open package to another client.

A worker started with `--model` that runs on another model anyway (the client switched it on its own) is caught as well. The model it should run on is the one its start really passed to the client (with agy, `--model gemini-4-neon-high --effort medium` starts `gemini-4-neon-medium`). The hook injects a warning into the worker's context with its next model call, asking it to report the mismatch at the top of its report; whether the client repeats it word for word is up to the client. For the conductor, `ah01 --list` and `ah01 --watch` show `actual_model`, `expected_model` and `model_mismatch: true` for that worker, and `ah01 --watch` returns a `model_mismatch` event once per pair of models, so no result of the wrong model is accepted silently.

### Editable `[roles]` and 3-tier model sizing

- **`[roles]` belongs to you.** The shipped defaults already span software and non-code work (`code`, `backend_and_infra`, `review_and_security`, `design_and_copy`, `images`, `research`), and you can rename, remove, or add any custom role (`writing`, `editorial`, `illustration`, `marketing`, `planning`, `docs`, `mobile`). The conductor checks `ah01 --config` before spawning and treats your `[roles]` as binding unless an agent is disabled, missing, over quota, or lacks a required capability (such as `claude` for image generation), and says so whenever it deviates.
- **Situational model size and effort.** Before each worker starts, the conductor inspects `ah01 --models`, picks from three transparent tiers, and announces client, model, effort, and reason in one short sentence in chat:

| Tier | Effort | Models | Typical work |
|---|---|---|---|
| **1. Light, economical** | `low` or `medium` | fast, smaller models | routine tasks, small targeted fixes, copy/doc tweaks, quick source lookups, read-only checks |
| **2. Standard** | `medium` or `high` | standard models | regular features, bounded refactors, test suites, article drafts, layout concepts, structured research |
| **3. Heavy** | `high`, `xhigh`, or `ultra` | flagship models | architecture, large builds, tricky debugging, deep editorial reviews, complex design direction, independent cross-model code & security reviews |

### Optional Pi worker (local or own models)

[Pi](https://pi.dev) can join as an optional fourth agent, for example to run a local model through Ollama. It is off by default and only works as a worker: it never conducts, is never a successor, and needs no skill and no hook. Nothing changes until you enable it:

```bash
ah01 --init --agents agy,claude,codex,pi
```

(or add `"pi"` to `enabled_agents`). An optional `[pi]` table sets its defaults:

```toml
[pi]
default_model = "ollama/qwen3:32b"   # provider/model when --spawn names no --model
default_effort = ""                  # empty = Pi's own; the conductor picks --effort per task
offline = true                       # start Pi with --offline: no startup network checks, local models still work
max_parallel = 1                     # Pi workers active at once (1 to 12); local models share one GPU
extra_args = ["--no-mcp"]            # further Pi options from the list below, never through a shell
```

`max_parallel` (default `1`) limits how many Pi workers are active at the same time: a local model shares one GPU, so two at once only slow each other down and double the cache. A second `--spawn --kind pi` stops with a clear message until the first is done; cloud workers (agy, claude, codex) always run next to it. Leave `default_effort` empty unless you want to override Pi's own thinking level for every task: the conductor chooses `--effort` per task.

`extra_args` takes only these Pi options, each with exactly its values: without a value `--no-mcp`, `--no-extensions`/`-ne`, `--no-skills`/`-ns`, `--no-prompt-templates`/`-np`, `--no-themes`, `--no-context-files`/`-nc`, `--no-tools`/`-nt`, `--no-builtin-tools`/`-nbt`, `--verbose`, `--approve`/`-a`, `--no-approve`/`-na`; with one value (`["--tools", "read,bash"]`, or `"--tools=read,bash"` for the long names) `--tools`/`-t`, `--exclude-tools`/`-xt`, `--extension`/`-e`, `--skill`, `--prompt-template`, `--theme`, `--use-theme`, `--mcp-config`. A value must not be empty, start with `-` or `@`, or carry spaces at its ends. Anything else (the options ah01 sets itself, `@file`, `--`, unknown options) makes ah01 ignore the whole list with a warning that names only the entry number, never its text. ah01 places them after its own options and before the prompt.

The conductor spawns it like any other worker: `ah01 --spawn NAME --kind pi --model provider/model` (short: `--pi`). ah01 always passes an explicit provider: `provider/model` is split at the first slash (`mlx/org/model` keeps `org/model` as the model), and a bare model id has to name exactly one provider in Pi's `models.json`, otherwise the spawn stops with a clear message. `ah01 --models` lists the models of that file (in `$PI_CODING_AGENT_DIR`, otherwise `~/.pi/agent`) with their context windows. ah01 reads only names, ids and limits there, never keys, headers or addresses, and never opens `auth.json`.

A Pi worker gets its task card as a system prompt, also when it is spawned without a first prompt, and writes its session to a file of its own inside the run, `.runtime/pi-sessions/`. From that file ah01 reads its context level, its compactions and its live steps on the board. `ah01 --quota` lists Pi without a usage source (no limit unless you set one), and `ah01 --watch` reports an error Pi itself shows, such as an unreachable model server, as an event. A Pi worker resumes no conversation: spawn a fresh one instead. A first prompt for Pi must not start with `@` (Pi would attach that file instead of sending the text): write `▶ @...`. After a model change inside Pi, ah01 measures the context against the window of the new model from `models.json`, or shows none if it is not listed there. A Pi opened by hand outside a run is never restarted by `--resume-all`.

### Agent CLI updates

`ah01 --update-agents` updates agy, claude and codex (as far as they are enabled and installed) with their own command: `agy update`, `claude update`, `codex update`. Pi only with `--agent pi`. `--check` only shows the installed versions, known updates, running sessions and cooldowns; `--dry-run` shows what would run; `--json` prints the result for scripts. It works without Rex.

With `auto_update = true` in `[updates]` (or `ah01 --init --auto-update on`) the same happens right before ah01 starts an agent, so a worker never gets stuck in an update dialog. It is off by default: a launcher should not change your programs unasked. A normal start stays fast and offline: nothing runs while Codex's own `version.json` names no newer version, while agy's own updater has just checked, or while ah01 checked Claude Code within `check_interval_hours`. When an update does run:

- One update per agent at a time. Starts in parallel (for example `--resume-all`) wait for it and then start the new version. Every start does that, also with `auto_update = false`: while `ah01 --update-agents` updates an agent, a start of it waits a bounded time (the update timeout plus a few seconds) and then goes on. A second `ah01 --update-agents` that waited looks at the result of the first and does not repeat an update that just failed or just happened.
- No questions (no input, `NONINTERACTIVE=1`) and a hard timeout; after it the whole update process group is stopped and the installed version starts.
- Only a version that really changed counts. An update whose agent afterwards has no readable version counts as failed. A failed, timed out or ineffective update waits 60 minutes before the next try (longer if the same version keeps failing), so a start never loops; `ah01 --update-agents` then ends with exit code 1. `--force` ignores that wait.
- Codex is never updated while another Codex session runs, or while that is unknown because `ps` failed: a Homebrew update removes files of the old version that the running session still uses. The start then says so and goes on; `ah01 --update-agents --force` updates anyway and warns on stderr before the update starts.
- Anything that goes wrong is one line in the terminal, and the agent starts as it is. `AH01_DRY_RUN=1` and `AH01_ISOLATED=1` never update.

### Non-interactive setup & language

The install prompt uses flags for the main setup choices.

```bash
ah01 --init --lang en --agents claude,codex --conductor claude \
     --quota-limit claude=75 --quota-limit codex=85 --session-limit claude=85 \
     --handover-threshold 80 --worker-rotation 75 --max-workers-in-window 6 --install-skill --install-hooks
```

Set the agy context window with `ah01 --init --agy-window-tokens TOKENS` (at least 1000). `ah01 --config` shows the active window.

Set the active pane prefix with `ah01 --init --conductor-prefix TEXT`. After handover the previous pane is labelled `old · <topic>` (German `alt · <topic>`).

Set the worker limit with `ah01 --init --max-workers-in-window N` (1 to 12). Existing configurations without this setting use 6.

Turn on the shared memory with `ah01 --init --memory-vault PATH` (alias `--vault`; `none` turns it off again). `$AH01_MEMORY_VAULT` overrides it for one shell or session.

`ah01 --init` never prompts interactively. Unspecified keys keep their existing values, and any modified file is backed up to `config.toml.bak`. If `--install-skill` or `--install-hooks` fails on any target, `--init` exits with code 1 and `--json` reports `"ok": false` with the failed targets under `"failed"`.

**Language.** English is the default. `language = "de"`, `AH01_LANG=de`, or `--lang de` switch CLI output, hook cards, and the installed handbook to German. The bus protocol understands both languages regardless: `STATUS: FERTIG`, `STATUS: ABGENOMMEN`, `STATUS: NACHBESSERUNG NÖTIG`, `STATUS: AUFTEILUNG EMPFOHLEN`, and `RÜCKFRAGE` are parsed identically to their English equivalents, and a run containing `steckbrief.md` or `offen.md` uses them as brief and board.

## Commands

To require a check before a worker reports completion, put a plain line such as `CHECK_CMD: python -m unittest` in the first 15 lines of the task file, before the first `##` heading. The German label is `PRÜFBEFEHL:`. The worker’s `ah01 --report --status done` runs it in the current directory with a 120-second timeout. Exit 0 records the check and writes the report. Failure returns exit 2 with shortened, redacted output and leaves the report unchanged. After three failures for the same task and command, use `ah01 --ask` or `--status question`. Dry runs skip the command.

Workers must acknowledge pending corrections with `ah01 --ack C-ID` before reporting `done`, `approved`, or `revision`. With a correction pending, the report exits with code 2 and leaves the existing report unchanged. The `question` and `split` statuses remain available.

| Command | What it does |
|---|---|
| `ah01 [--agy\|--claude\|--codex] [--model M] [--effort E] [--name TEXT] [PROMPT]` | Start a conductor in the current Rex block. Creates a new run. `--name` gives the run a name you can find again (see [Architecture](#architecture)). |
| `ah01 --solo [--agy\|--claude\|--codex] [--model M] [--effort E] [PROMPT]` | Start a [Solo run](#solo-mode) with one visible agent. |
| `ah01 --spawn NAME --kind AGENT [--model M] [--effort E] --prompt "▶ title"` | Open a visible worker pane without taking focus. The worker reads `task-NAME.md`. `NAME` is short and descriptive, such as `audit-web`; a bare number is refused. |
| `ah01 --spawn NAME --worktree [--base REF] [--branch NAME] [--cwd DIR] ...` | Start the worker in its own Git worktree `$WORK_DIR/wt-NAME` on a new branch `ah01/NAME` from `HEAD` (or `--base`) of the repository around `--cwd`, in the same subfolder. Existing branches, folders and Git worktree entries are never overwritten; if the start clearly fails, the new worktree is taken back, after an unclear start it stays, marked, until `--force` removes it. |
| `ah01 --events [--since SEQ] [--open] [--json]` | Read the run journal. Use `--open` for pending questions and acknowledgements. |
| `ah01 --ack [TASK@REV\|C-ID]` | Confirm a task or correction as a worker. |
| `ah01 --ask "QUESTION"` / `ah01 --answer QID "TEXT"` | A worker asks a question. The conductor answers by ID. |
| `ah01 --correction [NAME] "TEXT" [--targets NAME,...] [--no-deliver]` | Record a correction as conductor and try to deliver it to the running worker named first, the workers in `--targets`, or, with `"TEXT"` as the only argument, all running workers. If the worker named first is not running or the text is missing, nothing is recorded or sent (exit code 2). Use `--no-deliver` to record it only. |
| `ah01 --report --status done --summary TEXT --check CMD::EXIT::NOTE` | Write a structured worker report. Omit body options to keep the existing report text. |
| `ah01 --verdict BUILDER --status approved\|revision` | Record the reviewer’s decision for a builder. |
| `ah01 --watch [NAME ...] [--timeout S]` | Wait for the next event: question, result, status change, context level, a worker stopped by its rate limit. Exit 124 on timeout. |
| `ah01 --list` | All workers with status, model and context level as JSON. |
| `ah01 --read NAME [--lines N]` | The last visible lines of a worker. |
| `ah01 --prompt NAME [--wait] TEXT` | Send a follow-up prompt. `--wait` confirms that the worker really started a turn. |
| `ah01 --send-key NAME KEY...` | Send keys, for example `esc`, `enter`, `y`. |
| `ah01 --close NAME... [--remove-worktree] [--force]` | Close workers of this run, or the old conductor pane of a handover (`ah01 --close <old_block_id>`, only at `ready_to_close: true`; one already gone is reported under `already_closed`). The own conductor, board and gallery are protected. A worker's worktree stays and is reported under `worktrees`; `--remove-worktree` removes it with the checks below. |
| `ah01 --worktree check NAME [--base REF] [--json]` | Preview a merge into HEAD or another base with Git 2.38+. Reports conflicts, uncommitted changes and test files with changed or deleted lines. Leaves the checkout and index untouched. |
| `ah01 --worktree list [--json]` / `remove NAME... [--force]` / `prune [--force]` | The worktrees of this run with `dirty`, `unmerged`, `active_worker` and `safe_to_remove`. Removal only touches folders directly in `$WORK_DIR` (never through a symlink), never while a live worker uses them or that is unknown, and without `--force` never with uncommitted, untracked or ignored files, commits the repository's `HEAD` does not contain (including those of a detached `HEAD`), a merge state that cannot be checked or an unclear worker start. Without the run lock nothing is removed. See `ah01 --worktree --help`. |
| `ah01 --show [--replace] [--caption TEXT] [--no-open] PATH...` | Append media and jump to the first named item, or replace the selection. |
| `ah01 --gallery [FILE]` | Browse here. Use `--open-pane`, `--toggle-pane`, `list [--json]`, `remove`, `prune`, `clear` or `--path` to manage the gallery. |
| `ah01 --board [FILE]` | The live board in this terminal. See [The live board](#the-live-board). |
| `ah01 --board --open-pane [FILE]` / `--toggle-pane` | Open the board block of this window or point it at a file, show or hide it. |
| `ah01 --board list` / `add [-s SECTION] TEXT` / `check QUERY` / `uncheck QUERY` / `edit` / `--path` | Read and change the board from the command line. |
| `ah01 --memory init\|index\|search\|read\|links\|recent\|save\|move\|schema\|lint\|reindex\|status\|migrate ...` | Manage the optional [shared wiki](#shared-memory-optional) without Rex. |
| `ah01 --memory migrate --plan --details` / `ah01 --memory migrate --diff --backup <BACKUP>` | Show the full migration plan or compare the source with its backup before switching. |
| `ah01 --no-memory` | Start a run with the shared wiki disabled. |
| `ah01 --web [--host HOST] [--port PORT] [--state-dir PATH]...` | Serve the local mobile-first web chat and gallery PWA (default `127.0.0.1:8787`, port `0` picks a free port). See [Mobile web interface](#mobile-web-interface). |
| `ah01 --quota` | Weekly and 5-hour usage with the configured limits per agent, and a recommendation. |
| `ah01 --models` | Models and effort levels of the agents (Pi only once it is enabled or configured), without [blocked models](#blocked-models-and-the-model-check). |
| `ah01 --models --check [--json] [--save] [--exit-on-changes] [--snapshot PATH]` | New, removed and older models, successors of blocked models and conflicts in `config.toml`. |
| `ah01 --successor [--handover FILE]` | Start a successor in the same run and mode. Aliases: `--nachfolger`, and `--handoff` for `--handover`. |
| `ah01 --successor --team` | Switch from [Solo mode](#solo-mode) to a team on explicit request. |
| `ah01 --handover-check [--json]` | Reports whether the old pane can close (`ready_to_close`) and whether input still needs to be taken over (`needs_takeover`). A pane that no longer exists gives `already_closed: true` (exit code 0) with its late messages, then clears the stored predecessor (only the successor may; a Solo record only after its target took over the run). Alias: `--handoff-check`. |
| `ah01 --continue` | Re-attach to the last run of this window after a crash and resume the conductor's conversation. |
| `ah01 --archive [RUN] [--force]` | Archive a run: protocol files stay, everything else moves to the work directory. A run that still notes worktrees is only archived with `--force`. |
| `ah01 --park [--no-stop] [--dry-run]` | Record all Rex sessions, windows, blocks, boards, and unambiguously identified agent conversations, then stop Rex. |
| `ah01 --resume-all [--session LABEL\|ID] [--dry-run] [--json]` | Recover from a current park manifest or from the live Rex blocks after an unplanned restart. The report identifies the source. Use `--file PATH` to select a specific manifest. If an agent is already running in a block without confirming its parked conversation, it leaves the block alone, reports `already_running`, and prints the command to resume by hand (only a provably empty `agy` restart is replaced automatically). |
| `ah01 --doctor [--json]` | Check Rex, Python, agent CLIs, config, skill, hooks and client permissions. |
| `ah01 --init ...` / `ah01 --config [--json]` | Write and show the configuration. |
| `ah01 --update-agents [--agent A\|all] [--check] [--dry-run] [--force] [--json]` | Update the agent CLIs with their own update command. See [Agent CLI updates](#agent-cli-updates). |
| `ah01 --install-skill [--target T] [--dir PATH]` | Install the handbook as a skill for claude, codex, agy or into any directory. |
| `ah01 --uninstall-skill [--target T] [--json]` | Remove the installed handbook again: only from the folders `--install-skill` recorded, and only files that still are the packaged handbook byte for byte. `--target` names an agent yourself. |
| `ah01 --install-hooks [--target T]` / `--uninstall-hooks` | Register or remove the hook in the agents' config files. |
| `ah01 --help` / `ah01 --version` | Full help, version. |

`AH01_DRY_RUN=1` turns a start, `--spawn` (including `--worktree`), `--successor`, `--close`, `--worktree remove` and `prune`, `--archive`, `--park`, `--resume-all`, and `--update-agents` into dry runs that print what they would do without acting. A dry run of `--resume-all` never starts the Rex server: if Rex is offline, it previews a saved manifest or reports that live recovery needs Rex.

## Architecture

```
src/ah01/
  cli.py        entry point and setup commands
  core.py       run and bus resolution, worker verbs, watch loop, quota, model catalog, agent start
  host_rex.py   every call to the Rex CLI, the status collector, pane layout
  board.py      the live board: Markdown model, columns and viewport, keys and mouse, the board block in Rex
  progress.py   read-only live worker progress for the board (snapshots, incremental transcript parsing, step bars)
  gallery.py    run-scoped media gallery over the Kitty Graphics Protocol (--show, --gallery)
  web.py        local HTTP server for the mobile web interface (chat history, gallery review, conductor launch, Rex theme)
  web_assets/   self-contained PWA frontend (HTML, CSS, JS, service worker, icons)
  park.py       --park and --resume-all
  runs.py       run storage: run id, manifest, window binding, archive, index, brief memory, projects/ links (macOS, Linux)
  hook.py       role cards, context thresholds and turn bookkeeping for the three agents
  cards.py      the text of every card and notice, English and German
  config.py     config.toml
  updater.py    agent CLI updates: --update-agents and the optional update before a start
  models_check.py --models --check: model families, snapshot, successors of blocked models
  pi_agent.py   the optional Pi worker: its models.json (without keys) and an explicit provider per model
  installer.py  skill and hook installation
  events.py     append-only run journal (events.jsonl)
  worktree.py   isolated Git worktrees for workers (--spawn NAME --worktree, --worktree list|check|remove|prune)
  memory.py     public interface and CLI of the Markdown wiki (--memory)
  memory_model.py wiki front matter, visible Markdown spans and page validation
  memory_store.py vault access and transactions
  memory_graph.py in-memory wiki compilation (links, search ranking)
  memory_legacy.py read-only v0.2 adapter, backup and conversion into a new wiki
  doctor.py     --doctor
  statusline.py context measurement for Claude Code
  protocol.py   file names and status markers of the bus
  skills/       the conductor handbook (decision tree), design/content guide and review profiles (en, de)
```

- **Runs.** Each conductor start creates `~/.local/state/ah01/runs/<date>-<project>-<id>/` (`$XDG_STATE_HOME` is honoured). That directory is `$BUS_DIR`. Volatile state (worker registry, quota snapshot, context levels, activity tracking) lives in `.runtime/` inside it. `$WORK_DIR` (`~/.local/state/ah01/work/<run>`, next to `runs/`, overridable with `$AH01_WORK_ROOT`) holds heavy scratch material and the `--worktree` folders; unlike `/tmp` it survives a restart. Up to 0.2.17 it lay in `/tmp/ah01-work/<run>`: `ah01 --park` warns while work data is still there, and `ah01 --worktree list|remove|prune` still handles worktrees left there. The project part of the name is up to 28 characters of `--name` (if you pass it), otherwise of the git folder, or, for a start at home or in a folder that holds several projects, of the name of your Rex tab (a shell or window default such as `zsh` or `Window 1` does not count, then the folder name is used). To find a run in a file manager on Windows, open `~/.local/state/ah01/runs/` (`~` is `%USERPROFILE%`): the date and the project part of the folder name identify it, and ah01 creates no `projects/` links there. On macOS and Linux, open `~/.local/state/ah01/projects/`: ah01 keeps a link there for every run that has a name, like `Relaunch webshop (2026-12-05)`. The name comes from the first real heading of the run's `brief.md`, which wins over everything else, then from the project name, the heading of `board.md` and the topic; a run with none of these gets no link and stays findable in `runs/`. The links are relative, appear automatically (the first start after an update links all existing runs that have a name) and follow the name while the brief takes shape. The folders in `runs/` are never renamed, so `$BUS_DIR` stays stable; ah01 only ever replaces or removes its own links in `projects/`.
- **Rex.** ah01 uses only the public `rex` CLI: `split`, `send-key`, `capture`, `session inspect`, `block call`, `events`, `api call`. Worker status comes from Rex's program status records and event stream. A failed query is reported as `error`, never as `idle`.
- **Layout.** The conductor takes 65 % of the window width on the left (at least 60 %). The board fills the top quarter of the right side. Below it, the first three workers stack vertically. Workers four to six split those rows from top to bottom into two columns. With a higher limit, each additional worker splits the bottom pane of the column with fewer workers. Once the configured limit is reached, the next worker opens in the `<topic> workers` tab. In a custom layout, ah01 appends panes at the edge.
- **Roles.** The launcher sets `AH01_CONDUCTOR=1`, `AH01_SOLO=1` (Solo mode) or `AH01_WORKER=<name>` in the agent's environment. The hook turns that into a concise role card: who you are, where the bus is, the quota line, and core rules. The slim handbook (with a task decision tree) is read once per conductor conversation, while visual and editorial tasks load `DESIGN_AND_CONTENT.md` and server, hardware, OS setup, audit, destructive tasks, or commands that need your own input (`sudo`, interactive logins via a guarded `rex split --wait` that never captures the scrollback) load `SYSTEM_AND_OPS.md` on demand, and workers receive their specific `REVIEW PROFILE` section directly on the card. Agents that repeat the card in every turn (agy) get the full conductor card only at session start, after a compaction, with a handover or after a handbook change; normal follow-up turns get a two line card with the live header and the core guardrails.
- **No sandbox, no daemon.** Agents run directly through their own CLIs. Standard `ah01` keeps no background service: the conductor's launcher process collects status only while it runs. Only when you explicitly start `ah01 --web` does the local HTTP server run for the web interface.

## Skill, hooks and status line

Installing both the skill and hooks (`ah01 --init --install-skill --install-hooks`) gives you the complete ah01 experience: native skill discovery, automatic role cards, context warnings at 75 % and 90 %, and timely handover prompts before compaction.

- **Skill** (`ah01 --install-skill`): copies `SKILL.md`, `DESIGN_AND_CONTENT.md`, `REVIEW_PROFILES.md`, and `SYSTEM_AND_OPS.md` to `~/.claude/skills/ah01/`, `~/.codex/skills/ah01/`, and `~/.gemini/config/skills/ah01/`, so the agents discover the handbook as a native skill. A target that is a symlink is left untouched unless you pass `--force`. A `SKILL.md`, `DESIGN_AND_CONTENT.md`, `REVIEW_PROFILES.md`, or `SYSTEM_AND_OPS.md` that is already there is first copied to `<name>.bak`, byte for byte and, on macOS and Linux, never with wider permission bits. An existing `<name>.bak` of your own is never overwritten: further local copies are created atomically as `<name>.bak.1`, `<name>.bak.2`, and so on. If the file cannot be read or the copy cannot be written, the target fails with exit code 1 and the file stays as it was. `ah01 --uninstall-skill` removes the handbook again. By default it looks only at the folders `--install-skill` recorded, skips symlinks, compares every file byte for byte with the packaged English and German handbook (current or known previous releases), deletes only exact matches, and removes the folder only if it is empty afterwards. Without a record it deletes nothing and asks you to name the agent with `--target claude|codex|agy`.
- **Hooks** (`ah01 --install-hooks`): adds one entry each to `~/.claude/settings.json` (`SessionStart`, `UserPromptSubmit`), `~/.codex/hooks.json` (`UserPromptSubmit`), and `~/.gemini/config/hooks.json` (`PreInvocation`). The hook delivers the role card, context warnings at 75 % and 90 %, and the handover trigger. The first edit of any file writes `<file>.bak-ah01`. On macOS and Linux, this backup is readable by you only (mode `0600`), the config file keeps its own permission bits, and any older world-readable `.bak-ah01` is tightened to `0600` on the next run without altering its content. On Windows, the access rights (ACLs) of your user profile or the target folder apply instead. Other hooks in these files are never touched, even when they share a group with ah01's entry or mention `ah01 --hook` in their arguments: only a command executing `ah01` itself counts as ah01's. `ah01 --uninstall-hooks` removes only ah01's own command.
  - **Codex note:** Codex runs hooks only when `hooks = true` is set under `[features]` in `~/.codex/config.toml`, and prompts once to trust a new hook. While that flag is off, the launcher still injects the role card ahead of the first prompt, without live context warnings.
  - **Without a hook:** an agent is never left without its role. For Claude Code the launcher passes the role card through `--append-system-prompt`, so the first prompt stays as short as you typed it and the chat stays clean; for `agy` and `codex` the card goes ahead of the first prompt. Hooks remain the standard way for all three clients: only they deliver the context warnings and the handover trigger, and they record the conversation ids that park and resume rely on. The optional Pi worker never gets a skill or a hook: its card always goes through `--append-system-prompt`.
  - **Claude Code status line:** Claude Code exposes its context level only through its status line command. If you have no status line configured, the installer sets `ah01 --statusline`. If you already have one, ah01 leaves it alone; running `ah01 --install-hooks --target claude --wrap-statusline` keeps your status line intact and pipes it through `ah01 --statusline --pass-to` so context measurement works.

To remove everything cleanly again, follow [Removing it again](docs/INSTALL_PROMPT.md#removing-it-again): `ah01 --uninstall-hooks` removes ah01's own hook command, and `ah01 --uninstall-skill` removes only those handbook files that ah01 installed and that still match the packaged copies (current or known previous releases) byte for byte. Any handbook you wrote or edited yourself stays untouched, and so does a copy in the folder of an agent ah01 never installed for.

## What ah01 reads

File modes such as `0600` and `0700` in this section apply on macOS and Linux. On Windows, the access rights (ACLs) of your user profile or the target folder apply instead.

ah01 has no telemetry and sends nothing anywhere, with one opt-out exception:

- `ah01 --quota` queries Anthropic's usage endpoint for your weekly and 5-hour Claude usage using the login Claude Code already stores on your machine (`.credentials.json` or the macOS keychain). Both windows come from one request, and the answer is cached locally. Set `fetch_claude_usage = false` to use only locally cached values.
- For Codex, ah01 reads the rate-limit record in the newest session file under `~/.codex/` and selects the weekly and the short-term window by their duration rather than their array position. A short-term value only counts until the reset time the record names, so an old session file never keeps Codex blocked.
- For context levels, ah01 reads the local session files of the three agents (transcripts, session IDs) and, for an optional Pi worker, the session file it writes inside the run. Only IDs, paths, token counts, and the size and change time of a Claude transcript (to tell a status line with progress from an idle one) are written to the run directory and `~/.local/state/ah01/`.
- `ah01 --park` reads all Rex sessions, the process table (`ps`), and agent session files, writing a manifest to `~/.local/state/ah01/park/rex-park.json` (mode `0600`, plus up to ten timestamped copies). Command lines are only inspected in memory to recognise shells, agents, models, and unambiguously attributable conversation IDs; the command lines themselves are never stored. Model, effort, and conversation ID of a client you started by hand are read from its options in front of the prompt only: reading stops at the first word that is not an option, so a word from your prompt never ends up in the manifest. Where an agent's conversation ID is ambiguous (for example two agents of the same client in one folder), it is deliberately left empty so `--resume-all` starts a fresh session rather than resuming a guessed conversation. The manifest holds exactly these fields:
  - **Top level:** `schema_version`, `host`, `parked_ts`, `parked_at`, `server_instance` (Rex's id of that server run), `own_block`, `launcher` (path of the `ah01` command), `process_table` (whether the process table could be read), `sessions`.
  - **Per session:** `session_id`, `label`, `active_window_id`, `cwd`, `windows`.
  - **Per window:** `window_id`, `label`, `index`, `focused_block_id`, `cwd`, `blocks`.
  - **Per block:** `block_id`, `label`, `flavor` (Rex's block type), `rect` (position in the layout), `kind` (conductor, worker, solo agent, board, gallery, shell or other) and `cwd`. For a block with an agent also `agent`, `model`, `effort`, `conversation_id`, `conversation_source`, `start` (start time of the agent process), `started_directly` and `status`. For a managed main client also `mode` (team or solo). For a block of a run also `run_id`, `bus_dir`, `worker_name` and `worker_tab`, plus `memory_disabled` when wiki access is disabled for the run. For a board block the `board_path`, the path of the Markdown file it shows. For a gallery, `gallery_path` identifies its manifest. Where it applies, a `note`, and after a failed Rex query the `status` error with a `query_error` that holds Rex's message.

  By default, an empty Rex server uses the saved layout. With sessions present, newer run or hook activity makes ah01 use live recovery, leaving closed sessions closed. A registered agent with no usable conversation ID starts fresh. The JSON report includes `source` (`park` or `live`) and explains when the saved manifest was stale. Both modes use `recent-sends.json` to suppress repeated starts in the same block for 30 seconds per Rex server instance.

  Labels and folder paths are your own names, so treat the manifest as private. No prompt, no terminal content, and no process arguments are ever stored in it. `ah01 --resume-all` writes `resume-state.json` beside it: at the top level `parked_ts`, `restore_instance` (Rex's server ID) and `restore_started_ts`, and under `blocks` per parked block ID a `status`, a `ts` and the `target_block` (the replacement block ID).

- A running board records which file it displays in `~/.local/state/ah01/boards/rex-<block id>.json` (process ID, file path, block ID, timestamp; mode `0600` in a `0700` directory), and removes that file on exit. `ah01 --board --open-pane` reads it to check whether the board already shows the right file, and asks a running board to switch files via `rex-<block id>.target` beside it. A standalone checklist outside a run reads and writes only its Markdown file (plus the board state above). For a run's board it also reads the run's `.session.json` and local runtime state (`rex-status-snapshot.json`, `workers.json`, `.ctx/`, `.runtime/activity.json`) and follows the regular local transcript files of the agents read-only, from where it stopped last time, to show live worker progress and the run's time; it never calls `rex` for this. While a registered worker of the run is working, or when you change the board, it also writes `.runtime/activity.json` under the lock `.runtime/activity.lock` (both mode `0600`). Every change of a board (`add`, `check`, `uncheck`, ticking and undo in the view) holds an advisory lock for the moment of its read and write, so parallel changes never lose each other's ticks. The lock is an empty file `~/.local/state/ah01/boards/lock-<sha256 of the board's real path>.lock` (mode `0600`): nothing is ever put next to a board in your project folder.
- `ah01 --memory` reads Markdown pages in the selected vault and uses `.ah01-memory.lock` to coordinate writes. Save accepts standard input or a named file. Migration reads the entire old vault and writes to the selected backup and staging folders. It leaves the original and configuration unchanged.
- Agent CLI updates (with `ah01 --update-agents` or `auto_update = true`): ah01 runs `<agent> --version`, reads the update caches of the agents (`$CODEX_HOME/version.json` or `~/.codex/version.json`, `~/.gemini/antigravity-cli/last_check.timestamp` and `updater/update_status.json`, `.last-update-result.json` in Claude Code's config folder) and its own `state.json` as regular files of at most 64 KiB (256 KiB for `state.json`) in folders of your user, never through a symlink anywhere on the path, and lists the process table (`ps`) to find running agent sessions: before an update only Codex sessions matter, while `ah01 --update-agents --check` also counts running `agy` and `claude` sessions; command lines are only looked at in memory. If `ps` fails, ah01 treats Codex as running. The update commands themselves contact the servers of their makers. ah01 keeps `~/.local/state/ah01/updates/` (mode `0700`): `state.json` (mode `0600`; per agent the time of the last check and attempt, its outcome, the versions before and after, and the end of a retry cooldown), one empty lock file per agent (`agy.lock`, `claude.lock`, `codex.lock`, `pi.lock` once used) and `state.lock`, an empty lock file held while `state.json` is written. A start without its own update only checks whether an agent's lock file is held and never creates the folder or a lock file.
- `ah01 --doctor` reads the permission mode of each enabled, installed client from `~/.claude/settings.json`, `~/.codex/config.toml` and `~/.gemini/antigravity-cli/settings.json`. It reports only the path and which of the settings for autonomous permissions are missing.
- Pi's `models.json` is read only by `ah01 --models` (once Pi is enabled or configured) and by `ah01 --doctor` and a Pi spawn (once Pi is enabled), in `$PI_CODING_AGENT_DIR` or otherwise `~/.pi/agent`, as a regular file of at most 1 MiB (never through a symlink), keeping only provider, model id, name, context window, output limit, reasoning and input kinds. Keys, headers and addresses of a provider are never read into a result, and `auth.json` is never opened.
- On macOS and Linux, `~/.local/state/ah01/projects/` holds the readable links to the runs (`<Name> (<date>) -> ../runs/<run-id>`). ah01 only creates, replaces and removes its own links there and never follows a symlink while doing so. It reads each run's `brief.md`, `board.md` and manifest to find a name. `.projects.lock` (an empty lock file) and `.projects.synced` (a marker that the first full sync went through) sit beside it in the state directory. On Windows ah01 creates none of these; the runs are directly in `runs/`.
- `ah01 --install-skill` records the skill folders it wrote to in `~/.local/state/ah01/installed-skills.json` (mode `0600`): per folder the path and the agent, nothing else. `ah01 --uninstall-skill` reads it to know where ah01 itself installed the handbook, and removes the entry of every folder it has dealt with.
- `ah01 --web` (only while you run it) reads local Rex sessions, windows, blocks, and foreground process status via the `rex` CLI. From `~/.local/state/ah01/` (or `$AH01_STATE_DIR` / `$XDG_STATE_HOME/ah01/`) and any `--state-dir` paths you pass, it reads run bindings, manifests, context records, and `gallery.json`. Conductor transcripts and gallery media files are opened from the absolute paths recorded in those files, which may live outside the state directory. On macOS it optionally reads `~/Library/Preferences/com.superlogical.rex.plist` (and `~/Library/Preferences/.GlobalPreferences.plist` when Rex follows system appearance) plus Rex's local theme bundle (`themes.json` inside `Rex.app`) to mirror your active theme colours. There is no external telemetry and the web UI enforces a strict `default-src 'self'` Content Security Policy so browsers make no third-party requests; when you expose the server through Tailscale Serve, chats, any terminal-capture fallback output, and gallery media are served to the browsers permitted by your tailnet ACLs.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e .
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -t . -v
```

The tests never start Rex or an agent. Every test runs in a private directory under `/tmp` with a clean environment. `PYTHONDONTWRITEBYTECODE=1` keeps `__pycache__` out of the checkout: compiled files record the absolute path of your checkout, so do not pass them on with the folder.

## License

MIT, see [LICENSE](LICENSE).
