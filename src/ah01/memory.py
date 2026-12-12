"""Public interface and CLI for the Markdown wiki."""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

from . import config, memory_legacy, runs
from .i18n import t
from .memory_graph import card
from .memory_model import (MAX_NOTE_BYTES, STATUSES, TYPES, VaultError, check_secret,
                           find_secret, key, valid_date)
from .memory_store import decode, init_vault, opened, vault_path

__all__ = ["main", "find_secret", "vault_path", "init_vault", "opened", "VaultError"]
READ_COMMANDS = ("index", "search", "recent", "links", "read")


def help_text():
    return t("""Usage: ah01 --memory COMMAND [--vault PATH] [--json]
  init [PATH] [--git] [--set-config]
  status | schema | lint [--strict] | reindex
  index [--type T] [--status S] [--all] [--compact] [--limit N]
  search TEXT... [--type T] [--status S] [--project NAME] [--since DATE]
                 [--depth 0..2] [--all] [--limit N]
  read NAME [--section H | --outline | --raw] | links NAME
  recent [--days N] [--type T] [--project NAME] [--limit N]
  save NAME (--stdin | --file PATH) (--new | --base SHA256) [--force-new] [--dry-run]
  move OLD NEW [--type T] [--dry-run]
  migrate --plan [--details] | --stage TARGET --backup BACKUP | --prompt [--stage TARGET --backup BACKUP]
  migrate --diff --backup BACKUP [--vault SOURCE] [--json]
    Compare source files with the manifest. Exit 0 if unchanged, 3 for differences, 1 or 2 on error.

Types: project, knowledge, concept, idea. See schema for the page format.
Search before writing. Use read --raw for the original Markdown and read for the revision.
The vault comes from --vault, AH01_MEMORY_VAULT or memory_vault in config.toml.
""")


class Usage(VaultError):
    exit_code = 2
    code = "usage"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(t("Invalid arguments. See ah01 --memory --help."))


def parse(command, args):
    p = Parser(add_help=False, allow_abbrev=False)
    add = p.add_argument
    add("--vault")
    add("--json", action="store_true")
    if command in ("index", "search", "recent", "move"):
        add("--type", choices=TYPES)
    if command in ("index", "search", "recent"):
        add("--limit", type=int, default=None if command == "index" else 10)
    if command in ("index", "search"):
        add("--status", choices=STATUSES)
        add("--all", action="store_true")
    if command in ("save", "move"):
        add("--dry-run", action="store_true")
    if command in ("read", "links", "save", "move"):
        add("name")
    if command == "migrate":
        add("--plan", action="store_true")
        add("--details", action="store_true")
        add("--diff", action="store_true")
        add("--prompt", action="store_true")
        add("--stage")
        add("--backup")
    elif command == "init":
        add("path", nargs="?")
        add("--git", action="store_true")
        add("--set-config", action="store_true")
    elif command == "index":
        add("--compact", action="store_true")
    elif command == "recent":
        add("--days", type=int)
        add("--project")
    elif command == "search":
        add("text", nargs="+")
        add("--project")
        add("--since")
        add("--depth", type=int, choices=range(3), default=0)
    elif command == "read":
        view = p.add_mutually_exclusive_group()
        view.add_argument("--section")
        view.add_argument("--raw", action="store_true")
        view.add_argument("--outline", action="store_true")
    elif command == "save":
        source = p.add_mutually_exclusive_group(required=True)
        source.add_argument("--stdin", action="store_true")
        source.add_argument("--file")
        mode = p.add_mutually_exclusive_group(required=True)
        mode.add_argument("--base")
        mode.add_argument("--new", action="store_true")
        add("--force-new", action="store_true")
    elif command == "move":
        add("new")
    elif command == "lint":
        add("--strict", action="store_true")
    elif command not in ("status", "schema", "links", "reindex"):
        p.error(None)
    opts = p.parse_intermixed_args(args)
    if command == "migrate":
        if (opts.stage == "" or opts.backup == "" or opts.details and not opts.plan
                or bool(opts.stage or opts.diff) != bool(opts.backup)
                or sum((opts.plan, opts.diff, bool(opts.stage or opts.prompt))) != 1):
            p.error(None)
    if ((getattr(opts, "limit", None) is not None and opts.limit < 1)
            or command == "search" and opts.since is not None and not valid_date(opts.since)
            or command == "recent" and opts.days is not None and not 0 <= opts.days <= 365000
            or command == "save" and not opts.new and (opts.force_new or not re.fullmatch("[a-f0-9]{64}", opts.base))
            or command == "read" and opts.raw and opts.json
            or command == "init" and opts.path and opts.vault):
        p.error(None)
    return opts


def _source(opts):
    if opts.stdin:
        data = getattr(sys.stdin, "buffer", sys.stdin).read(MAX_NOTE_BYTES + 1)
        if isinstance(data, str):
            data = data.encode()
    else:
        data = runs.read_regular(opts.file, MAX_NOTE_BYTES)
    return decode(data if data is not None and len(data) <= MAX_NOTE_BYTES else None)


def _query(command, opts, vault):
    graph = vault.graph
    if command == "schema":
        return dict(text=vault.schema)
    if command in ("status", "lint"):
        warnings = list(graph.warnings())
        if vault.state != "current":
            warnings.append(t("Index out of date or modified. Check it before running reindex."))
        counts = {kind: sum(p.meta["type"] == kind for p in graph.pages.values()) for kind in TYPES}
        return dict(language=vault.lang, pages=counts, index=vault.state, errors=graph.errors,
                    warnings=warnings, ok=command == "status" or not (graph.errors or opts.strict and warnings))
    if command == "move":
        return vault.move(opts.name, opts.new, opts.type, opts.dry_run)
    if command == "reindex":
        return vault.commit(vault.files)
    if command == "read" and opts.raw:
        return dict(text=graph.lookup(opts.name, raw=True))
    if command in ("read", "links"):
        page = graph.lookup(opts.name)
        data = graph.links(page)
        if command == "read":
            if opts.outline:
                data["text"] = "\n".join("#" * h.level + " " + h.title for h in page.headings)
            else:
                data["text"] = page.section(opts.section) if opts.section else page.text
        return data
    if command == "search":
        return graph.search(" ".join(opts.text), opts.depth, opts.limit, kind=opts.type, status=opts.status,
                            project=opts.project, since=opts.since, show_all=opts.all)
    if command == "recent":
        since = None
        if opts.days is not None:
            since = (datetime.date.today() - datetime.timedelta(days=opts.days)).isoformat()
        pages = graph.select(kind=opts.type, since=since, project=opts.project, show_all=True)
        pages.sort(key=lambda p: p.meta["updated"], reverse=True)
    else:
        pages = graph.select(kind=opts.type, status=opts.status, show_all=opts.all)
        pages.sort(key=lambda p: (TYPES.index(p.meta["type"]), key(p.name)))
    selected = pages[:opts.limit]
    compact = getattr(opts, "compact", False)
    result = dict(total=len(pages), returned=len(selected), results=[card(p, compact) for p in selected])
    if command == "index":
        result["text"] = graph.index(selected, compact)
    return result


def dispatch(command, opts):
    path = vault_path(getattr(opts, "path", None) or opts.vault)
    if command == "migrate":
        return memory_legacy.migrate(path, opts)
    if memory_legacy.detect(path):
        return memory_legacy.query(path, command, opts)
    if command == "init":
        data = init_vault(path, opts.git)
        if opts.set_config:
            data["config"] = config.init(memory_vault=path)["path"]
        return data
    text = _source(opts) if command == "save" else None
    write = command in ("save", "move", "reindex") and not getattr(opts, "dry_run", False)
    with opened(path, write=write) as vault:
        if command == "save":
            return vault.save(opts.name, text, opts.base, opts.force_new, opts.dry_run)
        data = _query(command, opts, vault)
        if command in READ_COMMANDS:
            data["index"] = vault.state
            data["warnings"] = vault.graph.errors
        return data


def _show_successor(data):
    if target := data.get("successor"):
        print(t("Active successor: {name} · {summary}", name=target["name"], summary=target["summary"]))


def _print(command, data):
    if data.get("index") in ("modified", "stale", "missing") and command not in ("status", "lint"):
        print(t("Index out of date or modified. Check it before running reindex."), file=sys.stderr)
    if data.get("legacy") or command == "migrate":
        print(data["text"])
        return
    if command == "init":
        print(t("Vault ready: {path}", path=data["vault"]))
        if "config" in data:
            print(t("memory_vault saved in {path}", path=data["config"]))
    if command in ("status", "lint"):
        states = {"current": t("current"), "stale": t("out of date"),
                  "missing": t("missing"), "modified": t("manually edited")}
        print(t("Language {lang} · Index {state}", lang=data["language"], state=states[data["index"]]))
        print(" · ".join(f"{name} {n}" for name, n in data["pages"].items()))
        for message in data["errors"]:
            print(t("Error: {message}", message=message))
        for message in data["warnings"]:
            print(t("Warning: {text}", text=message))
    _show_successor(data)
    if "text" in data:
        print(data["text"], end="" if data["text"].endswith("\n") else "\n")
    if command in ("search", "recent"):
        for hit in data["results"]:
            replacement = " → " + hit["superseded_by"] if hit.get("superseded_by") else ""
            print(f"{hit['name']} · {hit['type']} [{hit['status']}{replacement}] · {hit['updated']} · {hit['summary']}")
            if "via" in hit:
                print(t("  Replaces: {name}", name=hit["via"]))
            _show_successor(hit)
            if hit.get("snippet"):
                print("  " + hit["snippet"])
        if not data["results"]:
            print(t("No matches."))
    for field, arrow in (("outgoing", "→"), ("backlinks", "←"), ("related", "")):
        for edge in data.get(field, []):
            prefix = arrow or f"{edge['depth']} · {edge['source']} " + ("→" if edge["direction"] == "out" else "←")
            anchor = "#" + edge["anchor"] if edge["anchor"] else ""
            detail = " - ".join(filter(None, (edge["relation"], edge["context"])))
            print(f"{prefix} {edge['name']}{anchor} · {detail}")
    if "changed" in data:
        if data["dry_run"]:
            print(t("Preview only. No changes written."))
            print(data["diff"])
        else:
            print(t("Index up to date. Changed paths: {n}", n=len(data["changed"])))
            for path in data["changed"]:
                print(path)
    if "revision" in data:
        print(t("Revision: {sha}", sha=data["revision"]))


def main(argv=None):
    args = list(argv or [])
    command = args.pop(0) if args else "help"
    if os.environ.get("AH01_NO_MEMORY") == "1":
        from .cli import disabled_memory
        return disabled_memory(args)
    try:
        if command in ("log", "sync", "concept"):
            raise Usage(t("This command was retired. Use search, read and save. See ah01 --memory schema."))
        if command in ("help", "--help", "-h") or "--help" in args or "-h" in args:
            print(help_text(), end="")
            return 0
        check_secret(command, *args)
        opts = parse(command, args)
        data = dispatch(command, opts)
        data.setdefault("ok", not (command == "search" and not data["total"]))
        if opts.json:
            print(json.dumps(dict(data, format=1), ensure_ascii=False))
        else:
            if command in READ_COMMANDS:
                for message in data.get("warnings", []):
                    print(t("Warning: {text}", text=message), file=sys.stderr)
            if getattr(opts, "raw", False):
                sys.stdout.buffer.write(data["text"].encode())
            else:
                _print(command, data)
        if command == "migrate" and opts.diff and not data["ok"]:
            return 3
        return 0 if data["ok"] else 1
    except (VaultError, OSError, ValueError, subprocess.SubprocessError) as exc:
        error = exc if isinstance(exc, VaultError) else VaultError(t("Cannot access the vault or input file. Check the path and permissions."))
        if "--json" in args:
            print(json.dumps(dict(format=1, ok=False, error=error.code, message=str(error)), ensure_ascii=False))
        else:
            print(t("Error: {message}", message=error), file=sys.stderr)
        return error.exit_code
