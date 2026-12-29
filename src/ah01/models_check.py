"""`ah01 --models --check`: what changed in the model catalogs, for people, scripts and cron.

Reads the same catalogs as `ah01 --models` (core.model_catalogs), but with the blocked models, and reports
per enabled agent: the current models of each family, new and removed models since the saved snapshot,
older generations, the state of [blocked_models] with successors that appeared, and settings in config.toml
that name a blocked, missing or older model. Nothing is written without --save.

No product name is known here. An older generation follows from the description of the vendor or from a
higher version number of the same family in the same catalog (split_version).

A catalog that could not be read (no file, `agy models` failed) is no empty catalog: that agent is marked
as not available, nothing of it counts as removed, and --save keeps what the snapshot said about it.
"""
import json
import os
import re
import time

from . import _platform, agents, config, core, pi_agent, runs
from .i18n import t

SNAPSHOT_FILE = "models-snapshot.json"
SNAPSHOT_FORMAT = 1
SNAPSHOT_MAX_BYTES = 1024 * 1024
EXIT_CHANGES = 3

# ---------------------------------------------------------------------------
# Families and versions
# ---------------------------------------------------------------------------

_DATE = re.compile(r"-(?:19|20)\d{2}-?\d{2}-?\d{2}(?=-|$)")   # alpha-5-5-20260101, alpha-2026-01-01
_NUMBER = re.compile(r"v?(\d{1,3}(?:\.\d{1,3})*)")            # 5, 6.2, v3 (a longer number is a build stamp)
_STAMP = re.compile(r"\d{4,}")
_ATTACHED = re.compile(r"([a-z]+)(\d{1,3}(?:\.\d{1,3})*)((?::.*)?)")   # alpha3.1:8b, only as the first word


def split_version(kind, slug):
    """(family, version) of a model name: "alpha-6.2-pro" -> ("alpha-*-pro", (6, 2)), "beta-5-6" ->
    ("beta-*", (5, 6)). The words around the number stay part of the family, so alpha-6.2-pro and
    alpha-6.3-mini are two families. The level of an agy name and a date are no part of either. Without a
    version number the family is the name itself and the version is ()."""
    name = agents.agy_level(slug)[0] if kind == "agy" else agents.model_key(slug)
    prefix, slash, name = name.rpartition("/")   # provider and organisation of a Pi model
    words = [word for word in _DATE.sub("", name).split("-") if not _STAMP.fullmatch(word)]
    family, version, index = [], [], 0
    while index < len(words):
        attached = _ATTACHED.fullmatch(words[index]) if index == 0 else None
        if attached and attached.group(1) != "v":
            version = [attached.group(2)]
            family.append(f"{attached.group(1)}*{attached.group(3)}")
            index += 1
            break
        if _NUMBER.fullmatch(words[index]):
            while index < len(words) and _NUMBER.fullmatch(words[index]):
                version.append(_NUMBER.fullmatch(words[index]).group(1))
                index += 1
            family.append("*")
            break
        family.append(words[index])
        index += 1
    numbers = [int(part) for word in version for part in word.split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:   # 5 and 5.0 are the same version
        numbers.pop()
    return prefix + slash + "-".join(family + words[index:]), tuple(numbers)


def vendor_calls_it_old(description):
    text = description.strip().lower() if isinstance(description, str) else ""
    return text.startswith(("previous generation", "legacy")) or "deprecated" in text


# ---------------------------------------------------------------------------
# Catalogs
# ---------------------------------------------------------------------------

def _iso(ts):
    try:
        return runs.iso(ts)
    except (OverflowError, OSError, ValueError):
        return None


def _mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def _claude_extra():
    """(names Claude Code offers, names it still knows but does not offer any more, time of the catalog)."""
    parsed, data = core.claude_catalog_file()
    if not parsed:
        return set(), [], None
    offered = {model["slug"] for model in parsed[0]}
    names = [entry.get("id") for entry in data["catalog"]["config"]["models"] if isinstance(entry, dict)]
    fetched = data.get("fetchedAt") or None
    return (offered, [name for name in names if isinstance(name, str) and name.strip() not in offered],
            fetched / 1000 if fetched and fetched > 1e11 else fetched)   # Claude Code writes milliseconds


def _codex_extra(offered):
    """(names in the cache of Codex it does not list, time of the cache or None)."""
    path = os.path.join(core.codex_home(), "models_cache.json")
    fetched = None
    try:
        with open(path, encoding="utf-8") as handle:
            fetched = runs.epoch(json.load(handle).get("fetched_at"))
    except (OSError, ValueError, AttributeError):
        pass
    return [m["slug"] for m in core.codex_catalog() or [] if m["slug"] not in offered], fetched or _mtime(path)


def _catalog(kind, block, bus_dir):
    """One catalog in the form the check needs: models (slug, description), aliases, hidden names (known to
    the client, but not offered), source, time and whether it is a real, current catalog."""
    models, source = block["models"], block["source"]
    aliases, hidden, fetched = {}, [], None
    if kind == "claude":
        available = source == "model-catalog"
        aliases = block["aliases"]
        # models_report adds the aliases as entries of their own: they are no models of the catalog.
        offered, hidden, fetched = _claude_extra()
        models = [model for model in models if model["slug"] in offered]
    elif kind == "codex":
        available = bool(models)
        hidden, fetched = _codex_extra({model["slug"] for model in models})
    elif kind == "agy":
        available = source in ("live", "cache")   # an old cache or the built-in list proves no change
        cached = core._read_agy_models_cache(bus_dir) if source in ("cache", "stale-cache") else None
        fetched = time.time() if source == "live" else cached[0] if cached else None
    else:
        available = source == pi_agent.MODELS_FILE   # otherwise the source names the problem
        fetched = _mtime(pi_agent.models_path())
    return {"models": models, "aliases": aliases, "hidden": hidden, "source": source, "available": available,
            "fetched_at": _iso(fetched) if fetched else None}


def _units(kind, catalog, cfg):
    """The models of a catalog as the units a person thinks in: for agy one per model with all its levels,
    otherwise one per name. A unit is blocked when every name of it is."""
    units = {}
    for model in catalog["models"]:
        slug = model["slug"]
        name = agents.agy_level(slug)[0] if kind == "agy" else slug
        family, version = split_version(kind, slug)
        unit = units.setdefault(name, {"name": name, "slugs": [], "family": family, "version": version,
                                       "described_old": False})
        unit["slugs"].append(slug)
        unit["described_old"] |= vendor_calls_it_old(model.get("description"))
    for unit in units.values():
        unit["blocked"] = all(core.blocked_model(kind, slug, cfg=cfg, aliases={}, models=catalog["models"])
                              for slug in unit["slugs"])
    return list(units.values())


def _newest(units):
    """The units with the highest version among units of one family."""
    top = max((unit["version"] for unit in units), default=())
    return [unit for unit in units if unit["version"] == top]


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------

def _legacy(units):
    found = []
    for unit in units:
        newer = [other for other in units if unit["version"] and other["family"] == unit["family"]
                 and other["version"] > unit["version"]]
        if newer or unit["described_old"]:
            found.append({"model": unit["name"], "reason": "newer_version" if newer else "description",
                          "newer": [other["name"] for other in _newest(newer)]})
    return found


def _entry_versions(kind, entry, units):
    """(family, version) of a blocked entry. A Pi entry may name no provider: then once per provider."""
    if kind == "pi" and units:
        prefixes = {unit["name"].partition("/")[0] for unit in units}
        if entry.partition("/")[0] not in prefixes:
            return [split_version(kind, f"{prefix}/{entry}") for prefix in sorted(prefixes)]
    return [split_version(kind, entry)]


def _successors(kind, entry, units, aliases, cfg):
    """Usable models that follow a blocked one: the highest unblocked version of its family above its own,
    and the model an alias of that name stands for today. An alias on an older version is no successor."""
    versions = _entry_versions(kind, entry, units)
    found = {}
    for family, version in versions:
        newer = [unit for unit in units if version and not unit["blocked"] and unit["family"] == family
                 and unit["version"] > version]
        for unit in _newest(newer):
            found[unit["name"]] = {"blocked": entry, "successor": unit["name"], "via": "family"}
    for alias, target in aliases.items():
        if alias == entry or alias not in entry.split("-") or cfg.is_model_blocked(kind, alias, target):
            continue
        family, version = split_version(kind, target)
        if (family, version) in versions or any(family == own and version < known for own, known in versions):
            continue
        found.setdefault(target, {"blocked": entry, "successor": target, "via": "alias", "alias": alias})
    return list(found.values())


def _blocked(kind, catalog, units, cfg):
    entries = cfg.blocked_for(kind)
    names = [model["slug"] for model in catalog["models"]] + catalog["hidden"]
    names += [name for pair in catalog["aliases"].items() for name in pair]
    active = {found[0] for name in names for entry in entries
              for found in [core.blocked_model(kind, name, cfg=_only(cfg, kind, entry), aliases={},
                                               models=catalog["models"])] if found}
    return {"configured": list(entries), "active_blocks": [entry for entry in entries if entry in active],
            "stale_blocks": [entry for entry in entries if entry not in active] if catalog["available"] else [],
            "successors_available": [item for entry in entries
                                     for item in _successors(kind, entry, units, catalog["aliases"], cfg)]}


def _only(cfg, kind, entry):
    """The config with a single blocked entry, to see what exactly this one matches."""
    return config.Config(path=cfg.path, blocked_models={kind: (entry,)})


def _conductor_issues(kind, catalog, cfg):
    model, effort = core.conductor_settings(kind, None, None, cfg=cfg)   # what a start really uses
    if not model:
        return []
    setting = {"setting": f"conductor_models.{kind}", "agent": kind, "model": model}
    if core.blocked_model(kind, model, effort, cfg, catalog["aliases"], catalog["models"]):
        return [dict(setting, issue="blocked")]
    if not catalog["available"] or (kind == "claude" and not re.search(r"\d", model)):
        return []   # nothing to compare with, or an alias of Claude Code, which its catalog need not list
    names = [m["slug"] for m in catalog["models"]] + catalog["hidden"]
    if not any(agents.model_matches(kind, model, name) for name in names):
        return [dict(setting, issue="missing")]
    return []


# A role that says not to use a model is no conflict: "not X", "never use X", "X is blocked". Only words of
# the same clause close to the name count, and "not only X", "X is not blocked" recommend the model.
_BEFORE = re.compile(r"\b(?:nicht|not|don't|kein\w*|nie|niemals|never|no|ohne|without|statt|instead of|außer|except|"
                     r"aussortiert\w*|gesperrt\w*|blocked|avoid|vermeide\w*)\b(?!\s+(?:only|just|nur|bloß)\b)"
                     r"(?:[\s:\"'`]+[^\s]+){0,4}[\s:\"'`]*$", re.I)
_AFTER = re.compile(r"^[\s\"'`(:=]*(?:(?!nicht\b|not\b)[^\s]+\s+){0,4}?(?:aussortiert|gesperrt|blocked|excluded|retired|avoid|"
                    r"tabu|raus|vermeiden|(?:nicht|nie|niemals)(?:\s+mehr)?\s+(?:be)?(?:nutzen|verwenden|einsetzen|starten))\b",
                    re.I)
_CLAUSE = re.compile(r"[;!?()\n]|[,.](?=\s|$)|\b(?:sondern|aber|but|use instead)\b", re.I)
_LIST = re.compile(r"\s*(?:,|/|,?\s*\b(?:und|oder|and|or)\b)\s*", re.I)


def _mentions(text, names):
    """[(start, end, name)] of every whole model name in a role text, the longest name first."""
    if not names:
        return []
    choice = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    # "alpha-1-0" is not in "alpha-1-0-high", "alpha-1-00", "alpha-1-0.5" or "x-alpha-1-0".
    pattern = re.compile(rf"(?<![\w./-])(?:{choice})(?![\w/-]|[.:]\w)", re.I)
    return [(match.start(), match.end(), match.group().lower()) for match in pattern.finditer(text)]


def _excluded(text, mentions, index):
    """True if the text rules out the model at this mention. Names in a row ("not A, B or C") share it."""
    first = last = index
    while first and _LIST.fullmatch(text[mentions[first - 1][1]:mentions[first][0]]):
        first -= 1
    while last + 1 < len(mentions) and _LIST.fullmatch(text[mentions[last][1]:mentions[last + 1][0]]):
        last += 1
    before = _CLAUSE.split(text[:mentions[first][0]])[-1]
    after = text[mentions[last][1]:]
    opening = re.match(r"\s*\(", after)   # "X (blocked)"
    after = _CLAUSE.split(after[opening.end():] if opening else after)[0]
    return bool(_BEFORE.search(before) or _AFTER.search(after))


def _role_issues(cfg, found):
    """Roles that recommend a blocked or older model by its full name. A name several agents offer counts for
    the agent named last before it in the role; without one, only if it is a problem for all of them."""
    states = {}   # model name -> {agent: "blocked", "legacy" or ""}
    for kind, (units, legacy) in found.items():
        old = {item["model"] for item in legacy}
        for unit in units:
            for name in (unit["name"], *unit["slugs"]):
                blocked = unit["blocked"] or core.blocked_model(kind, name, cfg=cfg, aliases={}, models=unit["slugs"])
                states.setdefault(name.lower(), {})[kind] = "blocked" if blocked else (
                    "legacy" if unit["name"] in old else "")
        for entry in cfg.blocked_for(kind):
            states.setdefault(entry, {}).setdefault(kind, "blocked")
    for alias in agents.CLAUDE_ALIASES:   # a plain word of a sentence, no full model name
        states.pop(alias, None)
    issues = []
    for role, text in cfg.roles.items():
        mentions, seen = _mentions(text, states), set()
        for index, (start, _, name) in enumerate(mentions):
            known = states[name]
            named = [word.lower() for word in re.findall(r"(?<![\w-])(agy|claude|codex|pi)(?![\w-])", text[:start], re.I)]
            if named and named[-1] in known:
                known = {named[-1]: known[named[-1]]}
            if not all(known.values()) or name in seen or _excluded(text, mentions, index):
                continue
            seen.add(name)
            kind, issue = next(iter(known.items()))
            issues.append({"setting": f"roles.{role}", "agent": kind, "model": name, "issue": issue})
    return issues


# ---------------------------------------------------------------------------
# Snapshot
# ---------------------------------------------------------------------------

def snapshot_path(explicit=None):
    return os.path.abspath(os.path.expanduser(explicit)) if explicit else os.path.join(runs.state_dir(), SNAPSHOT_FILE)


def _snapshot_file(path):
    """(content, identity) of the file at this path, (None, None) without one. The content is None for
    anything that is no plain readable file: a link is never followed, neither here nor when saving."""
    try:
        info = os.lstat(path)
    except OSError:
        return None, None
    raw = None if _platform.is_link_stat(info) else runs.read_regular(path, SNAPSHOT_MAX_BYTES)
    return raw, (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)


def _is_snapshot(data):
    """True only for exactly what _save writes: a file with anything else in it belongs to someone else."""
    return (isinstance(data, dict) and set(data) == {"format", "saved_at", "agents"}
            and type(data["format"]) is int and data["format"] == SNAPSHOT_FORMAT
            and isinstance(data["saved_at"], str) and bool(data["saved_at"].strip())
            and isinstance(data["agents"], dict)
            and all(isinstance(names, list) and all(isinstance(name, str) for name in names)
                    for names in data["agents"].values()))


def read_snapshot(path):
    """(snapshot, file): the saved snapshot, or None without one (an empty file, as mktemp leaves it, counts
    as none), and what _save needs to notice a change of the file. UsageError for anything else at this
    path: such a file is never compared with and never overwritten."""
    file = raw, identity = _snapshot_file(path)
    if identity is None or raw == b"":
        return None, file
    try:
        data = json.loads(raw.decode("utf-8")) if raw is not None else None
    except (ValueError, RecursionError):
        data = None
    if not _is_snapshot(data):
        raise core.UsageError(t("Error: {path} is no readable model snapshot. Remove it or name another file with "
                                "--snapshot.", path=path), 2)
    return data, file


def _save(path, previous, file, catalogs):
    """Writes the snapshot atomically, but only over the very file read_snapshot saw: reading the catalogs
    takes a moment, and what appeared or changed at this path since then stays (UsageError). An agent
    without a real catalog now keeps its saved models."""
    if core.dry_run():
        return False
    saved = dict(previous["agents"]) if previous else {}
    saved.update({kind: sorted(model["slug"] for model in catalog["models"])
                  for kind, catalog in catalogs.items() if catalog["available"]})
    text = json.dumps({"format": SNAPSHOT_FORMAT, "saved_at": runs.iso(time.time()), "agents": saved},
                      ensure_ascii=False, indent=2) + "\n"
    changed = core.UsageError(t("Error: {path} changed in the meantime. The model snapshot was not written.",
                                path=path), 2)

    def unchanged():
        if _snapshot_file(path) != file:
            raise changed

    try:
        if file[1] is not None:
            return core.write_atomic(path, text, before_replace=unchanged)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            core.write_exclusive(path, text)
        except FileExistsError:
            raise changed from None
        return True
    except OSError as exc:
        raise core.UsageError(t("Error: the model snapshot {path} was not written: {error}", path=path, error=exc),
                              1) from None


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def check(bus_dir=None, path=None, save=False):
    """The whole report as a dict (the output of --json)."""
    cfg = config.load()
    path = snapshot_path(path)
    snapshot, file = read_snapshot(path)
    blocks = core.model_catalogs(cfg, bus_dir, store=False)
    catalogs = {kind: _catalog(kind, blocks[kind], bus_dir) for kind in cfg.enabled_agents}
    report, found, issues = {}, {}, []
    for kind, catalog in catalogs.items():
        units = _units(kind, catalog, cfg)
        legacy = _legacy(units)
        found[kind] = units, legacy
        old = {item["model"] for item in legacy}
        slugs = [model["slug"] for model in catalog["models"]]
        saved = (snapshot or {"agents": {}})["agents"].get(kind)
        comparable = catalog["available"] and saved is not None
        report[kind] = {
            "available": catalog["available"], "in_snapshot": saved is not None,
            "current_top": [unit["name"] for unit in units if not unit["blocked"] and unit["name"] not in old],
            "added": [slug for slug in slugs if slug not in saved] if comparable else [],
            "removed": [slug for slug in saved if slug not in slugs] if comparable else [],
            "legacy": legacy, "blocked": _blocked(kind, catalog, units, cfg),
            "catalog_age": {"source": catalog["source"], "fetched_at": catalog["fetched_at"]},
        }
        issues += _conductor_issues(kind, catalog, cfg)
    issues += _role_issues(cfg, found)
    changed = bool(issues) or any(block["added"] or block["removed"] or block["blocked"]["successors_available"]
                                  for block in report.values())
    return {"snapshot_exists": snapshot is not None, "snapshot_path": path,
            "snapshot_saved_at": snapshot.get("saved_at") if snapshot else None,
            "snapshot_saved": _save(path, snapshot, file, catalogs) if save else False,
            "changes_detected": changed, "agents": report, "config_issues": issues}


def _issue_text(issue):
    values = dict(setting=issue["setting"], model=issue["model"], agent=issue["agent"])
    if issue["issue"] == "blocked":
        return t("{setting} names {model}, which is blocked for {agent}", **values)
    if issue["issue"] == "missing":
        return t("{setting} names {model}, which is not in the catalog of {agent}", **values)
    return t("{setting} names {model}, an older generation of {agent}", **values)


def render(report):
    """The report for people: quiet lines per agent, only with what there is to say."""
    lines = []

    def line(label, values):
        if values:
            lines.append(f"  {label} {', '.join(values)}")

    for kind, block in report["agents"].items():
        age = block["catalog_age"]
        lines.append(t("{agent} (catalog: {source}, {time})", agent=kind, source=age["source"],
                       time=age["fetched_at"] or t("time unknown")))
        if not block["available"]:
            lines.append("  " + t("No current catalog: not compared with the snapshot."))
        blocked = block["blocked"]
        line(t("Current:"), block["current_top"])
        line(t("New:"), block["added"])
        line(t("Removed:"), block["removed"])
        line(t("Blocked:"), blocked["configured"])
        line(t("Successor available:"), [
            t("{successor} (for {blocked})", successor=item["successor"], blocked=item["blocked"])
            for item in blocked["successors_available"]])
        line(t("Block without a model in the catalog:"), blocked["stale_blocks"])
        line(t("Older generation:"), [item["model"] for item in block["legacy"]])
        if report["snapshot_exists"] and not block["in_snapshot"]:
            lines.append("  " + t("Not in the snapshot yet."))
        lines.append("")
    if report["config_issues"]:
        lines.append(t("Conflicts in config.toml:"))
        lines += ["  " + _issue_text(issue) for issue in report["config_issues"]]
        lines.append("")
    path = report["snapshot_path"]
    if report["snapshot_exists"]:
        lines.append(t("Compared with the snapshot of {time}: {path}", path=path,
                       time=report["snapshot_saved_at"] or t("time unknown")))
    if report["snapshot_saved"]:
        lines.append(t("Snapshot saved: {path}", path=path))
    elif not report["snapshot_exists"]:
        lines.append(t("No snapshot yet, so new and removed models are unknown. Save one with: "
                       "ah01 --models --check --save"))
    lines.append(t("Something needs a look.") if report["changes_detected"] else t("Nothing new."))
    return "\n".join(lines)


def help_text(prog):
    return t("""Usage: {prog} --models [--json]
       {prog} --models --check [--json] [--save] [--exit-on-changes] [--snapshot PATH]

--models lists the usable models and effort levels of the agents as JSON, without the models of
[blocked_models] in config.toml.
--models --check looks at the catalogs of all enabled agents and shows the current models of each family,
new and removed models since the snapshot, successors of blocked models, older generations and settings
in config.toml that name a blocked, missing or older model. It changes nothing without --save.

  --json              The report as JSON.
  --save              Saves the models of today as the snapshot the next check compares with.
  --exit-on-changes   Exit code 3 if there are new or removed models, a successor of a blocked model or a
                      conflict in config.toml, otherwise 0. For cron and scripts.
  --snapshot PATH     Another snapshot file (default: models-snapshot.json in the state directory).
""", prog=prog)


def main(prog, argv, bus_dir=None):
    flags, path, index = set(), None, 0
    while index < len(argv):
        arg = argv[index]
        if arg in ("--help", "-h"):
            print(help_text(prog), end="")
            return 0
        if core.is_option(arg, "--snapshot"):
            if arg == "--snapshot" and argv[index + 1:index + 2] and argv[index + 1].startswith("-"):
                # The path is missing (an empty variable in a script). --snapshot=-name still names such a file.
                raise core.UsageError(t("--snapshot expects the path of a file."), 2)
            path, index = core.option_value(argv, index, "--snapshot")
        elif arg in ("--check", "--json", "--save", "--exit-on-changes"):
            flags.add(arg)
            index += 1
        else:
            raise core.UsageError(t("Unknown option for --models: {option} (help: {prog} --models --help)", option=arg,
                                    prog=prog), 2)
    if "--check" not in flags:
        raise core.UsageError(t("--save, --exit-on-changes and --snapshot only work together with --models --check."), 2)
    if path is not None and not path.strip():
        raise core.UsageError(t("--snapshot expects the path of a file."), 2)
    report = check(bus_dir, path, "--save" in flags)
    print(json.dumps(report, ensure_ascii=False, indent=2) if "--json" in flags else render(report))
    return EXIT_CHANGES if "--exit-on-changes" in flags and report["changes_detected"] else 0
