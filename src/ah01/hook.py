"""The ah01 hook: one source for the invisible hooks of Antigravity, Claude Code and Codex.

Entry: `ah01 --hook --client agy|claude|codex`, registered in the client configurations
    agy     PreInvocation (before every model call)
    claude  SessionStart and UserPromptSubmit
    codex   UserPromptSubmit
The payload arrives as JSON on stdin, the answer leaves as JSON on stdout. The hook never fails
loudly: any error ends in `{}` and exit code 0, so a broken hook cannot block an agent.
A call with --client claude from a Codex session is recognised by its transcript path under .codex/
or by CODEX_THREAD_ID.

Three levels, every rule exactly once:
  1. The card (texts in cards.py): role, paths, quota and the core rules.
  2. The handbook skills/SKILL.md, read once per conversation.
  3. The task file task-<name>.md with the brief, review rules per task type in REVIEW_PROFILES.md.

Role: AH01_CONDUCTOR=1 (conductor) or AH01_WORKER=<name>, bus from BUS_DIR. Both are set by the
launcher. A session without a role gets no card.

Turn deduplication:
  agy fires PreInvocation before every model call. The card comes only with the first call of a turn,
  after a compaction (CHECKPOINT), when the task changed (worker), when the handbook changed (conductor)
  or in the handover turn. How a turn is recognised:
    - invocationNum counts 0, 1, 2, ... within a turn and starts at 0 again with every turn (also for
      wake-up turns after background tasks without a USER_INPUT); the value 0 does arrive in the JSON.
    - initialNumSteps grows with every model call and is therefore NOT a turn key. It only serves as a
      label in the state.
    - Without invocationNum: the number of finished model answers (PLANNER_RESPONSE without tool_calls)
      plus the USER_INPUT steps in the transcript; without a transcript, lastUserInput is the fallback key.
  claude/codex: additionalContext stays in the conversation. So the card comes once per session
  (SessionStart or the first UserPromptSubmit) and after that only for a handover, a changed task or a
  changed handbook. Conductor prompts without a card receive a one-line language reminder.
  Every call also remembers, per Rex block, which session runs there in
  <state>/hook-state/pane-<block>.json, even without a role (solo session): `ah01 --park` takes the
  conversation id from there. Never for an isolated session.

Old conductor after a handover:
  As long as previous-conductor.json names an old conductor block that is still open (not the own block,
  for Solo only its split target, same Rex session), a conductor or Solo session gets one reminder line
  (cards.old_conductor_open_notice) in every turn after the handover turn: claude/codex with every
  UserPromptSubmit, agy with the first model call of a turn. A plain file read, never a Rex call.
  `ah01 --close` and, for a block already gone, `--handover-check` and `--watch` remove the record.

Large bus:
  brief.md, board.md and decisions.md are read in full by every successor. Once they reach BUS_WARN_TOTAL_BYTES
  together or one of them BUS_WARN_FILE_BYTES, a conductor or Solo session gets one warning
  (cards.bus_size_warning), once per session (bus_size_warned in the session state): a successor is a new
  session and is warned again. Only os.stat, the files are never read here, and never a Rex call.

Isolation:
  Codex memory consolidation and identified subagents receive no hook output and write no state.
  AH01_ISOLATED=1 (a fresh CLI session a worker started for itself): agy gets only the 75/90 percent
  warnings and the rotation notice, claude/codex get only context notices. Never a card, a compaction
  notice or a handover instruction, and the session never takes over the block's pane binding or
  context state.
  Native agy subagents inherit the environment of their block (AH01_WORKER, AH01_CONDUCTOR) and also get
  only the 75/90 percent warnings. How they are recognised:
    1. parentConversationId is set, or rootConversationId differs from conversationId in the payload,
    2. the transcript starts with a SYSTEM_MESSAGE "[Message] ... sender=<parent id>" instead of USER_INPUT,
    3. the conversation database has a parent_conversation_id (from the subagent's second model call on),
    4. only with incomplete start data (rootConversationId missing, transcript missing or empty and
       lastUserInput empty): a subagent only if another main session or a proven subagent was active in
       this block within the last ten minutes. Not sticky.
  A main session is proven when the transcript starts with USER_INPUT, or rootConversationId equals
  conversationId without a parent id in the database. Both beat the pane binding, which is then
  rewritten for the new session.
  Self-healing: the turn key and invocationNum are never stored in the subagent branch, and as long as
  a main session has not received a card (skill_announced missing), every call is due for one. A main
  session that call 0 wrongly isolated gets its first card with the next call at the latest.

Context thresholds, all read from config.toml:
  The handover instruction of the conductor (context.handover_percent), the rotation notice of a worker
  (context.worker_rotation_percent) and the warning levels 75 and 90 percent are separate states and
  fire independently. A jump from below the handover threshold straight past 75 or 90 percent therefore
  triggers the warning and the handover instruction.

Context state in .ctx/: the hook stores the state of the session for conductor and workers in the
runtime directory of the run (<bus>/.runtime/.ctx/), workers under <name>.json, conductors under
_conductor-<block>.json. `ah01 --list` and the conductor's block label read it.
  agy:    last measurement from the transcript, denominator context.agy_window_tokens.
  claude: the measurement is written by the status line tap (`ah01 --statusline`). The hook only records
          which block and session belong together while there is no entry for the session yet.
  codex:  last complete token_count line of the bound rollout file (last_token_usage and
          model_context_window, never the session total).
Without a real measurement or a real denominator the status is "unknown". Nothing is ever estimated.
With a measured value the thresholds apply at UserPromptSubmit for Claude and Codex sessions as well,
with the window of the session instead of the agy window.

Model of a session: when [conductor_models] of config.toml names a model for the client, a conductor or
Solo session whose transcript shows another model gets one warning per pair of models, first in the hook's
answer (agy: the last model answer of the transcript scan, or the last one that is no helper of the
orchestrator, claude/codex: core.transcript_model_state). A worker is checked the same way against the
AH01_MODEL (and AH01_EFFORT) of its start. The expected name is always the one the start really passes to
the client (core.started_model). Never a subagent or an isolated session. The compared running model goes into the context entry (model), where --list and
--watch read it. It never blocks and never changes the transcript or the client's settings.

Probe: AH01_HOOK_PROBE=1 (or a file probe.on in hook-state/) appends one line per agy call to
<state>/hook-state/probe.log (conversationId, invocationNum, initialNumSteps, turn key, card yes/no).
"""
import hashlib
import json
import ntpath
import os
import re
import stat
import sys
import time

from . import _platform, agents, cards, config, protocol, runs

# Window for the fallback with incomplete start data: a native subagent starts while its main session
# (pane binding "seen") or a sibling subagent ("subagent_seen") is at work. Both stamps are renewed at
# most every 60 s; ten minutes also cover long model calls without hitting blocks that went quiet.
PANE_ACTIVE_WINDOW_SEC = 10 * 60
WARN_LOW = 75
WARN_HIGH = 90
# Size of brief.md, board.md and decisions.md from which on a conductor or Solo session is warned (bus_size_notice).
BUS_WARN_TOTAL_BYTES = 120 * 1024
BUS_WARN_FILE_BYTES = 60 * 1024


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def env(name):
    return (os.environ.get(name) or "").strip()


def block_env():
    """Id of the own Rex block, or "" outside Rex."""
    return env("REX_BLOCK")


def window_env():
    return env("REX_WINDOW_ID")


def read_payload():
    try:
        raw = getattr(sys.stdin, "buffer", sys.stdin).read()
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {}
    return data if isinstance(data, dict) else {}


def safe_name(value):
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(value or "unknown"))[:120] or "unknown"


def state_folder():
    """<state>/hook-state: session states, pane bindings and the probe log."""
    return os.path.join(runs.state_dir(), "hook-state")


def load_state(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(path, state):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False)
        _platform.replace_atomic(tmp, path)
    except Exception:
        pass


def file_sig(path):
    try:
        st = os.stat(path)
        return f"{path}:{st.st_mtime_ns}:{st.st_size}"
    except Exception:
        return ""


def launcher_info():
    """(short name for the card, path for the handover instruction) of the launcher."""
    exe = env("AH01_EXECUTABLE")
    name = _platform.strip_exe(ntpath.basename(exe)) or "ah01"
    return name, exe or _platform.find_exe("ah01") or "ah01"


def core_module():
    """Loads core only when needed. None if it cannot be loaded.

    The hook runs before every model call, and core is the heaviest module of the package. It is needed
    only for the path resolution without an inherited bus and for Codex sessions."""
    try:
        from . import core
        return core
    except Exception:
        return None


def core_bus_dir(window_id):
    """Bus without an inherited BUS_DIR: the window binding, through the one path resolution in core."""
    try:
        return core_module().resolve_bus_dir(window_id=window_id or "default") or ""
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Context state in .ctx/ (format and path are defined in runs.ctx_entry, runs.ctx_path)
# ---------------------------------------------------------------------------

def ctx_key(info):
    if not info.get("bus_dir"):
        return None
    return runs.ctx_key(info.get("role"), info.get("agent_name"), info.get("block_id"))


def ctx_write(info, agent, session_id, **values):
    """Stores the context state of this session in the runtime directory of the run. Returns the entry
    or None."""
    try:
        key = ctx_key(info)
        if not key:
            return None
        entry = runs.ctx_entry(agent, info["role"], info.get("agent_name"), info.get("block_id"), session_id,
                               **values)
        runs.write_ctx(info["bus_dir"], key, entry)
        return entry
    except Exception:
        return None


def claude_state(info, payload, session_id, isolated=False):
    """State of a Claude session. The measurement is written by the status line tap (`ah01 --statusline`).

    The hook only records which block and session belong together, as long as there is no entry for
    this session yet (status "unknown" until the first measurement), and reads the state for the
    thresholds. A stored state counts only for exactly the session that measured it: without an own
    session id none fits. An isolated session never writes: the entry belongs to the worker itself."""
    session_id = str(session_id or "").strip()
    try:
        key = ctx_key(info)
        if not key:
            return None
        entry = runs.read_ctx(info["bus_dir"], key)
        fits = (bool(session_id) and entry and entry.get("agent") == "claude"
                and entry.get("block_id") == info.get("block_id") and bool(entry.get("session_id"))
                and entry.get("session_id") == session_id)
        if fits:
            return entry
    except Exception:
        return None
    if isolated:
        return None
    return ctx_write(info, "claude", session_id, transcript_path=str(payload.get("transcript_path") or ""))


def codex_state(info, payload, session_id, isolated=False):
    """State of a Codex session: bind the rollout file (hook payload, otherwise the path column of the
    thread table) and store the last complete token_count measurement from it. Without a source the
    status is "unknown". An isolated session is measured but not stored."""
    try:
        core = core_module()
        key = ctx_key(info)
        if core is None or not key:
            return None
        path = str(payload.get("transcript_path") or "")
        if not (path and os.path.isfile(path)):
            path = core.codex_rollout_path(session_id) or ""
        entry = core.codex_entry(info["role"], info.get("agent_name"), info.get("block_id"), session_id,
                                 path or None)
        if not isolated:
            runs.write_ctx(info["bus_dir"], key, entry)
        return entry
    except Exception:
        return None


def context_notices(info, entry, state, cfg):
    """Handover instruction or rotation notice and the warning levels 75/90 percent for Claude and Codex
    sessions, each exactly once.

    The basis is a measured value only (status "ok"). When the level falls below a threshold again after
    a compaction, that threshold is armed again. The window named is the one of the session."""
    if not entry or entry.get("status") != "ok":
        return []
    try:
        level = float(entry["percent_used"])
    except (KeyError, TypeError, ValueError):
        return []
    used, limit = entry.get("used"), entry.get("limit")
    pct = int(round(level))
    k = int(round(used / 1000)) if isinstance(used, (int, float)) else None
    limit_k = int(round(limit / 1000)) if isinstance(limit, (int, float)) and limit > 0 else None
    threshold = cfg.worker_rotation_percent if info["role"] == "worker" else cfg.handover_percent
    if level < threshold:
        state["handover_notified"] = False
    if level < WARN_LOW:
        state["warn_level"] = 0
    elif level < WARN_HIGH:
        state["warn_level"] = min(int(state.get("warn_level") or 0), WARN_LOW)
    msgs = []
    if level >= threshold and not state.get("handover_notified"):
        state["handover_notified"] = True
        if info["role"] == "solo":
            msgs.append(cards.solo_handover_notice(pct, launcher_path=launcher_fields(info)[1]))
        elif info["role"] == "conductor":
            msgs.append(cards.conductor_handover_notice(k, pct, info["bus_dir"], launcher_fields(info)[1]))
        else:
            result_file = os.path.join(info["bus_dir"], f"result-{info['agent_name']}.md")
            msgs.append(cards.worker_rotation_notice(k, pct, result_file))
    warn_level = int(state.get("warn_level") or 0)
    if level >= WARN_HIGH and warn_level < WARN_HIGH:
        state["warn_level"] = WARN_HIGH
        msgs.append(cards.warn_90_notice(k, pct, limit_k))
    elif level >= WARN_LOW and warn_level < WARN_LOW:
        state["warn_level"] = WARN_LOW
        msgs.append(cards.warn_75_notice(k, pct, limit_k))
    return msgs


# ---------------------------------------------------------------------------
# Model of a session: conductor ([conductor_models] of config.toml) and worker (AH01_MODEL of its start)
# ---------------------------------------------------------------------------

def expected_model(info, kind, cfg):
    """The model name a session should run on, or "": the name its start really passes to the client
    (core.started_model, the same one agent_flags uses), so the hook, --list and --watch compare against
    exactly what was started. A conductor or Solo session: [conductor_models] and [conductor_efforts] of
    config.toml for its client (an agy name that ends in its level takes no effort from there, as at the
    start, core.conductor_settings). A worker: the AH01_MODEL and AH01_EFFORT its start set (only while
    AH01_AGENT names this client), so gemini-4-neon-high with --effort medium is gemini-4-neon-medium.
    Without a model: nothing to compare."""
    role = (info or {}).get("role")
    if role in ("conductor", "solo"):
        model, effort = cfg.conductor_model(kind), cfg.conductor_effort(kind)
        if kind == "agy" and agents.agy_level(model)[1]:
            effort = ""
    elif role == "worker" and env("AH01_AGENT").lower() in ("", kind) and env("AH01_MODEL"):
        model, effort = env("AH01_MODEL"), env("AH01_EFFORT").lower()
    else:
        return ""
    if not model.strip():
        return ""
    core = core_module()
    if core is None:
        return model.strip()
    models = core.agy_cached_models((info or {}).get("bus_dir")) if kind == "agy" else None
    return core.started_model(kind, model, effort, models)


def model_mismatch(info, kind, actual, state, cfg, path=""):
    """(running model, warning) of a session against the model it should run on (expected_model): the
    warning that it runs on another one, or "". Once per pair of running and expected model
    (state["warned_model_mismatch"]); once the session runs on the expected model again, the mark is
    cleared, so a later switch is reported anew. Without an expected model or without a model in the
    transcript there is nothing to compare: ("", ""). Only reads: never blocks, never touches the
    transcript or the client's settings. The running model is returned only when it was compared, so the
    caller can store it in the context entry (--list and --watch show it).

    agy names helper steps of its orchestrator and variants in the transcript as well: before a difference
    counts, the running model is read from the transcript in path (core.transcript_model_state without
    strict): the last model that is no helper, a variant as its selectable name, an unknown name as it
    is (another model, never an older one from behind it). When there is none, nothing is reported and
    the mark stays as it is."""
    expected = expected_model(info, kind, cfg)
    if not expected or not actual:
        return "", ""

    def matches(model):
        return agents.model_matches(kind, expected, model)

    if kind == "agy" and not matches(actual):
        core = core_module()
        models = core.agy_cached_models(info.get("bus_dir")) if core else None
        actual = (core.transcript_model_state(path, "agy", models, strict=False)[0] if core and path else None) or ""
        if not actual:
            return "", ""
    if matches(actual):
        state.pop("warned_model_mismatch", None)
        return actual, ""
    key = f"{actual}|{expected}"
    if state.get("warned_model_mismatch") == key:
        return actual, ""
    state["warned_model_mismatch"] = key
    return actual, cards.model_mismatch_notice(actual, expected, info["role"], launcher_fields(info)[0])


def model_stamp(entry):
    """The transcript stamp the stored model of a context entry was read at, or None: the one the hook
    stored with it (model_mtime_ns, model_size), otherwise the one of the status line measurement."""
    return runs.model_stamp(entry)


def client_transcript(payload, entry):
    """The transcript a claude or codex session writes (hook payload, otherwise the file its context entry
    names), or ""."""
    return str(payload.get("transcript_path") or "") or (entry or {}).get("rollout_path") \
        or (entry or {}).get("transcript_path") or ""


def transcript_stamp(path):
    """(mtime_ns, size) of the regular transcript file, or None (as statusline.transcript_stamp)."""
    if not isinstance(path, str) or not os.path.isabs(path):
        return None
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return (st.st_mtime_ns, st.st_size) if stat.S_ISREG(st.st_mode) else None


def client_model(client, payload, entry):
    """The model a claude or codex session ran last, from its transcript (client_transcript), or ""."""
    core = core_module()
    path = client_transcript(payload, entry)
    if core is None or not path:
        return ""
    return core.transcript_model_state(path, client)[0] or ""


# ---------------------------------------------------------------------------
# Transcript (agy)
# ---------------------------------------------------------------------------

def scan_transcript(path):
    info = {
        "given": bool(path),
        "present": False,
        "last_tokens": 0,
        "checkpoints": 0,
        "user_inputs": 0,
        "finals": 0,       # finished model answers without a tool call = ended turns
        "first_step": None,
        "last_model": "",  # the model of the last model answer: what the session runs on now
    }
    if not path or not os.path.isfile(str(path)):
        return info
    try:
        with open(str(path), "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                if info["first_step"] is not None and not any(
                    marker in line for marker in ("CHECKPOINT", "PLANNER_RESPONSE", "USER_INPUT")
                ):
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                if info["first_step"] is None:
                    info["first_step"] = obj
                step_type = obj.get("type")
                if step_type == "CHECKPOINT":
                    info["checkpoints"] += 1
                    info["last_tokens"] = 0  # the level after a compaction is known only with the next model call
                elif step_type == "USER_INPUT":
                    info["user_inputs"] += 1
                elif step_type == "PLANNER_RESPONSE":
                    if isinstance(obj.get("model"), str) and obj["model"].strip():
                        info["last_model"] = obj["model"].strip()
                    total = (obj.get("input_tokens") or 0) + (obj.get("cache_read_tokens") or 0)
                    if total > 0:
                        info["last_tokens"] = total
                    if not obj.get("tool_calls"):
                        info["finals"] += 1
    except Exception:
        pass
    info["present"] = info["first_step"] is not None
    return info


def first_step_is_subagent_message(step):
    if not isinstance(step, dict) or step.get("type") != "SYSTEM_MESSAGE":
        return False
    content = str(step.get("content") or "")
    return "[Message]" in content and "sender=" in content


def db_parent_conversation(own_id):
    db_path = os.path.join(_platform.user_home(), ".gemini", "antigravity-cli", "conversation_summaries.db")
    if not own_id or not os.path.isfile(db_path):
        return False
    try:
        import pathlib
        import sqlite3
        con = sqlite3.connect(pathlib.Path(db_path).as_uri() + "?mode=ro", uri=True, timeout=0.5)
        try:
            row = con.execute(
                "SELECT parent_conversation_id FROM conversation_summaries WHERE conversation_id = ?",
                (own_id,),
            ).fetchone()
        finally:
            con.close()
        return bool(row and str(row[0] or "").strip())
    except Exception:
        return False


def detect_native_subagent(payload, tx, state, pane_binding):
    """True for native agy subagents. Order: explicit metadata before incomplete start data."""
    if state.get("subagent"):
        return True
    own_id = str(payload.get("conversationId") or "").strip()
    parent_id = str(payload.get("parentConversationId") or "").strip()
    root_id = str(payload.get("rootConversationId") or "").strip()
    if parent_id or (root_id and own_id and root_id != own_id):
        state["subagent"] = True
        return True
    first = tx.get("first_step")
    if first_step_is_subagent_message(first):
        state["subagent"] = True
        return True
    if isinstance(first, dict) and first.get("type") == "USER_INPUT":
        return False  # proven main session
    if db_parent_conversation(own_id):
        state["subagent"] = True
        return True
    if root_id and root_id == own_id:
        return False  # proven main session (own root, no parent id in the database): beats the pane binding
    incomplete_start = not tx.get("present") and not str(payload.get("lastUserInput") or "").strip()
    if incomplete_start and pane_binding.get("agent") == "agy":
        main_conv = str(pane_binding.get("session_id") or "")
        try:
            last_active = max(float(pane_binding.get("seen") or 0), float(pane_binding.get("subagent_seen") or 0))
            recent = (time.time() - last_active) < PANE_ACTIVE_WINDOW_SEC
        except Exception:
            recent = False
        if main_conv and main_conv != own_id and recent:
            return True  # not sticky: the next call with a transcript decides again
    return False


# ---------------------------------------------------------------------------
# Role, bus and task
# ---------------------------------------------------------------------------

def resolve_role():
    """Role from the environment the launcher set.

    Returns dict(role, agent_name, block_id, window_id, bus_dir, board_file, launcher, launcher_path).
    role is "conductor", "worker" or "" (no card). A role without a bus is no role: there would be
    nothing the card could point to."""
    block_id, window_id = block_env(), window_env()
    agent_name = env("AH01_WORKER")
    if env("AH01_SOLO") == "1":
        role = "solo"
    elif env("AH01_CONDUCTOR") == "1":
        role = "conductor"
    elif agent_name:
        role = "worker"
    else:
        role = ""
    bus_dir = env("BUS_DIR")
    if role and not bus_dir:
        bus_dir = core_bus_dir(window_id)
    if not bus_dir:
        role = ""
    board_file = env("AH01_BOARD_FILE") or (protocol.bus_file(bus_dir, protocol.BOARD_FILE) if bus_dir else "")
    launcher, launcher_path = launcher_info()
    return {
        "role": role,
        "agent_name": agent_name if role == "worker" else "",
        "block_id": block_id,
        "window_id": window_id,
        "bus_dir": bus_dir,
        "board_file": board_file,
        "launcher": launcher,
        "launcher_path": launcher_path,
    }


def launcher_fields(info):
    """(launcher, launcher_path) of a role. A role built without them decides from the environment."""
    if info.get("launcher") and info.get("launcher_path"):
        return info["launcher"], info["launcher_path"]
    return launcher_info()


def conductor_card(info, first, get_ready, cfg=None):
    launcher = launcher_fields(info)[0]
    if info.get("role") == "solo":
        return cards.solo_card(info["bus_dir"], info["board_file"], first=first, get_ready=get_ready,
                               launcher=launcher, cfg=cfg)
    return cards.conductor_card(info["bus_dir"], info["board_file"], cards.quota_line(info["bus_dir"], launcher),
                                first, get_ready, launcher=launcher, cfg=cfg)


# Which task file counts, which role it states and how the worker's card is built is decided in
# cards.py, for the hook and for the card the launcher inlines alike.
active_task_file = cards.active_task_file


def build_worker_card(info, task_file, cfg=None):
    return cards.task_worker_card(info["agent_name"], info["bus_dir"], task_file, cfg=cfg)


def style_switch(role, card, state, cfg):
    """The style rule after ASD-STE100 (asd_ste100 in config.toml) switched while a session runs: config.toml
    is read at every call, so the switch counts from the next turn on, without a restart. Once per switch:
    switched off, every role gets STE100_OFF (the rule it got earlier is still in its context); switched
    on, a worker without a new card this turn (its card does not come back every turn) gets the short
    rule. A conductor and a Solo session carry the rule in their turn card or language reminder anyway.
    state["asd_ste100"] holds the setting the session got last. Returns the line or ""."""
    on = cards.ste100(cfg)
    before = bool(state.get("asd_ste100", False))
    if on or "asd_ste100" in state:   # with the rule never on, the session state stays as it was
        state["asd_ste100"] = on
    if before == on or (on and (card or role != "worker")):
        return ""
    return cards.ste100_notice(on, role)


def handover_signal(info, user_input, state, fresh_session):
    """Returns (handover_file, signature) for a handover that has not been announced yet, otherwise
    ("", "")."""
    bus_dir = info["bus_dir"]
    explicit = protocol.is_handover_prompt(user_input)
    env_file = env("AH01_HANDOVER_FILE")
    active_txt = runs.runtime_path(bus_dir, "active-handover.txt")
    active_file = ""
    if fresh_session or explicit:
        try:
            with open(active_txt, "r", encoding="utf-8", errors="replace") as fh:
                active_file = fh.read().strip()
        except Exception:
            active_file = ""
    handover_file = env_file or active_file or (os.path.join(bus_dir, protocol.HANDOVER_FILE) if explicit else "")
    if not handover_file:
        return "", ""
    try:
        sig = f"{os.path.realpath(handover_file)}:{os.stat(handover_file).st_mtime_ns}"
    except Exception:
        sig = f"{os.path.realpath(handover_file)}:0"
    reported = state.get("handover_reported") or ""
    if sig == reported:
        return "", ""
    # First announcement in this session: the start prompt of a handover (with agy it stays in
    # lastUserInput for the whole turn) or the launcher's signal at session start. Not again after that.
    if not reported and (explicit or (fresh_session and (env_file or active_file))):
        return handover_file, sig
    # Successor session: handover.md was updated since the last announcement. The conductor that writes
    # it (its handover instruction was already delivered) is not treated as a recipient.
    if env_file and reported and not state.get("handover_notified"):
        return handover_file, sig
    return "", ""


def consume_handover(info, handover_file, sig, state):
    state["handover_reported"] = sig
    active_txt = runs.runtime_path(info["bus_dir"], "active-handover.txt")
    try:
        with open(active_txt, "r", encoding="utf-8", errors="replace") as fh:
            named = fh.read().strip()
        if not named or os.path.realpath(named) == os.path.realpath(handover_file):
            os.remove(active_txt)
    except Exception:
        pass


def delivery_sig(info):
    """Signature of what the session got with its last full card: mode, bus, language and rules. When it changes, the
    full card comes once more (policy_changed)."""
    mode = "solo" if info["role"] == "solo" else "team"
    policy = solo_sig() if mode == "solo" else skill_sig()
    return "|".join((mode, info["bus_dir"], env("AH01_LANG"), policy))


def handover_card(info, path):
    addendum = cards.solo_handover_addendum if info["role"] == "solo" else cards.handover_addendum
    return addendum(path, info["bus_dir"], info["board_file"], launcher_fields(info)[0])


def old_conductor_notice(info):
    """The one-line reminder for a conductor or Solo session whose old conductor block is still open after
    a handover (previous-conductor.json names it and it is neither the own block nor another split target),
    else "". A plain file read, never a Rex call: --close, --handover-check and --watch clear the record."""
    if not info or info.get("role") not in ("conductor", "solo") or env("AH01_ISOLATED") == "1":
        return ""
    try:
        previous = runs.open_previous_conductor(info["bus_dir"], block_env() or None, env("REX_SESSION") or None)
    except Exception:
        return ""
    if not previous:
        return ""
    return cards.old_conductor_open_notice(previous["conductor_block_id"], launcher_fields(info)[0])


def bus_size_notice(info, state):
    """The warning, once per session, that brief.md, board.md and decisions.md of the run have grown too large,
    else "". Sizes come from os.stat only; a missing or unreadable file counts as 0. An older run with a
    German-named brief or board is measured by the file it really has (protocol.bus_file)."""
    if (not info or info.get("role") not in ("conductor", "solo") or env("AH01_ISOLATED") == "1"
            or state.get("bus_size_warned")):
        return ""
    sizes = {}
    for name in (protocol.BRIEF_FILE, protocol.BOARD_FILE, protocol.DECISIONS_FILE):
        try:
            path = protocol.bus_file(info["bus_dir"], name)
            st = os.stat(path)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if stat.S_ISREG(st.st_mode):
            sizes[os.path.basename(path)] = st.st_size
    if not sizes:
        return ""
    total, largest = sum(sizes.values()), max(sizes, key=sizes.get)
    if total < BUS_WARN_TOTAL_BYTES and sizes[largest] < BUS_WARN_FILE_BYTES:
        return ""
    state["bus_size_warned"] = True
    return cards.bus_size_warning(None, round(total / 1024), largest, round(sizes[largest] / 1024))


def skill_sig():
    """Signature of the handbook and of the SYSTEM_AND_OPS guide in the active language: a change to
    either brings the full start card back into a running conductor session (policy_changed)."""
    return "|".join(file_sig(path) for path in (cards.skill_file(), cards.ops_guide_file()))


def solo_sig():
    """Signature of the Solo rules. Solo does not load the handbook, its rules are the start card itself: an update that
    changes them brings the full card back into a running Solo session once."""
    return hashlib.sha256(cards.solo_rules().encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# agy (PreInvocation)
# ---------------------------------------------------------------------------

def run_agy(payload):
    cfg = config.load()
    limit = cfg.agy_window_tokens
    limit_k = int(round(limit / 1000))
    handover_tokens = limit * cfg.handover_percent / 100.0
    rotation_tokens = limit * cfg.worker_rotation_percent / 100.0
    warn_low_tokens = limit * WARN_LOW / 100.0
    warn_high_tokens = limit * WARN_HIGH / 100.0

    isolated_session = env("AH01_ISOLATED") == "1"
    conv_id = str(payload.get("conversationId") or "unknown")
    folder = state_folder()
    state_file = os.path.join(folder, f"agy-{safe_name(conv_id)}.json")
    state = load_state(state_file)
    state.setdefault("warn_level", 0)
    state.setdefault("handover_notified", False)
    state.setdefault("notified_checkpoints", 0)
    transcript = str(payload.get("transcriptPath") or "")
    if not transcript and _platform.IS_WINDOWS and re.fullmatch(r"[a-zA-Z0-9_-]+", conv_id) and conv_id != "unknown":
        candidate = os.path.join(_platform.user_home(), ".gemini", "antigravity-cli", "brain", conv_id,
                                 ".system_generated", "logs", "transcript.jsonl")
        if os.path.isfile(candidate):
            transcript = candidate
    tx = scan_transcript(transcript)
    binding_file = os.path.join(folder, f"pane-{safe_name(block_env() or 'nopane')}.json")
    binding = load_state(binding_file)

    subagent = (not isolated_session) and detect_native_subagent(payload, tx, state, binding)
    isolated = isolated_session or subagent
    now = time.time()

    def stale(key):
        try:
            return now - float(binding.get(key) or 0) > 60
        except Exception:
            return True

    if not isolated:
        if binding.get("agent") != "agy" or binding.get("session_id") != conv_id:
            # a new main session takes over the block
            save_state(binding_file, {"agent": "agy", "session_id": conv_id, "cwd": str(payload.get("cwd") or ""),
                                      "transcript_path": transcript, "seen": now})
        elif stale("seen"):
            save_state(binding_file, {**binding, "seen": now})
    elif subagent and state.get("subagent") and stale("subagent_seen"):
        # A proven subagent keeps the block active, so that subagents started late (nested ones) are
        # recognised too. The binding itself stays with the main session.
        save_state(binding_file, {**binding, "subagent_seen": now})

    last_tokens = tx["last_tokens"]
    pct = int(round(last_tokens / limit * 100)) if last_tokens else 0
    k_tokens = int(round(last_tokens / 1000))
    msgs = []

    # 1. Compaction: reset the warning levels that are below their mark again afterwards (all sessions).
    #    The notice with its working instruction goes to main sessions only, never to isolated sessions
    #    or subagents (see 3.).
    new_compaction = tx["checkpoints"] > int(state.get("notified_checkpoints") or 0)
    if new_compaction:
        state["notified_checkpoints"] = tx["checkpoints"]
        if last_tokens < warn_low_tokens:
            state["warn_level"] = 0
        elif last_tokens < warn_high_tokens:
            state["warn_level"] = min(int(state.get("warn_level") or 0), WARN_LOW)

    # 2. Role only with the first call of a turn, otherwise from the cache in the session state.
    user_input = str(payload.get("lastUserInput") or payload.get("prompt") or "").strip()
    initial_steps = payload.get("initialNumSteps")
    try:
        invocation = int(payload["invocationNum"]) if payload.get("invocationNum") is not None else None
    except Exception:
        invocation = None
    if invocation is not None:
        # A new turn starts when invocationNum is 0 again or smaller than with the last call.
        last = state.get("invocation_num")
        first_in_turn = (state.get("turn_key") is None or last is None or invocation == 0
                         or invocation < int(last))
        turn_key = f"i{initial_steps}_u{tx['user_inputs']}" if first_in_turn else state.get("turn_key")
    else:
        if tx["present"]:
            turn_key = f"f{tx['finals']}_u{tx['user_inputs']}"
        else:
            turn_key = "l" + hashlib.sha1(user_input.encode("utf-8")).hexdigest()[:12]
        first_in_turn = state.get("turn_key") != turn_key
    new_checkpoint = tx["checkpoints"] > int(state.get("card_checkpoint") or 0)

    info = None
    if not isolated:
        cached = state.get("role_cache")
        if (first_in_turn or new_checkpoint or not isinstance(cached, dict)
                or (cached.get("role") == "solo") != (env("AH01_SOLO") == "1")
                or (env("BUS_DIR") and env("BUS_DIR") != cached.get("bus_dir"))):
            info = resolve_role()
            state["role_cache"] = info
        else:
            info = cached
    role = (info or {}).get("role") or ""
    running, model_warning = "", ""
    if role:
        runs.record_activity(info["bus_dir"])   # a model call of a session in the run: real work
        # A session on another model than it should run on (see 7.), and the model it really runs on.
        running, model_warning = model_mismatch(info, "agy", tx["last_model"], state, cfg,
                                                transcript)
        # Context state for `--list` and the conductor's label. A brand-new start without a measurement
        # is "unknown".
        ctx_write(info, "agy", conv_id, used=last_tokens or None, limit=limit if last_tokens else None,
                  source="agy_transcript", transcript_path=transcript,
                  model=running)
    # Self-healing: as long as this session has not received a card (for example call 0 was taken for a
    # subagent because of incomplete start data, or the task was not there yet), every call is due.
    card_due = first_in_turn or not state.get("skill_announced")

    # 3. Compaction notice for main sessions only.
    if new_compaction and not isolated:
        if role == "solo":
            msgs.append(cards.solo_compaction_notice(launcher=launcher_fields(info)[0]))
        else:
            msgs.append(cards.compaction_notice(tx["checkpoints"]))

    # 4. Handover instruction (conductor) or rotation notice (worker), independent of the warning levels.
    threshold = rotation_tokens if (role == "worker" or isolated_session) else handover_tokens
    if new_compaction and last_tokens < threshold:
        state["handover_notified"] = False
    if isolated_session and env("AH01_WORKER") and last_tokens >= rotation_tokens and not state.get("handover_notified"):
        state["handover_notified"] = True
        name = env("AH01_WORKER")
        msgs.append(cards.worker_rotation_notice(k_tokens, pct, os.path.join(env("BUS_DIR"), f"result-{name}.md")))
    if role and last_tokens >= threshold and not state.get("handover_notified"):
        state["handover_notified"] = True
        if role == "solo":
            msgs.append(cards.solo_handover_notice(pct, launcher_path=launcher_fields(info)[1]))
        elif role == "conductor":
            msgs.append(cards.conductor_handover_notice(k_tokens, pct, info["bus_dir"], launcher_fields(info)[1]))
        else:
            result_file = os.path.join(info["bus_dir"], f"result-{info['agent_name']}.md")
            msgs.append(cards.worker_rotation_notice(k_tokens, pct, result_file))

    # 5. Warning levels 90 and 75 percent (also for isolated sessions and subagents).
    warn_level = int(state.get("warn_level") or 0)
    if last_tokens >= warn_high_tokens and warn_level < WARN_HIGH:
        state["warn_level"] = WARN_HIGH
        msgs.append(cards.warn_90_notice(k_tokens, pct, limit_k))
    elif last_tokens >= warn_low_tokens and warn_level < WARN_LOW:
        state["warn_level"] = WARN_LOW
        msgs.append(cards.warn_75_notice(k_tokens, pct, limit_k))

    # 6. Role card, deduplicated per turn. A successor whose old conductor block is still open gets a
    #    one-line reminder in every later turn (not in the handover turn, whose card names --close).
    emitted = False
    old_notice = ""
    if role:
        card = ""
        if role in ("conductor", "solo"):
            fresh_session = not state.get("skill_announced")
            handover_file, h_sig = handover_signal(info, user_input, state, fresh_session)
            current_skill = delivery_sig(info)
            policy_changed = bool(state.get("skill_sig")) and state.get("skill_sig") != current_skill
            if card_due or new_checkpoint or handover_file or policy_changed:
                # The full start card at session start, after a compaction, with a handover and after a
                # handbook change; in every other turn only the two line turn card (agy repeats it).
                first = fresh_session or new_checkpoint or bool(handover_file) or policy_changed
                # The start-up line only in the very first card of the session, never in a later turn card
                # (with agy, lastUserInput keeps the start prompt across wake-up turns).
                startup = fresh_session and protocol.is_start_prompt(user_input) and not handover_file
                card = conductor_card(info, first, startup, cfg)
                if handover_file:
                    card += "\n" + handover_card(info, handover_file)
                    consume_handover(info, handover_file, h_sig, state)
                    state["handover_turn_key"] = turn_key   # the handover card already names --close
                state["skill_sig"] = current_skill
            if first_in_turn and not handover_file and state.get("handover_turn_key") != turn_key:
                old_notice = old_conductor_notice(info)
        else:
            task_file = active_task_file(info["bus_dir"], info["agent_name"],
                                         bound_file=cards.bound_task_file(info["bus_dir"], info["agent_name"]))
            t_sig = file_sig(task_file) if task_file else ""
            if task_file and (card_due or new_checkpoint or t_sig != state.get("task_mtime")):
                card = build_worker_card(info, task_file, cfg)
            if task_file:
                state["task_mtime"] = t_sig
        if first_in_turn or card:
            style = style_switch(role, card, state, cfg)
            if style:
                msgs.append(style)
        if card:
            msgs.append(card)
            emitted = True
            state["skill_announced"] = True
            state["card_checkpoint"] = tx["checkpoints"]
        if old_notice:
            msgs.append(old_notice)
        size_notice = bus_size_notice(info, state)
        if size_notice:
            msgs.append(size_notice)
    if not isolated:
        # Never store in the subagent's early exit: a main session classified wrongly there would not get
        # its first card with the next call of the same turn.
        state["turn_key"] = turn_key
        if invocation is not None:
            state["invocation_num"] = invocation

    # Probe for live acceptance: by environment or, for agy processes that already run, by a flag file.
    if env("AH01_HOOK_PROBE") == "1" or os.path.isfile(os.path.join(folder, "probe.on")):
        try:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "probe.log"), "a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "t": round(time.time(), 3), "conversationId": conv_id,
                    "invocationNum": payload.get("invocationNum"), "initialNumSteps": initial_steps,
                    "user_inputs": tx["user_inputs"], "turn_key": turn_key, "role": role,
                    "payload_keys": sorted(payload.keys()),
                    "isolated": isolated, "card": emitted,
                }, ensure_ascii=False) + "\n")
        except Exception:
            pass

    # 7. A conductor on another model than [conductor_models] names, a worker on another model than its
    #    start asked for: first, so it cannot be overlooked.
    if model_warning:
        msgs.insert(0, model_warning)

    save_state(state_file, state)
    if msgs:
        return {"injectSteps": [{"ephemeralMessage": "\n\n".join(msgs)}]}
    return {}


# ---------------------------------------------------------------------------
# claude / codex (SessionStart, UserPromptSubmit)
# ---------------------------------------------------------------------------

def codex_memory_session(payload):
    cwd = payload.get("cwd")
    if not cwd or str(payload.get("transcript_path") or "").strip():
        return False
    core = core_module()
    if core is None:
        return False
    memories = os.path.realpath(os.path.join(core.codex_home(), "memories"))
    return os.path.commonpath((os.path.realpath(cwd), memories)) == memories


def codex_background_session(payload, session_id):
    sources = (payload.get("source"), payload.get("thread_source"))
    if (codex_memory_session(payload) or payload.get("attached_thread_parent_id")
            or any(protocol.subagent_source(value) for value in sources)):
        return True
    core = core_module() if session_id else None
    source = core.codex_thread_source(session_id) if core else None
    if protocol.subagent_source(source):
        return True
    if block_env() and ("exec" in sources or source in ("exec", "unavailable")):
        previous = load_state(os.path.join(state_folder(), f"pane-{safe_name(block_env())}.json"))
        try:
            recent = time.time() - float(previous.get("seen") or 0) < PANE_ACTIVE_WINDOW_SEC
        except (ValueError, TypeError):
            recent = False
        return bool(recent and previous.get("session_id") and previous["session_id"] != session_id)
    return False


def recognize_client(client, payload):
    """Recognises Codex also when the call says --client claude (shared registration, direct calls)."""
    if client != "claude":
        return client
    path = str(payload.get("transcript_path") or "")
    if _platform.IS_WINDOWS:
        path = path.replace("\\", "/").lower()
    if "/.codex/" in path:
        return "codex"
    if "/.claude/" in path or env("CLAUDECODE") or env("CLAUDE_CODE_ENTRYPOINT"):
        return "claude"
    return "codex" if env("CODEX_THREAD_ID") or codex_memory_session(payload) else "claude"


def pane_binding(client, session_id, payload):
    """Remembers per Rex block which claude or codex session runs there, also without a role (solo).
    `ah01 --park` reads it. Outside Rex (no block) nothing is written."""
    block = block_env()
    if not block or not session_id:
        return
    path = os.path.join(state_folder(), f"pane-{safe_name(block)}.json")
    transcript = str(payload.get("transcript_path") or "")
    if client == "codex" and not transcript.strip():
        previous = load_state(path)
        if (previous.get("agent") == "codex" and previous.get("session_id") != session_id
                and os.path.isfile(str(previous.get("transcript_path") or ""))):
            return
    save_state(path, {
        "agent": client, "session_id": session_id, "cwd": str(payload.get("cwd") or ""),
        "transcript_path": transcript, "seen": time.time()})


def run_client(payload, client="claude"):
    session_id = str(payload.get("session_id") or payload.get("sessionId")
                     or (env("CODEX_THREAD_ID") if client == "codex" else "") or "")
    if client == "claude" and protocol.claude_subagent(payload):
        return {}
    if client == "codex" and codex_background_session(payload, session_id):
        return {}
    cfg = config.load()
    isolated = env("AH01_ISOLATED") == "1"
    name = env("AH01_WORKER")
    if isolated:
        bus = env("BUS_DIR")
        if not name or not bus:
            return {}
        info = {"role": "worker", "agent_name": name, "bus_dir": bus, "block_id": block_env()}
    else:
        info = resolve_role()
    event = str(payload.get("hook_event_name") or "UserPromptSubmit").strip()
    if event not in ("UserPromptSubmit", "SessionStart"):
        event = "UserPromptSubmit"
    role = info["role"]
    if not isolated:
        pane_binding(client, session_id, payload)
    if not role:
        return {}
    if not isolated:
        runs.record_activity(info["bus_dir"])   # a prompt or a start of a session in the run: real work
    session_key = session_id or block_env() or "default"
    state_file = os.path.join(state_folder(), f"{client}-{safe_name(session_key)}.json")
    state = load_state(state_file)
    user_input = str(payload.get("prompt") or payload.get("lastUserInput") or "").strip()
    fresh_session = event == "SessionStart" or not state.get("session_started")

    card = ""
    old_notice = ""
    if isolated:
        pass  # only the short context notices, no role card in an isolated session
    elif role in ("conductor", "solo"):
        handover_file, h_sig = handover_signal(info, user_input, state, fresh_session)
        # The turn of the handover card (SessionStart plus the handover prompt that follows it) gets no
        # reminder of the old block: the card names --close itself. Every later prompt gets it while the
        # old block is still open.
        handover_turn = bool(handover_file) or (state.pop("handover_turn", False)
                                                and protocol.is_handover_prompt(user_input))
        if event == "UserPromptSubmit" and not handover_turn:
            old_notice = old_conductor_notice(info)
        current_skill = delivery_sig(info)
        policy_changed = bool(state.get("skill_sig")) and state.get("skill_sig") != current_skill
        # Existing sessions from older versions have already received their first card.
        state.setdefault("user_prompt_seen", bool(state.get("session_started")))
        startup = (event == "UserPromptSubmit" and not state["user_prompt_seen"]
                   and not state.get("get_ready_sent") and protocol.is_start_prompt(user_input)
                   and not handover_file and not state.get("handover_reported"))
        if fresh_session or handover_file or policy_changed:
            card = conductor_card(info, True, startup, cfg)
            if handover_file:
                card += "\n" + handover_card(info, handover_file)
                consume_handover(info, handover_file, h_sig, state)
                state["handover_turn"] = event == "SessionStart"   # its prompt still belongs to this turn
            state["skill_sig"] = current_skill
        elif startup:
            card = cards.solo_ready() if role == "solo" else cards.start_prompt_line()
        elif role == "solo" and event == "UserPromptSubmit":
            card = conductor_card(info, False, False, cfg)
        if startup:
            state["get_ready_sent"] = True
        if event == "UserPromptSubmit":
            state["user_prompt_seen"] = True
    else:
        task_file = active_task_file(info["bus_dir"], info["agent_name"],
                                     bound_file=cards.bound_task_file(info["bus_dir"], info["agent_name"]))
        t_sig = file_sig(task_file) if task_file else ""
        if task_file and (fresh_session or t_sig != state.get("task_mtime")):
            card = build_worker_card(info, task_file, cfg)
        if task_file:
            state["task_mtime"] = t_sig

    if card:
        state["session_started"] = True
    # Context state: the binding in .ctx/ with every call, thresholds only when the user or the conductor
    # sent an input.
    entry = (codex_state if client == "codex" else claude_state)(info, payload, session_id, isolated)
    msgs = context_notices(info, entry, state, cfg) if event == "UserPromptSubmit" else []
    if not isolated and role == "conductor" and event == "UserPromptSubmit" and not card:
        msgs.insert(0, cards.language_reminder(cfg=cfg))
    if old_notice:
        msgs.append(old_notice)
    size_notice = bus_size_notice(info, state)
    if size_notice:
        msgs.append(size_notice)
    style = "" if isolated else style_switch(role, card, state, cfg)
    if style:
        msgs.insert(0, style)
    warning = ""
    if not isolated and expected_model(info, client, cfg):
        # The stamp of the transcript before it is read: an answer appended while reading makes the stamp
        # older than the model, never the model older than the stamp.
        stamp = transcript_stamp(client_transcript(payload, entry))
        running, warning = model_mismatch(info, client, client_model(client, payload, entry), state, cfg)
        if running and entry and (entry.get("model") != running or model_stamp(entry) != stamp):
            # The model the session really runs on, for --list and --watch (the status line keeps it), with
            # the transcript stamp it was read at: once the transcript changes (a newer answer, maybe after
            # a /model switch), core.model_fields reads the model from the transcript again.
            entry = dict(entry, model=running)
            entry.pop("model_mtime_ns", None)
            entry.pop("model_size", None)
            if stamp is not None:
                entry["model_mtime_ns"], entry["model_size"] = stamp
            runs.write_ctx(info["bus_dir"], ctx_key(info), entry, record_activity=False)
    if card or state:
        save_state(state_file, state)
    text = "\n\n".join(([warning] if warning else []) + ([card] if card else []) + msgs)
    if not text:
        return {}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def main(argv):
    client = "claude"
    for i, arg in enumerate(argv):
        if arg == "--client" and i + 1 < len(argv):
            client = argv[i + 1]
        elif arg.startswith("--client="):
            client = arg.split("=", 1)[1]
    payload = read_payload()
    try:
        client = recognize_client(client, payload)
        out = run_agy(payload) if client == "agy" else run_client(payload, client)
    except Exception:
        out = {}
    line = json.dumps(out, ensure_ascii=client == "agy") + "\n"
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write(line.encode("utf-8", errors="replace"))
    else:
        sys.stdout.write(line)
    return 0
