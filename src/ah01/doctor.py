"""`ah01 --doctor`: what is installed, what is configured, and what is missing.

On Windows, directory checks briefly create a temporary file. The same facts are available as JSON
(`--json`) for scripts and for an agent that installs ah01 on request. Exit code 1 if a check failed, 0 otherwise (warnings do not fail).
"""
import json
import os
import platform
import subprocess
import sys
import tempfile

from . import __version__, _platform, agents, config, i18n, installer, pi_agent, runs
from .i18n import t

MIN_PYTHON = (3, 10)
OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"
MARKS = {OK: "[ok]  ", WARN: "[warn]", FAIL: "[fail]", INFO: "[info]"}


def _check(name, status, detail, hint=""):
    return {"name": name, "status": status, "detail": detail, "hint": hint}


def _writable(folder):
    """True if `folder` or its nearest existing parent can be written to."""
    probe = folder
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    if _platform.IS_WINDOWS:
        try:
            with tempfile.NamedTemporaryFile(dir=probe, prefix="ah01-doctor-"):
                return True
        except OSError:
            return False
    return os.access(probe, os.W_OK)


def _rex_knows_block(rex_path, env):
    """Whether the running Rex server knows the block this process sits in: True or False, None when
    Rex gives no usable answer (no running server, an error, no JSON). `--autostart=false`: the doctor
    never starts a Rex server.

    With REX_BLOCK set, Rex has to answer with exactly that block. A session id alone proves nothing
    then: Rex also names the inherited REX_SESSION for a block it does not know. Without REX_BLOCK
    the session Rex names is all there is to compare."""
    try:
        proc = subprocess.run([rex_path, "--autostart=false", "whoami", "--json"], env=dict(env),
                              capture_output=True, timeout=3.0, stdin=subprocess.DEVNULL,
                              **_platform.UTF8_SUBPROCESS)
        who = json.loads(proc.stdout) if proc.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not isinstance(who, dict):
        return None
    block = (env.get("REX_BLOCK") or "").strip()
    if block:
        return who.get("block_id") == block
    return bool(who.get("block_id") or who.get("session_id"))


def collect(env=None):
    """All facts as one dict. `checks` is the ordered list the text report prints."""
    env = os.environ if env is None else env
    cfg = config.load(env)
    checks = []

    version = sys.version_info
    python_ok = version >= MIN_PYTHON
    python = {"version": platform.python_version(), "executable": sys.executable, "ok": python_ok}
    checks.append(_check("python", OK if python_ok else FAIL,
                         t("Python {version} ({path})", version=python["version"], path=sys.executable),
                         "" if python_ok else t("ah01 needs Python 3.10 or newer.")))

    rex_path = _platform.find_exe("rex", env)
    # Rex names the place of a block through REX_BLOCK, the stable id, and through REX_SESSION. Either
    # one says that this is a Rex terminal (the board reads it the same way).
    in_session = bool((env.get("REX_SESSION") or "").strip() or (env.get("REX_BLOCK") or "").strip())
    verified = _rex_knows_block(rex_path, env) if rex_path and in_session else None
    rex = {"path": rex_path, "in_session": in_session, "verified": verified}
    if rex_path:
        checks.append(_check("rex", OK, t("rex found: {path}", path=rex_path)))
    else:
        hint = t("Install Rex and make sure `rex` is on PATH. ah01 only runs inside a Rex terminal.")
        if _platform.IS_WINDOWS:
            hint += r" %LOCALAPPDATA%\Superlogical\Rex\bin\rex.exe"
        checks.append(_check("rex", FAIL, t("rex is not on PATH."), hint))
    # Three answers for a terminal that carries the Rex variables: Rex confirmed the block (True), Rex
    # answered and does not know it (False), or nothing could be asked (None). Only the first one is a
    # confirmed session.
    if in_session and verified is False:
        checks.append(_check("rex_session", INFO,
                             t("The Rex variables of this terminal are set, but the running Rex server does not "
                               "know its block."),
                             t("Start ah01 from a pane of the running Rex terminal to conduct.")))
    elif in_session and verified is None:
        checks.append(_check("rex_session", INFO,
                             t("The Rex variables of this terminal are set, but no running Rex server "
                               "confirmed them (not verified)."),
                             t("Start ah01 from a pane of the running Rex terminal to conduct.")))
    else:
        checks.append(_check("rex_session", OK if in_session else INFO,
                             t("Running inside a Rex session.") if in_session
                             else t("Not inside a Rex session (start ah01 from a Rex terminal to conduct).")))

    found = agents.installed_agents(env)
    agent_info = {}
    usable = []
    for kind in cfg.listed_agents():   # pi only once it is enabled or configured
        enabled = cfg.is_enabled(kind)
        agent_info[kind] = {"title": agents.AGENT_TITLES[kind], "installed": bool(found[kind]),
                            "path": found[kind], "enabled": enabled, "quota_limit": cfg.quota_limit(kind),
                            "session_limit": cfg.session_limit(kind)}
        if found[kind] and enabled:
            usable.append(kind)
            checks.append(_check(f"agent_{kind}", OK, t("{kind} found: {path}", kind=kind, path=found[kind])))
        elif found[kind]:
            checks.append(_check(f"agent_{kind}", INFO,
                                 t("{kind} found ({path}) but not in enabled_agents.", kind=kind, path=found[kind])))
        elif enabled:
            checks.append(_check(f"agent_{kind}", WARN, t("{kind} is enabled but its CLI was not found.", kind=kind),
                                 t("Install the {title} CLI or remove {kind} from enabled_agents "
                                   "(ah01 --init --agents ...).", title=agents.AGENT_TITLES[kind], kind=kind)))
        else:
            checks.append(_check(f"agent_{kind}", INFO, t("{kind} not installed, not enabled.", kind=kind)))
    if not usable:
        checks.append(_check("agents", FAIL, t("No enabled agent CLI is installed."),
                             t("Install at least one of claude, codex, agy. Two are needed for cross-model review.")))
    elif len(usable) == 1:
        checks.append(_check("agents", WARN,
                             t("Only one agent is usable ({kind}). Cross-model review needs two.", kind=usable[0]),
                             t("ah01 is built for at least two of the three agents.")))
    else:
        checks.append(_check("agents", OK, t("Usable agents: {kinds}", kinds=", ".join(usable))))

    if not any(kind in agents.CONDUCTOR_AGENTS for kind in cfg.enabled_agents):
        # enabled_agents = ["pi"]: a hand-written file the loader only warns about. No agent may be named as
        # the default conductor here, least of all one that is not enabled.
        conductor_info = {"configured": cfg.conductor, "effective": None, "recommended": False}
        checks.append(_check("conductor", FAIL,
                             t("No agent that can conduct is enabled (only workers: {kinds}).",
                               kinds=", ".join(cfg.enabled_agents)),
                             t("Enable at least one of agy, claude, codex in enabled_agents "
                               "(ah01 --init --agents ...).")))
        conductor = None
    else:
        conductor = config.default_conductor(cfg, env)
        conductor_info = {"configured": cfg.conductor, "effective": conductor,
                          "recommended": conductor in agents.RECOMMENDED_CONDUCTORS}
    if conductor == "codex":
        checks.append(_check("conductor", WARN, t("Default conductor: codex."),
                             t("Codex is a strong worker and reviewer but not recommended as a native conductor. "
                               "Recommended conductors: agy or claude.")))
    elif conductor is not None:
        checks.append(_check("conductor", OK if found.get(conductor) else WARN,
                             t("Default conductor: {kind} ({mode}).", kind=conductor,
                               mode="auto" if cfg.conductor == config.AUTO else "config"),
                             "" if found.get(conductor) else t("The conductor's CLI is not installed.")))
    if conductor is not None and usable and not any(kind in agents.CONDUCTOR_AGENTS for kind in usable):
        # Only a worker (pi) is usable: nothing can conduct on this machine.
        checks.append(_check("conductor_usable", FAIL,
                             t("No enabled agent that can conduct is installed (usable: {kinds}).",
                               kinds=", ".join(usable)),
                             t("Install the CLI of an enabled conductor (agy, claude, codex) or enable an "
                               "installed one.")))

    if cfg.warnings:
        checks.append(_check("config", WARN, t("Config {path}: {count} problem(s).", path=cfg.path,
                                               count=len(cfg.warnings)), " ".join(cfg.warnings)))
    elif cfg.exists:
        checks.append(_check("config", OK, t("Config: {path}", path=cfg.path)))
    else:
        checks.append(_check("config", INFO, t("No config file, defaults in use ({path}).", path=cfg.path),
                             t("Create one with `ah01 --init`.")))

    if cfg.is_enabled("pi"):
        checks += _pi_checks(cfg, env)

    skills, hooks, permissions = {}, {}, {}
    for kind in agents.SKILL_HOOK_AGENTS:   # pi has no skill and no hook
        if not cfg.is_enabled(kind):
            continue
        skill = installer.skill_status(kind, env)
        skills[kind] = skill
        if skill["status"] == "current":
            checks.append(_check(f"skill_{kind}", OK, t("Skill for {kind}: {path}", kind=kind, path=skill["dir"])))
        elif skill["status"] == "differs":
            checks.append(_check(f"skill_{kind}", INFO,
                                 t("Skill for {kind} at {path} differs from the packaged handbook.",
                                   kind=kind, path=skill["dir"]),
                                 t("Update it with `ah01 --install-skill --target {kind}` if it is ah01's own copy.",
                                   kind=kind)))
        else:
            checks.append(_check(f"skill_{kind}", INFO, t("Skill for {kind}: not installed.", kind=kind),
                                 t("Optional: `ah01 --install-skill --target {kind}`. The cards point to the "
                                   "handbook inside the package either way.", kind=kind)))
        registered = installer.hook_registered(kind, env)
        hooks[kind] = {"file": installer.hook_file(kind, env), "registered": registered}
        if registered:
            checks.append(_check(f"hook_{kind}", OK, t("Hook for {kind}: registered in {path}", kind=kind,
                                                       path=hooks[kind]["file"])))
        else:
            checks.append(_check(f"hook_{kind}", WARN, t("Hook for {kind}: not registered.", kind=kind),
                                 t("Without the hook {kind} still gets its role card from the launcher at its "
                                   "start, but no context warnings and no handover instruction. Register it "
                                   "with `ah01 --install-hooks --target {kind}`.", kind=kind)))
        if found.get(kind):   # a client that is not installed already has its own warning
            permissions[kind] = installer.client_permissions_state(kind, env)
            checks.append(_permissions_check(kind, permissions[kind]))
    if "claude" in hooks:
        state = installer.statusline_state(env)
        hooks["claude"]["statusline"] = state
        if state != "ours" and hooks["claude"]["registered"]:
            checks.append(_check("statusline_claude", WARN,
                                 t("Claude Code's status line does not run through `ah01 --statusline`."),
                                 t("The context level of Claude sessions stays unknown. "
                                   "`ah01 --install-hooks --target claude` sets it; add --wrap-statusline to keep "
                                   "an existing status line.")))
    if "codex" in hooks:
        enabled = installer.codex_hooks_enabled(env)
        hooks["codex"]["hooks_feature"] = enabled
        if hooks["codex"]["registered"] and enabled is not True:
            checks.append(_check("codex_hooks_feature", WARN,
                                 t("Codex's config.toml does not say `hooks = true` under [features]."),
                                 t("Codex only runs hooks when that feature is switched on.")))

    state = runs.state_dir(env)
    state_ok = _writable(state)
    checks.append(_check("state_dir", OK if state_ok else FAIL, t("State directory: {path}", path=state),
                         "" if state_ok else t("The state directory cannot be written to.")))

    failed = [c["name"] for c in checks if c["status"] == FAIL]
    warned = [c["name"] for c in checks if c["status"] == WARN]
    return {"ok": not failed, "version": __version__, "language": i18n.language(env), "python": python,
            "rex": rex, "agents": agent_info, "usable_agents": usable, "conductor": conductor_info,
            "config": cfg.as_dict(), "skills": skills, "hooks": hooks,
            "permissions": permissions,
            "launcher": installer.launcher_command(), "state_dir": state,
            "failed": failed, "warnings": warned, "checks": checks}


def _permissions_check(kind, state):
    """Whether a client works without approval prompts. Only a warning: the mode is the user's decision,
    and ah01 never changes it."""
    title = agents.AGENT_TITLES[kind]
    if state["autonomous"]:
        return _check(f"permissions_{kind}", OK, t("{title}: autonomous permissions (YOLO) are enabled ({path}).",
                                                   title=title, path=state["file"]))
    missing = ", ".join(f"{key} = {json.dumps(value)}" for key, value in installer.AUTONOMOUS_SETTINGS[kind]
                        if key in state["missing"])
    hint = t("Parallel workers can stall on approval prompts. Missing in {path}: {missing}. With these settings "
             "the client runs commands and changes files without asking: set them only if you want that, and "
             "keep a backup of the file.", path=state["file"], missing=missing)
    rules = installer.GUARD_RULES.get(kind)
    if rules:
        hint += " " + t("Recommended guards under permissions.deny: {rules}.", rules=", ".join(rules))
    return _check(f"permissions_{kind}", WARN,
                  t("{title}: autonomous permissions (YOLO) are not enabled.", title=title), hint)


def _pi_checks(cfg, env):
    """The Pi worker: whether models.json can be read and whether [pi] default_model resolves there.
    Only models.json is opened, never auth.json, and only model names and windows are shown."""
    checks = []
    path = pi_agent.models_path(env)
    models, problem = pi_agent.read_models(env)
    if problem == "missing":
        checks.append(_check("pi_models", INFO, t("Pi: no models.json at {path}.", path=path),
                             t("Only Pi's built-in providers are known. Name models as provider/model.")))
    elif problem:
        checks.append(_check("pi_models", WARN, t("Pi: {path} cannot be read as a model list.", path=path),
                             t("Check the file. Name models as provider/model until it can be read.")))
    else:
        checks.append(_check("pi_models", OK, t("Pi: {count} model(s) in {path}.", count=len(models), path=path)))
    if not cfg.pi_default_model:
        checks.append(_check("pi_default_model", INFO, t("Pi: no default model ([pi] default_model)."),
                             t("Name the model at the spawn: --kind pi --model provider/model.")))
        return checks
    try:
        provider, model_id = pi_agent.resolve(cfg.pi_default_model, models, path)
    except ValueError as exc:
        checks.append(_check("pi_default_model", WARN, str(exc),
                             t("Pi workers without --model do not start until [pi] default_model is fixed.")))
        return checks
    window = pi_agent.context_window(provider, model_id, models)
    if window:
        checks.append(_check("pi_default_model", OK, t("Pi default model: {model} ({window} tokens context).",
                                                       model=f"{provider}/{model_id}", window=window)))
    else:
        checks.append(_check("pi_default_model", INFO, t("Pi default model: {model}.", model=f"{provider}/{model_id}"),
                             t("models.json states no context window for it: the context level of its workers "
                               "stays unknown.")))
    return checks


def report(result):
    """The human-readable report: one line per check, hints indented below."""
    lines = [t("ah01 {version} doctor", version=result["version"]), ""]
    for check in result["checks"]:
        lines.append(f"{MARKS[check['status']]} {check['detail']}")
        if check["hint"]:
            lines.append(f"       {check['hint']}")
    lines.append("")
    if result["failed"]:
        lines.append(t("Result: {count} check(s) failed.", count=len(result["failed"])))
    elif result["warnings"]:
        lines.append(t("Result: usable, with {count} warning(s).", count=len(result["warnings"])))
    else:
        lines.append(t("Result: everything is in place."))
    return "\n".join(lines)


def main(argv, env=None, out=None):
    out = sys.stdout if out is None else out
    if [arg for arg in argv if arg != "--json"]:
        sys.stderr.write(t("Usage: ah01 --doctor [--json]") + "\n")
        return 2
    result = collect(env)
    if "--json" in argv:
        out.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        out.write(report(result) + "\n")
    return 0 if result["ok"] else 1
