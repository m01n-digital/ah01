"""The agent CLIs ah01 conducts, and where their binaries are.

agy, claude and codex are enabled by default and may conduct. Pi is optional: it is off until
enabled_agents names it, and it only ever runs as a worker (no conductor, no skill, no hook).

ah01 starts every agent directly. There is no wrapper and no kernel sandbox in between.
"""
import os
import re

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

_CANDIDATES = {
    "agy": ("~/.local/bin/agy", "~/.antigravity/bin/agy", "/opt/homebrew/bin/agy", "/usr/local/bin/agy"),
    "claude": ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"),
    "codex": ("/opt/homebrew/bin/codex", "~/.local/bin/codex", "/usr/local/bin/codex"),
    "pi": ("~/.local/bin/pi", "/opt/homebrew/bin/pi", "/usr/local/bin/pi"),
}
_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def _executable(path):
    return os.path.isfile(path) and os.access(path, os.X_OK)


def find_agent_binary(kind, env=None):
    """Absolute path of an agent CLI, or None if it is not installed.

    Order: first executable hit on PATH, for claude the newest version under
    ~/.local/share/claude/versions/, then the usual install locations."""
    if kind not in VALID_AGENTS:
        return None
    env = os.environ if env is None else env
    home = env.get("HOME") or os.path.expanduser("~")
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
