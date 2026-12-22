"""`ah01 --statusline`: a status line command for Claude Code that also records the context level.

Claude Code hands its status line command the state of the session as JSON on stdin, including the
context window. That is the only place where Claude reports a measured context level with a real
denominator, so this tap stores it for the run (<bus>/.runtime/.ctx/). `ah01 --list`, the conductor
label and the handover threshold of the hook read it from there.

    ah01 --statusline                       prints a short line of its own
    ah01 --statusline --pass-to '<command>' feeds the same JSON to your status line command and
                                            passes its output and exit code through

Only identity and numbers are stored: session id, transcript path with its size and change time, block,
used, limit, percent, and the id of the model Claude names (model.id). A call counts as work in the run only when the session, the numbers or the
transcript changed since the last one (see shows_progress).
`used` is input + cache creation + cache read tokens of context_window.current_usage, `limit` is
context_window.context_window_size. If Claude names used_percentage, that value counts. Without a
denominator or a session id the entry says "unknown". Nothing is ever estimated, and a failure to
store never disturbs the status line.
"""
import json
import math
import os
import stat
import subprocess
import sys
import threading

from . import _platform, protocol, runs


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def measurement(data):
    """(used, limit, percent) from the status line JSON. Each value may be None."""
    window = data.get("context_window")
    if not isinstance(window, dict):
        return None, None, None
    usage = window.get("current_usage")
    used = None
    if isinstance(usage, dict):
        parts = [_number(usage.get(name)) for name in
                 ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
        if any(part is not None for part in parts):
            used = sum(max(0, part) for part in parts if part is not None)
    elif _number(usage) is not None:
        used = max(0, usage)  # short form without a breakdown: the context length itself
    limit = _number(window.get("context_window_size"))
    limit = limit if limit is not None and limit > 0 else None
    return used, limit, _number(window.get("used_percentage"))


def role(env):
    """(role, name) of the session from the launcher's environment: conductor before worker."""
    if env.get("AH01_SOLO") == "1":
        return "solo", ""
    if (env.get("AH01_CONDUCTOR") or "").strip() == "1":
        return "conductor", ""
    name = (env.get("AH01_WORKER") or "").strip()
    return ("worker", name) if name else ("", "")


def store(data, env):
    """Writes the context state if the session belongs to a run. Returns the entry or None."""
    if (env.get("AH01_ISOLATED") or "").strip() == "1":
        return None
    session_role, name = role(env)
    bus_dir = (env.get("BUS_DIR") or "").strip()
    if not session_role or not bus_dir or not isinstance(data, dict) or protocol.claude_subagent(data):
        return None
    block_id = (env.get("REX_BLOCK") or "").strip()
    key = runs.ctx_key(session_role, name, block_id)
    if not key:
        return None
    used, limit, percent = measurement(data)
    session_id = data.get("session_id")
    session_id = session_id.strip() if isinstance(session_id, str) else ""
    prev = runs.read_ctx(bus_dir, key)
    entry = runs.ctx_entry("claude", session_role, name, block_id, session_id, used=used, limit=limit,
                           percent=percent, source="claude_statusline",
                           transcript_path=str(data.get("transcript_path") or ""))
    stamp = transcript_stamp(entry.get("transcript_path"))
    if stamp is not None:
        entry["transcript_mtime_ns"], entry["transcript_size"] = stamp
    # The model the session runs on (--list and --watch show it): the one Claude names in this very call
    # first. Otherwise the one the hook found in the transcript of this very session stays, but only while
    # the transcript is unchanged since: a newer answer may come from another model (a /model switch), and
    # without a stored model core.model_fields reads it from the transcript itself.
    model = model_id(data)
    if model:
        entry["model"] = model
    elif (isinstance(prev, dict) and session_id and prev.get("session_id") == session_id
            and prev.get("block_id") == block_id and isinstance(prev.get("model"), str) and prev["model"]
            and runs.model_stamp(prev) == stamp):
        entry["model"] = prev["model"]
    return entry if runs.write_ctx(bus_dir, key, entry, record_activity=shows_progress(prev, entry)) else None


def model_id(data):
    """The id of the model Claude names in the status line JSON (model.id, or model as a plain string),
    or "": one word of at most 200 characters without control characters, not a placeholder."""
    model = data.get("model") if isinstance(data, dict) else None
    if isinstance(model, dict):
        model = model.get("id")
    text = model.strip() if isinstance(model, str) else ""
    if (not text or len(text) > 200 or text[0] in "<-"
            or any(char.isspace() or not char.isprintable() for char in text)):
        return ""
    return text


def transcript_stamp(path):
    """(mtime_ns, size) of the regular transcript file, or None."""
    if not isinstance(path, str) or not os.path.isabs(path):
        return None
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return (st.st_mtime_ns, st.st_size) if stat.S_ISREG(st.st_mode) else None


def shows_progress(prev, entry):
    """True if this status line call proves work since the last one: a first entry, another session, other
    token numbers, or a transcript that grew or changed. Claude Code may run the status line on a timer in
    an idle session as well; such a call repeats itself and does not count as work in the run."""
    if not isinstance(prev, dict):
        return True
    if any(prev.get(name) != entry.get(name) for name in ("session_id", "used", "limit", "percent_used")):
        return True
    stamp = (entry.get("transcript_mtime_ns"), entry.get("transcript_size"))
    return stamp != (None, None) and stamp != (prev.get("transcript_mtime_ns"), prev.get("transcript_size"))


def own_line(data, env):
    """The line shown when no other status line command is passed: model, role, context level."""
    parts = []
    model = data.get("model") if isinstance(data, dict) else None
    if isinstance(model, dict) and model.get("display_name"):
        parts.append(str(model["display_name"]))
    session_role, name = role(env)
    if session_role:
        parts.append("ah01 Solo" if session_role == "solo" else f"ah01 {name or session_role}")
    used, limit, percent = measurement(data) if isinstance(data, dict) else (None, None, None)
    if percent is None and used is not None and limit:
        percent = used / limit * 100
    if percent is not None:
        parts.append(f"ctx {int(round(percent))}%")
    return " · ".join(parts)


def _start_statusline(command, env):
    if not _platform.IS_WINDOWS:
        return subprocess.Popen(command, shell=True, stdin=subprocess.PIPE)
    # Claude invokes the status line via Git Bash. Preserve its shell for a wrapped command.
    for key in ("CLAUDE_CODE_GIT_BASH_PATH", "SHELL"):
        shell = env.get(key, "")
        if os.path.basename(shell).lower() in ("bash", "bash.exe") and os.path.isfile(shell):
            return subprocess.Popen([shell, "-c", command], stdin=subprocess.PIPE, **_platform.UTF8_SUBPROCESS)
    return subprocess.Popen(command, shell=True, stdin=subprocess.PIPE, **_platform.UTF8_SUBPROCESS)


def main(argv, stdin=None, stdout=None, env=None):
    env = os.environ if env is None else env
    stdin = getattr(sys.stdin, "buffer", sys.stdin) if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    pass_to = None
    if argv[:1] == ["--pass-to"] and len(argv) == 2:
        pass_to = argv[1]
    elif argv:
        sys.stderr.write("Usage: ah01 --statusline [--pass-to '<command>']\n")
        return 2
    raw = stdin.read()
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    try:
        data = json.loads(raw.decode("utf-8", "replace")) if raw.strip() else {}
    except ValueError:
        data = {}

    child = None
    if pass_to:
        try:
            child = _start_statusline(pass_to, env)
        except OSError as exc:
            sys.stderr.write(f"ah01 --statusline: {pass_to}: {exc}\n")
            return 127

    def feed():
        try:
            # Preserve the payload byte for byte, including LF, even with a Windows text pipe.
            getattr(child.stdin, "buffer", child.stdin).write(raw)
        except OSError:
            pass  # the command closed stdin already
        finally:
            try:
                child.stdin.close()  # always, also after a write error: otherwise the pipe stays open
            except OSError:
                pass

    feeder = None
    if child is not None:
        feeder = threading.Thread(target=feed)
        feeder.start()
    try:
        store(data, env)  # runs while the other command works
    except Exception:
        pass  # the status line never depends on storing
    if child is None:
        line = own_line(data, env) + "\n"
        if _platform.IS_WINDOWS and hasattr(stdout, "buffer"):
            stdout.buffer.write(line.encode("utf-8", errors="replace"))
        else:
            stdout.write(line)
        return 0
    feeder.join()
    code = child.wait()
    return code if code >= 0 else 128 - code
