# Install ah01 (pronounced "ahoy") by prompt

Already installed? Follow the [update steps](../README.md#updating) to refresh the program and handbooks.

For a new installation, any of the three agents can run the setup commands for you. Paste the prompt below into Claude Code, Codex or Antigravity inside a Rex terminal. Edit the wish list first. Where you leave "default", the agent passes no flag and ah01 uses its default.

**On Windows 11:** native support is an early preview. So far it has only been tested sporadically. Full testing under day-to-day working conditions is planned for 2027.

## The prompt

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

## What the wishes turn into

| Wish | Flag of `ah01 --init` | Default |
|---|---|---|
| Agents to enable | `--agents "claude,codex,agy"` | on first setup: every installed of agy, claude, codex (never pi) |
| Conductor | `--conductor auto\|agy\|claude\|codex` | `auto`: agy, then claude, then codex. With only codex available the prompt makes the agent ask you first (step 1) |
| Weekly quota limit | `--quota-limit claude=75` (repeatable, `agy=none` for no limit) | claude 70, codex 85, agy none |
| 5-hour session limit | `--session-limit claude=85` (repeatable, `codex=none` for no limit) | claude 90, codex 90, agy none |
| Handover threshold | `--handover-threshold 80` | 80 |
| Worker rotation threshold | `--worker-rotation 75` | 75 |
| agy context window | `--agy-window-tokens 512000` (at least 1000) | 512000 tokens |
| Language | `--lang en\|de` | en |
| Autonomous permissions (YOLO mode) | no flag, `ah01 --init` never changes this: step 7 of the prompt shows the changes to the clients' own settings, asks you, and makes them with a backup and guards | ask (nothing changes without your yes) |
| Mobile web app (PWA) | no flag: step 9 of the prompt asks you after setup, then sets up `ah01 --web`, Tailscale Serve and, if you want, a background service | optional (asked, never done without your yes) |
| Pi worker for local models | `--agents "agy,claude,codex,pi"` (all agents you want, plus `pi`); the optional `[pi]` table has no flag, see below | off: pi is never enabled on its own |
| Shared memory vault | `--memory-vault PATH` (or `none` to turn it off); step 10 asks you after setup and runs `ah01 --memory init <path> --set-config` | optional (off by default; asked, never created without your yes) |
| Handbook as a skill for the enabled agents | `--install-skill` | not installed |
| Hook entries for the enabled agents | `--install-hooks` | not installed |

For optional [conductor defaults](../README.md#conductor-model-and-effort), edit `[conductor_models]` and `[conductor_efforts]` in the config file. To request shorter, more consistent replies, run `ah01 --init --asd-ste100 on`. This style is off by default.

Isolated Git worktrees need no setup either: `ah01 --spawn NAME --worktree` gives a worker its own branch and folder under `$WORK_DIR`, and `ah01 --worktree check NAME` previews the merge with Git 2.38+ (see `ah01 --worktree --help`). Only `git` has to be installed.

The optional Pi worker (a fourth agent for local or own models, for example through Ollama) is off until `enabled_agents` names it. It only works as a worker: a conductor spawns it with `ah01 --spawn NAME --kind pi --model provider/model`, and `ah01 --models` lists the models of Pi's `models.json` (never its keys, and `auth.json` is never opened). Defaults for it go into an optional `[pi]` table of the config file, which `ah01 --init` keeps as it is:

```toml
[pi]
default_model = "ollama/qwen3:32b"   # provider/model when --spawn names no --model
default_effort = ""                  # empty = Pi's own; the conductor picks --effort per task
offline = true                       # --offline: no startup network checks, local models still work
max_parallel = 1                     # Pi workers active at once (1 to 12); local models share one GPU
extra_args = ["--no-mcp"]            # further Pi options from the list in the README, never through a shell
```

The live board needs no setup: it opens at the top right of the window when a conductor starts, and it shows live worker progress plus the run's uptime and active time by itself. To stop it from opening, or to name the Markdown editor behind its key `e`, edit `[board]` in the config file (`auto_open`, `editor_command`, `viewer_command`); the README describes the three settings.

`ah01 --init` never asks a question and can be repeated: values you do not pass keep what the config file says, and a changed file is kept as `config.toml.bak`. On macOS and Linux, the rewritten file keeps the permission bits of your config and the backup is readable by you only (at most mode 0600), so a private file stays private under any umask. On Windows, the access rights (ACLs) of your user profile or the target folder apply instead. `--json` prints the result as JSON.

If a skill or hook target could not be installed (for example a config file of an agent that cannot be parsed, or a skill directory that is a symlink), `--init` ends with exit code 1, and `--json` reports `"ok": false` and names the targets under `"failed"` (such as `hooks.claude`). The config itself is written all the same, and the file that could not be parsed stays exactly as it was.

`./install.sh` replaces an existing `ah01` only when it is an unchanged earlier installation of this package. That takes two things: a launcher in a Python environment whose package metadata names the distribution `ah01` with the console script `ah01 = ah01.cli:main`, and a launcher file that still has the SHA-256 the installer recorded for it (`RECORD` in that package metadata). It checks the command found on PATH and the file at the place it installs to, each time the real file behind any symlink, and it only reads files. Anything else makes it stop with exit code 1 and leaves the file untouched unless you pass `--force`: a program that merely prints a version line starting with `ah01`, and equally a launcher inside such an environment that was edited or exchanged afterwards.

## Choosing the conductor

Recommended conductors are **agy** and **claude**. **codex** is an excellent worker and reviewer (backend, shell, security and code review, image generation), but it is not recommended as a native conductor: its native harness handles quiet background-process monitoring (`ah01 --watch` and waiting reactively on worker panes) poorly; in practice it only conducted well together with the Pi harness, which took over that part. ah01 never runs Pi as a conductor, only as an optional worker. `--conductor codex` is accepted and prints a short note. The automatic choice never prefers codex over an installed agy or claude. If codex is the only agent that is installed and enabled, `auto` does resolve to codex: the prompt therefore makes the agent stop and ask you before it configures that (step 1).

## What gets written

| Step | Files |
|---|---|
| `./install.sh` | the `ah01` command (uv tool, pipx, or `~/.local/share/ah01-venv` plus a link in `~/.local/bin`) |
| `.\install.ps1` (native Windows) | the `ah01` command (uv tool, pipx, or `%LOCALAPPDATA%\ah01\venv` plus a copy of the launcher in `%USERPROFILE%\.local\bin`) |
| `ah01 --init` | `~/.config/ah01/config.toml` (or `$XDG_CONFIG_HOME/ah01/config.toml`, or `$AH01_CONFIG`) |
| `--install-skill` | `SKILL.md`, `DESIGN_AND_CONTENT.md`, `REVIEW_PROFILES.md`, and `SYSTEM_AND_OPS.md` in `~/.claude/skills/ah01/`, `~/.codex/skills/ah01/`, `~/.gemini/config/skills/ah01/`, for the enabled agents. A file that is already there is kept as `<name>.bak` first, byte for byte and, on macOS and Linux, with permission bits no wider than its own. A `<name>.bak` of your own is never overwritten: the next copy goes to `<name>.bak.1`, then `<name>.bak.2`, and so on. The folders written to are recorded in `~/.local/state/ah01/installed-skills.json` (mode 0600 on macOS and Linux), which is what `ah01 --uninstall-skill` goes by. |
| `--install-hooks` | one entry each in `~/.claude/settings.json`, `~/.codex/hooks.json`, `~/.gemini/config/hooks.json`, for the enabled agents. The first change keeps `<file>.bak-ah01`. On macOS and Linux, this backup has mode 0600, the config file keeps its own permission bits, and a `.bak-ah01` that an older version left readable by others is set to 0600 on the next run, its content stays. |
| Step 7 of the prompt, only with your consent | the permission settings in `~/.claude/settings.json`, `~/.codex/config.toml`, `~/.gemini/antigravity-cli/settings.json`, for the clients you agree to. The agent makes these changes, not an ah01 command, and first keeps each existing file as `<file>.bak-ah01-yolo`, or under the next free name (`.bak-ah01-yolo.1`). |

File modes and permission bits in this table apply on macOS and Linux. On Windows, the access rights (ACLs) of your user profile or the target folder apply instead.

Check these details after installing skills and hooks.

- Codex runs hooks only with `hooks = true` under `[features]` in `~/.codex/config.toml` (`$CODEX_HOME/config.toml`), and asks once to trust a new hook. `--install-hooks` registers the hook but never edits that file. `ah01 --doctor` shows a registered hook without the switch as the warning `codex_hooks_feature`: Codex sessions then get no context warnings and no handover instruction, and the role card only arrives with the first prompt. The prompt makes the agent explain that and ask you before it sets `hooks = true` (step 6).
- If Claude Code already has a status line, ah01 leaves it alone and the context level of Claude sessions stays unknown: no context warnings for Claude, and no handover at the threshold. The prompt therefore makes the agent ask you (step 5). With your consent it runs `ah01 --install-hooks --target claude --wrap-statusline`, which keeps your status line and adds the measurement. `ah01 --doctor` shows the open case as the warning `statusline_claude`.
- A freshly installed client asks before it runs commands or changes files, so parallel workers stall until someone confirms each prompt. `ah01 --doctor` shows this as the warnings `permissions_claude`, `permissions_codex` and `permissions_agy`, for every enabled client that is installed, and names the missing settings. ah01 itself never changes them. The prompt makes the agent explain the mode, ask you, and keep a backup of an existing file as `<file>.bak-ah01-yolo` (step 7). With autonomous permissions a client runs commands and changes files without asking, in all its sessions, so decide this deliberately for each client. The `deny` entries for Claude Code and Antigravity block `rex server stop`, `rex server restart` and `ah01 --park`, which would end every running session. For Claude Code, a `Bash(...)` rule only covers the Bash tool. On native Windows, Claude Code can also run commands through PowerShell, so the prompt adds the same three rules as `PowerShell(...)` there. All these rules catch accidents and are no sandbox. The two Codex settings contain no such guard; Codex workers only have the same rule in their role card.
- A skill directory that is a symlink is skipped (exit code 1 of `--install-skill`), because it points to a skill someone maintains elsewhere. `--force` writes through it.
- A `SKILL.md`, `DESIGN_AND_CONTENT.md`, `REVIEW_PROFILES.md`, or `SYSTEM_AND_OPS.md` that cannot be read, is no regular file, or cannot be copied to a backup (`<name>.bak`, or the next free `<name>.bak.N`) is never replaced: that target fails (exit code 1) and the file stays exactly as it was. Backups of your own are never overwritten.

## Verifying

```bash
ah01 --doctor          # human-readable
ah01 --doctor --json   # for the agent: "ok", "failed", "warnings", "checks"
```

Exit code 0 means no check failed. Warnings (an enabled agent that is not installed, a hook that is not registered, a Codex hook that is registered while `hooks = true` is missing, a client without autonomous permissions, codex as conductor) do not fail the check.

## Optional: Mobile web interface

After setup, you can chat with running conductors, attach photos or screenshots, review galleries, and launch new conductors from your phone or browser via the built-in PWA.

Start the local web server and leave it running in this terminal:

```bash
ah01 --web                 # listens on 127.0.0.1:8787 (no built-in login; loopback only)
```

In a second terminal, expose it privately over HTTPS inside your Tailscale tailnet:

```bash
tailscale serve --bg 8787  # any client allowed by your tailnet ACLs can send messages and start conductors
```

On a fresh Tailscale account, the very first `tailscale serve` asks once to enable MagicDNS and HTTPS certificates and prints the matching link to the Tailscale admin console right in the terminal. Open that link, switch the feature on, then run the command again.

Open `https://<machine>.<tailnet>.ts.net/` on your phone and type **`https://`** explicitly, because mobile browsers often try `http://` first for bare hostnames. Install it to your home screen from Chrome (**Install app** / **Add to Home screen**) or Safari (**Share** -> **Add to Home Screen**).

To stop sharing this path over Tailscale again:

```bash
tailscale serve --https=443 --set-path=/ off
```

See [Mobile web interface](../README.md#mobile-web-interface) for custom ports (`--port`), additional state directories (`--state-dir`), and background options.

## Optional: Shared memory vault

If you want Claude Code, Codex, Antigravity, and your own standalone sessions outside Rex to share one long-lived memory across tabs and runs, you can create a plain Obsidian-compatible Markdown vault (`ah01 --memory`). It uses no vector database and no background service, and stays off until you configure a folder.

In step 10 of the install prompt, the agent asks before doing anything, asks you for the target folder (suggesting `~/Documents/ah01-Vault`) and whether to run `git init`, and never touches an existing Obsidian vault of yours unless you explicitly name that path.

To set it up yourself (or later on):

```bash
ah01 --memory init ~/Documents/ah01-Vault --git --set-config
ah01 --memory status
```

The wiki starts with `_Index.md`, `_Schema.md` and folders for projects, knowledge, concepts and ideas. Use `--git` for local version control and `--set-config` to save the folder. The setting `AH01_MEMORY_VAULT` overrides the configured path. Start with `ah01 --no-memory` to disable the wiki for a run.

For a v0.2 folder, start with `ah01 --memory migrate --plan`. See [Shared memory](../README.md#shared-memory-optional) for backup, staging, the compilation prompt and the final switch.

## Removing it again

```bash
ah01 --uninstall-hooks         # removes only ah01's own hook command, other hooks stay
ah01 --uninstall-skill         # removes only the handbook copies ah01 installed, see below
uv tool uninstall ah01         # or: pipx uninstall ah01, or remove the venv and the link
```

Run the first two while `ah01` is still installed.

`ah01 --uninstall-skill` goes by the record `--install-skill` keeps in `~/.local/state/ah01/installed-skills.json`: it only looks at the skill folders ah01 itself wrote to. There it skips a folder that is a symlink (a skill somebody maintains elsewhere), compares `SKILL.md`, `DESIGN_AND_CONTENT.md`, `REVIEW_PROFILES.md`, and `SYSTEM_AND_OPS.md` byte for byte with the packaged handbook in English and German (current or known previous releases), and deletes only an exact match. A file of your own, an edited one, an unknown version and all `.bak` and `.bak.N` copies stay. The folder goes only if it is empty afterwards, and its entry leaves the record.

A handbook in the folder of an agent ah01 never installed for is not touched, even if it is byte for byte the packaged file: the same content proves the version, not who put it there. Without a record nothing is deleted, and the command tells you to name the agent yourself:

```bash
ah01 --uninstall-skill --target claude     # or codex, agy, all: the same comparison, in the folder you chose
```

Never remove a skill folder recursively: it can hold files of your own and the `.bak` / `.bak.N` copies the installer made of files it replaced. A folder that is not empty afterwards stays, look at what is left. The config files keep their first version as `<file>.bak-ah01`.

If you agreed to autonomous permissions, these settings stay when you remove ah01. To return to approval prompts, take the entries from step 7 out of the client's file again, or set them back to the values in `<file>.bak-ah01-yolo`. If the agent created the file, there is no backup, and removing the entries is enough.

Runs, park files and board state stay in `~/.local/state/ah01/` until you delete them, and any shared memory vault you created is left untouched.
