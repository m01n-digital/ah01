"""Parking and resuming whole Rex sessions: `ah01 --park` and `ah01 --resume-all`.

--park        reads all Rex sessions, windows and blocks, classifies every block (conductor, worker,
              solo agent, board, shell), resolves the conversation id of every agent, writes the manifest
              <state>/park/rex-park.json plus a timestamped copy and then stops the Rex server.
--resume-all  restores a current park manifest, including missing layout, or recovers agents and
              viewers in the blocks Rex restored after an unplanned restart. Live recovery reads
              public Rex CLI responses and ah01 state, and sends only to identified waiting shells.

The manifest in park/ is stored with mode 0600 (directory 0700). It holds ids, labels, folders, the
layout and the conversation ids, and never a command line: what runs in a block is only classified
(shell, agent, launcher), its arguments are not kept. Both verbs can be started from any shell and
any block.
"""
import json
import ntpath
import os
from pathlib import Path
import re
import shlex
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import uuid

from . import board as board_pane
from . import gallery
from . import _platform, _win_procs, core, host_rex, protocol, runs
from .agents import SKILL_HOOK_AGENTS, WORKER_ONLY_AGENTS
from .core import HostError, UsageError
from .i18n import t

SCHEMA_VERSION = 1
PARK_DIR = "park"
PARK_FILE = "rex-park.json"
STATE_FILE = "resume-state.json"    # which parked blocks have already been resumed
COPIES = 10                         # this many timestamped copies of the manifest are kept
COPY = re.compile(r"^rex-park-\d{8}-\d{6}(?:-\d+)?\.json$")
TERMINAL = "com.superlogical.terminal"
AGENTS = dict(core.AGENT_MAP)
INTERPRETERS = ("python", "node", "bun", "deno", "ruby", "perl", "env", "sudo", "caffeinate", "nice")
SHELLS = {"zsh", "bash", "fish", "sh", "dash", "ksh", "tcsh", "csh", "nu", "xonsh", "elvish",
          "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe"}
UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
ROLLOUT = re.compile(r"rollout-.*-(" + UUID + r")\.jsonl$")
FRESH_TOLERANCE_S = 5.0   # evidence may be this much older than the process start (ps has second resolution)
JUST_SENT_S = 30.0        # for this long after sending, a block counts as starting even if the shell still shows
LAUNCHER_MAX_AGE_S = 24 * 3600.0   # older park manifests never intercept ordinary ah01 starts on their own
RESTORE_WINDOW_S = 120.0           # time window from the first contact of the new server instance for Rex autostarts
SPLIT_TOL = 0.015                  # tolerance for continuous cut edges in the stored rectangle layout
WORKING = ("working",)    # status that prevents stopping without --force ("error" is added as "unclear")
AGENT_KINDS = ("conductor", "worker", "solo_agent")
ORDER = {"board": 0, "gallery": 0, "conductor": 1, "worker": 2, "solo_agent": 3}   # resumed in this order, the board first
PARK_USAGE = "--park [--no-stop] [--force] [--dry-run] [--file <PATH>] [--json]"
RESUME_USAGE = "--resume-all [--file <PATH>] [--session <LABEL|ID>] [--dry-run] [--json]"


# ---------------------------------------------------------------------------
# Places
# ---------------------------------------------------------------------------

def park_dir(state):
    return os.path.join(state, PARK_DIR)


def park_file(state):
    return os.path.join(park_dir(state), PARK_FILE)


def safe(value):
    """File name from a block id, the same rule the hook uses for its pane files."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(value or "unknown"))[:120] or "unknown"


def _canonical(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(os.path.expanduser(path)))) if path else ""


def _same_path(path_a, path_b):
    return bool(path_a and path_b) and _canonical(path_a) == _canonical(path_b)


def _is_run(bus_dir, state):
    """True for a directory directly under runs/ or one with a manifest. A bus directory that was
    named explicitly with --bus and has neither is not a run."""
    if not bus_dir:
        return False
    parent = os.path.realpath(os.path.dirname(os.path.abspath(bus_dir)))
    return parent == os.path.realpath(runs.runs_dir(state)) or os.path.lexists(os.path.join(bus_dir, runs.MANIFEST))


def read_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class Situation:
    """What both verbs need from the outside: Rex adapter, environment, clock, home. Replaceable in tests."""

    def __init__(self, host=None, env=None, now=None, home=None):
        self.env = os.environ if env is None else env
        self.host = host or host_rex.RexHost(env=self.env)
        self.run = self.host._run
        self.now = now or time.time
        self.home = home or _platform.user_home(self.env)
        self.state = runs.state_dir(self.env)

    def path(self, *parts):
        return os.path.join(self.home, *parts)

    def claude_dir(self):
        return self.env.get("CLAUDE_CONFIG_DIR") or self.path(".claude")

    def codex_dir(self):
        return self.env.get("CODEX_HOME") or self.path(".codex")

    def block_call(self, session_id, block_id, method, timeout=2.5):
        return self.host.block_call({"session_id": session_id}, block_id, method, timeout=timeout)

    def own_block(self):
        return (self.env.get("REX_BLOCK") or "").strip()


# ---------------------------------------------------------------------------
# Processes of a block
# ---------------------------------------------------------------------------

def elapsed_seconds(etime):
    """Seconds from the etime field of ps ([[DD-]HH:]MM:SS) or None."""
    match = re.match(r"^(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)$", etime or "")
    if not match:
        return None
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def process_table(run, now):
    """Take a single snapshot. A failed Windows query must never authorize a server stop."""
    if _platform.IS_WINDOWS and (run is host_rex.run_program or run is subprocess.run or run is None):
        try:
            return _win_procs.process_table(now)
        except OSError as exc:
            raise HostError(str(exc)) from exc
    try:
        proc = run(["ps", "-axo", "pid=,ppid=,etime=,command="], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {}
    if proc.returncode != 0:
        return {}
    table = {}
    for line in (proc.stdout or "").splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        age = elapsed_seconds(parts[2])
        table[int(parts[0])] = {"ppid": int(parts[1]), "cmd": parts[3].strip(),
                                "start": None if age is None else now - age}
    return table


def descendants(table, roots):
    """Pids of the roots and all their children, breadth first: the process nearest to the block comes first."""
    children = {}
    for pid, entry in table.items():
        if _platform.IS_WINDOWS:
            # A reused parent PID can point at a process newer than its supposed child.
            parent = table.get(entry["ppid"], {}).get("start")
            child = entry.get("start")
            if parent is not None and child is not None and child < parent - 1:
                continue
        children.setdefault(entry["ppid"], []).append(pid)
    order, pending, seen = [], [root for root in roots if root], set()
    while pending:
        pid = pending.pop(0)
        if pid in seen or pid not in table:
            continue
        seen.add(pid)
        order.append(pid)
        pending += sorted(children.get(pid, []))
    return order


def _words(cmd):
    # ps has already flattened argv. A Windows command line still contains its quoting.
    return _win_procs.split_win_cmdline(cmd) if _platform.IS_WINDOWS else cmd.split()


def _basename(word):
    if _platform.IS_WINDOWS:
        return _platform.strip_exe(ntpath.basename(word)).lower()
    return os.path.basename(word)


def _program_args(cmd):
    words = _words(cmd)
    paths = ntpath if _platform.IS_WINDOWS else os.path
    for index, word in enumerate(words[:5]):
        if word.startswith("-") or ("=" in word and not paths.isabs(word)):
            continue
        path = word.lower().replace("\\", "/") if _platform.IS_WINDOWS else word
        name = "claude" if "/claude/versions/" in path else _basename(word)
        if not name.lower().startswith(INTERPRETERS):
            return name, words[index + 1:]
    return "", []


def program(cmd):
    """Name of the program of a command line, without a leading interpreter (python, node, sudo ...)."""
    return _program_args(cmd)[0]


def _win_launcher(cmd):
    """Windows keeps the ah01 starter alive, with its original argv, above the actual client."""
    from . import cli
    words = _words(cmd)
    if words and _basename(words[0]).startswith("python"):
        words.pop(0)
        while words and re.fullmatch(r"-[bBdEIOPqRsSuvx]+", words[0]):
            words.pop(0)
        if words[:1] == ["-m"]:
            words.pop(0)
    if not words or (_basename(words[0]) != "ah01" and
                     not words[0].lower().replace("\\", "/").endswith("/ah01/__main__.py")):
        return None
    try:
        args, _ = cli._take_lang(words[1:])
        if args[:1] in (["--board"], ["--gallery"]):
            kind = args[0][2:]
            commands = board_pane.CLI_WORDS if kind == "board" else gallery.GALLERY_COMMANDS
            path = args[1] if len(args) > 1 else ""
            if path.startswith("-") or path in commands:
                return None
            return dict(type=kind, agent=None, payload={"file": _platform.expand_home(path)})
        verb, opts = core.parse_start(args, "ah01", check_role=False)
    except (UsageError, cli.CliError, ValueError):
        return None
    if verb != "start":
        return None
    # Without an explicit selection only the actual client can identify the agent.
    agent = opts["kind"] if opts["explicit_kind"] else None
    fields = {key: opts[key] for key in ("worker", "model", "effort", "resume")}
    if opts["solo"]:
        fields["mode"] = "solo"
    return dict(type="launcher", agent=agent, payload=fields)


def recognize(cmd):
    """Classifies a command line. Returns dict(type, agent, payload) with type 'launcher' (ah01's PTY
    starter), 'agent' (agy, claude or codex itself), 'board' (the live board, `ah01 --board`, also as
    `python -m ah01 --board`) or None."""
    if _platform.IS_WINDOWS:
        launcher = _win_launcher(cmd)
        if launcher:
            return launcher
        agent = AGENTS.get(program(cmd))
        return dict(type="agent" if agent else None, agent=agent, payload={})
    if " --pty-run " in cmd:
        head, rest = cmd.split(" --pty-run ", 1)
        try:
            payload = json.JSONDecoder().raw_decode(rest.strip())[0]
        except ValueError:
            payload = {}
        payload = payload if isinstance(payload, dict) else {}
        agent = AGENTS.get(str(payload.get("kind") or "").lower()) or AGENTS.get(program(head).lower())
        if agent:
            return {"type": "launcher", "agent": agent, "payload": payload}
    named = gallery_file_from_command(cmd)
    if named is not None:
        return {"type": "gallery", "agent": None, "payload": {"file": named}}
    if board_pane.board_file_from_command(cmd) is not None:
        return {"type": "board", "agent": None, "payload": {}}
    agent = AGENTS.get(program(cmd).lower())
    return {"type": "agent" if agent else None, "agent": agent, "payload": {}}


def gallery_file_from_command(cmd):
    if _platform.IS_WINDOWS:
        viewer = _win_launcher(cmd)
        return viewer["payload"]["file"] if viewer and viewer["type"] == "gallery" else None
    return board_pane.viewer_file_from_command(cmd, "--gallery", gallery.GALLERY_COMMANDS)


def recognize_rex(entry):
    """The same from a process entry of `rex block call process`. Rex names the script and the
    program, not the whole command line: the board is recognised where the entry carries its
    arguments (argv, args, cmdline or command) with `--board` in them."""
    entry = entry if isinstance(entry, dict) else {}
    script = str(entry.get("script") or "")
    is_launcher = (_basename(script).lower() == "ah01"
                   or script.replace("\\", "/").endswith("ah01/__main__.py"))
    names = [str(entry.get("argv0") or ""), str(entry.get("name") or ""), str(entry.get("invoked_path") or "")]
    if _platform.IS_WINDOWS:
        is_launcher = is_launcher or any(_basename(n) == "ah01" for n in names)
        agent = next((AGENTS[_basename(n)] for n in names if _basename(n) in AGENTS), None)
    else:
        agent = next((AGENTS[program(n).lower()] for n in names if program(n).lower() in AGENTS), None)
    if is_launcher and agent:
        return {"type": "launcher", "agent": agent, "payload": {}}
    if is_launcher:
        for field in ("argv", "args", "cmdline", "command"):
            args = entry.get(field)
            words = _words(args) if isinstance(args, str) else args
            if isinstance(words, list) and "--gallery" in words:
                args = ["ah01", *words[words.index("--gallery"):]]
                named = gallery_file_from_command(subprocess.list2cmdline(args) if _platform.IS_WINDOWS
                                                  else " ".join(args))
                if named is not None:
                    return {"type": "gallery", "agent": None, "payload": {"file": named}}
    if is_launcher and any(_is_board_arguments(entry.get(field)) for field in ("argv", "args", "cmdline", "command")):
        return {"type": "board", "agent": None, "payload": {}}
    return {"type": "agent" if agent else None, "agent": agent, "payload": {}}


def _is_board_arguments(words):
    """True if these arguments of the ah01 launcher (a list or one string) start the live board."""
    words = _words(words) if isinstance(words, str) else [str(word) for word in words] if isinstance(words, list) else []
    if "--board" not in words:
        return False
    rest = words[words.index("--board") + 1:]
    return board_pane.board_file_from_command(" ".join(["ah01", "--board", *rest])) is not None


def block_processes(proc, table):
    """Recognized processes of a block, the one nearest to the block first: dicts with pid, cmd, start,
    type, agent, payload.

    With a process table, all children of the block's shell count, with their full command line.
    Without it (ps not allowed) there is only what Rex knows about child, foreground and ancestors."""
    proc = proc if isinstance(proc, dict) else {}
    # From the outside in: child of the block, ancestors of the foreground process, the foreground process.
    parts = [proc.get("child")] + list(reversed(proc.get("ancestors") or [])) + [proc.get("foreground")]
    parts = [part for part in parts if isinstance(part, dict)]
    pids = [part.get("pid") for part in parts if isinstance(part.get("pid"), int)]
    found = []
    for pid in descendants(table, pids):
        info = recognize(table[pid]["cmd"])
        if info["type"]:
            found.append(dict(info, pid=pid, cmd=table[pid]["cmd"], start=table[pid]["start"]))
    if _platform.IS_WINDOWS:
        for item in found:
            if item["type"] == "launcher" and not item["agent"]:
                children = set(descendants(table, [item["pid"]]))
                item["agent"] = next((p["agent"] for p in found
                                      if p["type"] == "agent" and p["pid"] in children), None)
        found = [p for p in found if p["type"] != "launcher" or p["agent"]]
    if found:
        return found
    seen = set()
    for part in parts:
        info = recognize_rex(part)
        if info["type"] and part.get("pid") not in seen:
            seen.add(part.get("pid"))
            found.append(dict(info, pid=part.get("pid"), cmd="", start=None))
    return found


def is_shell(entry):
    entry = entry if isinstance(entry, dict) else {}
    return any(_basename(str(entry.get(field) or "")).lstrip("-").lower() in SHELLS
               for field in ("name", "argv0"))


def block_state(proc, table):
    """What is running in the block right now: 'agent', 'board' (the live board), 'shell' (a waiting
    shell), 'busy' (another program in the foreground) or 'dead' (no process left)."""
    types = {p["type"] for p in block_processes(proc, table)}
    if types & {"launcher", "agent"}:
        return "agent"
    if "gallery" in types:
        return "gallery"
    if "board" in types:
        return "board"
    proc = proc if isinstance(proc, dict) else {}
    foreground, child = proc.get("foreground"), proc.get("child")
    if isinstance(foreground, dict) and foreground.get("pid"):
        return "shell" if is_shell(foreground) else "busy"
    if isinstance(child, dict) and child.get("pid") and proc.get("last_exit") is None:
        return "shell" if is_shell(child) else "busy"
    return "dead"


def _file_path(value):
    url = urllib.parse.urlsplit(value)
    if not _platform.IS_WINDOWS:
        return urllib.parse.unquote(url.path)
    # url2pathname uses nturl2path on Windows. Use the same rules in cross-platform tests.
    if os.name == "nt":
        convert = urllib.request.url2pathname
    else:
        from nturl2path import url2pathname as convert
    unc = "//" + url.netloc if url.netloc and url.netloc.lower() != "localhost" else ""
    return convert(unc + url.path)


def folder_of(pwd, proc, home):
    """Working directory of a block: the answer of `pwd`, otherwise the directory of the foreground
    process, of the block's child or of an ancestor, last the home directory."""
    paths = ntpath if _platform.IS_WINDOWS else os.path
    pwd = pwd if isinstance(pwd, dict) else {}
    for field in ("pwd", "cwd", "path", "dir", "url"):
        value = pwd.get(field)
        if isinstance(value, str) and value:
            if value.startswith("file://"):
                try:
                    value = _file_path(value)
                except (ValueError, OSError):
                    continue
            if paths.isabs(value):
                return value
    proc = proc if isinstance(proc, dict) else {}
    for part in [proc.get("foreground"), proc.get("child")] + list(proc.get("ancestors") or []):
        if isinstance(part, dict) and isinstance(part.get("cwd"), str) and paths.isabs(part["cwd"]):
            return part["cwd"]
    return home


# ---------------------------------------------------------------------------
# Runs and bindings
# ---------------------------------------------------------------------------

def run_index(state):
    """All runs that are not archived, read once: {"conductor": {block: run}, "worker": {block:
    (run, entry)}, "window": {window: run}}. With several runs per block the youngest wins.

    HostError if the storage is locked for this process: without runs/ every conductor and every
    worker would wrongly be parked as a solo session."""
    try:
        os.listdir(runs.runs_dir(state))
    except FileNotFoundError:
        pass
    except PermissionError as exc:
        raise HostError(t("The storage {state} is locked for this process ({error}).", state=state, error=exc))
    except OSError:
        pass
    index = {"conductor": {}, "worker": {}, "window": {}, "runs": set()}
    active = [(run_dir, m) for run_dir, m in runs.all_runs(state)
              if m.get("status") != "archived" and (m.get("host") or "rex") == "rex"]
    for run_dir, manifest in sorted(active, key=lambda pair: pair[1].get("created_ts") or 0):
        index["runs"].add(run_dir)
        run = {"run_id": manifest.get("run_id") or os.path.basename(run_dir), "bus_dir": run_dir,
               "manifest": manifest}
        if manifest.get("conductor_block_id"):
            index["conductor"][manifest["conductor_block_id"]] = run
        for window in (manifest.get("window_id"), manifest.get("worker_window_id")):
            if window:
                index["window"][window] = run
        for block, entry in runs.read_registry(run_dir).items():
            if isinstance(entry, dict) and entry.get("name"):
                index["worker"][block] = (run, entry)
    return index


def run_of_window(state, index, window):
    """The run a window is bound to (bindings/), otherwise the run from runs/."""
    binding = runs.read_binding(state, window) if window else None
    if binding:
        manifest = runs.read_manifest(binding["bus_dir"])
        if manifest is not None and manifest.get("status") != "archived":
            return {"run_id": manifest.get("run_id") or os.path.basename(binding["bus_dir"]),
                    "bus_dir": binding["bus_dir"], "manifest": manifest}
    return index["window"].get(window)


# ---------------------------------------------------------------------------
# Conversation id
# ---------------------------------------------------------------------------

# What the command line of a client says is read from its options only. ps shows a command line flat,
# without the quotes of the shell, so the prompt cannot be told from an option by its looks: reading
# stops at the first word that is no option. "value" options take exactly one word that is skipped,
# "text" options carry free text (a prompt, JSON with a prompt in it) and end the reading as well.
# Every other option counts as a switch without a value.
CLIENT_OPTIONS = {
    "claude": {
        "model": ("--model",), "effort": ("--effort",), "conversation": ("--resume", "-r"), "settings": ("--settings",),
        "value": ("--add-dir", "--agent", "--allowedTools", "--allowed-tools", "--autocompact", "--betas",
                  "--debug-file", "--disallowedTools", "--disallowed-tools", "--environment", "--fallback-model",
                  "--file", "--input-format", "--max-budget-usd", "--mcp-config", "--name", "-n",
                  "--output-format", "--permission-mode", "--permission-prompts", "--plugin-dir", "--plugin-url",
                  "--remote-control-session-name-prefix", "--session-id", "--setting-sources",
                  "--system-prompt-snapshot", "--tools"),
        "text": ("--append-system-prompt", "--system-prompt", "--agents", "--json-schema"),
    },
    "codex": {
        "model": ("--model", "-m"), "effort": (), "conversation": (), "settings": (), "config": ("--config", "-c"),
        "value": ("--enable", "--disable", "--remote", "--remote-auth-token-env", "--image", "-i",
                  "--local-provider", "--profile", "-p", "--sandbox", "-s", "--cd", "-C", "--add-dir",
                  "--ask-for-approval", "-a"),
        "text": (),
    },
    "agy": {
        "model": ("--model",), "effort": ("--effort",), "conversation": ("--conversation", "--resume", "-r"),
        "settings": (),
        "value": ("--add-dir", "--agent", "--input-format", "--log-file", "--mode", "--output-format",
                  "--print-timeout", "--project", "--settings"),
        "text": ("--prompt-interactive", "-i", "--print", "-p", "--prompt", "--json-schema"),
    },
}
MODEL_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,127}$")
CODEX_EFFORT = re.compile(r"^model_reasoning_effort=\\?[\"']?([A-Za-z]+)")
ULTRACODE = re.compile(r"[\"']?ultracode[\"']?\s*:\s*true")
MAX_SETTINGS_WORDS = 40   # a JSON value of --settings that ps shows in several words is joined up to here


def client_arguments(agent, cmd):
    """The words after the client's own program word, or None if the command line is not this client.
    The program word is found as in program(): interpreters and their options are skipped.

    On POSIX a quote is a literal part of the argument. On Windows decode the original argv first."""
    name, args = _program_args(cmd)
    return args if AGENTS.get(name.lower()) == agent else None


def client_options(agent, cmd):
    """{"model", "effort", "conversation"} from the options of a client's command line, None each where
    nothing certain is given.

    Only the options in front of the prompt are read (see CLIENT_OPTIONS): the first `--`, the first
    word that is no option and every option that carries free text end the reading. A word of the
    prompt therefore never becomes a model, an effort or a conversation id. The first occurrence of
    an option counts."""
    found = {"model": None, "effort": None, "conversation": None}
    words, spec = client_arguments(agent, cmd), CLIENT_OPTIONS.get(agent)
    if words is None or spec is None:
        return found
    effort, settings, resuming, i = None, "", False, 0
    while i < len(words):
        word = words[i]
        if word == "--":
            break
        if not word.startswith("-") or word == "-":
            if agent == "codex" and not resuming and word == "resume":
                resuming, i = True, i + 1      # `codex resume [options] <id>`: the subcommand, options go on
                continue
            if resuming and re.fullmatch(UUID, word):
                found["conversation"] = core.valid_conversation_id(word)
            break                              # the prompt begins here
        name, given, value = word.partition("=")
        if name in spec["text"]:
            break
        i += 1
        is_resume = name in spec["conversation"]
        if not given:
            if is_resume and agent == "claude":    # claude --resume [value]: the value may be missing
                wants_value = i < len(words) and not words[i].startswith("-")
            else:
                wants_value = is_resume or any(name in spec.get(kind, ())
                                               for kind in ("model", "effort", "settings", "config", "value"))
            if not wants_value:
                continue                       # a switch
            if i >= len(words):
                break
            value, i = words[i], i + 1
        if name == "--settings":
            # JSON with blanks arrives in several words: they are joined until the braces are balanced.
            joined = 0
            while (value.startswith("{") and value.count("{") > value.count("}") and i < len(words)
                   and joined < MAX_SETTINGS_WORDS):
                value, i, joined = f"{value} {words[i]}", i + 1, joined + 1
            if value.startswith("{") and value.count("{") != value.count("}"):
                break                          # where the value ends is open: nothing after it is read
            if name in spec["settings"]:
                settings = settings or value
        elif name in spec["model"]:
            if found["model"] is None:
                found["model"] = value if MODEL_SLUG.match(value) else None
        elif name in spec["effort"]:
            effort = effort or value
        elif name in spec.get("config", ()):
            match = CODEX_EFFORT.match(value)
            if match:
                effort = effort or match.group(1)
        elif is_resume and found["conversation"] is None:
            found["conversation"] = core.valid_conversation_id(value)
    level = (effort or "").lower()
    if agent == "claude" and level in ("max", "xhigh") and ULTRACODE.search(settings):
        level = "ultra"
    found["effort"] = level if level in core.EFFORTS else None
    return found


def model_from(agent, cmd):
    """(model, effort) from the command line of a solo session, as far as its options give them. Text
    of the prompt is never read, see client_options."""
    found = client_options(agent, cmd)
    return found["model"], found["effort"]


def conversation_from_argv(agent, cmd, payload=None):
    """The conversation a process was started with. ah01's own starter says it in its payload, a
    client that was started by hand in its options (agy --conversation, claude --resume, codex resume)."""
    if payload:
        return core.valid_conversation_id(payload.get("resume"))
    return client_options(agent, cmd)["conversation"]


def codex_rollout(situation, pid):
    """Conversation id from the rollout file a Codex process currently holds open (lsof), or None."""
    if _platform.IS_WINDOWS:
        return None
    try:
        proc = situation.run(["lsof", "-Fn", "-p", str(int(pid))], capture_output=True, text=True, timeout=5)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None
    for line in (proc.stdout or "").splitlines():
        match = ROLLOUT.search(line)
        if line.startswith("n") and match:
            return core.valid_conversation_id(match.group(1))
    return None


def hook_pane(situation, block_id):
    """What the hook last recorded for this block: {agent, session_id, seen, ...} or {}."""
    return read_json(os.path.join(situation.state, "hook-state", f"pane-{safe(block_id)}.json")) or {}


def conversation_evidence(situation, agent, block_id, processes, ctx_state=None):
    """(conversation id, source) from sources that can be proven, otherwise (None, None).

    Order: the run's state in .ctx/ (ah01 blocks only), the running process itself (the Claude session
    file of the pid, the open Codex rollout file), the pane binding of the hook, the command line.
    Evidence from before the start of the process belongs to an earlier session in the same block
    and never counts: a block id that is used again does not inherit the conversation of the session
    before. The same holds while the start of the process is unknown (a process Rex names that is not
    in the process table): what was recorded for the block then cannot be told from an earlier
    session. The command line deliberately comes after the running evidence: after /clear or /new it
    still names the old conversation."""
    own = [p for p in processes if p["agent"] == agent]
    start = next((p["start"] for p in own if p.get("start") is not None), None)

    def fresh(stamp):
        # Without a known start of the process nothing can be compared: the id then stays unproven.
        return start is not None and stamp is not None and stamp >= start - FRESH_TOLERANCE_S

    ctx_id, ctx_time = None, None
    if ctx_state:
        entry, ctx_time = ctx_state
        if entry.get("agent") == agent:
            ctx_id = core.valid_conversation_id(entry.get("session_id"))
    if ctx_id and fresh(ctx_time):
        return ctx_id, "ctx"
    for process in own:
        if agent == "claude" and process.get("pid"):
            session = read_json(os.path.join(situation.claude_dir(), "sessions", f"{process['pid']}.json")) or {}
            value = core.valid_conversation_id(session.get("sessionId"))
            if value:
                return value, "claude-session"
        if agent == "codex" and process.get("pid") and process["type"] == "agent":
            value = codex_rollout(situation, process["pid"])
            if value:
                return value, "codex-rollout"
    pane = hook_pane(situation, block_id)
    seen = pane.get("seen") if isinstance(pane.get("seen"), (int, float)) else None
    value = core.valid_conversation_id(pane.get("session_id") if pane.get("agent") == agent else None)
    if value and fresh(seen):
        return value, "hook-pane"
    for process in own:
        value = conversation_from_argv(agent, process.get("cmd") or "", process.get("payload"))
        if value:
            return value, "argv"
    return None, None


def sqlite_read(path, sql, values=()):
    """Rows of an SQLite file opened read only, or [] (missing, locked, different schema)."""
    if not os.path.isfile(path):
        return []
    try:
        con = sqlite3.connect(Path(path).absolute().as_uri() + "?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return []
    try:
        return con.execute(sql, values).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()


def conversation_guess(situation, agent, cwd, start, taken):
    """(conversation id, source) from the client's history: the one conversation in the block's folder
    that changed since the process started and belongs to no other block. Otherwise (None, None).

    With two or more such conversations nothing tells which of them runs in this block: then there is
    no hit, and never the youngest one. Without a known process start there is no hit either: rather
    no id than the conversation of another window. Pi keeps no history ah01 reads: never a hit (and
    never the history of another client)."""
    if start is None or not cwd or agent not in ("agy", "claude", "codex"):
        return None, None
    limit = start - FRESH_TOLERANCE_S
    candidates = []
    if agent == "agy":
        rows = sqlite_read(situation.path(".gemini", "antigravity-cli", "conversation_summaries.db"),
                           "SELECT conversation_id, last_modified_time, workspace_uris FROM conversation_summaries "
                           "WHERE parent_conversation_id = '' ORDER BY last_modified_time DESC LIMIT 200")
        for conversation, modified, places in rows:
            try:
                uris = json.loads(places or "[]")
            except ValueError:
                uris = []
            uris = [str(uri).rstrip("/") for uri in uris] if isinstance(uris, list) else []
            if _platform.IS_WINDOWS:
                folders = (folder_of({"url": uri}, {}, "") for uri in uris if uri.startswith("file://"))
                matches = any(ntpath.normcase(p) == ntpath.normcase(cwd) for p in folders)
            else:
                matches = "file://" + cwd.rstrip("/") in uris or "file://" + urllib.parse.quote(cwd.rstrip("/")) in uris
            if matches:
                candidates.append((core.timestamp(modified), conversation))
        source = "agy-history"
    elif agent == "claude":
        folder = os.path.join(situation.claude_dir(), "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd))
        try:
            names = [n for n in os.listdir(folder) if n.endswith(".jsonl")]
        except OSError:
            names = []
        for name in names:
            try:
                candidates.append((os.stat(os.path.join(folder, name)).st_mtime, name[:-6]))
            except OSError:
                pass
        source = "claude-history"
    elif agent == "codex":
        db = os.path.join(situation.codex_dir(), "state_5.sqlite")
        rows = sqlite_read(db, "SELECT id, updated_at FROM threads WHERE cwd = ? AND archived = 0 "
                               "ORDER BY updated_at DESC LIMIT 20", (cwd,))
        rows = rows or sqlite_read(db, "SELECT id, updated_at FROM threads WHERE cwd = ? "
                                       "ORDER BY updated_at DESC LIMIT 20", (cwd,))
        candidates = [(float(stamp) if isinstance(stamp, (int, float)) else None, conversation)
                      for conversation, stamp in rows]
        source = "codex-history"
    matching = set()
    for stamp, conversation in candidates:
        value = core.valid_conversation_id(conversation)
        if value and stamp is not None and stamp >= limit and value not in taken:
            matching.add(value)
    return (matching.pop(), source) if len(matching) == 1 else (None, None)


# ---------------------------------------------------------------------------
# Is an agent working right now?
# ---------------------------------------------------------------------------

def turn_status(situation, session_id, block_id, agent, proc):
    """'working', 'idle', 'done', 'blocked' or 'error' for a block with a running agent.

    What counts is the server's status record and the visible text, as for --prompt --wait. Codex never
    clears its working record: there the working indicator decides. Every failed query is 'error' and
    never 'idle'."""
    try:
        pstat = situation.block_call(session_id, block_id, "program_status")
    except HostError:
        return "error"
    records = (pstat or {}).get("records") or []
    rec = records[0] if records and isinstance(records[0], dict) else {}
    foreground = (proc or {}).get("foreground") or {}
    state = rec.get("state") or ""
    owner = (rec.get("owner") or {}).get("pid")
    if state and owner and owner != foreground.get("pid") and not host_rex.pid_alive(owner):
        state = ""  # the record belongs to a process that no longer exists
    if state in ("idle", "done", "blocked"):
        return state
    try:
        tail = situation.host.read({"session_id": session_id}, block_id, 20)
    except HostError:
        return "error"
    visible = host_rex.working_visible(tail)
    if state == "working":
        return "done" if agent == "codex" and not visible and host_rex.codex_idle(tail) else "working"
    return "working" if visible else "idle"


# ---------------------------------------------------------------------------
# --park: inventory
# ---------------------------------------------------------------------------

def is_board_label(label):
    """True for the label of the board block (core.BOARD_LABELS)."""
    return (label or "").strip().lower() in core.BOARD_LABELS


def board_path(situation, block_id, process, cwd, run):
    """The file the board of a block shows: what the running board wrote into its state file,
    otherwise the file named on its command line, otherwise the board of the window's run, otherwise
    ''. Only the path is kept, never the command line."""
    shown = board_pane.read_state(board_pane.state_file(block_id, "json", situation.env)).get("file")
    if isinstance(shown, str) and os.path.isabs(shown):
        return shown
    named = ((process or {}).get("payload", {}).get("file") if _platform.IS_WINDOWS
             else board_pane.board_file_from_command((process or {}).get("cmd") or ""))
    if named:
        return os.path.realpath(named if os.path.isabs(named) else os.path.join(cwd or situation.home, named))
    return protocol.bus_file(run["bus_dir"], protocol.BOARD_FILE) if run else ""


def block_entry(situation, session_id, window_id, block, rect, table, index, own_block):
    """One block of the manifest: kind, folder, agent, run and, as far as provable, the conversation id."""
    block_id, label = block.get("block_id") or "", block.get("label") or ""
    entry = {"block_id": block_id, "label": label, "flavor": block.get("flavor") or "", "rect": rect,
             "kind": "shell", "cwd": situation.home}
    if entry["flavor"] and not entry["flavor"].startswith(TERMINAL):
        return dict(entry, kind="other")  # not a terminal: nothing to park, nothing to resume
    try:
        proc = situation.block_call(session_id, block_id, "process")
    except HostError as exc:
        # Without process information it is open whether an agent is working here. That is never "idle".
        return dict(entry, status="error", query_error=str(exc))
    try:
        pwd = situation.block_call(session_id, block_id, "pwd")
    except HostError:
        pwd = {}
    processes = block_processes(proc, table)
    entry["cwd"] = folder_of(pwd, proc, situation.home)
    launcher = next((p for p in processes if p["type"] == "launcher"), None)
    agent_procs = [p for p in processes if p["type"] in ("launcher", "agent")]
    if not agent_procs:
        gallery_proc = next((p for p in processes if p["type"] == "gallery"), None)
        if gallery_proc or label.strip().lower() in core.GALLERY_LABELS:
            state = board_pane.read_state(gallery.state_file(block_id, situation.env))
            named = (gallery_proc or {}).get("payload", {}).get("file")
            run = run_of_window(situation.state, index, window_id)
            if isinstance(state.get("file"), str) and os.path.isabs(state["file"]):
                path = state["file"]
            elif named:
                path = os.path.realpath(os.path.join(entry["cwd"], named))
            else:
                path = (os.path.join(run["bus_dir"], protocol.GALLERY_FILE) if run else
                        os.path.join(gallery.galleries_dir(situation.env), "default.json"))
            return dict(entry, kind="gallery", gallery_path=path)
        board_proc = next((p for p in processes if p["type"] == "board"), None)
        if board_proc or is_board_label(label):
            # A running board, or the block that carries its label: resumed with the same file.
            entry.update(kind="board", board_path=board_path(
                situation, block_id, board_proc, entry["cwd"], run_of_window(situation.state, index, window_id)))
        return entry

    agent = agent_procs[0]["agent"]
    payload = (launcher or {}).get("payload") or {}
    child = (proc or {}).get("child") or {}
    entry.update(kind="solo_agent", agent=agent, model=None, effort=None, conversation_id="",
                 conversation_source="", start=next((p["start"] for p in agent_procs if p.get("start")), None),
                 # The agent is the block's own command (no shell underneath): Rex restarts it with
                 # that command after a restart.
                 started_directly=bool(child.get("pid")) and child.get("pid") == agent_procs[0].get("pid"))
    as_worker, as_conductor = index["worker"].get(block_id), index["conductor"].get(block_id)
    worker_name = str(payload.get("worker") or "")
    ctx_key, run, reg, is_worker = None, None, {}, False
    # An ah01 block is one in which ah01's PTY starter runs. Only when there is no process table and Rex
    # does not name the script, the block's assignment in the runs decides.
    if launcher or (not table and (as_worker or as_conductor)):
        if payload:
            is_worker = bool(worker_name)  # the starter says itself whether it is worker or conductor
        else:
            is_worker = bool(as_worker)
        if is_worker:
            if as_worker and worker_name in ("", str(as_worker[1].get("name") or "")):
                run, reg = as_worker
                worker_name = str(reg.get("name") or "")
            else:
                run = run_of_window(situation.state, index, window_id)
        else:
            run = as_conductor or run_of_window(situation.state, index, window_id)
    if run:
        manifest = run["manifest"] or {}
        if is_worker and not reg:
            reg = runs.read_registry(run["bus_dir"]).get(block_id) or {}
            reg = reg if isinstance(reg, dict) else {}
        entry.update(run_id=run["run_id"], bus_dir=run["bus_dir"])
        if manifest.get("memory_disabled"):
            entry["memory_disabled"] = True
        if worker_name:
            entry.update(kind="worker", worker_name=worker_name,
                         worker_tab=bool(reg.get("worker_tab")) or window_id == manifest.get("worker_window_id"))
            ctx_key = runs.ctx_key("worker", worker_name, block_id)
        else:
            entry.update(kind="conductor", mode=payload.get("mode", manifest.get("mode", "team")))
            ctx_key = runs.ctx_key("conductor", "", block_id)
    elif payload.get("mode") == "solo":
        entry.update(kind="conductor", mode="solo", bus_dir="", note=t("Cannot restore AH01 Solo without its run."))
    elif launcher:
        entry["note"] = t("ah01 block without a run it can be assigned to: it will be resumed as a solo session.")
    if entry["kind"] == "solo_agent" and agent in WORKER_ONLY_AGENTS:
        entry["note"] = t("Pi outside a run is never started again automatically: spawn it as a worker "
                          "(--spawn NAME --kind pi).")
    # Model and effort: the starter's payload, otherwise the registry. Only a client that was started by
    # hand is asked through the options of its command line (never through the text of its prompt).
    from_argv = (None, None) if payload else next(
        (model_from(agent, p["cmd"]) for p in agent_procs if p["type"] == "agent" and p.get("cmd")), (None, None))
    entry["model"] = payload.get("model") or reg.get("model") or from_argv[0]
    effort = str(payload.get("effort") or reg.get("effort") or from_argv[1] or "").lower()
    entry["effort"] = effort if effort in core.EFFORTS else None
    ctx_state = None
    if ctx_key:
        stored = runs.read_ctx(run["bus_dir"], ctx_key)
        if stored:
            try:
                ctx_state = (stored, os.stat(runs.ctx_path(run["bus_dir"], ctx_key)).st_mtime)
            except OSError:
                ctx_state = (stored, None)
    conversation, source = conversation_evidence(situation, agent, block_id, agent_procs, ctx_state)
    entry.update(conversation_id=conversation or "", conversation_source=source or "")
    if block_id == own_block:
        entry["status"] = "self"  # parking is started from here: this turn does not count as work
    else:
        entry["status"] = turn_status(situation, session_id, block_id, agent, proc)
    return entry


def park_is_stale(situation, manifest, index, sessions):
    """Check ah01 activity and creation times of live run blocks missing from the snapshot."""
    parked = core._number(manifest.get("parked_ts"))
    if parked is None:
        return True
    cutoff = parked + FRESH_TOLERANCE_S
    known = {b["block_id"] for s in manifest["sessions"] for w in s["windows"] for b in w["blocks"]}
    for session in sessions:
        for window in session["windows"]:
            for block in situation.host.blocks_of(window):
                bid = block.get("block_id")
                if bid in known:
                    continue
                worker = index["worker"].get(bid)
                run = worker[0] if worker else index["conductor"].get(bid)
                if run:
                    stamps = [block.get("created_at"), run["manifest"].get("created_ts")]
                    # A Rex UUIDv7 carries its creation time even when inspect omits created_at.
                    try:
                        identifier = uuid.UUID(bid.removeprefix("block:"))
                    except ValueError:
                        identifier = None
                    if identifier and identifier.version == 7:
                        stamps.append((identifier.int >> 80) / 1000)
                    if worker:
                        stamps.append(worker[1].get("created_at"))
                    if any((core._number(x) or core.timestamp(x) or 0) > parked for x in stamps):
                        return True

    def changed(path):
        try:
            return os.lstat(path).st_mtime > cutoff
        except FileNotFoundError:
            return False  # a hook or registry writer atomically renamed this file

    for directory in index["runs"]:
        for parent, _, files in os.walk(directory):
            if changed(parent) or any(changed(os.path.join(parent, name)) for name in files):
                return True
    for folder in ("bindings", "hook-state"):
        directory = os.path.join(situation.state, folder)
        try:
            entries = os.scandir(directory)
        except FileNotFoundError:
            continue
        with entries:
            for entry in entries:
                if not entry.name.endswith(".json") or not changed(entry.path):
                    continue
                if folder == "bindings":
                    binding = read_json(entry.path) or {}
                    bound = runs.read_manifest(binding.get("bus_dir")) or {}
                    if bound.get("status") == "archived":
                        continue
                return True
    return False


def live_run_roles(situation, index):
    """Resolve all registered conversations before considering solo agents, even across --session."""
    roles = {}
    for bid in index["conductor"].keys() | index["worker"].keys():
        worker = index["worker"].get(bid)
        run = worker[0] if worker else index["conductor"][bid]
        manifest = run["manifest"]
        kind = "worker" if worker else "conductor"
        record = worker[1] if worker else manifest
        name = record.get("name", "") if worker else ""
        ctx = runs.read_ctx(run["bus_dir"], runs.ctx_key(kind, name, bid)) or {}
        if ctx.get("block_id") and ctx["block_id"] != bid:
            ctx = {}
        pane = hook_pane(situation, bid)
        agents = [record.get("agent")] if worker else [ctx.get("agent"), pane.get("agent"), record.get("agent")]
        agent = next((a for a in agents if a in core.VALID_AGENTS), None)
        role = dict(kind=kind, run_id=run["run_id"], bus_dir=run["bus_dir"], agent=agent,
                    model=record.get("model"), effort=record.get("effort"), worker_name=name)
        if not worker:
            role["mode"] = manifest.get("mode", "team")
        role["conversation_id"] = next((cid for evidence in (ctx, pane)
                                        if agent and evidence.get("agent") == agent
                                        and (cid := core.valid_conversation_id(evidence.get("session_id")))), "")
        if pane.get("agent") != agent:
            pane = {}
        if ctx.get("agent") != agent:
            ctx = {}
        roles[bid] = role, manifest, pane, ctx
    return roles


def live_cwd(home, pwd, agent, manifest, pane, ctx):
    def usable(path):
        return isinstance(path, str) and os.path.isabs(path) and os.path.isdir(path)

    if usable(pwd) and not _same_path(pwd, home):
        return pwd
    project, hooked = manifest.get("cwd"), pane.get("cwd")
    if agent == "claude":
        # The transcript's project key can identify an ancestor of the hook's subdirectory.
        transcript = ctx.get("transcript_path") or pane.get("transcript_path")
        if isinstance(transcript, str) and transcript:
            key = os.path.basename(os.path.dirname(transcript))
            for candidate in (hooked, project):
                while usable(candidate):
                    if re.sub(r"[^A-Za-z0-9]", "-", candidate) == key:
                        return candidate
                    parent = os.path.dirname(candidate)
                    if parent == candidate:
                        break
                    candidate = parent
        choices = (project, hooked)
    else:
        choices = (hooked, project)
    return next((p for p in choices if usable(p) and not _same_path(home, p)), home)


def live_viewer(situation, block, run):
    bid, label = block["block_id"], (block.get("label") or "").strip().lower()
    for kind, labels, path in (
        ("board", core.BOARD_LABELS, board_pane.state_file(bid, "json", situation.env)),
        ("gallery", core.GALLERY_LABELS, gallery.state_file(bid, situation.env)),
    ):
        state = read_json(path) or {}
        if state.get("block") not in (None, bid):
            state = {}
        if label not in labels and not state:
            continue
        shown = state.get("file")
        if not isinstance(shown, str) or not os.path.isabs(shown):
            shown = ""
            if run and kind == "board":
                shown = protocol.bus_file(run["bus_dir"], protocol.BOARD_FILE)
            elif run:
                path = os.path.join(run["bus_dir"], protocol.GALLERY_FILE)
                if run["manifest"].get("status") == "active" or os.path.isfile(path):
                    shown = path
        return {"kind": kind, kind + "_path": shown}
    return {}


def server_instance(situation):
    """Random id of this server run (server.status) or ''. A new id means: the server was restarted."""
    try:
        status = json.loads(situation.host.call(["rex", "--autostart=false", "api", "call", "server.status"]))
    except (HostError, ValueError):
        return ""
    return str(status.get("instance_id") or "") if isinstance(status, dict) else ""


def rex_sessions(situation, autostart=False, timeout=5.0):
    """All sessions of the server. Only with autostart=True may the question start a missing server."""
    args = ["--timeout", f"{int(timeout)}s", "session", "ls"] if autostart else ["--autostart=false", "session", "ls"]
    listing = situation.host.rex_json(args, timeout=timeout + 5.0)
    sessions = listing.get("sessions") if isinstance(listing, dict) else None
    if not isinstance(sessions, list):
        raise HostError(t("rex session ls: unexpected answer"))
    return [s for s in sessions if isinstance(s, dict) and s.get("session_id")]


def rex_inspect(situation, session_id):
    info = situation.host.rex_json(["--autostart=false", "session", "inspect", session_id], timeout=5.0)
    if not isinstance(info, dict) or not isinstance(info.get("windows"), list):
        raise HostError(t("rex session inspect: unexpected answer"))
    return info


def inventory(situation):
    """The park manifest as a dict. Read only: Rex, process table, runs, hook and client state.

    No question of the inventory may start a Rex server: a server that disappears in between is
    reported as an error and never brought up again by a query about one of its blocks."""
    host = situation.host
    allowed = getattr(host, "autostart", True)
    host.autostart = False
    try:
        return _inventory(situation)
    finally:
        host.autostart = allowed


def _inventory(situation):
    now = situation.now()
    own_block = situation.own_block()
    index = run_index(situation.state)
    table = process_table(situation.run, now)
    sessions = []
    for session in rex_sessions(situation):
        info = rex_inspect(situation, session["session_id"])
        windows = []
        for win in info["windows"]:
            if not isinstance(win, dict):
                continue
            rects = situation.host.rects_of(win)
            blocks = [block_entry(situation, session["session_id"], win.get("window_id") or "", block,
                                  rects.get(block.get("block_id")), table, index, own_block)
                      for block in situation.host.blocks_of(win) if isinstance(block, dict) and block.get("block_id")]
            windows.append({"window_id": win.get("window_id") or "", "label": win.get("label") or "",
                            "index": len(windows), "focused_block_id": win.get("focused_block_id") or "",
                            "cwd": next((b["cwd"] for b in blocks if b.get("cwd")), situation.home),
                            "blocks": blocks})
        sessions.append({"session_id": session["session_id"], "label": session.get("label") or info.get("label") or "",
                         "active_window_id": info.get("active_window_id") or "",
                         "cwd": next((w["cwd"] for w in windows), situation.home), "windows": windows})
    add_guessed(situation, sessions)
    return {"schema_version": SCHEMA_VERSION, "host": "rex", "parked_ts": now, "parked_at": runs.iso(now),
            "server_instance": server_instance(situation), "own_block": own_block,
            "launcher": core.launcher_path(), "process_table": bool(table), "sessions": sessions}


def agent_blocks(sessions):
    """(session, window, block) of all blocks with an agent, in manifest order."""
    return [(s, w, b) for s in sessions for w in s["windows"] for b in w["blocks"] if b["kind"] in AGENT_KINDS]


def add_guessed(situation, sessions):
    """Second pass for agents without a proven conversation id: the client's history in the block's folder.

    If several such blocks of the same client share a folder, the id stays empty for all of them. An id
    that is already taken never goes to a second block."""
    everyone = agent_blocks(sessions)
    taken = {b["conversation_id"] for _, _, b in everyone if b["conversation_id"]}
    pending = [b for _, _, b in everyone if not b["conversation_id"]]
    for block in pending:
        if block.get("mode") == "solo":
            continue  # never import a different conversation into an unbound Solo run
        if sum(1 for b in pending if (b["agent"], b["cwd"]) == (block["agent"], block["cwd"])) > 1:
            continue
        conversation, source = conversation_guess(situation, block["agent"], block["cwd"], block.get("start"), taken)
        if conversation:
            block.update(conversation_id=conversation, conversation_source=source)
            taken.add(conversation)
    duplicates = {}
    for _, _, block in everyone:
        if block["conversation_id"]:
            duplicates.setdefault((block["agent"], block["conversation_id"]), []).append(block)
    for group in duplicates.values():
        for block in group[1:] if len(group) > 1 else []:
            block["note"] = t("The same conversation id as block {block}: on resume only one of the two "
                              "opens the conversation.", block=group[0]["block_id"])


# ---------------------------------------------------------------------------
# --park: write, report, stop
# ---------------------------------------------------------------------------

def write_manifest(state, manifest, target=None):
    """Writes the manifest atomically with mode 0600. Without an explicit target also a timestamped
    copy, of which the last COPIES stay. Returns (path, path of the copy or None)."""
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    if target:
        runs.write_atomic(target, text, mode=0o600)
        return target, None
    folder = park_dir(state)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(manifest["parked_ts"]))
    copy, n = os.path.join(folder, f"rex-park-{stamp}.json"), 1
    while os.path.lexists(copy):
        n += 1
        copy = os.path.join(folder, f"rex-park-{stamp}-{n}.json")
    runs.write_atomic(copy, text, mode=0o600)
    runs.write_atomic(park_file(state), text, mode=0o600)
    copies = sorted((os.stat(os.path.join(folder, name)).st_mtime, name) for name in os.listdir(folder)
                    if COPY.match(name))
    for _, name in copies[:-COPIES]:
        try:
            os.unlink(os.path.join(folder, name))
        except OSError:
            pass
    try:
        os.unlink(os.path.join(folder, STATE_FILE))  # new park state: nothing has been resumed yet
    except OSError:
        pass
    return park_file(state), copy


def _temp_roots():
    """Folders the system may empty on a restart: /tmp, /private/tmp and the temp folder of Python."""
    roots = set() if _platform.IS_WINDOWS else {"/tmp", "/private/tmp"}
    try:
        roots.add(tempfile.gettempdir())
    except (OSError, RuntimeError):
        pass
    return sorted({_canonical(root) for root in roots})


def _in_temp(path, roots):
    real = _canonical(path)
    return any(real == root or real.startswith(root.rstrip(os.sep) + os.sep) for root in roots)


def _entries(path):
    """Number of entries in the folder that `path` really is (a symlink counts as its target, only read,
    never written): 0 if it is missing, empty, a broken link, no folder or unreadable."""
    try:
        real = os.path.realpath(path)
        if not os.path.isdir(real):
            return 0
        return len(os.listdir(real))
    except (OSError, ValueError):
        return 0


def tmp_work_warnings(manifest, env):
    """Work data of the parked runs that a restart would delete: a non-empty /tmp/ah01-work/<run-id> of
    ah01 0.2.17 or older, and a work root ($AH01_WORK_ROOT, or <state>/work when $AH01_STATE_DIR or
    $XDG_STATE_HOME lies in a temporary folder) whose real place is temporary and holds data. Symlinks are
    judged by their target, read only. Only a warning, it never stops --park and never frees a path for
    writing or deleting. Returns [{"path", "entries", "kind", "run_id"}]."""
    roots, out, seen = _temp_roots(), [], set()

    def covered(real):
        return real in seen or any(real.startswith(path.rstrip(os.sep) + os.sep) for path in seen)

    try:
        root = os.path.dirname(runs.work_dir("default", env))
    except (TypeError, ValueError):
        root = None
    if root and _in_temp(root, roots):
        count = _entries(root)
        if count:
            out.append({"path": root, "entries": count, "kind": "work_root", "run_id": None})
            seen.add(os.path.realpath(root))
    buses = {}
    for block in (b for s in manifest["sessions"] for w in s["windows"] for b in w["blocks"]):
        if block.get("bus_dir"):
            buses.setdefault(block["bus_dir"], block.get("run_id") or os.path.basename(block["bus_dir"]))
    for bus_dir, run_id in sorted(buses.items()):
        legacy = runs.legacy_work_dir(bus_dir)
        if legacy is None:   # Windows: the versions that worked there never ran on it
            continue
        real = os.path.realpath(legacy)
        if covered(real):
            continue
        count = _entries(legacy)
        if count:
            out.append({"path": legacy, "entries": count, "kind": "legacy", "run_id": run_id})
            seen.add(real)
    return out


def tmp_work_lines(warnings, env):
    """Report lines for tmp_work_warnings (empty if there are none)."""
    if not warnings:
        return []
    lines = [t("WARNING: work data in a temporary folder, a restart deletes it:")]
    for item in warnings:
        lines.append("  " + t("{path} (entries: {count})", path=item["path"], count=item["entries"]))
    lines.append("  " + t("Commit or move it before the restart, for example to {target}.",
                          target=runs.default_work_root(env)))
    return lines


def location(session, window, block):
    return (f"{session.get('label') or session['session_id']} / {window.get('label') or window['window_id']} / "
            f"{block['label'] or block['block_id']}")


def count(manifest):
    counts = {"sessions": len(manifest["sessions"]), "windows": 0, "blocks": 0, "conductor": 0, "worker": 0,
              "solo_agent": 0, "board": 0, "shell": 0, "other": 0, "without_id": 0}
    for session in manifest["sessions"]:
        counts["windows"] += len(session["windows"])
        for window in session["windows"]:
            for block in window["blocks"]:
                counts["blocks"] += 1
                counts[block["kind"]] = counts.get(block["kind"], 0) + 1
                if block["kind"] in AGENT_KINDS and not block.get("conversation_id"):
                    counts["without_id"] += 1
    return counts


def park_role(block):
    if block["kind"] == "conductor":
        return "ah01 Solo" if block.get("mode") == "solo" else t("conductor")
    if block["kind"] == "worker":
        return t("worker {name}", name=block.get("worker_name"))
    return t("free client")


def park_report(manifest, working, unclear, path, copy, dry, stopping, prog="ah01"):
    """Readable summary of --park: (lines of the report, lines about working and unclear blocks)."""
    c = count(manifest)
    lines = [t("{prog} --park: {sessions} sessions, {windows} windows, {blocks} blocks ({conductors} "
               "conductors, {workers} workers, {solo} solo agents, {boards} boards, {shells} shells/other)",
               prog=prog, sessions=c["sessions"], windows=c["windows"], blocks=c["blocks"],
               conductors=c["conductor"], workers=c["worker"], solo=c["solo_agent"], boards=c["board"],
               shells=c["shell"] + c["other"])]
    managed = sum(b.get("mode") == "solo" for _, _, b in agent_blocks(manifest["sessions"]))
    if managed:
        lines.append(t("Main clients in ah01 Solo: {count}. Solo agents outside ah01 are free clients.", count=managed))
    if c.get("gallery"):
        lines.append(t("Gallery panes: {count}", count=c["gallery"]))
    for session, window, block in agent_blocks(manifest["sessions"]):
        if block["conversation_id"]:
            conversation = f"{block['conversation_id']} ({block['conversation_source']})"
        else:
            conversation = t("NO conversation id: starts fresh on resume")
        lines.append(f"  {location(session, window, block)}: {park_role(block)} {block['agent']} "
                     f"[{block.get('status')}] {conversation}")
        if block.get("started_directly") and block["kind"] == "solo_agent":
            lines.append("    " + t("Note: the agent is the block's own command. Rex restarts it fresh after "
                                    "the restart; --resume-all replaces a still empty agy block automatically."))
        if block.get("note"):
            lines.append("    " + t("Note: {note}", note=block["note"]))
    if not manifest.get("process_table"):
        lines.append("  " + t("Note: ps could not be run. Model, effort and conversation ids come only from "
                              "Rex, the runs and the hook state."))
    if dry:
        lines.append(t("Dry run: nothing written, Rex keeps running."))
    elif copy:
        lines.append(t("Manifest: {path} (copy: {copy})", path=path, copy=copy))
    else:
        lines.append(t("Manifest: {path}", path=path))
    pending = []
    if working or unclear:
        pending.append(t("Rex is NOT stopped:") if stopping else t("Attention:"))
        pending += ["  " + t("still working: {location} ({agent})", location=location(s, w, b), agent=b["agent"])
                    for s, w, b in working]
        pending += ["  " + t("state unclear (query failed): {location}", location=location(s, w, b))
                    for s, w, b in unclear]
        pending.append("  " + t("Wait for the turn to end and park again, or park anyway with --force."))
    return lines, pending


def options(argv, allowed, with_value, usage):
    """Reads the options of a verb: switches from `allowed`, value options from `with_value`."""
    opts, i = {}, 0
    while i < len(argv):
        arg = argv[i]
        name = next((n for n in with_value if core.is_option(arg, n)), None)
        if name:
            opts[name], i = core.option_value(argv, i, name)
        elif arg in allowed:
            opts[arg], i = True, i + 1
        else:
            raise UsageError(t("Usage: {usage}", usage=usage), 2)
    return opts


def cmd_park(prog, argv, situation=None, out=None):
    """`--park [--no-stop] [--force] [--dry-run] [--file <PATH>] [--json]`. Exit 0, or 1 if an agent is
    still working (without --force) and the server is therefore not stopped."""
    opts = options(argv, ("--no-stop", "--force", "--dry-run", "--json"), ("--file",), f"{prog} {PARK_USAGE}")
    situation = situation or Situation()
    out = out or sys.stdout
    worker = (situation.env.get("AH01_WORKER") or "").strip()
    if worker:
        # Hard host guard: a worker never parks or stops the Rex server, whatever the flags say.
        msg = t("Refused: {prog} --park cannot be run from an ah01 worker ({worker}). "
                "Only the user or conductor may park and stop the Rex server.", prog=prog, worker=worker)
        if opts.get("--json"):
            print(json.dumps({"ok": False, "error": msg, "stops": False, "worker": worker},
                             ensure_ascii=False, indent=2), file=out)
        else:
            print(msg, file=sys.stderr)
        return 1
    dry = bool(opts.get("--dry-run")) or runs.dry_run(situation.env)
    manifest = inventory(situation)
    everyone = agent_blocks(manifest["sessions"])
    working = [(s, w, b) for s, w, b in everyone if b.get("status") in WORKING]
    unclear = [(s, w, b) for s in manifest["sessions"] for w in s["windows"] for b in w["blocks"]
               if b.get("status") == "error"]
    blocked = bool(working or unclear) and not opts.get("--force")
    stopping = not dry and not opts.get("--no-stop")
    path, copy = (os.path.abspath(os.path.expanduser(opts["--file"])) if opts.get("--file")
                  else park_file(situation.state)), None
    if not dry:
        try:
            path, copy = write_manifest(situation.state, manifest, path if opts.get("--file") else None)
        except OSError as exc:
            raise HostError(t("The park manifest cannot be written ({error}). Rex was not stopped.", error=exc))
    stops = stopping and not blocked
    lines, pending = park_report(manifest, working, unclear, path, copy, dry, stopping, prog)
    tmp_work = tmp_work_warnings(manifest, situation.env)
    lines += tmp_work_lines(tmp_work, situation.env)
    if stops:
        lines.append(t("The Rex server is being stopped now. After the restart: {prog} --resume-all", prog=prog))
    elif not dry and not blocked:
        lines.append(t("Rex keeps running (--no-stop). Resume: {prog} --resume-all", prog=prog))
    if opts.get("--json"):
        print(json.dumps({"ok": not blocked, "dry_run": dry, "file": path, "copy": copy,
                          "stops": stops, "counts": count(manifest),
                          "working": [dict(location=location(s, w, b), session_id=s["session_id"],
                                           window_id=w["window_id"], block_id=b["block_id"], agent=b["agent"])
                                      for s, w, b in working],
                          "unclear": [dict(location=location(s, w, b), block_id=b["block_id"])
                                      for s, w, b in unclear],
                          "tmp_work_warnings": tmp_work,
                          "manifest": manifest}, ensure_ascii=False, indent=2), file=out)
    else:
        # With --force, working agents are only a note in the report, otherwise the reason for exit 1 on stderr.
        print("\n".join(lines + ([] if blocked else pending)), file=out)
        if blocked:
            print("\n".join(pending), file=sys.stderr)
    out.flush()
    sys.stderr.flush()
    if stops:
        # If --park itself runs in a Rex block, this process ends with the server. Therefore last.
        situation.host.call(["rex", "--autostart=false", "server", "stop"], timeout=60.0)
    return 1 if blocked else 0


# ---------------------------------------------------------------------------
# State of the resume, and intercepting an ah01 block that Rex restarted itself
# ---------------------------------------------------------------------------

def read_raw_state(state, manifest):
    """The whole resume state that belongs to manifest['parked_ts'], otherwise an empty skeleton."""
    stored = read_json(os.path.join(park_dir(state), STATE_FILE)) or {}
    if stored.get("parked_ts") != manifest.get("parked_ts") or not isinstance(stored.get("blocks"), dict):
        return {"parked_ts": manifest.get("parked_ts"), "blocks": {}}
    return stored


def read_state(state, manifest):
    """Blocks of this park state that are already resumed or invalidated: {block_id: {...}}."""
    return dict(read_raw_state(state, manifest)["blocks"])


def note_state(state, manifest, block_id, status, now=None, target_block=None, server_instance=""):
    """Records that a parked block is dealt with (including replacement block and restore instance)."""
    try:
        now_ts = time.time() if now is None else now
        raw = read_raw_state(state, manifest)
        blocks = dict(raw["blocks"])
        before = blocks.get(block_id) if isinstance(blocks.get(block_id), dict) else {}
        entry = {"status": status, "ts": now_ts}
        effective_target = target_block or before.get("target_block")
        if effective_target:
            entry["target_block"] = effective_target
        blocks[block_id] = entry
        data = {"parked_ts": manifest.get("parked_ts"), "blocks": blocks}
        parked_instance = manifest.get("server_instance") or ""
        if raw.get("restore_instance"):
            data["restore_instance"] = raw["restore_instance"]
            if isinstance(raw.get("restore_started_ts"), (int, float)):
                data["restore_started_ts"] = raw["restore_started_ts"]
        elif server_instance and server_instance != parked_instance:
            data["restore_instance"] = server_instance
            data["restore_started_ts"] = now_ts
        runs.write_atomic(os.path.join(park_dir(state), STATE_FILE),
                          json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        return True
    except OSError:
        return False


def _find_parked_block(manifest, block_id):
    for session in manifest.get("sessions") or []:
        for window in session.get("windows") or []:
            for block in window.get("blocks") or []:
                if block.get("block_id") == block_id:
                    return session, window, block
    return None, None, None


def invalidate_parked_block(adapter, state, ctx, reason="invalidated"):
    """Marks a parked block as dealt with for good (for example on --fresh or --resume-session)."""
    manifest = read_json(park_file(state))
    block_id = (ctx or {}).get("block_id")
    if not manifest or not block_id or _find_parked_block(manifest, block_id)[2] is None:
        return False
    now_ts = getattr(adapter, "_now", time.time)()
    instance = server_instance(Situation(host=adapter, env=adapter.env, now=lambda: now_ts))
    return note_state(state, manifest, block_id, reason, now=now_ts, server_instance=instance)


def _valid_parked_context(adapter, state, ctx):
    """Checks manifest age, restore instance, restore window, session/label and window for a start."""
    manifest = read_json(park_file(state))
    ctx = ctx or {}
    block_id = ctx.get("block_id")
    if not manifest or not block_id or not manifest.get("server_instance"):
        return None
    now_ts = getattr(adapter, "_now", time.time)()
    parked_ts = manifest.get("parked_ts")
    if (not isinstance(parked_ts, (int, float))
            or now_ts < parked_ts - FRESH_TOLERANCE_S
            or now_ts - parked_ts > LAUNCHER_MAX_AGE_S):
        return None
    parked_session, parked_window, entry = _find_parked_block(manifest, block_id)
    if not entry or entry.get("kind") not in ("conductor", "worker"):
        return None
    ctx_session = ctx.get("session_id") or ""
    ctx_window = ctx.get("window_id") or ""
    if ((ctx_session and ctx_session != parked_session.get("session_id"))
            or (ctx_window and ctx_window != parked_window.get("window_id"))):
        return None
    raw_state = read_raw_state(state, manifest)
    if block_id in raw_state["blocks"]:
        return None
    situation = Situation(host=adapter, env=adapter.env, now=lambda: now_ts)
    instance_now = server_instance(situation)
    if not instance_now or instance_now == manifest["server_instance"]:
        return None
    restore_instance = raw_state.get("restore_instance") or ""
    restore_start = raw_state.get("restore_started_ts")
    if restore_instance and restore_instance != instance_now:
        return None
    if isinstance(restore_start, (int, float)) and now_ts - restore_start > RESTORE_WINDOW_S:
        return None
    try:
        info = rex_inspect(situation, parked_session["session_id"])
    except HostError:
        return None
    if parked_session.get("label") and info.get("label") and info.get("label") != parked_session.get("label"):
        return None
    window_now = next((w for w in info.get("windows") or [] if isinstance(w, dict)
                       and any(b.get("block_id") == block_id for b in adapter.blocks_of(w))), None)
    if window_now is None or window_now.get("window_id") != parked_window.get("window_id"):
        return None
    return manifest, parked_session, parked_window, entry, now_ts, instance_now


def parked_solo_bus(adapter, state, ctx):
    """Only reconnect to a parked Solo run after a verified change of server instance."""
    hit = _valid_parked_context(adapter, state, ctx)
    if not hit:
        return None
    entry = hit[3]
    if entry.get("kind") != "conductor" or entry.get("mode") != "solo":
        return None
    problem = run_problem(entry, state)
    if problem:
        raise UsageError(problem)
    return entry["bus_dir"]


def parked_conversation(adapter, state, ctx, kind, worker, bus_dir, consume=True):
    """Conversation id for an ah01 start in a parked block during the direct restore, otherwise None."""
    if not bus_dir:
        return None
    hit = _valid_parked_context(adapter, state, ctx)
    if not hit:
        return None
    manifest, _, _, entry, now_ts, instance_now = hit
    if "mode" in entry and entry["mode"] != (runs.read_manifest(bus_dir) or {}).get("mode", "team"):
        return None
    if entry.get("kind") != ("worker" if worker else "conductor"):
        return None
    if (entry.get("agent") != kind or (entry.get("worker_name") or "") != (worker or "")
            or not _same_path(entry.get("bus_dir") or "", bus_dir)):
        return None
    conversation = core.valid_conversation_id(entry.get("conversation_id"))
    if not conversation:
        return None
    if consume:
        note_state(state, manifest, (ctx or {}).get("block_id"), "taken_by_start", now=now_ts,
                   server_instance=instance_now)
    return conversation


# ---------------------------------------------------------------------------
# --resume-all: split geometry and resuming
# ---------------------------------------------------------------------------

def split_ratio(new_share):
    """Percentage of the new block for `rex split --ratio`, an integer limited to 10..90."""
    value = float(new_share) * 100.0 if float(new_share) <= 1.0 else float(new_share)
    return max(10, min(90, int(round(value))))


def _norm_rect(rect):
    if not isinstance(rect, dict):
        return None
    try:
        x = float(rect["x"])
        y = float(rect["y"])
        w = float(rect["w"] if "w" in rect else rect["width"])
        h = float(rect["h"] if "h" in rect else rect["height"])
    except (KeyError, TypeError, ValueError):
        return None
    return (x, y, w, h) if w > 0 and h > 0 else None


def _outline(elements):
    x0 = min(r[0] for _, r in elements)
    y0 = min(r[1] for _, r in elements)
    x1 = max(r[0] + r[2] for _, r in elements)
    y1 = max(r[1] + r[3] for _, r in elements)
    return (x0, y0, max(1e-6, x1 - x0), max(1e-6, y1 - y0))


def _build_split_tree(elements):
    """Reconstructs the binary split tree recursively from [(block, (x, y, w, h)), ...].

    A leaf is {"leaf": block, "box": box}, a node {"axis": "x"|"y", "before", "after", "box"}."""
    if len(elements) == 1:
        block, box = elements[0]
        return {"leaf": block, "box": box}
    box = _outline(elements)
    by_x = sorted(elements, key=lambda e: (e[1][0], e[1][1]))
    max_right = by_x[0][1][0] + by_x[0][1][2]
    for i in range(1, len(by_x)):
        if by_x[i][1][0] >= max_right - SPLIT_TOL:
            return {"axis": "x", "before": _build_split_tree(by_x[:i]), "after": _build_split_tree(by_x[i:]),
                    "box": box}
        max_right = max(max_right, by_x[i][1][0] + by_x[i][1][2])
    by_y = sorted(elements, key=lambda e: (e[1][1], e[1][0]))
    max_bottom = by_y[0][1][1] + by_y[0][1][3]
    for i in range(1, len(by_y)):
        if by_y[i][1][1] >= max_bottom - SPLIT_TOL:
            return {"axis": "y", "before": _build_split_tree(by_y[:i]), "after": _build_split_tree(by_y[i:]),
                    "box": box}
        max_bottom = max(max_bottom, by_y[i][1][1] + by_y[i][1][3])
    axis = "x" if box[2] >= box[3] else "y"
    ordered = by_x if axis == "x" else by_y
    middle = len(ordered) // 2
    return {"axis": axis, "before": _build_split_tree(ordered[:middle]), "after": _build_split_tree(ordered[middle:]),
            "box": box}


def _first_leaf(node):
    while "leaf" not in node:
        node = node["before"]
    return node["leaf"]


def _all_leaves(node):
    if "leaf" in node:
        return [node["leaf"]]
    return _all_leaves(node["before"]) + _all_leaves(node["after"])


def _present_leaves(node, assigned):
    if "leaf" in node:
        bid = node["leaf"]["block_id"]
        return [(node["leaf"], node["box"], assigned[bid][0])] if bid in assigned else []
    return _present_leaves(node["before"], assigned) + _present_leaves(node["after"], assigned)


def _choose_anchor(present, axis, anchor_is_before):
    """Picks the existing neighbour block that lies directly at the cut edge as the split anchor."""
    if axis == "x":
        if anchor_is_before:
            return max(present, key=lambda p: (round(p[1][0] + p[1][2], 3), round(p[1][3], 3), -p[1][1]))[2]
        return max(present, key=lambda p: (-round(p[1][0], 3), round(p[1][3], 3), -p[1][1]))[2]
    if anchor_is_before:
        return max(present, key=lambda p: (round(p[1][1] + p[1][3], 3), round(p[1][2], 3), -p[1][0]))[2]
    return max(present, key=lambda p: (-round(p[1][1], 3), round(p[1][2], 3), -p[1][0]))[2]


def _start_argv(situation, block, launcher):
    """The argv for a launch, or None (shell, other, a board without a known file)."""
    kind, conversation = block["kind"], core.valid_conversation_id(block.get("conversation_id"))
    if kind in ("board", "gallery"):
        path = block.get(kind + "_path")
        return [launcher, "--" + kind, path] if path else None
    if kind not in AGENT_KINDS:
        return None
    effort = block.get("effort") if block.get("effort") in core.EFFORTS else None
    if kind == "solo_agent":
        if block.get("agent") in WORKER_ONLY_AGENTS:
            # Pi opened by hand: nothing proves its provider and model, and it may not even be enabled. It is
            # never started automatically (and build_agent_argv refuses Pi without provider/model anyway).
            return None
        return core.build_agent_argv(block["agent"], "", block.get("model"), effort,
                                     resume_id=conversation)
    solo = kind == "conductor" and block.get("mode") == "solo"
    argv = [launcher, "--solo"] if solo else [launcher]
    argv += (["--worker", block["worker_name"], "--kind", block["agent"]] if kind == "worker"
             else ["--agent", block["agent"]])
    argv += (["--model", block["model"]] if block.get("model") else []) + (["--effort", effort] if effort else [])
    if block.get("memory_disabled") or core.memory_disabled(block["bus_dir"], situation.env):
        argv.append("--no-memory")
    argv += ["--bus", block["bus_dir"]]
    if conversation:
        argv += ["--resume-session", conversation]
    elif solo or block.get("live"):
        argv.append("--fresh")  # keep an older park manifest from supplying a different conversation
    return argv


def _windows_argv(argv, env):
    """Do not leave executable lookup to a project's working directory."""
    if not ntpath.isabs(argv[0]):
        binary = _platform.find_exe(_basename(argv[0]), env)
        if not binary:
            raise HostError(f"{argv[0]}: " + t("not installed"))
        argv = [binary, *argv[1:]]
    error = core.windows_agent_error(argv)
    if error:
        raise HostError(error)
    return argv


def _shell(proc):
    for part in (proc.get("foreground"), proc.get("child"), *(proc.get("ancestors") or [])):
        if isinstance(part, dict):
            for field in ("name", "argv0"):
                name = _basename(str(part.get(field) or "")).lstrip("-").lower()
                if name in SHELLS:
                    return name
    return ""


def _windows_line(shell, cwd, argv):
    """Only for existing shells. Pass one CRT argument string through PowerShell 5.1 unchanged."""
    if any(re.search(r"[\x00-\x1f]", arg) for arg in [cwd, *argv]):
        raise HostError("Cannot type control characters into a shell.")
    if shell == "cmd":
        # cmd expands environment variables even in double quotes. Never interpolate such input.
        if any(re.search(r'["%!]', arg) for arg in [cwd, *argv]):
            raise HostError("Cannot pass these arguments safely through cmd.exe.")
        parts = [f'cd /d "{cwd}"'] if cwd else []
        if argv:
            def quote(arg):
                return '"' + arg + "\\" * (len(arg) - len(arg.rstrip("\\"))) + '"'
            parts.append(" ".join(map(quote, argv)))
        return " && ".join(parts)
    if shell not in ("pwsh", "powershell"):
        raise HostError("Cannot identify a PowerShell or cmd.exe prompt.")

    def literal(value):
        # PowerShell also treats typographic apostrophes as delimiters.
        if re.search(r"[\u2018-\u201b]", value):
            raise HostError("Cannot type typographic quotes into PowerShell.")
        return "'" + value.replace("'", "''") + "'"

    if not argv:
        return "Set-Location -LiteralPath " + literal(cwd)
    line = "Start-Process -NoNewWindow -Wait -FilePath " + literal(argv[0])
    if cwd:
        line += " -WorkingDirectory " + literal(cwd)
    if len(argv) > 1:
        line += " -ArgumentList " + literal(subprocess.list2cmdline(argv[1:]))
    return line


def start_command(situation, block, launcher, shell="powershell"):
    """Line for an existing shell. A new Windows split instead takes _start_argv directly."""
    argv = _start_argv(situation, block, launcher)
    if not argv:
        return None
    cwd = block.get("cwd") if block["kind"] in AGENT_KINDS else ""
    cwd = cwd if cwd and os.path.isdir(cwd) else ""
    if _platform.IS_WINDOWS:
        return _windows_line(shell, cwd, _windows_argv(argv, situation.env))
    return (f"cd {shlex.quote(cwd)} && " if cwd else "") + shlex.join(argv)


def agy_user_inputs(situation, conv_id):
    """Number of USER_INPUT steps of a fully readable agy transcript, otherwise None (unknown/unreadable)."""
    conv_id = core.valid_conversation_id(conv_id)
    if not conv_id:
        return None
    path = situation.path(".gemini", "antigravity-cli", "brain", conv_id, ".system_generated", "logs",
                          "transcript.jsonl")
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            inputs, events = 0, 0
            for raw in handle:
                line = raw.strip()
                if not line:
                    continue
                data = json.loads(line)
                if not isinstance(data, dict) or not isinstance(data.get("type"), str) or not data["type"].strip():
                    return None
                events += 1
                if data["type"] == "USER_INPUT":
                    inputs += 1
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return inputs if events > 0 else None


def run_problem(block, state):
    """Reason why this ah01 block is not started, or None: its run is missing or has no readable manifest."""
    if block["kind"] not in ("conductor", "worker"):
        return None
    bus_dir = block.get("bus_dir") or ""
    is_run = _is_run(bus_dir, state)
    manifest = runs.read_manifest(bus_dir)
    if not bus_dir or (is_run and manifest is None) or (not is_run and not os.path.isdir(bus_dir)):
        return t("The run {run} is missing or has no readable manifest.", run=bus_dir or "?")
    mode = (manifest or {}).get("mode", "team")
    if mode not in ("solo", "team") or block.get("mode", mode) != mode or (mode == "solo" and block["kind"] == "worker"):
        return t("Run mode conflicts with restore data.")
    if mode == "solo":
        if runs.pid_alive(manifest.get("conductor_pid")):
            return t("Error: this AH01 Solo run already has a live owner.")
        block["mode"] = mode
    return None


def bind_run(situation, block, session_id, window_id, block_id, old_window):
    """Writes the new Rex ids into the run: manifest and window binding (conductor) or registry (worker)."""
    bus_dir = block["bus_dir"]
    if block["kind"] == "conductor":
        if not _is_run(bus_dir, situation.state):
            return
        fields = {"session_id": session_id, "window_id": window_id, "conductor_block_id": block_id, "host": "rex"}
        manifest = runs.read_manifest(bus_dir) or {}
        if manifest.get("status") != "archived":  # an archived run is reactivated by the launcher itself
            fields["status"] = "active"
        runs.update_manifest(bus_dir, **fields)
        runs.write_binding(situation.state, window_id, block.get("run_id") or os.path.basename(bus_dir),
                           bus_dir, session_id)
        if old_window and old_window != window_id:
            old = runs.read_binding(situation.state, old_window)
            if old and os.path.realpath(old["bus_dir"]) == os.path.realpath(bus_dir):
                try:
                    os.unlink(runs.binding_path(situation.state, old_window))
                except OSError:
                    pass
        return
    old_block = block["block_id"]

    def move(reg):
        entry = reg.pop(old_block, None) if old_block != block_id else reg.get(block_id)
        entry = dict(entry) if isinstance(entry, dict) else {
            "name": block["worker_name"], "agent": block["agent"], "model": block.get("model"),
            "effort": block.get("effort"), "created_at": situation.now()}
        entry.update(block_id=block_id, window_id=window_id)
        entry.pop("pid", None)
        # A direct split can report its new PID before the parent receives the Rex response.
        if _platform.IS_WINDOWS and old_block != block_id and isinstance(reg.get(block_id), dict):
            entry.update(reg[block_id])
        reg[block_id] = entry

    core.registry_update(bus_dir, move)


class Resume:
    """One run of --resume-all: finds or builds sessions, windows and blocks and resumes the agents."""

    def __init__(self, situation, manifest, dry=False):
        self.situation, self.manifest, self.dry = situation, manifest, dry
        self.host = situation.host
        # A preview never starts the Rex server: starting it would already set off its session restore.
        # So in a dry run every Rex call of this host forbids the autostart, also the questions about a
        # block that already exists (process, folder). Only the real run may start Rex.
        self.host.autostart = not dry
        self.entries = []        # report per block
        self.warnings = []
        self.block_map = {}      # parked block id -> today's block id
        self.launcher = core.launcher_path()
        self.table = {}
        self.direct = {}    # new Windows split id -> argv already started by Rex
        self.instance = ""
        self.source = "park"
        self.source_note = ""
        self.server_new = False
        self.new_count = 0
        self._own_session = None  # session of the calling block, asked once (own_session)

    # -- Rex ---------------------------------------------------------------

    def rex(self, args, command=(), timeout=10.0):
        return self.host.rex_json(args, command, timeout=timeout)

    def placeholder(self, kind):
        self.new_count += 1
        return f"{kind}:new{self.new_count}"

    def new_session(self, session, window):
        """Creates a missing session with its first window. Returns (session_id, info)."""
        if self.dry:
            sid = self.placeholder("session")
            return sid, {"session_id": sid, "windows": []}
        before = {s["session_id"] for s in rex_sessions(self.situation)}
        args = ["session", "new"] + ([session["label"]] if session.get("label") else [])
        args += ["-c", self.folder(window.get("cwd") or session.get("cwd"))]
        if window.get("label"):
            args += ["--window", window["label"][:128]]
        answer = self.rex(args)
        sid = answer.get("session_id") if isinstance(answer, dict) else None
        if not sid:
            sid = next((s["session_id"] for s in rex_sessions(self.situation) if s["session_id"] not in before),
                       None)
        if not sid:
            raise HostError(t("rex session new for {label!r} returned no session id.", label=session.get("label")))
        return sid, rex_inspect(self.situation, sid)

    def new_window(self, session_id, window):
        """Creates a missing window. Returns (window_id, first block id)."""
        if self.dry:
            return self.placeholder("window"), self.placeholder("block")
        args = ["window", "new", "-s", session_id] + ([window["label"][:128]] if window.get("label") else [])
        args += ["--focus=false", "-c", self.folder(window.get("cwd"))]
        answer = self.rex(args)
        try:
            return answer["window_id"], answer["block_ids"][0]
        except (KeyError, IndexError, TypeError):
            raise HostError(t("rex window new for {label!r} returned no ids.", label=window.get("label")))

    def new_block(self, session_id, anchor, block, direction, ratio=50):
        """Creates a missing block as a split next to the anchor, in the parked folder, with label and --ratio."""
        command = None
        if _platform.IS_WINDOWS and block["kind"] in ORDER:
            problem = run_problem(block, self.situation.state)
            if problem:
                raise HostError(problem)
            command = _start_argv(self.situation, block, self.launcher)
            if command:
                command = _windows_argv(command, self.situation.env)
                # The actual target id only exists after Rex starts the command. Reserve the
                # parked split before that call too, so two simultaneous restores cannot start it.
                if not self.claim_start("split:" + block["block_id"]):
                    raise HostError(t("Just started, the agent is still coming up."))
        if self.dry:
            target = self.placeholder("block")
        else:
            args = ["split", "-s", session_id, "-b", anchor, f"--split={direction}", "--focus=false"]
            if ratio is not None:
                args += ["--ratio", str(split_ratio(ratio))]
            if block.get("label"):
                args += ["--label", block["label"]]
            args += ["-c", self.folder(block.get("cwd"))]
            if command:
                args += ["--shell=none", "--keep-open"]
            answer = self.rex(args, command or ())
            try:
                target = answer["block_ids"][0]
            except (KeyError, IndexError, TypeError):
                raise HostError(t("rex split for block {label!r} returned no id.",
                                  label=block.get("label") or block["block_id"]))
        if command:
            self.direct[target] = command
        return target

    def folder(self, cwd):
        return cwd if cwd and os.path.isdir(cwd) else self.situation.home

    def block_state(self, session_id, block_id, wait=False):
        """(process information, state) of a block. With wait=True a shell that is only just starting
        (block just created, server just started) gets up to three seconds."""
        proc, state = {}, "dead"
        own = block_id == self.situation.own_block()
        for attempt in range(16 if wait else 1):
            proc = self.situation.block_call(session_id, block_id, "process")
            state = block_state(proc, self.table)
            if state in ("shell", "agent", "board", "gallery") or own:
                break  # this call runs in the own block: waiting changes nothing about that
            if wait and attempt < 15:
                self.host._sleep(0.2)
        return proc, state

    def send(self, session_id, block_id, text):
        """Types a line into the block's shell and sends Enter after it."""
        self.host.call(["rex", "send", "-s", session_id, "-b", block_id, text], timeout=5.0)
        self.host.call(["rex", "send-key", "-s", session_id, "-b", block_id, "enter"], timeout=5.0)

    # -- Flow ----------------------------------------------------------------

    def claim_start(self, target):
        """Reserve the actual target before sending. Concurrent calls and either source share this lock."""
        if not self.instance:
            if self.dry:
                return True
            raise HostError(t("Cannot identify the Rex server instance for a safe restart."))
        folder = park_dir(self.situation.state)
        path = os.path.join(folder, "recent-sends.json")
        now = self.situation.now()

        def recent():
            state = read_json(path) or {}
            if state.get("server_instance") != self.instance:
                return {}
            blocks = state.get("blocks")
            if not isinstance(blocks, dict):
                raise HostError(t("Could not read the recent block starts."))
            return {bid: ts for bid, ts in blocks.items()
                    if isinstance(ts, (int, float)) and now - ts < JUST_SENT_S}

        if self.dry:
            return target not in recent()
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            with runs.locked_run(folder) as locked:
                if not locked:
                    raise OSError(folder)
                blocks = recent()
                if target in blocks:
                    return False
                blocks[target] = now
                runs.write_atomic(path, json.dumps({"server_instance": self.instance, "blocks": blocks}))
                return True
        except OSError as exc:
            raise HostError(t("Could not record the block start ({error}).", error=exc)) from exc

    def run(self, only_session=None, automatic=False):
        index = run_index(self.situation.state)
        try:
            present = rex_sessions(self.situation, autostart=not self.dry, timeout=45.0)
        except HostError as exc:
            if not self.dry:
                raise
            if self.manifest is None:
                raise HostError(t("No park manifest and Rex is unavailable. A dry run never starts Rex ({error}).",
                                  error=exc)) from exc
            present = []
            self.warnings.append(t("Rex is not running and a dry run never starts it ({error}). The preview "
                                   "lists every parked session as to be created; what Rex restores by "
                                   "itself at its start is not known yet.", error=exc))
        self.instance = server_instance(self.situation)
        self.table = process_table(self.situation.run, self.situation.now())
        inspected = {}
        if automatic:
            for session in present:
                sid = session["session_id"]
                info = rex_inspect(self.situation, sid)
                inspected[sid] = dict(info, session_id=sid, label=session.get("label") or info.get("label") or "")
            stale = bool(self.manifest and present and
                         park_is_stale(self.situation, self.manifest, index, inspected.values()))
            if self.manifest is None or stale:
                self.source = "live"
                self.host.autostart = False
                if stale:
                    self.source_note = t("The park manifest is out of date. Using the current Rex blocks.")
                self.live_sessions(inspected.values(), index, only_session)
                return self
        parked_instance = self.manifest.get("server_instance") or ""
        self.server_new = bool(parked_instance and self.instance and self.instance != parked_instance)
        chosen = [s for s in self.manifest.get("sessions") or []
                  if not only_session or only_session in (s.get("session_id"), s.get("label"))]
        if only_session and not chosen:
            raise HostError(t("The park manifest knows no session {session!r}.", session=only_session))
        for session in chosen:
            try:
                self.session(session, present, inspected)
            except HostError as exc:
                self.warnings.append(t("Session {session}: {error}",
                                       session=session.get("label") or session.get("session_id"), error=exc))
        return self

    def live_sessions(self, sessions, index, only_session):
        roles = live_run_roles(self.situation, index)
        taken = {role["conversation_id"] for role, *_ in roles.values() if role["conversation_id"]}
        chosen = [s for s in sessions if not only_session or only_session in (s.get("label"), s["session_id"])]
        if only_session and not chosen:
            raise HostError(t("Rex has no session {session!r}.", session=only_session))
        for session in chosen:
            for window in session["windows"]:
                run = run_of_window(self.situation.state, index, window["window_id"])
                blocks = []
                for raw in self.host.blocks_of(window):
                    bid = raw["block_id"]
                    block = dict(block_id=bid, label=raw.get("label") or "", kind="other", live=True)
                    if (raw.get("flavor") or "").startswith(TERMINAL):
                        block.update(kind="shell")
                        role = roles.get(bid)
                        block.update(live_viewer(self.situation, raw, run) or (role[0] if role else {}))
                    blocks.append(block)
                for block in sorted(blocks, key=lambda b: ORDER.get(b["kind"], 9)):
                    bid = block["block_id"]
                    self.block_map[bid] = bid
                    try:
                        self.live_block(session, window, block, roles.get(bid), taken)
                    except HostError as exc:
                        self.report(session, window, block, "error", str(exc))

    def live_block_state(self, sid, bid):
        proc, state = self.block_state(sid, bid)
        if state == "busy" and bid == self.situation.own_block():
            # This CLI or its Rex query can be in the foreground of its own shell.
            chain = [p for p in (proc.get("child"), *(proc.get("ancestors") or []), proc.get("foreground"))
                     if isinstance(p, dict)]
            from_shell = any(p.get("pid") == os.getppid() and is_shell(p) for p in chain)
            if from_shell and any(p.get("pid") == os.getpid() for p in chain):
                state = "shell"
        return proc, state

    def skip_occupied(self, session, window, block, state):
        if state in ("agent", "board", "gallery"):
            if block["kind"] == "shell":
                block["kind"] = state
            self.report(session, window, block, "already_running")
        elif state == "busy":
            self.report(session, window, block, "busy", t("Another program is running in the block. Nothing was sent."))
        else:
            self.report(session, window, block, "untouched")

    def live_block(self, session, window, block, role, taken):
        sid, bid = session["session_id"], block["block_id"]
        if block["kind"] == "other":
            return self.report(session, window, block, "untouched")
        proc, state = self.live_block_state(sid, bid)
        if state != "shell":
            return self.skip_occupied(session, window, block, state)
        if role:
            _, manifest, pane, ctx = role
        else:
            manifest, pane, ctx = {}, hook_pane(self.situation, bid), {}
        if block["kind"] == "shell":
            seen = core._number(pane.get("seen"))
            conversation = core.valid_conversation_id(pane.get("session_id"))
            cwd = pane.get("cwd")
            if (pane.get("agent") not in SKILL_HOOK_AGENTS or not conversation or conversation in taken
                    or seen is None or not 0 <= self.situation.now() - seen <= LAUNCHER_MAX_AGE_S
                    or not isinstance(cwd, str) or not os.path.isabs(cwd) or not os.path.isdir(cwd)):
                return self.report(session, window, block, "untouched")
            block.update(kind="solo_agent", agent=pane["agent"], conversation_id=conversation)
            taken.add(conversation)
        if block["kind"] in AGENT_KINDS:
            problem = run_problem(block, self.situation.state)
            if problem:
                return self.report(session, window, block, "refused", problem)
            if not block.get("agent"):
                return self.report(session, window, block, "refused", t("No known agent for this run block."))
            try:
                pwd = self.situation.block_call(sid, bid, "pwd")
            except HostError:
                pwd = {}
            if block["kind"] == "conductor":
                pane, ctx = {}, {}  # the conductor's fallback is the run's project directory
            block["cwd"] = live_cwd(self.situation.home, folder_of(pwd, proc, ""), block["agent"], manifest, pane, ctx)
        command = start_command(self.situation, block, self.launcher, _shell(proc))
        if not command:
            return self.report(session, window, block, "untouched", t("no command known"))
        if not self.dry:
            current, state = self.live_block_state(sid, bid)
            if state != "shell":
                return self.skip_occupied(session, window, block, state)
            if _platform.IS_WINDOWS and _shell(current) != _shell(proc):
                raise HostError("The shell changed before resume.")
        if not self.claim_start(bid):
            return self.report(session, window, block, "already_running", t("Just started, the agent is still coming up."))
        if not self.dry:
            self.send(sid, bid, command)
        status = "started_fresh" if block["kind"] in AGENT_KINDS and not block.get("conversation_id") else "resumed"
        self.report(session, window, block, status, command)

    def session(self, session, present, inspected):
        ids = {s["session_id"] for s in present}
        same_label = [s["session_id"] for s in present
                      if session.get("label") and s.get("label") == session["label"]]
        new = False
        if session["session_id"] in ids:
            sid = session["session_id"]
            info = inspected.get(sid) or rex_inspect(self.situation, sid)
        elif len(same_label) == 1:
            sid = same_label[0]
            info = rex_inspect(self.situation, sid)
        else:
            if not session.get("windows"):
                return
            sid, info = self.new_session(session, session["windows"][0])
            new = True
        # Assigning the windows: the same id, otherwise a window with a uniquely equal name, otherwise, with
        # the same number of windows, the same position (Rex restored but gave new ids). Only then a new one.
        parked = session.get("windows") or []
        windows_now = [w for w in info.get("windows") or [] if isinstance(w, dict)]
        by_id = {w.get("window_id") for w in windows_now} & {w["window_id"] for w in parked}
        taken, plan = set(by_id), []
        for nr, window in enumerate(parked):
            win = next((w for w in windows_now if w.get("window_id") == window["window_id"]), None)
            if win is None:
                free = [w for w in windows_now if w.get("window_id") not in taken]
                same = [w for w in free if window.get("label") and w.get("label") == window["label"]]
                if len(same) == 1:
                    win = same[0]
                elif len(windows_now) == len(parked) and windows_now[nr] in free:
                    win = windows_now[nr]
                elif new and nr == 0 and free:
                    win = free[0]  # the first window of the session that was just created
            if win is not None:
                taken.add(win.get("window_id"))
                wid, fresh = win.get("window_id"), new
                blocks_now = [b.get("block_id") for b in self.host.blocks_of(win)]
            else:
                wid, first = self.new_window(sid, window)
                blocks_now, fresh = [first], True
            plan.append((window, wid, blocks_now, fresh))
        resumed = read_state(self.situation.state, self.manifest)
        replacements = {e.get("target_block") for e in resumed.values()
                        if isinstance(e, dict) and e.get("target_block")}
        today = {"ids": {b for _, _, blocks, _ in plan for b in blocks}, "labels": {},
                 "parked": {b["block_id"] for w in parked for b in w["blocks"]} | replacements,
                 "state": resumed}
        for win in windows_now:
            for block in self.host.blocks_of(win):
                today["ids"].add(block.get("block_id"))
                today["labels"][block.get("block_id")] = block.get("label") or ""
        for window, wid, blocks_now, fresh in plan:
            self.window(session, sid, window, wid, blocks_now, today, fresh)
        self.focus(session, sid, {w["window_id"]: wid for w, wid, _, _ in plan})

    def window(self, session, sid, window, wid, blocks_now, today, fresh):
        """Assigns the parked blocks of a window, recreates missing ones (split tree and ratio included) and
        resumes them in a fixed order: conductor, workers, solo agents, last the shells."""
        blocks = window.get("blocks") or []
        if not blocks:
            return
        with_rect = [(b, _norm_rect(b.get("rect"))) for b in blocks]
        valid_rect = [(b, r) for b, r in with_rect if r is not None]
        tree = _build_split_tree(valid_rect) if valid_rect else None
        root_leaf_id = _first_leaf(tree)["block_id"] if tree else blocks[0]["block_id"]

        unassigned = [b for b in blocks_now if b not in today["parked"]]
        same_count = len(blocks_now) == len(blocks)
        resumed = today.get("state") or {}
        assigned = {}  # parked block_id -> (target id, new)

        if fresh and unassigned:
            start_block = next((b for b in blocks if b["block_id"] == root_leaf_id), blocks[0])
            target = unassigned.pop(0)
            if start_block.get("label") and not self.dry:
                self.host.label({"session_id": sid}, target, start_block["label"])
            assigned[start_block["block_id"]] = (target, True)

        for nr, block in enumerate(blocks):
            bid = block["block_id"]
            if bid in assigned:
                continue
            target = None
            remembered = (resumed.get(bid) or {}).get("target_block")
            same = [b for b in unassigned if block.get("label") and today["labels"].get(b) == block["label"]]
            if remembered and remembered in today["ids"]:
                target = remembered
            elif bid in today["ids"]:
                target = bid
            elif len(same) == 1:
                target = same[0]
            elif same_count and nr < len(blocks_now) and blocks_now[nr] in unassigned:
                target = blocks_now[nr]
            if target in unassigned:
                unassigned.remove(target)
            if target is not None:
                assigned[bid] = (target, False)

        # Windows starts commands at split time. A refused run cannot anchor its neighbours.
        if _platform.IS_WINDOWS:
            refused = set()
            for block in blocks:
                if block["block_id"] not in assigned:
                    problem = run_problem(block, self.situation.state)
                    if problem:
                        self.report(session, window, block, "refused", problem)
                        refused.add(block["block_id"])
            if refused:
                with_rect = [(b, r) for b, r in with_rect if b["block_id"] not in refused]
                valid_rect = [(b, r) for b, r in with_rect if r is not None]
                tree = _build_split_tree(valid_rect) if valid_rect else None

        # Recreate missing blocks that have a valid rectangle along the reconstructed binary split tree:
        def fill_tree(node):
            if "leaf" in node:
                return
            before, after, axis = node["before"], node["after"], node["axis"]
            have_before = _present_leaves(before, assigned)
            have_after = _present_leaves(after, assigned)
            size_before = before["box"][2] if axis == "x" else before["box"][3]
            size_after = after["box"][2] if axis == "x" else after["box"][3]
            if have_before and not have_after:
                anchor = _choose_anchor(have_before, axis, True)
                direction = "right" if axis == "x" else "below"
                new_share = size_after / max(1e-6, size_before + size_after)
                target_block = _first_leaf(after)
                try:
                    new_id = self.new_block(sid, anchor, target_block, direction, ratio=new_share)
                    assigned[target_block["block_id"]] = (new_id, True)
                except HostError as exc:
                    for b in _all_leaves(after):
                        self.report(session, window, b, "error", str(exc))
                    return
            elif have_after and not have_before:
                anchor = _choose_anchor(have_after, axis, False)
                direction = "left" if axis == "x" else "above"
                new_share = size_before / max(1e-6, size_before + size_after)
                target_block = _first_leaf(before)
                try:
                    new_id = self.new_block(sid, anchor, target_block, direction, ratio=new_share)
                    assigned[target_block["block_id"]] = (new_id, True)
                except HostError as exc:
                    for b in _all_leaves(before):
                        self.report(session, window, b, "error", str(exc))
                    return
            fill_tree(before)
            fill_tree(after)

        if tree:
            if not _present_leaves(tree, assigned):
                base_anchor = blocks_now[0] if blocks_now else None
                first = _first_leaf(tree)
                if not base_anchor:
                    for b in _all_leaves(tree):
                        self.report(session, window, b, "error", t("no anchor for the missing block"))
                else:
                    try:
                        new_id = self.new_block(sid, base_anchor, first, "right", ratio=50)
                        assigned[first["block_id"]] = (new_id, True)
                    except HostError as exc:
                        for b in _all_leaves(tree):
                            self.report(session, window, b, "error", str(exc))
            if _present_leaves(tree, assigned):
                fill_tree(tree)

        # Fallback for missing blocks without a stored rectangle:
        last = next((assigned[b["block_id"]][0] for b in reversed(blocks) if b["block_id"] in assigned),
                    blocks_now[0] if blocks_now else None)
        for b, r in with_rect:
            if r is not None or b["block_id"] in assigned:
                continue
            if not last:
                self.report(session, window, b, "error", t("no anchor for the missing block"))
                continue
            try:
                new_id = self.new_block(sid, last, b, "below", ratio=50)
                assigned[b["block_id"]] = (new_id, True)
                last = new_id
            except HostError as exc:
                self.report(session, window, b, "error", str(exc))

        targets = []
        for block in blocks:
            bid = block["block_id"]
            if bid in assigned:
                target, new = assigned[bid]
                self.block_map[bid] = target
                targets.append((block, target, new))
        for block, target, new in sorted(targets, key=lambda item: ORDER.get(item[0]["kind"], 9)):
            try:
                self.block(session, sid, window, wid, block, target, new)
            except HostError as exc:
                self.report(session, window, block, "error", str(exc), target)

    def block(self, session, sid, window, wid, block, target, new):
        kind = block["kind"]
        if kind == "other":
            return self.report(session, window, block, "untouched", "", target)
        if target in self.direct:
            if not self.claim_start(target):
                return self.report(session, window, block, "already_running", "", target)
            return self.finish_start(session, sid, window, wid, block, target,
                                     subprocess.list2cmdline(self.direct[target]))
        planned = self.dry and new  # in a dry run the new block does not exist yet
        proc, state = ({}, "shell") if planned else self.block_state(sid, target, wait=kind in ORDER)
        if new and state in ("dead", "busy"):
            state = "shell"  # just created by us: only the starting shell runs there, the input waits for it
        if state == "busy" and kind in ORDER and target == self.situation.own_block():
            # The block in which --resume-all itself is running: the "other program" is us. The line waits
            # in the input and the shell runs it as soon as this call ends.
            state = "shell"
        where = location(session, window, block)
        if kind == "shell":
            # Never run an old command. At most the folder is restored.
            if state != "shell" or planned:
                return self.report(session, window, block, "untouched", "", target)
            try:
                pwd = self.situation.block_call(sid, target, "pwd")
            except HostError:
                pwd = {}
            current, wanted = folder_of(pwd, proc, ""), block.get("cwd") or ""
            if wanted and current and os.path.isdir(wanted) and os.path.realpath(current) != os.path.realpath(wanted):
                change = (_windows_line(_shell(proc), wanted, []) if _platform.IS_WINDOWS
                          else f"cd {shlex.quote(wanted)}")
                if not self.dry:
                    self.send(sid, target, change)
                return self.report(session, window, block, "cd", change, target)
            return self.report(session, window, block, "untouched", "", target)
        if state == "agent" or (state in ("board", "gallery") and kind == state):
            resumed = read_state(self.situation.state, self.manifest)
            if (kind == "solo_agent" and block.get("started_directly") and block.get("conversation_id")
                    and block["block_id"] not in resumed and target not in resumed and self.server_new):
                command = start_command(self.situation, block, self.launcher)
                autostart = self.solo_autostart_status(target, block, proc)
                if autostart == "replace" and command:
                    if not self.claim_start(target):
                        return self.report(session, window, block, "already_running", "", target)
                    if block.get("cwd") and not os.path.isdir(block["cwd"]):
                        self.warnings.append(t("{location}: the folder {cwd} is missing, the agent starts in the "
                                               "shell's current folder.", location=where, cwd=block["cwd"]))
                    replacement = self.new_block(sid, target, block, "below", ratio=50)
                    if not self.dry:
                        if not replacement:
                            raise HostError(t("No replacement block received for the solo autostart."))
                        if not self.claim_start(replacement):
                            return self.report(session, window, block, "already_running", "", replacement)
                        if replacement not in self.direct:
                            self.send(sid, replacement, command)
                        self.block_map[block["block_id"]] = replacement
                        now = self.situation.now()
                        instance = self.instance if self.server_new else ""
                        note_state(self.situation.state, self.manifest, block["block_id"], "resumed", now,
                                   target_block=replacement, server_instance=instance)
                        note_state(self.situation.state, self.manifest, replacement, "resumed", now,
                                   target_block=replacement, server_instance=instance)
                        self.host.close({"session_id": sid}, target)
                    else:
                        self.block_map[block["block_id"]] = replacement
                    return self.report(session, window, block, "resumed", command, replacement)
                if autostart == "hint":
                    hint = t("Rex restarted this block itself. The parked conversation by hand: {command}",
                             command=command or "")
                    return self.report(session, window, block, "already_running", hint, target)
            return self.report(session, window, block, "already_running", "", target)
        if state in ("busy", "board", "gallery"):
            # Also a running board in a block that was parked as an agent: it is never typed into.
            return self.report(session, window, block, "busy",
                               t("Another program is running in the block. Nothing was sent."), target)
        problem = run_problem(block, self.situation.state)
        if problem:
            return self.report(session, window, block, "refused", problem, target)
        shell = "powershell" if planned or state == "dead" else _shell(proc)
        command = start_command(self.situation, block, self.launcher, shell)
        if not command:
            return self.report(session, window, block, "untouched", t("no command known"), target)
        # Honor successful starts recorded by earlier versions during this same server instance.
        previous = read_raw_state(self.situation.state, self.manifest)
        sent = previous["blocks"].get(target) or {}
        previous_instance = previous.get("restore_instance") or self.manifest.get("server_instance")
        recently_resumed = (previous_instance == self.instance and sent.get("status") == "resumed"
                            and self.situation.now() - (sent.get("ts") or 0) < JUST_SENT_S)
        if recently_resumed or not self.claim_start(target):
            return self.report(session, window, block, "already_running",
                               t("Just started, the agent is still coming up."), target)
        if kind not in ("board", "gallery") and block.get("cwd") and not os.path.isdir(block["cwd"]):
            self.warnings.append(t("{location}: the folder {cwd} is missing, the agent starts in the "
                                   "shell's current folder.", location=where, cwd=block["cwd"]))
        if state == "dead":
            # The block has no shell any more (its command has ended): a replacement block next to it resumes.
            old, target = target, self.new_block(sid, target, block, "below", ratio=50)
            self.block_map[block["block_id"]] = target
            if not self.claim_start(target):
                return self.report(session, window, block, "already_running", "", target)
            self.warnings.append(t("{location}: block {old} has no shell any more, the conversation continues "
                                   "in the new block {new}. The old block stays.",
                                   location=where, old=old, new=target))
        return self.finish_start(session, sid, window, wid, block, target, command)

    def finish_start(self, session, sid, window, wid, block, target, command):
        kind = block["kind"]
        if not self.dry:
            if kind in ("conductor", "worker"):
                bind_run(self.situation, block, sid, wid, target, window["window_id"])
            if target not in self.direct:
                self.send(sid, target, command)
            now = self.situation.now()
            instance = self.instance if self.server_new else ""
            note_state(self.situation.state, self.manifest, block["block_id"], "resumed", now,
                       target_block=target if target != block["block_id"] else None, server_instance=instance)
            if target != block["block_id"]:
                note_state(self.situation.state, self.manifest, target, "resumed", now,
                           target_block=target, server_instance=instance)
        status = "resumed" if block.get("conversation_id") or kind in ("board", "gallery") else "started_fresh"
        return self.report(session, window, block, status, command, target)

    def solo_autostart_status(self, target, block, proc):
        """For a directly started solo block after a server restart: 'own_conversation', 'replace' or 'hint'."""
        agent = block.get("agent")
        parked_id = core.valid_conversation_id(block.get("conversation_id"))
        if not parked_id:
            return "hint"
        processes = [p for p in block_processes(proc, self.table) if p["agent"] == agent]
        if not processes:
            return "hint"
        argv_id = next((conversation_from_argv(agent, p.get("cmd") or "", p.get("payload")) for p in processes), None)
        if argv_id and argv_id == parked_id:
            return "own_conversation"
        if agent != "agy":
            return "hint"
        pane = hook_pane(self.situation, target)
        seen = pane.get("seen") if isinstance(pane.get("seen"), (int, float)) else None
        parked_ts = self.manifest.get("parked_ts") if isinstance(self.manifest.get("parked_ts"), (int, float)) else None
        start = next((p["start"] for p in processes if p.get("start") is not None), None)
        if (pane.get("agent") != agent or seen is None or parked_ts is None or seen <= parked_ts
                or (start is not None and seen < start - FRESH_TOLERANCE_S)):
            return "hint"
        running_id = core.valid_conversation_id(pane.get("session_id"))
        if not running_id:
            return "hint"
        if running_id == parked_id:
            return "own_conversation"
        inputs = agy_user_inputs(self.situation, running_id)
        if inputs is not None and inputs == 0:
            return "replace"
        return "hint"

    def own_session(self):
        """The session of the block from which --resume-all runs, or "" outside of Rex.

        With REX_BLOCK set Rex is asked once where that block is today (`rex --autostart=false whoami`):
        the block id stays the same when a tab moves to another session, an inherited REX_SESSION does
        not, and it may be missing altogether. Without an answer for this block REX_SESSION counts."""
        if self._own_session is None:
            session, block = (self.situation.env.get("REX_SESSION") or "").strip(), self.situation.own_block()
            if block:
                who = self.host.whoami()
                if who.get("block_id") == block and who.get("session_id"):
                    session = who["session_id"]
            self._own_session = session
        return self._own_session

    def focus(self, session, sid, window_map):
        """Restores the active window and the focused blocks as far as they differ. Errors do not count.
        The session from which --resume-all itself runs keeps its focus: the user is reading the report there."""
        if self.dry or sid == self.own_session():
            return
        try:
            info = rex_inspect(self.situation, sid)
            today = {w.get("window_id"): w for w in info["windows"] if isinstance(w, dict)}
            for window in session.get("windows") or []:
                wid = window_map.get(window["window_id"])
                block = self.block_map.get(window.get("focused_block_id"))
                if wid in today and block and today[wid].get("focused_block_id") != block:
                    self.host.api_call({"session_id": sid}, "session.focus_block", {"block_id": block})
            active = window_map.get(session.get("active_window_id"))
            info = rex_inspect(self.situation, sid)
            if active and info.get("active_window_id") != active:
                self.host.api_call({"session_id": sid}, "session.focus_window", {"window_id": active})
        except HostError:
            pass

    def report(self, session, window, block, status, text="", target=None):
        self.entries.append({"location": location(session, window, block), "kind": block["kind"],
                             "mode": block.get("mode"), "status": status,
                             "agent": block.get("agent"), "block_id": target or block["block_id"],
                             "parked_as": block["block_id"], "conversation_id": block.get("conversation_id") or "",
                             "text": text})


def status_text(status):
    texts = {"resumed": t("resumed"), "started_fresh": t("started fresh (no conversation id)"),
             "already_running": t("already running, nothing sent"), "refused": t("REFUSED"),
             "busy": t("skipped"), "error": t("ERROR"), "cd": t("folder restored")}
    return texts.get(status, status)


def role_text(kind):
    texts = {"conductor": t("Conductor"), "worker": t("Worker"), "solo_agent": t("Free client"),
             "gallery": t("Gallery"), "board": t("Board"), "shell": t("Shell"), "other": t("Block")}
    return texts.get(kind, kind)


def resume_report(resume, prog="ah01"):
    lines, counts = [], {}
    for e in resume.entries:
        counts[(e["kind"], e["status"])] = counts.get((e["kind"], e["status"]), 0) + 1
        if e["status"] == "untouched":
            continue
        extra = f": {e['text']}" if e["text"] and e["status"] in ("refused", "busy", "error", "already_running") else ""
        label = "ah01 Solo" if e.get("mode") == "solo" else role_text(e["kind"])
        who = f"{label} {e['agent']}" if e.get("agent") else label
        lines.append(f"  {e['location']}: {who} {status_text(e['status'])}{extra}")

    def n(*status, kinds=tuple(ORDER)):
        return sum(v for (kind, st), v in counts.items() if st in status and kind in kinds)

    head = t("{prog} --resume-all{dry}: {conductors} conductors, {workers} workers, {solo} solo agents and "
             "{boards} boards resumed, {running} were already running, {skipped} skipped",
             prog=prog, dry=t(" (dry run, nothing sent)") if resume.dry else "",
             conductors=n("resumed", "started_fresh", kinds=("conductor",)),
             workers=n("resumed", "started_fresh", kinds=("worker",)),
             solo=n("resumed", "started_fresh", kinds=("solo_agent",)),
             boards=n("resumed", kinds=("board",)),
             running=sum(v for (_, st), v in counts.items() if st == "already_running"),
             skipped=sum(v for (_, st), v in counts.items() if st in ("refused", "busy", "error")))
    managed = sum(e.get("mode") == "solo" and e["status"] in ("resumed", "started_fresh") for e in resume.entries)
    if managed:
        lines.insert(0, t("Main clients in ah01 Solo: {count}. Solo agents outside ah01 are free clients.", count=managed))
    if n("resumed", kinds=("gallery",)):
        lines.append(t("Gallery panes restored: {count}", count=n("resumed", kinds=("gallery",))))
    source = t("Source: live Rex blocks") if resume.source == "live" else t("Source: park manifest")
    if resume.source_note:
        source += ". " + resume.source_note
    return [head, source] + lines + ["  " + t("Note: {note}", note=w) for w in resume.warnings]


def cmd_resume_all(prog, argv, situation=None, out=None):
    """Restore from the selected park manifest or from the current Rex blocks and ah01 state."""
    opts = options(argv, ("--dry-run", "--json"), ("--file", "--session"), f"{prog} {RESUME_USAGE}")
    situation = situation or Situation()
    out = out or sys.stdout
    dry = bool(opts.get("--dry-run")) or runs.dry_run(situation.env)
    explicit = "--file" in opts
    path = os.path.abspath(os.path.expanduser(opts["--file"])) if explicit else park_file(situation.state)
    try:
        with open(path, encoding="utf-8") as handle:
            manifest = json.load(handle)
    except PermissionError as exc:
        raise HostError(t("The park manifest {path} is locked for this process ({error}).", path=path, error=exc))
    except FileNotFoundError:
        if explicit:
            raise HostError(t("No park manifest at {path}.", path=path))
        manifest = None
    except (OSError, ValueError) as exc:
        raise HostError(t("The park manifest {path} cannot be read ({error}).", path=path, error=exc))
    else:
        if (not isinstance(manifest, dict) or not isinstance(manifest.get("sessions"), list)
                or manifest.get("schema_version") != SCHEMA_VERSION):
            raise HostError(t("{path} is not a park manifest of version {version}.", path=path, version=SCHEMA_VERSION))
    resume = Resume(situation, manifest, dry).run(opts.get("--session"), automatic=not explicit)
    failed = [e for e in resume.entries if e["status"] in ("error", "refused")]
    if opts.get("--json"):
        result = {"ok": not failed and not resume.warnings, "dry_run": dry, "source": resume.source,
                  "source_note": resume.source_note, "file": path if resume.source == "park" else None,
                  "blocks": resume.entries, "block_map": resume.block_map, "warnings": resume.warnings}
        print(json.dumps(result, ensure_ascii=False, indent=2), file=out)
    else:
        print("\n".join(resume_report(resume, prog)), file=out)
    out.flush()
    return 1 if failed else 0


def main(verb, prog, argv, situation=None):
    """Entry from core.main for the verbs 'park' and 'resume-all'."""
    if verb == "park":
        return cmd_park(prog, argv, situation)
    return cmd_resume_all(prog, argv, situation)
