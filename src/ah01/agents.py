"""The three agent CLIs ah01 conducts, and where their binaries are.

ah01 starts every agent directly. There is no wrapper and no kernel sandbox in between.
"""
import os
import re

VALID_AGENTS = ("agy", "claude", "codex")
AGENT_TITLES = {"agy": "Antigravity", "claude": "Claude Code", "codex": "Codex"}
# Names under which Rex and the process table report an agent.
AGENT_MAP = {"antigravity": "agy", "agy": "agy", "claude-code": "claude", "claude": "claude", "codex": "codex"}
# Order of the automatic conductor choice. Codex is a strong worker and reviewer, but it is not
# recommended as a native conductor, so it comes last.
CONDUCTOR_PREFERENCE = ("agy", "claude", "codex")
RECOMMENDED_CONDUCTORS = ("agy", "claude")

_CANDIDATES = {
    "agy": ("~/.local/bin/agy", "~/.antigravity/bin/agy", "/opt/homebrew/bin/agy", "/usr/local/bin/agy"),
    "claude": ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"),
    "codex": ("/opt/homebrew/bin/codex", "~/.local/bin/codex", "/usr/local/bin/codex"),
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
    """{kind: path or None} for all three agents."""
    return {kind: find_agent_binary(kind, env) for kind in VALID_AGENTS}
