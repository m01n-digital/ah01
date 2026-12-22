"""The agent CLIs ah01 conducts, and where their binaries are.

agy, claude and codex are enabled by default and may conduct. Pi is optional: it is off until
enabled_agents names it, and it only ever runs as a worker (no conductor, no skill, no hook).

ah01 starts every agent directly. There is no wrapper and no kernel sandbox in between.
"""
import ntpath
import os
import re

from . import _platform

VALID_AGENTS = ("agy", "claude", "codex", "pi")
# Enabled without a config file and after `ah01 --init` without --agents. Pi stays off until asked for.
DEFAULT_ENABLED_AGENTS = ("agy", "claude", "codex")
# The agents that may conduct. Pi works as a worker only.
CONDUCTOR_AGENTS = ("agy", "claude", "codex")
WORKER_ONLY_AGENTS = ("pi",)
# The agents ah01 installs a skill and a hook for. Pi gets its role card from the launcher.
SKILL_HOOK_AGENTS = ("agy", "claude", "codex")
AGENT_TITLES = {"agy": "Antigravity", "claude": "Claude Code", "codex": "Codex", "pi": "Pi"}
# Names under which Rex and the process table report an agent.
AGENT_MAP = {"antigravity": "agy", "agy": "agy", "claude-code": "claude", "claude": "claude", "codex": "codex",
             "pi": "pi"}
# Order of the automatic conductor choice. Codex is a strong worker and reviewer, but it is not
# recommended as a native conductor, so it comes last.
CONDUCTOR_PREFERENCE = CONDUCTOR_AGENTS
RECOMMENDED_CONDUCTORS = ("agy", "claude")
# The effort levels ah01 accepts for every agent (`--effort`). Each client gets what it can do.
EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra")
# The levels an agy model name can end in (gemini-4-neon-xhigh), and Claude Code's model aliases.
AGY_LEVELS = EFFORTS[:5]
CLAUDE_ALIASES = ("fable", "opus", "sonnet", "haiku")

_CANDIDATES = {
    "agy": ("~/.local/bin/agy", "~/.antigravity/bin/agy", "/opt/homebrew/bin/agy", "/usr/local/bin/agy"),
    "claude": ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"),
    "codex": ("/opt/homebrew/bin/codex", "~/.local/bin/codex", "/usr/local/bin/codex"),
    "pi": ("~/.local/bin/pi", "/opt/homebrew/bin/pi", "/usr/local/bin/pi"),
}
# Where the installers of Windows put them, measured there: (environment variable, its default below the home
# directory, path in it). "" stands for the home directory itself.
_WINDOWS_CANDIDATES = {
    "agy": (("LOCALAPPDATA", ("AppData", "Local"), ("agy", "bin", "agy.exe")),),
    "codex": (("LOCALAPPDATA", ("AppData", "Local"), ("Programs", "OpenAI", "Codex", "bin", "codex.exe")),),
}
_WINDOWS_PROGRAMS = (".com", ".exe", ".bat", ".cmd")   # what a process can be started from
_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def _executable(path):
    return os.path.isfile(path) and os.access(path, os.X_OK)


def agent_of_program(name):
    """The agent a process belongs to by its program name or path, or None: claude, on Windows also
    claude.exe and C:\\Users\\x\\.local\\bin\\claude.exe."""
    name = name if isinstance(name, str) else ""
    name = _platform.strip_exe(ntpath.basename(name)) if _platform.IS_WINDOWS else os.path.basename(name)
    return AGENT_MAP.get(name.lower())


def _find_on_windows(kind, env, home):
    """Like shutil.which with PATHEXT, but never from the current directory, which Windows searches first:
    a program in the folder of some project must not run as the agent."""
    known = [ext.strip().lower() for ext in (env.get("PATHEXT") or "").split(";")]
    extensions = [ext for ext in known if ext in _WINDOWS_PROGRAMS] or _WINDOWS_PROGRAMS
    for folder in (env.get("PATH") or "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if not os.path.isabs(folder):
            continue
        for extension in extensions:
            candidate = os.path.join(folder, kind + extension)
            if os.path.isfile(candidate):
                return os.path.abspath(candidate)
    places = (*_WINDOWS_CANDIDATES.get(kind, ()),
              ("", (), (".local", "bin", kind + ".exe")),
              ("APPDATA", ("AppData", "Roaming"), ("npm", kind + ".cmd")))
    for variable, default, parts in places:
        candidate = os.path.join(env.get(variable) or os.path.join(home, *default), *parts)
        if os.path.isfile(candidate):
            return candidate
    return None


def find_agent_binary(kind, env=None):
    """Absolute path of an agent CLI, or None if it is not installed.

    Order: first executable hit on PATH, for claude the newest version under
    ~/.local/share/claude/versions/ (not on Windows), then the usual install locations."""
    if kind not in VALID_AGENTS:
        return None
    env = os.environ if env is None else env
    home = _platform.user_home(env)
    if _platform.IS_WINDOWS:
        return _find_on_windows(kind, env, home)
    for folder in (env.get("PATH") or "").split(os.pathsep):
        candidate = os.path.join(folder or os.curdir, kind)
        if _executable(candidate):
            return os.path.abspath(candidate)
    if kind == "claude":
        versions = os.path.join(home, ".local", "share", "claude", "versions")
        try:
            names = [n for n in os.listdir(versions) if _VERSION.match(n)]
        except OSError:
            names = []
        for name in sorted(names, key=lambda n: tuple(int(part) for part in n.split(".")), reverse=True):
            candidate = os.path.join(versions, name)
            if _executable(candidate):
                return candidate
    for candidate in _CANDIDATES[kind]:
        candidate = os.path.join(home, candidate[2:]) if candidate.startswith("~/") else candidate
        if _executable(candidate):
            return candidate
    return None


def resolve_agent_binary(kind, env=None):
    """Path of the agent CLI for a start. Falls back to the bare name, so that a missing CLI is
    reported by the start itself ("claude: No such file or directory") instead of being hidden."""
    if kind not in VALID_AGENTS:
        raise ValueError(f"Unknown agent {kind!r} (allowed: {', '.join(VALID_AGENTS)})")
    return find_agent_binary(kind, env) or kind


def installed_agents(env=None):
    """{kind: path or None} for every agent ah01 knows."""
    return {kind: find_agent_binary(kind, env) for kind in VALID_AGENTS}


def listed_agents(enabled):
    """The agents a report or the config file shows: the default ones always, an optional one (pi) only
    while it is enabled. So nothing changes for anyone who never enabled pi."""
    return tuple(kind for kind in VALID_AGENTS if kind in DEFAULT_ENABLED_AGENTS or kind in enabled)


# ---------------------------------------------------------------------------
# Model names: is a session on the model it should be on?
# ---------------------------------------------------------------------------

def model_key(model):
    """A model name for comparison: trimmed, lower case, without a context suffix such as "[1m]"."""
    text = model.strip().lower() if isinstance(model, str) else ""
    return re.sub(r"\[[^\]]*\]$", "", text).strip()


def agy_level(model):
    """(family, level) of an agy model name that ends in a level (gemini-4-neon-xhigh -> gemini-4-neon,
    xhigh), otherwise (model, "")."""
    family, _, level = model_key(model).rpartition("-")
    return (family, level) if family and level in AGY_LEVELS else (model_key(model), "")


def model_matches(kind, expected, actual, effort=None, slug=None):
    """Whether a session that reports the model `actual` runs on the configured `expected` (with the
    configured `effort`). Nothing to compare (either side empty) counts as a match: only a proven
    difference is one.

    agy: the same family and, where a level is asked for (in the name or as effort), that level. A
    family the client clamps (gemini-4-carbon with xhigh runs as -high) is checked with slug(model,
    effort), core.agy_model_slug, which only the caller loads. claude: the same name, a dated variant of
    it, or an alias (opus) of the running model. codex: the same name."""
    want, got = model_key(expected), model_key(actual)
    if not want or not got or want == got:
        return True
    if kind == "agy":
        (want_family, want_level), (got_family, got_level) = agy_level(want), agy_level(got)
        if want_family != got_family:
            return False
        level = want_level or (effort or "").strip().lower()
        if not level or level == got_level:
            return True
        if want_level or slug is None:
            return False
        try:
            return model_key(slug(want_family, level)) == got
        except Exception:
            return False
    if kind == "claude":
        return got.startswith(want + "-") or (want in CLAUDE_ALIASES and want in got.split("-"))
    return False
