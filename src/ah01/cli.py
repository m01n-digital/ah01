"""Entry point of the `ah01` command.

Setup commands are handled here: --version, --doctor, --init, --config, --install-skill,
--uninstall-skill, --install-hooks, --uninstall-hooks, --update-agents (see updater.py), the two commands the agent CLIs call themselves
(--hook, --statusline), the live board (--board, see board.main) and the shared memory (--memory, see
memory.main), which both work without Rex. Everything else (starting a
conductor, worker verbs, the run journal verbs --report, --ask, --answer, --ack, --correction, --verdict and
--events, --park, --resume-all and --help) goes to core.main, which also refuses --solo with them. After a Rex restart,
--resume-all can also recover agents from the restored blocks without a prior --park.

--lang en|de may stand anywhere before a `--` and sets the language of this call.
"""
import json
import os
import sys

from . import __version__, _platform, i18n
from .i18n import t

INIT_USAGE = ("ah01 --init [--lang en|de] [--agents a,b,c] [--conductor auto|agy|claude|codex] "
              "[--quota-limit AGENT=PERCENT|none ...] [--session-limit AGENT=PERCENT|none ...] "
              "[--handover-threshold PERCENT] [--worker-rotation PERCENT] [--agy-window-tokens TOKENS] "
              "[--max-workers-in-window N] [--conductor-prefix TEXT] [--memory-vault PATH|none] [--auto-update on|off] "
              "[--asd-ste100 on|off] [--install-skill] [--install-hooks] [--json]")


class CliError(Exception):
    """A usage problem of a setup command: message to stderr, exit code 2."""


def _take_lang(argv):
    """Removes a global --lang option. Returns (argv without it, language or None)."""
    out, lang, i = [], None, 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            out += argv[i:]
            break
        if arg == "--lang" or arg.startswith("--lang="):
            if arg == "--lang":
                if i + 1 >= len(argv):
                    raise CliError(t("--lang expects en or de."))
                value, i = argv[i + 1], i + 2
            else:
                value, i = arg.split("=", 1)[1], i + 1
            lang = i18n.normalize(value)
            if not lang:
                raise CliError(t("Unknown language {value!r} (en or de).", value=value))
            continue
        out.append(arg)
        i += 1
    return out, lang


def _options(argv, flags=(), valued=(), repeated=(), usage=""):
    """Parses the options of a setup command: switches, options with one value, repeatable options."""
    opts, i = {name: [] for name in repeated}, 0
    while i < len(argv):
        arg = argv[i]
        name, sep, inline = arg.partition("=")
        if arg in flags:
            opts[arg], i = True, i + 1
        elif name in valued or name in repeated:
            if sep:
                value, i = inline, i + 1
            elif i + 1 < len(argv):
                value, i = argv[i + 1], i + 2
            else:
                raise CliError(t("Option {name} expects a value.", name=name))
            if name in repeated:
                opts[name].append(value)
            else:
                opts[name] = value
        else:
            raise CliError(t("Unknown option {arg}. Usage: {usage}", arg=arg, usage=usage))
    return opts


def _percent(text, name):
    try:
        value = int(str(text).strip().rstrip("%"))
    except ValueError:
        raise CliError(t("{name} expects a whole percentage, not {value!r}.", name=name, value=text))
    return value


def _limits(items, option):
    """["claude=75", "agy=none"] -> {"claude": 75, "agy": None}, for --quota-limit and --session-limit."""
    from . import config
    limits = {}
    for item in items:
        kind, sep, raw = item.partition("=")
        kind, raw = kind.strip().lower(), raw.strip().lower()
        if not sep or not kind:
            raise CliError(t("{option} expects AGENT=PERCENT or AGENT=none, not {value!r}.", option=option,
                             value=item))
        limits[kind] = None if raw in config._NO_LIMIT or raw == "0" else _percent(raw, option)
    return limits


# ---------------------------------------------------------------------------
# --init and --config
# ---------------------------------------------------------------------------

def _install_skills(kinds, lang, force=False):
    """Installs the skill for every agent. A target that cannot be written is reported as an error of
    that target; the other targets are still installed."""
    from . import installer
    results = {}
    for kind in kinds:
        try:
            results[kind] = installer.install_skill_for(kind, lang, force)
        except OSError as exc:
            results[kind] = {"dir": installer.skill_dir(kind), "status": "error", "files": [], "note": str(exc)}
    return results


def _install_hooks(kinds, wrap=False):
    from . import installer
    results = {}
    for kind in kinds:
        try:
            results[kind] = installer.install_hooks_for(kind, wrap_statusline=wrap)
        except OSError as exc:
            results[kind] = {"file": installer.hook_file(kind), "status": "error", "notes": [str(exc)]}
    return results


def _failed_installs(skills=None, hooks=None):
    """["hooks.claude", ...]: every target whose installation did not happen. A hook target fails with
    status error (a config that cannot be parsed or written), a skill target also when it was skipped."""
    failed = [f"skills.{kind}" for kind, result in (skills or {}).items()
              if result["status"] in ("error", "skipped")]
    failed += [f"hooks.{kind}" for kind, result in (hooks or {}).items() if result["status"] == "error"]
    return failed


def _print_installs(title, results, key):
    print(title)
    for kind, result in results.items():
        print(f"  {kind}: {result['status']} ({result[key]})")
        for note in ([result["note"]] if result.get("note") else []) + list(result.get("notes") or []):
            print(f"    {note}")


def cmd_init(argv, lang=None):
    from . import agents, config
    opts = _options(argv, flags=("--install-skill", "--install-hooks", "--wrap-statusline", "--json"),
                    valued=("--agents", "--conductor", "--handover-threshold", "--handoff-threshold",
                            "--worker-rotation", "--agy-window-tokens", "--max-workers-in-window", "--conductor-prefix",
                            "--memory-vault", "--vault", "--auto-update", "--asd-ste100"),
                    repeated=("--quota-limit", "--session-limit"), usage=INIT_USAGE)
    current = config.load()
    found = agents.installed_agents()
    if opts.get("--agents") is not None:
        enabled = [part for part in opts["--agents"].replace(" ", ",").split(",") if part]
    elif not current.exists:
        # First setup without a wish list: enable what is installed. With nothing installed the defaults
        # stay on. Pi is optional and never switched on unasked: --agents agy,claude,codex,pi does that.
        enabled = [kind for kind in agents.DEFAULT_ENABLED_AGENTS if found[kind]] or None
    else:
        enabled = None
    threshold = opts.get("--handover-threshold", opts.get("--handoff-threshold"))
    window = opts.get("--agy-window-tokens")
    if window is not None:
        try:
            window = int(window)
        except ValueError:
            raise CliError(t("--agy-window-tokens expects a whole number of at least 1000, got {value!r}.", value=window))
    workers = opts.get("--max-workers-in-window")
    if workers is not None:
        try:
            workers = int(workers)
        except ValueError:
            raise CliError(t("--max-workers-in-window expects a whole number from 1 to 12, got {value!r}.",
                             value=workers))
    auto_update = opts.get("--auto-update")
    if auto_update is not None:
        word = auto_update.strip().lower()
        if word not in ("on", "off", "true", "false", "yes", "no"):
            raise CliError(t("--auto-update expects on or off."))
        auto_update = word in ("on", "true", "yes")
    asd = opts.get("--asd-ste100")
    if asd is not None:
        word = asd.strip().lower()
        if word not in ("on", "off", "true", "false", "yes", "no"):
            raise CliError(t("--asd-ste100 expects on or off."))
        asd = word in ("on", "true", "yes")
    try:
        result = config.init(
            auto_update=auto_update, asd_ste100=asd, agy_window_tokens=window, max_workers_in_window=workers, conductor_prefix=opts.get("--conductor-prefix"),
            language=lang, enabled=enabled, conductor=opts.get("--conductor"),
            memory_vault=opts.get("--memory-vault", opts.get("--vault")),
            quota_limits=_limits(opts["--quota-limit"], "--quota-limit"),
            session_limits=_limits(opts["--session-limit"], "--session-limit"),
            handover=None if threshold is None else _percent(threshold, "--handover-threshold"),
            rotation=None if opts.get("--worker-rotation") is None
            else _percent(opts["--worker-rotation"], "--worker-rotation"))
    except ValueError as exc:
        raise CliError(str(exc))
    except OSError as exc:
        print(t("The config file was not written: {error}", error=exc), file=sys.stderr)
        return 1
    cfg = result["config"]
    i18n.set_language(lang or cfg.language)
    conductor = config.default_conductor(cfg)
    notes = []
    if conductor == "codex":
        notes.append(t("Note: Codex is a strong worker and reviewer, but it is not recommended as a native "
                       "conductor (in practice it only conducted well together with the Pi harness). "
                       "Recommended conductors: agy or claude."))
    missing = [kind for kind in cfg.enabled_agents if not found[kind]]
    if missing:
        notes.append(t("Enabled but not installed on this machine: {kinds}.", kinds=", ".join(missing)))
    if len([kind for kind in cfg.enabled_agents if found[kind]]) < 2:
        notes.append(t("Fewer than two usable agents: cross-model review needs two."))
    # Pi has neither a skill nor a hook: it gets its role card from the launcher.
    own = [kind for kind in cfg.enabled_agents if kind in agents.SKILL_HOOK_AGENTS]
    skills = _install_skills(own, cfg.language) if opts.get("--install-skill") else None
    hooks = _install_hooks(own, bool(opts.get("--wrap-statusline"))) if opts.get("--install-hooks") else None
    # The config is written at this point. A skill or hook target that failed still makes the whole
    # call fail: an agent that automates the setup must see it in "ok" and in the exit code.
    failed = _failed_installs(skills, hooks)
    if opts.get("--json"):
        print(json.dumps({"ok": not failed, "failed": failed, "path": result["path"],
                          "created": result["created"], "changed": result["changed"],
                          "backup": result["backup"], "config": cfg.as_dict(), "conductor": conductor,
                          "notes": notes, "skills": skills, "hooks": hooks}, ensure_ascii=False, indent=2))
        return 1 if failed else 0
    state = (t("created") if result["created"] else t("updated")) if result["changed"] else t("unchanged")
    print(t("Config {state}: {path}", state=state, path=result["path"]))
    if result["backup"]:
        print(t("Previous version kept as {path}", path=result["backup"]))
    print(_config_text(cfg, conductor))
    if skills is not None:
        _print_installs(t("Skill:"), skills, "dir")
    if hooks is not None:
        _print_installs(t("Hooks:"), hooks, "file")
    for note in notes:
        print(note)
    if failed:
        print(t("Setup incomplete, not installed: {targets}. The config itself was written.",
                targets=", ".join(failed)), file=sys.stderr)
        return 1
    print(t("Check the setup with: ah01 --doctor"))
    return 0


def _board_text(cfg):
    if cfg.board_viewer:
        return t("own viewer: {command}", command=" ".join(cfg.board_viewer))
    if cfg.board_auto_open:
        return t("built in, opens when a conductor starts")
    return t("built in, opened by hand (ah01 --board --open-pane)")


def _memory_text(cfg):
    from . import config
    if os.environ.get("AH01_NO_MEMORY") == "1":
        return t("disabled for this run (--no-memory)")
    vault = config.memory_vault_path(cfg)
    if not vault:
        return t("off (ah01 --init --memory-vault PATH)")
    if os.path.isdir(vault):
        return vault
    return t("{path} (missing, create it with ah01 --memory init)", path=vault)


def _updates_text(cfg):
    if cfg.auto_update:
        return t("before each start (checks every {hours} h, timeout {seconds} s)",
                 hours=cfg.update_check_interval_hours, seconds=cfg.update_timeout_seconds)
    return t("off, by hand with ah01 --update-agents (on: ah01 --init --auto-update on)")


def _asd_text(cfg):
    if cfg.asd_ste100:
        return t("on, short and clear answers (off: ah01 --init --asd-ste100 off)")
    return t("off (on: ah01 --init --asd-ste100 on)")


def _config_text(cfg, conductor):
    from . import agents

    def shown(limit):
        return ", ".join(f"{kind} {limit(kind) if limit(kind) is not None else 'none'}"
                         for kind in cfg.enabled_agents)

    def conducting(value):
        """[conductor_models] or [conductor_efforts] of the enabled conductors: "-" = the client's own."""
        return ", ".join(f"{kind} {value(kind) or '-'}" for kind in cfg.enabled_agents
                         if kind in agents.CONDUCTOR_AGENTS) or "-"

    mode = "auto" if cfg.conductor == "auto" else "config"
    width = max(len(name) for name in cfg.roles) + 1
    blocked = "; ".join(f"{kind} {', '.join(cfg.blocked_for(kind))}" for kind in agents.VALID_AGENTS
                        if cfg.blocked_for(kind))
    pi = [] if not cfg.shows_pi() else [
        t("  pi worker:               model {model}, effort {effort}, offline {offline}, "
          "max parallel {parallel}, extra args {extra}",
          model=cfg.pi_default_model or t("none (--model provider/model at the spawn)"),
          effort=cfg.pi_default_effort or "-", offline="true" if cfg.pi_offline else "false",
          parallel=cfg.pi_max_parallel, extra=" ".join(cfg.pi_extra_args) or "-")]
    return "\n".join([
        t("  language:                {value}", value=cfg.language),
        t("  enabled agents:          {value}", value=", ".join(cfg.enabled_agents)),
        t("  default conductor:       {value} ({mode})", value=conductor, mode=mode),
        t("  quota limits (%):        {value}", value=shown(cfg.quota_limit)),
        t("  5h session limits (%):   {value}", value=shown(cfg.session_limit)),
        t("  conductor models:        {value}", value=conducting(cfg.conductor_model)),
        t("  conductor efforts:       {value}", value=conducting(cfg.conductor_effort)),
        *([t("  blocked models:          {value}", value=blocked)] if blocked else []),
        t("  handover threshold:      {value}%", value=cfg.handover_percent),
        t("  worker rotation:         {value}%", value=cfg.worker_rotation_percent),
        t("  agy context window:      {value} tokens", value=cfg.agy_window_tokens),
        t("  conductor prefix:        {value}", value=cfg.conductor_prefix),
        t("  workers in window:       {value}", value=cfg.max_workers_in_window),
        t("  live board:              {value}", value=_board_text(cfg)),
        t("  board editor:            {value}",
          value=" ".join(cfg.board_editor) or t("$VISUAL or $EDITOR, otherwise the system default")),
        t("  memory vault:            {value}", value=_memory_text(cfg)),
        t("  agent updates:           {value}", value=_updates_text(cfg)),
        t("  ASD-STE100 style:        {value}", value=_asd_text(cfg)),
        *pi,
        t("  roles (preferred agent per kind of task, edit [roles] in config.toml):"),
        *(f"    {name + ':':<{width}} {value}" for name, value in cfg.roles.items()),
    ])


def cmd_config(argv):
    from . import config
    opts = _options(argv, flags=("--json", "--path"), usage="ah01 --config [--json] [--path]")
    cfg = config.load()
    conductor = config.default_conductor(cfg)
    if opts.get("--path"):
        print(cfg.path)
        return 0
    if opts.get("--json"):
        print(json.dumps(dict(cfg.as_dict(), conductor=conductor, memory_vault_path=config.memory_vault_path(cfg)),
                         ensure_ascii=False, indent=2))
        return 0
    print(t("Config file: {path}", path=cfg.path) if cfg.exists
          else t("No config file at {path}, defaults in use. Create one with `ah01 --init`.", path=cfg.path))
    print(_config_text(cfg, conductor))
    for warning in cfg.warnings:
        print(t("Warning: {text}", text=warning))
    return 0


# ---------------------------------------------------------------------------
# Skill and hooks
# ---------------------------------------------------------------------------

def cmd_install_skill(argv, lang=None):
    from . import config, installer
    opts = _options(argv, flags=("--force", "--json"), valued=("--target", "--dir"),
                    usage="ah01 --install-skill [--target claude|codex|agy|all] [--dir PATH] [--lang en|de] [--force]")
    cfg = config.load()
    lang = lang or cfg.language
    if opts.get("--dir"):
        results = {"dir": installer.install_skill_to(opts["--dir"], lang, bool(opts.get("--force")))}
    else:
        try:
            kinds = installer.targets(opts.get("--target"), cfg.enabled_agents)
        except ValueError as exc:
            raise CliError(str(exc))
        results = _install_skills(kinds, lang, bool(opts.get("--force")))
    if opts.get("--json"):
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        _print_installs(t("Skill:"), results, "dir")
    return 1 if _failed_installs(skills=results) else 0


def cmd_uninstall_skill(argv):
    """`--uninstall-skill [--target claude|codex|agy|all] [--json]`. Without --target only the folders
    --install-skill noted are looked at. Exit 1 only if a folder could not be handled."""
    from . import agents, installer
    opts = _options(argv, flags=("--json",), valued=("--target",),
                    usage="ah01 --uninstall-skill [--target claude|codex|agy|all] [--json]")
    kinds = None
    if opts.get("--target") is not None:
        try:
            kinds = installer.targets(opts["--target"], agents.VALID_AGENTS)
        except ValueError as exc:
            raise CliError(str(exc))
    results = installer.uninstall_skills(kinds)
    failed = any(result["status"] == "error" for result in results.values())
    note = "" if results else t(
        "No skill installation is noted in {path}: nothing was removed. If a handbook that ah01 installed "
        "is still there, name the agent: ah01 --uninstall-skill --target claude|codex|agy",
        path=installer.receipt_file())
    if opts.get("--json"):
        print(json.dumps({"ok": not failed, "receipt": installer.receipt_file(), "skills": results, "note": note},
                         ensure_ascii=False, indent=2))
    elif note:
        print(note)
    else:
        _print_installs(t("Skill:"), results, "dir")
    return 1 if failed else 0


def cmd_hooks(argv, uninstall=False):
    from . import config, installer
    usage = ("ah01 --uninstall-hooks [--target claude|codex|agy|all]" if uninstall
             else "ah01 --install-hooks [--target claude|codex|agy|all] [--wrap-statusline]")
    opts = _options(argv, flags=("--json",) if uninstall else ("--json", "--wrap-statusline"),
                    valued=("--target",), usage=usage)
    try:
        kinds = installer.targets(opts.get("--target"), config.load().enabled_agents)
    except ValueError as exc:
        raise CliError(str(exc))
    if uninstall:
        results = {}
        for kind in kinds:
            try:
                results[kind] = installer.uninstall_hooks_for(kind)
            except OSError as exc:
                results[kind] = {"file": installer.hook_file(kind), "status": "error", "notes": [str(exc)]}
    else:
        results = _install_hooks(kinds, bool(opts.get("--wrap-statusline")))
    if opts.get("--json"):
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        _print_installs(t("Hooks:"), results, "file")
    return 1 if any(result["status"] == "error" for result in results.values()) else 0


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

def disabled_memory(args):
    """Refuse even help and explicit paths without importing config or opening a vault."""
    with i18n.using_language(i18n.normalize(os.environ.get("AH01_LANG")) or "en"):
        message = t("Memory is disabled for this run.")
    if "--json" in args:
        print(json.dumps(dict(format=1, ok=False, error="disabled", message=message), ensure_ascii=False))
    else:
        print(message, file=sys.stderr)
    return 1


def main(argv=None):
    _platform.utf8_streams()
    argv = list(sys.argv[1:] if argv is None else argv)
    first = argv[0] if argv else ""
    # Called by the agent CLIs on every prompt or redraw: no option parsing, no extra imports.
    if first in ("--hook", "--statusline", "--pty-run") and "--team" in argv[1:]:
        print(t("Error: --team is only available with --successor in AH01 Solo."), file=sys.stderr)
        return 2
    if first in ("--hook", "--statusline", "--pty-run") and "--solo" in argv[1:]:
        print(t("Error: --solo is a start option and cannot be combined with worker or other commands."), file=sys.stderr)
        return 2
    if first == "--hook":
        from . import hook
        return hook.main(argv[1:])
    if first == "--statusline":
        from . import statusline
        return statusline.main(argv[1:])
    if first == "--pty-run":
        from . import core
        return core.main(argv)
    try:
        argv, lang = _take_lang(argv)
        if lang:
            i18n.set_language(lang)
            os.environ["AH01_LANG"] = lang  # workers and hooks started from here speak the same language
        first = argv[0] if argv else ""
        options = argv[:argv.index("--")] if "--" in argv else argv
        if "--team" in options and first not in ("--successor", "--nachfolger"):
            raise CliError(t("Error: --team is only available with --successor in AH01 Solo."))
        if "--solo" in options and first in (
                "--version", "-V", "--doctor", "--show", "--gallery", "--web", "--board", "--memory",
                "--update-agents", "--init", "--config", "--install-skill", "--uninstall-skill",
                "--install-hooks", "--uninstall-hooks"):
            raise CliError(t("Error: --solo is a start option and cannot be combined with worker or other commands."))
        if first in ("--version", "-V"):
            print(f"ah01 {__version__}")
            return 0
        if first == "--doctor":
            from . import doctor
            return doctor.main(argv[1:])
        if first in ("--show", "--gallery"):
            from . import gallery
            return gallery.main(first, argv[1:])
        if first == "--web":
            from . import web
            return web.main(argv[1:])
        if first == "--board":
            from . import board
            return board.main(argv[1:])
        if first == "--memory":
            if os.environ.get("AH01_NO_MEMORY") == "1":
                return disabled_memory(argv[1:])
            from . import memory
            return memory.main(argv[1:])
        if first == "--update-agents":
            from . import updater
            return updater.cmd_update_agents(argv[1:])
        if first == "--init":
            return cmd_init(argv[1:], lang)
        if first == "--config":
            return cmd_config(argv[1:])
        if first == "--install-skill":
            return cmd_install_skill(argv[1:], lang)
        if first == "--uninstall-skill":
            return cmd_uninstall_skill(argv[1:])
        if first == "--install-hooks":
            return cmd_hooks(argv[1:])
        if first == "--uninstall-hooks":
            return cmd_hooks(argv[1:], uninstall=True)
    except CliError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    from . import core
    return core.main(argv)


if __name__ == "__main__":
    sys.exit(main())
