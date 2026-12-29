"""config.toml: which agents are used, who conducts, weekly and 5 hour quota limits, roles, context
thresholds, language, the fixed model and effort of a conductor per client ([conductor_models],
[conductor_efforts]), models that must not be used ([blocked_models]), the optional style rule after
ASD-STE100 (asd_ste100), agent CLI updates ([updates]), and the optional Pi worker ([pi]).

Location: $AH01_CONFIG, otherwise $XDG_CONFIG_HOME/ah01/config.toml, otherwise ~/.config/ah01/config.toml.
A missing file means defaults. A broken file never stops ah01: the defaults apply and the problem is
listed in Config.warnings (shown by `ah01 --config` and `ah01 --doctor`).
"""
import os
import re
import stat
import unicodedata
from dataclasses import dataclass, field

from . import _platform, agents
from .i18n import t

try:  # Python 3.11+
    import tomllib as _toml
except ImportError:  # Python 3.10
    _toml = None

DEFAULT_CONDUCTOR_PREFIX = "ah01"
DEFAULT_LANGUAGE = "en"
# Weekly usage in percent, None = no limit. Pi runs local or own models: no usage source, no limit.
DEFAULT_QUOTA_LIMITS = {"claude": 70, "codex": 85, "agy": None, "pi": None}
# Usage of the rolling 5 hour window in percent, None = no limit. Antigravity and Pi report no such value.
DEFAULT_SESSION_LIMITS = {"claude": 90, "codex": 90, "agy": None, "pi": None}
# Which agent is preferred for which kind of task. A proposal: [roles] in config.toml replaces it, with
# any role names the user likes. Values are free text, the conductor reads them with `ah01 --config`.
DEFAULT_ROLES = {
    "code": "claude (large structured code, components, refactoring, build pipelines)",
    "backend_and_infra": "codex (backend, shell, servers, DNS, infrastructure)",
    "review_and_security": "codex (cross-model code, tech & security review only; not design/copy; claude or agy when codex built)",
    # Several vendors on purpose: with one agent alone a conductor of that kind sent all design work to itself.
    "design_and_copy": "agy, claude, codex (design, UX, image & content review, art direction, layout, natural writing, "
                       "editing; mix vendors instead of always the same model)",
    "images": "agy, codex (claude does not generate images)",
    "research": "any enabled agent with free quota",
}
DEFAULT_ROLES_DE = {
    "code": "claude (größere Programmieraufgaben, Komponenten, Refactoring und Build-Pipelines)",
    "backend_and_infra": "codex (Backend, Shell, Server, DNS und Infrastruktur)",
    "review_and_security": "codex (unabhängige Code-, Technik- und Sicherheitsprüfung, nicht Gestaltung/Text; bei Code von codex prüfen claude oder agy)",
    # German copy is written and edited by claude: agy writes English well, German less so.
    "design_and_copy": "agy, claude, codex (Design-, UX-, Bild- und Sichtprüfung, Art Direction, Layout; Anbieter mischen "
                       "statt immer dasselbe Modell); englische Texte: agy; deutsche Texte & Lektorat: claude",
    "images": "agy, codex (claude erzeugt keine Bilder)",
    "research": "jeder aktivierte Agent mit freier Quota",
}
_PREVIOUS_DEFAULT_ROLES = {
    "en": (
        {
            "code": "claude (large structured code, components, refactoring, build pipelines)",
            "backend_and_infra": "codex (backend, shell, servers, DNS, infrastructure)",
            "review_and_security": "codex (cross-model code & security review; claude or agy when codex built)",
            "design_and_copy": "agy (visual review, art direction, layout, natural writing, editing)",
            "images": "agy, codex (claude does not generate images)",
            "research": "any enabled agent with free quota",
        },
        {   # until 0.5.2
            "code": "claude (large structured code, components, refactoring, build pipelines)",
            "backend_and_infra": "codex (backend, shell, servers, DNS, infrastructure)",
            "review_and_security": "codex (cross-model code, tech & security review only; not design/copy; claude or agy when codex built)",
            "design_and_copy": "agy (design, UX, image & content review, art direction, layout, natural writing, editing)",
            "images": "agy, codex (claude does not generate images)",
            "research": "any enabled agent with free quota",
        },
    ),
    "de": (
        {
            "code": "claude (größere Programmieraufgaben, Komponenten, Refactoring und Build-Pipelines)",
            "backend_and_infra": "codex (Backend, Shell, Server, DNS und Infrastruktur)",
            "review_and_security": "codex (unabhängige Code- und Sicherheitsprüfung, bei Code von codex prüfen claude oder agy)",
            "design_and_copy": "agy (visuelle Prüfung, Art Direction, Layout, Schreiben und Lektorat)",
            "images": "agy, codex (claude erzeugt keine Bilder)",
            "research": "jeder aktivierte Agent mit freier Quota",
        },
        {   # until 0.2.18
            "code": "claude (größere Programmieraufgaben, Komponenten, Refactoring und Build-Pipelines)",
            "backend_and_infra": "codex (Backend, Shell, Server, DNS und Infrastruktur)",
            "review_and_security": "codex (unabhängige Code-, Technik- und Sicherheitsprüfung, nicht Gestaltung/Text; bei Code von codex prüfen claude oder agy)",
            "design_and_copy": "agy (Gestaltungs-, UX-, Bild- und Inhaltsprüfung, Art Direction, Layout, Schreiben und Lektorat)",
            "images": "agy, codex (claude erzeugt keine Bilder)",
            "research": "jeder aktivierte Agent mit freier Quota",
        },
        {   # until 0.5.2
            "code": "claude (größere Programmieraufgaben, Komponenten, Refactoring und Build-Pipelines)",
            "backend_and_infra": "codex (Backend, Shell, Server, DNS und Infrastruktur)",
            "review_and_security": "codex (unabhängige Code-, Technik- und Sicherheitsprüfung, nicht Gestaltung/Text; bei Code von codex prüfen claude oder agy)",
            "design_and_copy": "agy (Design-, UX-, Bild- und Sichtprüfung, Art Direction, Layout, englische Texte); "
                               "deutsche Texte & Lektorat: claude",
            "images": "agy, codex (claude erzeugt keine Bilder)",
            "research": "jeder aktivierte Agent mit freier Quota",
        },
    ),
}
# [conductor_models] and [conductor_efforts]: the model and effort a conductor (team and Solo) starts with
# when no --model or --effort is given and none is inherited, per client. "" = the client's own default.
# Workers (--spawn) never use them. They keep a conductor from slipping onto a smaller model unseen, for
# example after the default model of the client was changed in another chat.
DEFAULT_CONDUCTOR_MODELS = {kind: "" for kind in agents.CONDUCTOR_AGENTS}
DEFAULT_CONDUCTOR_EFFORTS = {kind: "" for kind in agents.CONDUCTOR_AGENTS}
# [blocked_models]: models ah01 neither lists nor starts, per agent. Empty by default: which model is out is
# the choice of the user, never of ah01. An entry names one version, so its successor stays usable.
DEFAULT_BLOCKED_MODELS = {kind: () for kind in agents.VALID_AGENTS}
DEFAULT_HANDOVER_PERCENT = 80
DEFAULT_WORKER_ROTATION_PERCENT = 75
DEFAULT_AGY_WINDOW_TOKENS = 512000
DEFAULT_MAX_WORKERS_IN_WINDOW = 6
AUTO = "auto"
_NO_LIMIT = ("", "none", "off", "no", "null", "unlimited")
# [pi] extra_args: only these options of Pi (1.5.2) are passed on, each with exactly the values it takes.
# Everything else is refused: what ah01 itself passes (provider, model, thinking, session, name, system
# prompt), what would turn the visible worker into something else (a one-shot run, another mode, a resumed
# session), "--", a file attachment (@...) and every option Pi does not know. Without a value of its own an
# option could swallow the next one of ah01 (`-e --provider`), so a value is checked as strictly as a flag.
PI_FLAGS_NO_VALUE = ("--no-mcp", "--no-extensions", "-ne", "--no-skills", "-ns", "--no-prompt-templates", "-np",
                     "--no-themes", "--no-context-files", "-nc", "--no-tools", "-nt", "--no-builtin-tools", "-nbt",
                     "--verbose", "--approve", "-a", "--no-approve", "-na")
PI_FLAGS_ONE_VALUE = ("--tools", "-t", "--exclude-tools", "-xt", "--extension", "-e", "--skill", "--prompt-template",
                      "--theme", "--use-theme", "--mcp-config")
PI_EXTRA_ARGS_MAX = 32
# [updates]: agent CLI updates before a start. Off by default: a public launcher never changes global
# programs unasked. `ah01 --update-agents` works either way.
DEFAULT_AUTO_UPDATE = False
DEFAULT_UPDATE_CHECK_INTERVAL_HOURS = 6
DEFAULT_UPDATE_TIMEOUT_SECONDS = 120
UPDATE_CHECK_INTERVAL_RANGE = (1, 168)
UPDATE_TIMEOUT_RANGE = (15, 600)
DEFAULT_PI_MAX_PARALLEL = 1   # one local model, one GPU: a second Pi worker at once only slows both down
PI_TEXT_MAX = 200


def default_roles(lang=DEFAULT_LANGUAGE):
    return dict(DEFAULT_ROLES_DE if lang == "de" else DEFAULT_ROLES)


def _is_default_roles(roles, lang):
    return roles == default_roles(lang) or any(roles == old for old in _PREVIOUS_DEFAULT_ROLES.get(lang, ()))


@dataclass(frozen=True)
class Config:
    path: str
    exists: bool = False
    language: str = DEFAULT_LANGUAGE
    enabled_agents: tuple = agents.DEFAULT_ENABLED_AGENTS
    conductor: str = AUTO                      # "auto" or one of the agents
    quota_limits: dict = field(default_factory=lambda: dict(DEFAULT_QUOTA_LIMITS))
    session_limits: dict = field(default_factory=lambda: dict(DEFAULT_SESSION_LIMITS))
    roles: dict = field(default_factory=default_roles)  # role name -> preferred agent(s)
    conductor_models: dict = field(default_factory=lambda: dict(DEFAULT_CONDUCTOR_MODELS))
    conductor_efforts: dict = field(default_factory=lambda: dict(DEFAULT_CONDUCTOR_EFFORTS))
    blocked_models: dict = field(default_factory=lambda: dict(DEFAULT_BLOCKED_MODELS))  # agent -> model ids
    blocked_models_configured: bool = False    # the file has a [blocked_models] table
    handover_percent: int = DEFAULT_HANDOVER_PERCENT
    worker_rotation_percent: int = DEFAULT_WORKER_ROTATION_PERCENT
    agy_window_tokens: int = DEFAULT_AGY_WINDOW_TOKENS
    fetch_claude_usage: bool = True
    board_auto_open: bool = True               # open the built-in board block when a conductor starts
    board_editor: tuple = ()                   # command of the Markdown editor behind the key e
    board_viewer: tuple = ()                   # an own viewer command; replaces the built-in board
    warnings: tuple = ()
    max_workers_in_window: int = DEFAULT_MAX_WORKERS_IN_WINDOW
    conductor_prefix: str = DEFAULT_CONDUCTOR_PREFIX
    memory_vault: str = ""                     # folder of the shared Obsidian memory, "" = off
    pi_default_model: str = ""                 # [pi] model of Pi workers without --model, "provider/id"
    pi_default_effort: str = ""                # [pi] effort of Pi workers without --effort, "" = Pi's own
    pi_offline: bool = True                    # [pi] start Pi with --offline (no update or catalog checks)
    pi_max_parallel: int = DEFAULT_PI_MAX_PARALLEL  # [pi] Pi workers that may be active at the same time (1..12)
    pi_extra_args: tuple = ()                  # [pi] further Pi options of a fixed list (see pi_extra_args)
    pi_configured: bool = False                # the file has a [pi] table
    auto_update: bool = DEFAULT_AUTO_UPDATE    # [updates] update agy, claude, codex before a start
    update_check_interval_hours: int = DEFAULT_UPDATE_CHECK_INTERVAL_HOURS  # [updates] 1..168
    update_timeout_seconds: int = DEFAULT_UPDATE_TIMEOUT_SECONDS            # [updates] 15..600
    updates_configured: bool = False           # the file has an [updates] table
    asd_ste100: bool = False                   # style rule after ASD-STE100 in conductor, Solo and worker cards

    def is_enabled(self, kind):
        return kind in self.enabled_agents

    def quota_limit(self, kind):
        """Weekly limit in percent above which an agent should be spared, or None for no limit."""
        return self.quota_limits.get(kind)

    def session_limit(self, kind):
        """Limit of the rolling 5 hour window in percent above which an agent should be spared, or None."""
        return self.session_limits.get(kind)

    def conductor_model(self, kind):
        """The configured model of a conductor of this client ([conductor_models]), or "" for the client's own."""
        value = (self.conductor_models or {}).get(kind)
        return value if isinstance(value, str) else ""

    def conductor_effort(self, kind):
        """The configured effort of a conductor of this client ([conductor_efforts]), or "" for the client's own."""
        value = (self.conductor_efforts or {}).get(kind)
        return value if isinstance(value, str) else ""

    def blocked_for(self, kind):
        """The model ids [blocked_models] lists for this agent, in lower case."""
        return tuple((self.blocked_models or {}).get(kind) or ())

    def is_model_blocked(self, kind, model, resolved=None):
        """The entry of [blocked_models] that blocks `model` or the model it resolves to (an alias, a name
        with its level), or None. Only the exact name counts, without a context suffix such as "[1m]":
        "alpha-1-0" never blocks "alpha-1-1". For agy an entry without a level blocks all levels of that
        model ("alpha-1-0" also blocks "alpha-1-0-high")."""
        entries = self.blocked_for(kind)
        if not entries:
            return None
        for name in (model, resolved):
            if not isinstance(name, str) or not name.strip():
                continue
            names = {name.strip().lower(), agents.model_key(name)}
            if kind == "agy":
                names.add(agents.agy_level(name)[0])
            for entry in entries:
                if entry.lower() in names:
                    return entry
        return None

    def shows_blocked_models(self):
        """[blocked_models] is written and reported once it is there: a file without it stays as it was."""
        return self.blocked_models_configured or any(self.blocked_for(kind) for kind in agents.VALID_AGENTS)

    def shows_pi(self):
        """Pi appears in the file, in --config and in reports only once it is enabled or configured."""
        return "pi" in self.enabled_agents or self.pi_configured

    def listed_agents(self):
        """The agents of the limit tables: the default ones, and pi when it shows (see shows_pi)."""
        return agents.listed_agents(("pi",) if self.shows_pi() else ())

    def shows_updates(self):
        """[updates] is written to the file once it is there or differs from the defaults: a file without it
        stays byte for byte as it was."""
        return self.updates_configured or self.update_settings() != Config(path="").update_settings()

    def update_settings(self):
        return {"auto_update": self.auto_update, "check_interval_hours": self.update_check_interval_hours,
                "timeout_seconds": self.update_timeout_seconds}

    def pi_settings(self):
        return {"default_model": self.pi_default_model, "default_effort": self.pi_default_effort,
                "offline": self.pi_offline, "max_parallel": self.pi_max_parallel,
                "extra_args": list(self.pi_extra_args)}

    def as_dict(self):
        listed = self.listed_agents()
        out = {"path": self.path, "exists": self.exists, "language": self.language,
               "enabled_agents": list(self.enabled_agents), "default_conductor": self.conductor,
               "quota_limits": {kind: self.quota_limits.get(kind) for kind in listed},
               "session_limits": {kind: self.session_limits.get(kind) for kind in listed},
               "roles": dict(self.roles),
               "conductor_models": {kind: self.conductor_model(kind) for kind in agents.CONDUCTOR_AGENTS},
               "conductor_efforts": {kind: self.conductor_effort(kind) for kind in agents.CONDUCTOR_AGENTS},
               "conductor_prefix": self.conductor_prefix,
               "max_workers_in_window": self.max_workers_in_window,
               "handover_percent": self.handover_percent,
               "worker_rotation_percent": self.worker_rotation_percent,
               "agy_window_tokens": self.agy_window_tokens, "fetch_claude_usage": self.fetch_claude_usage,
               "board_auto_open": self.board_auto_open, "board_editor_command": list(self.board_editor),
               "board_viewer_command": list(self.board_viewer), "memory_vault": self.memory_vault,
               "asd_ste100": self.asd_ste100,
               "updates": self.update_settings(), "warnings": list(self.warnings)}
        if self.shows_blocked_models():
            out["blocked_models"] = {kind: list(self.blocked_for(kind)) for kind in agents.VALID_AGENTS
                                     if kind in listed or self.blocked_for(kind)}
        if self.shows_pi():
            out["pi"] = self.pi_settings()
        return out


# ---------------------------------------------------------------------------
# Location
# ---------------------------------------------------------------------------

def config_path(env=None):
    env = os.environ if env is None else env
    explicit = env.get("AH01_CONFIG")
    if explicit:
        return os.path.abspath(os.path.expanduser(_platform.expand_home(explicit, env)))
    base = env.get("XDG_CONFIG_HOME") or os.path.join(_platform.user_home(env), ".config")
    return os.path.join(base, "ah01", "config.toml")


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f"}


def _unescape(text):
    """The content of a basic TOML string (between the double quotes)."""
    def one(match):
        code = match.group(1)
        if code[0] in "uU":
            return chr(int(code[1:], 16))
        return _ESCAPES.get(code, code)
    return re.sub(r"\\(u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}|.)", one, text)


def _bare(text):
    """The positions of text that are outside of quoted strings, as (index, character)."""
    quote, escaped = "", False
    for index, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\" and quote == '"':
                escaped = True
            elif char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        else:
            yield index, char


def _mini_key(text):
    """A key as written in the file: bare, or quoted when it has other characters."""
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return _unescape(text[1:-1]) if text[0] == '"' else text[1:-1]
    return text


def _mini_path(text):
    """The parts of a key, which may be dotted (conductor_models.agy, a."b.c"): split at every dot outside
    of quotes, each part bare or quoted. ValueError for an empty bare part (a..b), as in tomllib."""
    dots = [index for index, char in _bare(text) if char == "."]
    parts = [text[a + 1:b] for a, b in zip([-1] + dots, dots + [len(text)])]
    if any(not part.strip() for part in parts):
        raise ValueError(f"invalid key {text.strip()!r}")
    return tuple(_mini_key(part) for part in parts)


def _mini_pair(text):
    """(key path, value text) of key = value, split at the first equals sign outside of quotes, the key
    split at its dots (_mini_path). None without an equals sign."""
    for index, char in _bare(text):
        if char == "=":
            return _mini_path(text[:index]), text[index + 1:]
    return None


def _mini_dotted(target, path, value, frozen=lambda depth: False):
    """Sets value at the key path below the table target, creating the tables a dotted key names, as
    tomllib does: an existing key at the end is an error, and so is a part on the way that holds no table
    or that frozen(depth) names (a table of its own [header], an inline table). Returns the paths, relative
    to target, of the tables made or extended on the way."""
    made = []
    for depth, part in enumerate(path[:-1], 1):
        if frozen(depth) or not isinstance(target.setdefault(part, {}), dict):
            raise ValueError(f"the key {'.'.join(path)!r} redefines {'.'.join(path[:depth])!r}")
        target = target[part]
        made.append(path[:depth])
    if path[-1] in target:
        raise ValueError(f"duplicate key {'.'.join(path)!r}")
    target[path[-1]] = value
    return made


def _mini_value(text):
    text = text.strip()
    if not text:
        raise ValueError("missing value")
    if text[0] == '"' and text[-1] == '"' and len(text) >= 2:
        return _unescape(text[1:-1])
    if text[0] == "'" and text[-1] == "'" and len(text) >= 2:
        return text[1:-1]
    if text[0] == "[" and text[-1] == "]":
        return [_mini_value(part) for part in _mini_split(text[1:-1])]
    if text[0] == "{" and text[-1] == "}":
        table, dotted = {}, set()   # dotted: the tables a dotted key made here, which more may extend
        for part in _mini_split(text[1:-1]):
            pair = _mini_pair(part)
            if pair is None:
                raise ValueError(f"expected key = value in {part!r}")
            path = pair[0]
            dotted.update(_mini_dotted(table, path, _mini_value(pair[1]),
                                       lambda depth: path[:depth] not in dotted and _has(table, path[:depth])))
        return table
    if text in ("true", "false"):
        return text == "true"
    try:
        return int(text.replace("_", ""))
    except ValueError:
        return float(text)


def _has(table, path):
    """True if the nested key path exists in table."""
    for part in path:
        if not isinstance(table, dict) or part not in table:
            return False
        table = table[part]
    return True


def _mini_split(text):
    """Splits a comma separated list, respecting quotes and nested brackets."""
    parts, depth, start = [], 0, 0
    for index, char in _bare(text):
        if char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(text[start:index])
            start = index + 1
    parts.append(text[start:])
    return [part for part in (p.strip() for p in parts) if part]


def _strip_comment(line):
    for index, char in _bare(line):
        if char == "#":
            return line[:index]
    return line


def parse_minimal_toml(text):
    """The subset of TOML that config.toml uses: tables, strings, integers, booleans, arrays, inline
    tables and dotted keys (`conductor_models.agy = "gemini-4-neon-xhigh"`, also inside a table or an
    inline table). Used on Python 3.10, which has no tomllib; it reads such a file to the same data.

    A key that is set twice in one table, a [table] that is opened twice, a [table] that opens an
    inline table again (`limits = {a = 1}` followed by `[limits]`) or a table a dotted key made
    (`a.b = 1` followed by `[a]`), and a dotted key that runs into a value, an inline table or a
    [table] of its own are errors, as in tomllib: a file with such a line is rejected on every Python
    version, and never read with the last of the two values or with both tables merged."""
    data, table, pending, declared = {}, None, "", set()
    current, sealed = (), set()  # path of the open table; paths of inline tables, which are complete
    dotted = set()               # paths of the tables dotted keys made: no [table] may open them again

    def seal(path, value):
        if isinstance(value, dict):
            sealed.add(path)
            for key, inner in value.items():
                seal(path + (key,), inner)
    for number, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw).strip()
        if pending:
            line = pending + " " + line
            pending = ""
        if not line:
            continue
        plain = "".join(char for _, char in _bare(line))  # brackets inside a string do not count
        if plain.count("[") + plain.count("{") > plain.count("]") + plain.count("}"):
            pending = line  # array or inline table continues on the next line
            continue
        try:
            pair = _mini_pair(line)
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}")
        if line.startswith("[") and line.endswith("]") and pair is None:
            table, name = data, line[1:-1]
            dots = [index for index, char in _bare(name) if char == "."]  # a dot in a quoted name is no level
            path = tuple(_mini_key(name[a + 1:b]) for a, b in zip([-1] + dots, dots + [len(name)]))
            if not name.startswith("["):  # [[array of tables]] may repeat, config.toml has none
                if path in declared or path in dotted:
                    raise ValueError(f"line {number}: the table {line} is defined twice")
                declared.add(path)
            for depth, part in enumerate(path, 1):
                if path[:depth] in sealed:
                    raise ValueError(f"line {number}: {line} opens an inline table again")
                table = table.setdefault(part, {})
                if not isinstance(table, dict):
                    raise ValueError(f"line {number}: {line} is not a table")
            current = path
            continue
        if pair is None:
            raise ValueError(f"line {number}: expected key = value")
        target = data if table is None else table
        path = pair[0]
        try:
            value = _mini_value(pair[1])
            made = _mini_dotted(target, path, value, lambda depth: current + path[:depth] in declared | sealed)
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}")
        dotted.update(current + part for part in made)
        seal(current + path, value)
    if pending:
        raise ValueError("unclosed bracket at the end of the file")
    return data


def parse_toml(text):
    """Parses config.toml with tomllib where Python has it, otherwise with the built-in parser. A file
    that tomllib rejects is also given to the built-in parser: where that rejects it too (a key that
    is set twice, a line without a value), its message is the one reported, so the warning reads the
    same on every Python version."""
    if _toml is None:
        return parse_minimal_toml(text)
    try:
        return _toml.loads(text)
    except ValueError:
        parse_minimal_toml(text)
        raise


def _percent(value, default, name, warnings):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= 99:
        if value is not None:
            warnings.append(f"{name} = {value!r} is not a percentage between 1 and 99, using {default}.")
        return default
    return int(value)


def _limit(value, default, kind, warnings, table="quota_limits"):
    """A limit from [quota_limits] or [session_limits]: a whole percentage, or no limit (false, 0,
    "none"). The limit is shown and compared as a whole number, so a fraction (89.9) is reported and
    never cut off silently."""
    if value is None:
        return default
    if value is False or (type(value) is int and value == 0) or (
            isinstance(value, str) and value.strip().lower() in _NO_LIMIT):
        return None
    if type(value) is not int or not 1 <= value <= 100:
        whole = "whole " if type(value) is float else ""
        warnings.append(f"{table}.{kind} = {value!r} is not a {whole}percentage between 1 and 100, "
                        f"using {default if default is not None else 'none'}.")
        return default
    return value


def _command(value, name, example, warnings):
    """A command from the file: a list of strings (program and arguments), empty or missing = none."""
    if not value:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(part, str) and part for part in value):
        warnings.append(f"{name} must be a list of strings, e.g. {example}. Ignored.")
        return ()
    return tuple(value)


def _valid_token_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1000


def _valid_worker_count(value):
    return type(value) is int and 1 <= value <= 12


def _role_text(value):
    """One line of text from a role name or value: line breaks and control characters become spaces."""
    return " ".join("".join(char if char.isprintable() else " " for char in value).split())


def _roles(raw, warnings, language):
    """[roles] from the file: every valid entry of the user, with any role names. A value is a non-empty
    string or a list of non-empty strings (joined with commas). No table means the default proposal."""
    if raw is None:
        return default_roles(language)
    if not isinstance(raw, dict):
        warnings.append(f"roles = {raw!r} is not a table of role = agent entries, using the default roles.")
        return default_roles(language)
    roles = {}
    for key, value in raw.items():
        name = _role_text(str(key))
        if isinstance(value, str):
            text = _role_text(value)
        elif isinstance(value, (list, tuple)) and value and all(
                isinstance(part, str) and _role_text(part) for part in value):
            text = ", ".join(_role_text(part) for part in value)
        else:
            text = ""
        if not name or not text:
            warnings.append(f"roles.{name or repr(key)} = {value!r} must be a non-empty string or a list "
                            f"of non-empty strings. Ignored.")
            continue
        roles[name] = text
    if not roles:
        warnings.append("roles has no valid entry, using the default roles.")
        return default_roles(language)
    return roles


def _table(data, name, warnings):
    """A table of the file as a dict. Anything else in its place (true, a number, a list) is reported
    and counts as an empty table, so its settings fall back to their defaults."""
    value = data.get(name)
    if isinstance(value, dict):
        return value
    if value is not None:
        warnings.append(f"{name} = {value!r} is not a table, using the defaults.")
    return {}


def _word(value, default):
    """A single word from the file, in lower case. Missing or empty means the default. Anything that
    is no string (true, a number, a list) becomes "", which the caller reports as unknown."""
    if value is None or value == "":
        return default
    return value.strip().lower() if isinstance(value, str) else ""


def _prefix(value):
    prefix = value.strip() if isinstance(value, str) else ""
    if (not 1 <= len(prefix) <= 16 or "·" in prefix
            or prefix.casefold() in {"old", "alt", "board", "gallery"}
            or any(unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for ch in value)):
        return None
    return prefix


def _pi_text(value):
    """A model name from [pi]: one word of printable characters that is no option, otherwise None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if (len(text) > PI_TEXT_MAX or text.startswith("-") or any(char.isspace() for char in text)
            or any(unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for char in text)):
        return None
    return text


def _pi_arg_problem(arg):
    """Why a single entry of [pi] extra_args is no clean word, or "". Never names the entry itself: it may
    hold a secret (a key after "="), and the reason ends up in --config and --doctor."""
    if not isinstance(arg, str) or not arg or len(arg) > PI_TEXT_MAX:
        return "is not a non-empty string"
    if any(unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for char in arg):
        return "has control characters"
    if arg != arg.strip():
        return "has spaces at its start or end"
    return ""


def _pi_value_problem(value):
    """Why the value of an option of [pi] extra_args is refused, or "" when it is fine."""
    if value is None:
        return "lacks the value its option needs"
    if _pi_arg_problem(value):
        return "has a value that is empty, too long, has control characters or spaces at its start or end"
    if value.startswith(("-", "@")):
        return "has a value that starts with - or @"
    return ""


def pi_extra_args(args):
    """(options, problems) of [pi] extra_args. options is the tuple ah01 passes on, with "--option=value"
    split into "--option", "value" (Pi itself only reads the separate form); problems is a list of
    (entry number from 1, reason), never with the text of an entry. With any problem the whole list is
    refused by the caller: a half list could change what the rest means."""
    options, problems, index = [], [], 0
    args = list(args)
    while index < len(args):
        number, arg = index + 1, args[index]
        index += 1
        problem = _pi_arg_problem(arg)
        if problem:
            problems.append((number, problem))
            continue
        name, equals, value = arg.partition("=")
        if arg in PI_FLAGS_NO_VALUE:
            options.append(arg)
        elif equals and name in PI_FLAGS_NO_VALUE:
            problems.append((number, "is an option without a value, but has one"))
        elif arg in PI_FLAGS_ONE_VALUE:
            value = args[index] if index < len(args) else None
            problem = _pi_value_problem(value)
            if problem:
                problems.append((number, problem))
            else:
                options += [arg, value]
            index += value is not None
        elif equals and name in PI_FLAGS_ONE_VALUE and name.startswith("--"):
            problem = _pi_value_problem(value)
            if problem:
                problems.append((number, problem))
            else:
                options += [name, value]
        else:
            problems.append((number, "is no option ah01 passes on to Pi (see [pi] in the README)"))
    return tuple(options), problems


def _pi(data, warnings):
    """The fields of the optional [pi] table. Pi is only used for workers, so a bad value is reported
    and replaced by its default; it never touches the other agents."""
    found = {}
    if "pi" not in data:
        return found
    table = _table(data, "pi", warnings)
    found["pi_configured"] = True
    model = table.get("default_model", "")
    if model in ("", None):
        model = ""
    elif _pi_text(model) is None:
        warnings.append(f"pi.default_model = {model!r} is not a model name (provider/model), ignored.")
        model = ""
    found["pi_default_model"] = _pi_text(model) or ""
    raw_effort = table.get("default_effort")
    effort = _word(raw_effort, "")
    if (raw_effort not in (None, "") and not effort) or (effort and effort not in agents.EFFORTS):
        warnings.append(f"pi.default_effort = {table.get('default_effort')!r} is unknown "
                        f"({', '.join(agents.EFFORTS)}), ignored.")
        effort = ""
    found["pi_default_effort"] = effort
    offline = table.get("offline", True)
    if not isinstance(offline, bool):
        warnings.append(f"pi.offline = {offline!r} is not true or false, using true.")
        offline = True
    found["pi_offline"] = offline
    parallel = table.get("max_parallel", DEFAULT_PI_MAX_PARALLEL)
    if not _valid_worker_count(parallel):
        warnings.append(f"pi.max_parallel = {parallel!r} → {DEFAULT_PI_MAX_PARALLEL} (1, 2, …, 12)")
        parallel = DEFAULT_PI_MAX_PARALLEL
    found["pi_max_parallel"] = parallel
    extra = table.get("extra_args", [])
    if extra in ((), [], None):
        extra = ()
    elif not isinstance(extra, (list, tuple)) or len(extra) > PI_EXTRA_ARGS_MAX:
        warnings.append(f"pi.extra_args must be a list of at most {PI_EXTRA_ARGS_MAX} strings, "
                        f'e.g. ["--no-mcp"]. Ignored.')
        extra = ()
    else:
        extra, bad = pi_extra_args(extra)
        if bad:
            # Entry numbers and reasons only: a refused entry may hold a key, and this text is shown.
            warnings.append("pi.extra_args ignored: " + "; ".join(f"entry {number} {why}" for number, why in bad)
                            + ".")
            extra = ()
    found["pi_extra_args"] = tuple(extra)
    return found


def _conductor_settings(data, warnings):
    """[conductor_models] and [conductor_efforts]: {agent: model} and {agent: effort} of the agents that
    conduct. A missing table or key means "" (the client's own default). A model is one word without
    spaces or control characters that does not start with "-"; an effort is one of agents.EFFORTS. Any
    other value, and a key that is no conductor, is reported and ignored."""
    models, efforts = dict(DEFAULT_CONDUCTOR_MODELS), dict(DEFAULT_CONDUCTOR_EFFORTS)
    for name, target in (("conductor_models", models), ("conductor_efforts", efforts)):
        for key, value in _table(data, name, warnings).items():
            kind = key.strip().lower() if isinstance(key, str) else ""
            if kind not in agents.CONDUCTOR_AGENTS:
                warnings.append(f"{name}.{key} is no conductor ({', '.join(agents.CONDUCTOR_AGENTS)}), ignored.")
                continue
            if value is None or value == "":
                continue
            if name == "conductor_models":
                text = _pi_text(value)
                if not text:
                    warnings.append(f"{name}.{kind} = {value!r} is not a model name, using the client's own.")
                    continue
                target[kind] = text
            else:
                effort = _word(value, "")
                if effort not in agents.EFFORTS:
                    warnings.append(f"{name}.{kind} = {value!r} is unknown ({', '.join(agents.EFFORTS)}), "
                                    "using the client's own.")
                    continue
                target[kind] = effort
    return {"conductor_models": models, "conductor_efforts": efforts}


def _blocked_models(data, warnings):
    """[blocked_models]: {agent: model ids} as a list of names or a single name, in lower case and without
    repetitions. An empty name is skipped; an unknown agent and anything that is no model name (one word
    without spaces or control characters) is reported and ignored."""
    found = dict(DEFAULT_BLOCKED_MODELS)
    for key, value in _table(data, "blocked_models", warnings).items():
        kind = key.strip().lower() if isinstance(key, str) else ""
        if kind not in agents.VALID_AGENTS:
            warnings.append(f"blocked_models.{key} is no agent ({', '.join(agents.VALID_AGENTS)}), ignored.")
            continue
        if not isinstance(value, (str, list, tuple)):
            warnings.append(f"blocked_models.{kind} = {value!r} is not a model name or a list of them, ignored.")
            continue
        names = list(found[kind])
        for entry in [value] if isinstance(value, str) else value:
            text = _pi_text(entry)
            if text:
                names.append(text.lower())
            elif text is None:
                warnings.append(f"blocked_models.{kind}: {entry!r} is not a model name, ignored.")
        found[kind] = tuple(dict.fromkeys(names))
    return {"blocked_models": found, "blocked_models_configured": isinstance(data.get("blocked_models"), dict)}


def _whole(value, default, low, high, name, warnings):
    """A whole number from low to high, otherwise the default (reported unless the value is missing)."""
    if type(value) is int and low <= value <= high:
        return value
    if value is not None:
        warnings.append(f"{name} = {value!r} is not a whole number from {low} to {high}, using {default}.")
    return default


def _updates(data, warnings):
    """The settings of [updates] as keyword arguments of Config."""
    table = _table(data, "updates", warnings)
    auto = table.get("auto_update", DEFAULT_AUTO_UPDATE)
    if not isinstance(auto, bool):
        warnings.append(f"updates.auto_update = {auto!r} is not true or false, using false.")
        auto = DEFAULT_AUTO_UPDATE
    return {"auto_update": auto,
            "update_check_interval_hours": _whole(table.get("check_interval_hours"), DEFAULT_UPDATE_CHECK_INTERVAL_HOURS,
                                                  *UPDATE_CHECK_INTERVAL_RANGE, "updates.check_interval_hours", warnings),
            "update_timeout_seconds": _whole(table.get("timeout_seconds"), DEFAULT_UPDATE_TIMEOUT_SECONDS,
                                             *UPDATE_TIMEOUT_RANGE, "updates.timeout_seconds", warnings),
            "updates_configured": isinstance(data.get("updates"), dict)}


def from_data(data, path, exists=True):
    """Builds a validated Config from parsed TOML. Unknown keys are ignored, bad values are replaced
    by the default and reported in warnings. Every value is checked for its type before it is used:
    no content of the file, whatever stands where, makes this raise."""
    warnings = []
    data = data if isinstance(data, dict) else {}

    language = _word(data.get("language"), DEFAULT_LANGUAGE)
    if language not in ("en", "de"):
        warnings.append(f"language = {data.get('language')!r} is unknown (en or de), using en.")
        language = DEFAULT_LANGUAGE

    raw_agents = data.get("enabled_agents")
    defaults = ", ".join(agents.DEFAULT_ENABLED_AGENTS)
    if raw_agents is None:
        enabled = agents.DEFAULT_ENABLED_AGENTS
    elif not isinstance(raw_agents, (str, list, tuple)):
        warnings.append(f"enabled_agents = {raw_agents!r} is not a list of agent names, "
                        f"the default agents stay enabled ({defaults}).")
        enabled = agents.DEFAULT_ENABLED_AGENTS
    else:
        names = [raw_agents] if isinstance(raw_agents, str) else list(raw_agents)

        def agent_name(entry):
            return entry.strip().lower() if isinstance(entry, str) else ""

        enabled = tuple(dict.fromkeys(agent_name(n) for n in names if agent_name(n) in agents.VALID_AGENTS))
        unknown = [str(n) for n in names if agent_name(n) not in agents.VALID_AGENTS]
        if unknown:
            warnings.append(f"enabled_agents: unknown agent(s) {', '.join(unknown)} ignored "
                            f"(allowed: {', '.join(agents.VALID_AGENTS)}).")
        if not enabled:
            warnings.append(f"enabled_agents is empty, the default agents stay enabled ({defaults}).")
            enabled = agents.DEFAULT_ENABLED_AGENTS
        elif not any(kind in agents.CONDUCTOR_AGENTS for kind in enabled):
            warnings.append(f"enabled_agents names no agent that can conduct ({', '.join(agents.CONDUCTOR_AGENTS)}): "
                            f"{', '.join(enabled)} only work(s) as a worker. Enable at least one of them.")

    conductor = _word(data.get("default_conductor"), AUTO)
    if conductor in agents.WORKER_ONLY_AGENTS:
        warnings.append(f"default_conductor = {conductor!r} only works as a worker, using auto.")
        conductor = AUTO
    elif conductor != AUTO and conductor not in agents.CONDUCTOR_AGENTS:
        warnings.append(f"default_conductor = {data.get('default_conductor')!r} is unknown, using auto.")
        conductor = AUTO
    elif conductor != AUTO and conductor not in enabled:
        warnings.append(f"default_conductor = {conductor!r} is not in enabled_agents, using auto.")
        conductor = AUTO

    raw_limits = _table(data, "quota_limits", warnings)
    limits = {kind: _limit(raw_limits.get(kind), DEFAULT_QUOTA_LIMITS[kind], kind, warnings)
              for kind in agents.VALID_AGENTS}
    # A file from before [session_limits] existed has no such table: the defaults apply, without a warning.
    raw_session = _table(data, "session_limits", warnings)
    session_limits = {kind: _limit(raw_session.get(kind), DEFAULT_SESSION_LIMITS[kind], kind, warnings,
                                   "session_limits")
                      for kind in agents.VALID_AGENTS}

    roles = _roles(data.get("roles"), warnings, language)
    conducting = _conductor_settings(data, warnings)
    blocked = _blocked_models(data, warnings)

    layout = _table(data, "layout", warnings)
    raw_prefix = layout.get("conductor_prefix", DEFAULT_CONDUCTOR_PREFIX)
    prefix = _prefix(raw_prefix)
    if prefix is None:
        prefix = DEFAULT_CONDUCTOR_PREFIX
        warnings.append(f"layout.conductor_prefix = {raw_prefix!a} → {prefix}")
    workers = layout.get("max_workers_in_window", DEFAULT_MAX_WORKERS_IN_WINDOW)
    if not _valid_worker_count(workers):
        warnings.append(f"layout.max_workers_in_window = {workers!r} → {DEFAULT_MAX_WORKERS_IN_WINDOW} "
                        "(1, 2, …, 12)")
        workers = DEFAULT_MAX_WORKERS_IN_WINDOW

    context = _table(data, "context", warnings)
    handover = _percent(context.get("handover_percent"), DEFAULT_HANDOVER_PERCENT,
                        "context.handover_percent", warnings)
    rotation = _percent(context.get("worker_rotation_percent"), DEFAULT_WORKER_ROTATION_PERCENT,
                        "context.worker_rotation_percent", warnings)
    window = context.get("agy_window_tokens")
    if not _valid_token_count(window):
        if window is not None:
            warnings.append(f"context.agy_window_tokens = {window!r} is not a token count, "
                            f"using {DEFAULT_AGY_WINDOW_TOKENS}.")
        window = DEFAULT_AGY_WINDOW_TOKENS

    quota = _table(data, "quota", warnings)
    fetch = quota.get("fetch_claude_usage", True)
    if not isinstance(fetch, bool):
        warnings.append(f"quota.fetch_claude_usage = {fetch!r} is not true or false, using true.")
        fetch = True

    board = _table(data, "board", warnings)
    auto_open = board.get("auto_open", True)
    if not isinstance(auto_open, bool):
        warnings.append(f"board.auto_open = {auto_open!r} is not true or false, using true.")
        auto_open = True
    editor = _command(board.get("editor_command"), "board.editor_command", '["code", "{file}"]', warnings)
    viewer = _command(board.get("viewer_command"), "board.viewer_command", '["glow", "{file}"]', warnings)

    vault = data.get("memory_vault", "")
    if not isinstance(vault, str) or any(unicodedata.category(ch) in {"Cc", "Cf", "Zl", "Zp"} for ch in vault):
        warnings.append(f"memory_vault = {vault!r} is not a folder path, the memory stays off.")
        vault = ""
    vault = "" if vault.strip().lower() in _NO_LIMIT else vault.strip()

    asd = data.get("asd_ste100", False)
    if not isinstance(asd, bool):
        warnings.append(f"asd_ste100 = {asd!r} is not true or false, using false.")
        asd = False

    pi = _pi(data, warnings)
    updates = _updates(data, warnings)

    return Config(path=path, exists=exists, language=language, enabled_agents=tuple(enabled),
                  conductor=conductor, quota_limits=limits, session_limits=session_limits, roles=roles,
                  handover_percent=handover,
                  worker_rotation_percent=rotation, agy_window_tokens=window, fetch_claude_usage=fetch,
                  board_auto_open=auto_open, board_editor=editor, board_viewer=viewer,
                  conductor_prefix=prefix, warnings=tuple(warnings), max_workers_in_window=workers,
                  memory_vault=vault, asd_ste100=asd, **conducting, **blocked, **pi, **updates)


_cache = {}


def load(env=None):
    """The active configuration. Cached per file state, so repeated calls cost one os.stat."""
    path = config_path(env)
    try:
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    cached = _cache.get(path)
    if cached and cached[0] == stamp:
        return cached[1]
    if stamp is None:
        cfg = Config(path=path)
    else:
        try:
            with open(path, encoding="utf-8") as handle:
                cfg = from_data(parse_toml(handle.read()), path)
        except (OSError, ValueError) as exc:  # tomllib.TOMLDecodeError is a ValueError
            cfg = Config(path=path, exists=True,
                         warnings=(f"{path} could not be read ({exc}). Defaults are in use.",))
    _cache[path] = (stamp, cfg)
    return cfg


def memory_vault_path(cfg=None, env=None):
    """The folder of the shared memory (`ah01 --memory`), absolute and with ~ expanded, or "" when it is
    off. $AH01_MEMORY_VAULT overrides memory_vault of config.toml ("none" or "off" turns it off)."""
    env = os.environ if env is None else env
    if env.get("AH01_NO_MEMORY") == "1":
        return ""
    raw = env.get("AH01_MEMORY_VAULT")
    if raw is None or not raw.strip():
        raw = (load(env) if cfg is None else cfg).memory_vault
    raw = (raw or "").strip()
    if not raw or raw.lower() in _NO_LIMIT:
        return ""
    return os.path.abspath(os.path.expanduser(_platform.expand_home(raw, env)))


def clean_memory_vault(value):
    """The value stored in config.toml for --memory-vault: "" for none or off, a path starting with ~
    as it is, anything else as an absolute path."""
    text = str(value or "").strip()
    if not text or text.lower() in _NO_LIMIT:
        return ""
    if any(unicodedata.category(ch) in {"Cc", "Cf", "Zl", "Zp"} for ch in text):
        raise ValueError(t("--memory-vault expects a folder path."))
    return text if _platform.expand_home(text) != text else os.path.abspath(text)


def default_conductor(cfg=None, env=None):
    """The agent that conducts when none is named.

    A configured default_conductor wins. With "auto" it is the first enabled and installed agent in the
    order agy, claude, codex: Codex is a strong worker and reviewer but not recommended as conductor.
    Pi never conducts. If no agent that can conduct is enabled (enabled_agents = ["pi"]), the answer is
    still one of them, the first one installed: the start then says that it is not enabled, instead of
    failing here."""
    cfg = load(env) if cfg is None else cfg
    if cfg.conductor != AUTO:
        return cfg.conductor
    order = ([kind for kind in agents.CONDUCTOR_PREFERENCE if kind in cfg.enabled_agents]
             or list(agents.CONDUCTOR_PREFERENCE))
    for kind in order:
        if agents.find_agent_binary(kind, env):
            return kind
    return order[0]


# ---------------------------------------------------------------------------
# Writing (ah01 --init)
# ---------------------------------------------------------------------------

def _toml_string(value):
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    text = re.sub(r"[\x00-\x1f\x7f]", lambda m: f"\\u{ord(m.group()):04x}", text)
    return '"' + text + '"'


def _toml_key(name):
    """A key for the file: bare when TOML allows it, quoted otherwise."""
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else _toml_string(name)


def render(cfg):
    """config.toml in its canonical form, with a comment for every setting. Pi (its limits and the [pi]
    table) is only written once it is enabled or configured: a file without it stays as it was."""
    listed = cfg.listed_agents()

    def table(values):
        return [f"{kind} = {values.get(kind)}" if values.get(kind) is not None else f'{kind} = "none"'
                for kind in listed]

    pi = [] if not cfg.shows_pi() else [
        "[pi]",
        "# Pi (https://pi.dev) as an optional worker for local or own models, never a conductor. It is used",
        '# once enabled_agents names "pi": `ah01 --spawn NAME --kind pi`.',
        '# Model of Pi workers without --model, as "provider/model", e.g. "ollama/qwen3:32b". A name without',
        "# provider must be unique in Pi's models.json.",
        f"default_model = {_toml_string(cfg.pi_default_model)}",
        '# Effort of Pi workers without --effort: low, medium, high, xhigh, max (ultra becomes max). Empty = Pi\'s own.',
        f"default_effort = {_toml_string(cfg.pi_default_effort)}",
        "# Start Pi with --offline: no update and catalog checks at the start. Requests to the model still work.",
        f"offline = {'true' if cfg.pi_offline else 'false'}",
        "# Pi workers that may be active at the same time (1 to 12). A local model shares one GPU: with 1 a second",
        "# Pi worker waits until the first is done. Cloud workers (agy, claude, codex) run in parallel anyway.",
        f"max_parallel = {cfg.pi_max_parallel}",
        '# Further Pi options from a fixed list (README), e.g. ["--no-mcp"] or ["--tools", "read,bash"].',
        "extra_args = [" + ", ".join(_toml_string(part) for part in cfg.pi_extra_args) + "]",
        "",
    ]

    blocked = [] if not cfg.shows_blocked_models() else [
        "# Models ah01 neither lists (`ah01 --models`) nor starts, per agent, as a list of exact names. A",
        "# successor with a new version number is not blocked, and an alias is free again once it points to one.",
        "# For agy a name without its level blocks all levels. Check for successors: `ah01 --models --check`.",
        "[blocked_models]",
        *(f"{kind} = [" + ", ".join(_toml_string(name) for name in cfg.blocked_for(kind)) + "]"
          for kind in agents.VALID_AGENTS if kind in listed or cfg.blocked_for(kind)),
        "",
    ]

    updates = [] if not cfg.shows_updates() else [
        "[updates]",
        "# Update the agent CLIs (agy, claude, codex) with their own update command before ah01 starts them.",
        "# false = only when you run `ah01 --update-agents`. A running Codex session is never updated under",
        "# its feet; a failed update is retried after 60 minutes at the earliest.",
        f"auto_update = {'true' if cfg.auto_update else 'false'}",
        "# Hours between two update checks of claude and agy (1 to 168). Codex reads its own version cache.",
        f"check_interval_hours = {cfg.update_check_interval_hours}",
        "# Seconds one update may take before it is stopped and the installed version starts (15 to 600).",
        f"timeout_seconds = {cfg.update_timeout_seconds}",
        "",
    ]

    return "\n".join([
        "# ah01 configuration. Written by `ah01 --init`, safe to edit by hand.",
        "# Show the active values: ah01 --config",
        "",
        '# Language of CLI output, hook cards and the installed skill: "en" or "de".',
        f"language = {_toml_string(cfg.language)}",
        "",
        "# The agent CLIs ah01 may start: any of \"agy\", \"claude\", \"codex\".",
        "enabled_agents = [" + ", ".join(_toml_string(kind) for kind in cfg.enabled_agents) + "]",
        "",
        '# Who conducts when you just type `ah01`. "auto" picks the first installed agent in the order',
        "# agy, claude, codex. Recommended conductors are agy and claude. Codex is a strong worker and",
        "# reviewer but not recommended as a native conductor.",
        f"default_conductor = {_toml_string(cfg.conductor)}",
        "",
        "# Folder of the shared memory, an Obsidian compatible Markdown vault (`ah01 --memory`). Empty = off.",
        "# Create it with `ah01 --memory init PATH`, for example ~/Documents/ah01-Vault.",
        f"memory_vault = {_toml_string(cfg.memory_vault)}",
        "",
        "# Style rule after ASD-STE100 (Simplified Technical English) for conductor, Solo and workers: short",
        "# active sentences, one idea each, the same word for the same thing, no filler and no unasked paths,",
        "# hashes or technical dumps. Natural prose, never telegraphic. false = off. Takes effect at the next",
        "# turn, also in running sessions; switch it with `ah01 --init --asd-ste100 on|off`.",
        f"asd_ste100 = {'true' if cfg.asd_ste100 else 'false'}",
        "",
        "# Weekly usage in percent above which an agent is spared for workers. \"none\" = no limit.",
        "[quota_limits]",
        *table(cfg.quota_limits),
        "",
        "# Usage of the rolling 5 hour window in percent above which an agent is spared until that window",
        "# resets. \"none\" = no limit. Antigravity reports no such value.",
        "[session_limits]",
        *table(cfg.session_limits),
        "",
        "# Model of a conductor (team and Solo) per client when it starts without --model. Empty = the",
        "# client's own default. A --model at the start, a Solo run that goes on and a successor, which takes",
        "# over the model its predecessor really ran last, come first. Workers (--spawn) never use it.",
        '# For agy a full name with its level, e.g. agy = "gemini-4-neon-xhigh". A conductor whose session',
        "# runs on another model than the one named here is warned once (agy, claude).",
        "[conductor_models]",
        *(f"{kind} = {_toml_string(cfg.conductor_model(kind))}" for kind in agents.CONDUCTOR_AGENTS),
        "",
        "# Effort of a conductor per client when it starts without --effort: low, medium, high, xhigh, max,",
        "# ultra. Empty = the client's own. With agy a model name that already ends in its level needs none.",
        "[conductor_efforts]",
        *(f"{kind} = {_toml_string(cfg.conductor_effort(kind))}" for kind in agents.CONDUCTOR_AGENTS),
        "",
        *blocked,
        "# Which agent is preferred for which kind of task. This list is yours: change the entries, remove",
        "# them or add roles of your own (for example docs or mobile). A value is free text or a list of",
        "# agents. The conductor reads the list with `ah01 --config` and follows it. Model size and effort",
        "# are not fixed here: the conductor chooses them per task (`ah01 --models`).",
        "[roles]",
        *(f"{_toml_key(name)} = {_toml_string(value)}" for name, value in cfg.roles.items()),
        "",
        "[context]",
        "# Context usage in percent at which the conductor must hand over to a fresh successor.",
        f"handover_percent = {cfg.handover_percent}",
        "# Context usage in percent at which a worker should finish up and be replaced by a fresh one.",
        f"worker_rotation_percent = {cfg.worker_rotation_percent}",
        "# Context window of the Antigravity model in tokens (its transcript reports tokens, not percent).",
        f"agy_window_tokens = {cfg.agy_window_tokens}",
        "",
        "[quota]",
        "# Ask Anthropic's usage endpoint for the weekly and 5 hour Claude usage, with the login Claude Code",
        "# already stored on this machine. false = only read locally cached values.",
        f"fetch_claude_usage = {'true' if cfg.fetch_claude_usage else 'false'}",
        "",
        "[layout]",
        "# Text or symbol before the active conductor topic in Rex.",
        f"conductor_prefix = {_toml_string(cfg.conductor_prefix)}",
        "# Maximum number of simultaneous workers in the conductor's window (besides the live board).",
        "# Workers 1 to 3 stack on the right; workers 4 to 6 split those rows into a 2x3 grid below the board.",
        '# Further workers go into a separate "<topic> workers" tab once the limit is reached. Whole number from 1 to 12.',
        f"max_workers_in_window = {cfg.max_workers_in_window}",
        "",
        "[board]",
        "# The built-in live board (`ah01 --board`) opens at the top right of the window when a conductor",
        "# starts. false = open it yourself with `ah01 --board --open-pane`.",
        f"auto_open = {'true' if cfg.board_auto_open else 'false'}",
        "# The Markdown editor behind the key e in the board, as a list: program and arguments. {file} is",
        "# replaced by the path of the board file; without it the path is appended. Empty = $VISUAL or",
        "# $EDITOR, otherwise the system's default program for the file.",
        "editor_command = [" + ", ".join(_toml_string(part) for part in cfg.board_editor) + "]",
        "# An own viewer instead of the built-in board: this command runs once when a conductor starts",
        "# ({file} is replaced by the path of board.md), and the built-in board block is not opened.",
        "viewer_command = [" + ", ".join(_toml_string(part) for part in cfg.board_viewer) + "]",
        "",
        *updates,
        *pi,
    ])


def init(env=None, language=None, enabled=None, conductor=None, quota_limits=None, handover=None,
         rotation=None, session_limits=None, max_workers_in_window=None, conductor_prefix=None,
         agy_window_tokens=None, memory_vault=None, auto_update=None, asd_ste100=None):
    """Creates or updates config.toml without asking anything.

    Values that are not passed keep what the existing file says (or the default). The [roles] list is
    preserved unless unchanged defaults follow a language switch. An existing file that changes is kept as
    config.toml.bak, byte for byte. The rewritten file keeps the permission bits of the old one, and
    the copy is readable by the owner at most: a private config (0600) and its copy stay private under
    any umask. Raises ValueError for values that make no sense, OSError if the file cannot be read or
    written.
    Returns dict(path, created, changed, backup, config)."""
    current = load(env)
    path = current.path
    language = current.language if language is None else str(language).strip().lower()
    if language not in ("en", "de"):
        raise ValueError(t("Unknown language {value!r} (en or de).", value=language))
    if enabled is None:
        enabled = current.enabled_agents
    else:
        enabled = tuple(dict.fromkeys(str(kind).strip().lower() for kind in enabled if str(kind).strip()))
        unknown = [kind for kind in enabled if kind not in agents.VALID_AGENTS]
        if unknown or not enabled:
            raise ValueError(t("Unknown agent(s) {names} (allowed: agy, claude, codex, pi).",
                               names=", ".join(unknown) or "-"))
        if not any(kind in agents.CONDUCTOR_AGENTS for kind in enabled):
            raise ValueError(t("Pi only works as a worker: enable at least one agent that can conduct as well "
                               "(agy, claude, codex)."))
    if conductor is None:
        conductor = current.conductor if current.conductor in enabled else AUTO
    else:
        conductor = str(conductor).strip().lower()
        if conductor in agents.WORKER_ONLY_AGENTS:
            raise ValueError(t("{value!r} only works as a worker and cannot conduct (auto, agy, claude, codex).",
                               value=conductor))
        if conductor != AUTO and conductor not in agents.CONDUCTOR_AGENTS:
            raise ValueError(t("Unknown conductor {value!r} (auto, agy, claude, codex).", value=conductor))
        if conductor != AUTO and conductor not in enabled:
            raise ValueError(t("The conductor {value!r} is not among the enabled agents ({names}).",
                               value=conductor, names=", ".join(enabled)))
    limits = dict(current.quota_limits)
    for kind, value in (quota_limits or {}).items():
        if kind not in agents.VALID_AGENTS:
            raise ValueError(t("Unknown agent {value!r} in a quota limit.", value=kind))
        if value is not None and not 1 <= value <= 100:
            raise ValueError(t("The quota limit for {kind} must be between 1 and 100, or none.", kind=kind))
        limits[kind] = value
    session = dict(current.session_limits)
    for kind, value in (session_limits or {}).items():
        if kind not in agents.VALID_AGENTS:
            raise ValueError(t("Unknown agent {value!r} in a session limit.", value=kind))
        if value is not None and not 1 <= value <= 100:
            raise ValueError(t("The session limit for {kind} must be between 1 and 100, or none.", kind=kind))
        session[kind] = value
    if handover is not None and not 1 <= handover <= 99:
        raise ValueError(t("The handover threshold must be between 1 and 99 percent."))
    if rotation is not None and not 1 <= rotation <= 99:
        raise ValueError(t("The worker rotation threshold must be between 1 and 99 percent."))
    if agy_window_tokens is None:
        agy_window_tokens = current.agy_window_tokens
    elif not _valid_token_count(agy_window_tokens):
        raise ValueError(t("--agy-window-tokens expects a whole number of at least 1000, got {value!r}.",
                           value=agy_window_tokens))
    if max_workers_in_window is None:
        max_workers_in_window = current.max_workers_in_window
    elif not _valid_worker_count(max_workers_in_window):
        raise ValueError(t("--max-workers-in-window expects a whole number from 1 to 12, got {value!r}.",
                           value=max_workers_in_window))
    if auto_update is not None and not isinstance(auto_update, bool):
        raise ValueError(t("--auto-update expects on or off."))
    if asd_ste100 is not None and not isinstance(asd_ste100, bool):
        raise ValueError(t("--asd-ste100 expects on or off."))
    roles = current.roles
    if not current.exists or (language != current.language and _is_default_roles(roles, current.language)):
        roles = default_roles(language)
    prefix = current.conductor_prefix if conductor_prefix is None else _prefix(conductor_prefix)
    if prefix is None:
        raise ValueError(t("Choose a conductor prefix of 1 to 16 characters without controls or ·. "
                           "The names old, alt, board and gallery are reserved."))
    new = Config(path=path, exists=True, language=language, enabled_agents=enabled, conductor=conductor,
                 conductor_prefix=prefix,
                 max_workers_in_window=max_workers_in_window,
                 quota_limits=limits, session_limits=session, roles=roles,
                 conductor_models=dict(current.conductor_models), conductor_efforts=dict(current.conductor_efforts),
                 blocked_models=dict(current.blocked_models),
                 blocked_models_configured=current.blocked_models_configured,
                 handover_percent=current.handover_percent if handover is None else int(handover),
                 worker_rotation_percent=current.worker_rotation_percent if rotation is None else int(rotation),
                 agy_window_tokens=agy_window_tokens, fetch_claude_usage=current.fetch_claude_usage,
                 board_auto_open=current.board_auto_open, board_editor=current.board_editor,
                 board_viewer=current.board_viewer,
                 memory_vault=current.memory_vault if memory_vault is None else clean_memory_vault(memory_vault),
                 pi_default_model=current.pi_default_model, pi_default_effort=current.pi_default_effort,
                 pi_offline=current.pi_offline, pi_max_parallel=current.pi_max_parallel,
                 pi_extra_args=current.pi_extra_args,
                 pi_configured=current.pi_configured,
                 auto_update=current.auto_update if auto_update is None else auto_update,
                 update_check_interval_hours=current.update_check_interval_hours,
                 update_timeout_seconds=current.update_timeout_seconds,
                 updates_configured=current.updates_configured,
                 asd_ste100=current.asd_ste100 if asd_ste100 is None else asd_ste100)
    data = render(new).encode("utf-8")
    old = None
    if os.path.lexists(path):
        # What is there is read as bytes: a file in another encoding is kept as it is, and a file that
        # cannot be read is never replaced, because it could not be kept as config.toml.bak.
        try:
            with open(path, "rb") as handle:
                old = handle.read()
        except OSError as exc:
            raise OSError(t("{path} exists and cannot be read ({error}). Left untouched.", path=path,
                            error=exc.strerror or exc))
    backup = None
    if old == data:
        return {"path": path, "created": False, "changed": False, "backup": None, "config": new}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    keep = _mode(path) if old is not None else None
    if old is not None:
        # The copy holds the whole config: readable by the owner at most, never more open than the
        # config itself, and never more open than a copy that is already there.
        backup = path + ".bak"
        limit, previous = (0o600 if keep is None else keep & 0o600), _mode(backup)
        _replace(backup, old, limit if previous is None else limit & previous)
    _replace(path, data, keep)
    _cache.pop(path, None)
    return {"path": path, "created": old is None, "changed": True, "backup": backup, "config": load(env)}


def _mode(path):
    """Permission bits of an existing file, or None."""
    try:
        return stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        return None


def _replace(path, data, mode=None):
    """Replaces `path` atomically with the bytes `data`. With `mode` the file has exactly these
    permission bits from the moment it appears: the temporary file is created owner-only and gets its
    final bits before it takes the place of the old file. Without `mode` (a new file) the umask decides."""
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        os.unlink(tmp)
    except OSError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666 if mode is None else 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            if mode is not None:
                _platform.fchmod_if_supported(handle.fileno(), mode)
        _platform.replace_atomic(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
