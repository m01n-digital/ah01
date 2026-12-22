"""Vault access and transactions. All names below the root are relative to pinned directories."""
import contextlib
import datetime
import difflib
import errno
import json
import os
import re
import secrets
import stat
import subprocess
import time

from . import _platform, config, i18n, runs
from .i18n import t
from .memory_graph import Snapshot, invalid_page, safe_path, similar
from .memory_model import (FOLDERS, MAX_NOTE_BYTES, WIKI, Conflict, VaultError, check_name,
                           check_secret, digest, edit, header, key, preserve)

SCHEMA = "_Schema.md"
INDEX = "_Index.md"
LOCK = ".ah01-memory.lock"
MAX_NOTES = 20000
MAX_TOTAL = 128 * 1024 * 1024
LOCK_TIMEOUT_S = 10
MARKER = re.compile(r"<!-- ah01:wiki v=1 lang=(de|en) -->")
INDEX_MARKER = re.compile(r"<!-- ah01:index v=1 source=[a-f0-9]{64} body=([a-f0-9]{64}) -->")


def schema_text():
    return t("""# Memory

## Pages
All subjects are welcome, including software, abstract problems, ideas, legal and personal matters.
Connect useful insights across subjects. Keep passwords, tokens, API keys and run logs out.
Projects (project) describe current work and cases. Knowledge (knowledge) explains reusable methods,
solutions and facts. Concepts (concept) develop designs and comparisons. Ideas (idea) capture early thoughts.

## Fields
```yaml
---
type: idea
summary: "Compare two routes on foot to see which is quieter at different times of day."
status: draft
updated: 2026-01-01
aliases: ["Quiet routes"]
---
```
Use a plain one-line summary of 40 to 240 characters in one or two sentences.
Status is draft, active, parked, done, superseded or archived. Dates use YYYY-MM-DD.
Optional fields are created, aliases (a list of strings) and superseded_by (a replacement page).
Follow with one H1 and independent prose of at least 100 characters for ideas or 200 for other pages.

## Links
Use an existing file stem in `[[Page]]`, `[[Page|label]]` or `[[Page#Section]]`.
Backlinks are computed automatically. An optional `## Connections` section uses one line per link,
for example `- builds on: [[Page]] - explains how to measure noise`. Give at least 15 characters
of reason after ` - ` or `: `. Relations are solves, builds on, originated in, used in / uses,
contrasts with and supersedes.

## Maintenance
Search and read first. Preserve reasons and sources when updating a page with save --base.
Record the date, source and scope of decisions and time-sensitive facts.
Use move for renames and type changes. After manual edits run lint and reindex.
""")


def vault_path(explicit=None, env=None):
    if explicit:
        return os.path.abspath(os.path.expanduser(_platform.expand_home(explicit, env)))
    return config.memory_vault_path(env=env)


def decode(data):
    if data is None:
        raise VaultError(t("Expected a regular UTF-8 file of at most 2 MiB."))
    try:
        return data.decode("utf-8")
    except UnicodeError:
        raise VaultError(t("Invalid UTF-8.")) from None


def _stat(fd, name):
    try:
        return _platform.stat_entry(fd, name)
    except FileNotFoundError:
        return None


def _existing(fd, name):
    st = _stat(fd, name)
    if st is None:
        raise Conflict(t("The vault changed. Read the page again."))
    return st


def _read(fd, name):
    st = _stat(fd, name)
    if st is None:
        return None
    if not stat.S_ISREG(st.st_mode):
        raise VaultError(t("Unsafe vault entry. Check for symlinks or special files."))
    return decode(runs.read_regular(name, MAX_TOTAL if name == INDEX else MAX_NOTE_BYTES, dir_fd=fd))


@contextlib.contextmanager
def locked(root_fd, write=False, create=False, timeout=None):
    flags = os.O_RDWR if write else os.O_RDONLY
    if create:
        flags |= os.O_CREAT
    try:
        fd = _platform.open_in_dir(root_fd, LOCK, flags)
    except FileNotFoundError:
        if write:
            raise VaultError(t("Missing wiki lock. Run init on this wiki first.")) from None
        yield
        return
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise VaultError(t("Unsafe vault entry. Check for symlinks or special files."))
        deadline = time.monotonic() + (LOCK_TIMEOUT_S if timeout is None else timeout)
        while True:
            try:
                _platform.lock_fd(fd, shared=not write, blocking=False)
                break
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EINTR):
                    raise
                if time.monotonic() >= deadline:
                    raise VaultError(t("Another process is writing to the vault. Try again in a moment."))
                time.sleep(.01)
        yield
    finally:
        os.close(fd)


def _publish(fd, name, expected, value, mode):
    """Exclusive creation even on case-insensitive volumes. Check again immediately before replace."""
    tmp = ".ah01-" + secrets.token_hex(12) + ".tmp"
    if value is not None:
        out = _platform.open_in_dir(fd, tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        if value is not None:
            with os.fdopen(out, "wb") as stream:
                _platform.fchmod_if_supported(out, mode)
                stream.write(value.encode())
                stream.flush()
                os.fsync(out)
        if _read(fd, name) != expected:
            raise Conflict(t("The vault changed. Read the page again."))
        if value is None:
            _platform.unlink_in_dir(fd, name)
        elif expected is None:
            if any(key(n) == key(name) for n in _platform.listdir(fd)):
                raise Conflict(t("This name already exists."))
            # Never over an existing page. On Windows the rename refuses that itself and, unlike a hard
            # link, also works on FAT and exFAT.
            if _platform.IS_WINDOWS:
                _platform.rename_in_dir(fd, tmp, name)
            else:
                _platform.link_in_dir(fd, tmp, name)
        else:
            _platform.replace_in_dir(fd, tmp, name)
    finally:
        if value is not None:
            with contextlib.suppress(FileNotFoundError):
                _platform.unlink_in_dir(fd, tmp)


class Journal:
    """Only undo our own successful publications, never an intervening external edit."""
    def __init__(self):
        self.undo = []

    def change(self, fd, name, before, after, mode=0o600):
        if before == after:
            return
        if before is not None:
            mode = stat.S_IMODE(_existing(fd, name).st_mode)
        _publish(fd, name, before, after, mode)
        self.undo.append((fd, name, after, before, mode))

    def rollback(self):
        failed = False
        for entry in reversed(self.undo):
            try:
                _publish(*entry)
            except Exception:
                failed = True
        if failed:
            raise VaultError(t("Rollback incomplete. Check the vault before writing again."))


def _language(schema):
    match = MARKER.fullmatch((schema or "").partition("\n")[0].rstrip("\r"))
    if not match:
        raise VaultError(t("Unknown wiki format. Use an empty folder or migrate the old vault."))
    check_secret(schema)
    return match[1]


def _root(path, init=False):
    if not path:
        raise VaultError(t("No memory vault is configured. Create one with: ah01 --memory init PATH --set-config"))
    check_secret(str(path))
    path = os.path.abspath(path)
    if init:
        os.makedirs(path, mode=0o700, exist_ok=True)
    return _platform.open_dir(path)


def _layout(root, lang, *, strict=False):
    skipped = {}
    for name in sorted(_platform.listdir(root)):
        if name in (SCHEMA, INDEX) or name in FOLDERS[lang].values() or name.startswith("."):
            continue
        mode = _existing(root, name).st_mode
        if name == "Attachments" and stat.S_ISDIR(mode):
            continue
        if stat.S_ISDIR(mode):
            name += "/"
        elif not stat.S_ISREG(mode):
            raise VaultError(t("Unsafe vault entry. Check for symlinks or special files."))
        elif not name.casefold().endswith(".md"):
            continue
        skipped[name] = t("Unexpected entry in the wiki root: {path}", path=safe_path(name))
    if strict and skipped:
        raise VaultError("\n".join(skipped.values()))
    return skipped


def init_vault(path, git=False, *, root_fd=None):
    with contextlib.ExitStack() as stack:
        root = _root(path, init=True) if root_fd is None else root_fd.dup()
        stack.callback(root.close)
        if set(_platform.listdir(root)) - {LOCK}:
            _layout(root, _language(_read(root, SCHEMA)), strict=True)
        stack.enter_context(locked(root, write=True, create=True))
        existing = set(_platform.listdir(root)) - {LOCK}
        lang = _language(_read(root, SCHEMA)) if existing else i18n.language()
        created = []
        journal = Journal()
        try:
            if not existing:
                for folder in FOLDERS[lang].values():
                    _platform.mkdir_in_dir(root, folder)
                    created.append(folder)
                schema = f"<!-- ah01:wiki v=1 lang={lang} -->\n" + schema_text()
                journal.change(root, SCHEMA, None, schema)
                journal.change(root, INDEX, None, Snapshot({}, lang).render())
            if git and not _stat(root, ".git"):
                if not _stat(root, ".gitignore"):
                    journal.change(root, ".gitignore", None, LOCK + "\n.obsidian/workspace*.json\n.trash/\n.DS_Store\n")
                env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
                result = subprocess.run(_platform.program_argv(["git", "init", "-q", os.path.abspath(path)]),
                                        env=env, capture_output=True, timeout=30)
                if result.returncode:
                    raise VaultError(t("Git initialization failed."))
        except BaseException:
            journal.rollback()
            for folder in reversed(created):
                _platform.rmdir_in_dir(root, folder)
            raise
        return dict(vault=os.path.abspath(path), language=lang, created=created + [e[1] for e in journal.undo])


def _index_state(index, expected):
    if index is None:
        return "missing"
    first, _, body = index.partition("\n")
    match = INDEX_MARKER.fullmatch(first)
    if not match or digest(body.encode()) != match[1]:
        return "modified"
    return "current" if index == expected else "stale"


@contextlib.contextmanager
def opened(path, write=False, *, root_fd=None):
    with contextlib.ExitStack() as stack:
        root = _root(path) if root_fd is None else root_fd.dup()
        stack.callback(root.close)
        lang = _language(_read(root, SCHEMA))
        if write and _stat(root, LOCK) is None:
            _layout(root, lang, strict=True)
        stack.enter_context(locked(root, write, create=write))
        schema = _read(root, SCHEMA)
        lang = _language(schema)
        folders = {"": root}
        files = {}
        total = 0
        skipped = _layout(root, lang)
        count = 0
        for folder in FOLDERS[lang].values():
            fd = _platform.open_dir(folder, root)
            folders[folder] = fd
            stack.callback(fd.close)
            for name in sorted(_platform.listdir(fd)):
                entry = _existing(fd, name)
                if not stat.S_ISREG(entry.st_mode):
                    raise VaultError(t("Unsafe vault entry. Check for symlinks or special files."))
                if not name.casefold().endswith(".md"):
                    continue
                path = folder + "/" + name
                count += 1
                if count > MAX_NOTES:
                    raise VaultError(t("Wiki exceeds 20000 pages or 128 MiB."))
                if entry.st_size > MAX_NOTE_BYTES:
                    skipped[path] = invalid_page(path, t("Expected a regular UTF-8 file of at most 2 MiB."))
                    continue
                data = runs.read_regular(name, MAX_NOTE_BYTES, dir_fd=fd)
                if data is None:
                    raise Conflict(t("The vault changed. Read the page again."))
                total += len(data)
                if total > MAX_TOTAL:
                    raise VaultError(t("Wiki exceeds 20000 pages or 128 MiB."))
                try:
                    files[path] = decode(data)
                except VaultError as exc:
                    skipped[path] = invalid_page(path, exc)
        yield Vault(folders, schema, lang, files, _read(root, INDEX), write, skipped)


class Vault:
    def __init__(self, folders, schema, lang, files, index, writable, skipped):
        self.folders = folders
        self.schema = schema
        self.lang = lang
        self.files = files
        self.index = index
        self.writable = writable
        self.graph = Snapshot(files, lang, skipped)
        self.state = _index_state(index, self.graph.render())

    def location(self, path):
        folder, _, name = path.rpartition("/")
        return self.folders[folder], name

    def commit(self, files, dry_run=False, moved=None, check_duplicate=None):
        self.graph.require_complete()
        if self.state == "modified":
            raise Conflict(t("The index was edited by hand. Back up your changes, remove _Index.md "
                             "and run ah01 --memory reindex."))
        if len(files) > MAX_NOTES or sum(len(s.encode()) for s in files.values()) > MAX_TOTAL:
            raise VaultError(t("Wiki exceeds 20000 pages or 128 MiB."))
        compiled = Snapshot(files, self.lang).validate()
        if check_duplicate:
            page = compiled.pages[check_duplicate]
            for other in self.graph.pages.values():
                if similar(page, other):
                    raise Conflict(t("Similar page: {name}. Read it first or use --force-new.", name=other.name))
        index = compiled.render()
        paths = sorted(p for p in files if files[p] != self.files.get(p)) + sorted(self.files.keys() - files.keys())
        result = dict(changed=paths, dry_run=dry_run, index=index != self.index)
        if dry_run:
            result["diff"] = "".join("".join(difflib.unified_diff(
                self.files.get(p, "").splitlines(True), files.get(p, "").splitlines(True), p, p)) for p in paths)
            check_secret(result["diff"])
            return result
        if not self.writable:
            raise VaultError(t("A write lock is required."))
        journal = Journal()
        try:
            for path in paths:
                mode = 0o600
                if moved and path == moved[1]:
                    mode = stat.S_IMODE(_existing(*self.location(moved[0])).st_mode)
                journal.change(*self.location(path), self.files.get(path), files.get(path), mode)
            journal.change(self.folders[""], INDEX, self.index, index)
        except BaseException:
            journal.rollback()
            raise
        return result

    def save(self, name, text, base=None, force_new=False, dry_run=False):
        self.graph.require_complete()
        check_secret(name, text)
        front = header(text)
        kind = front.values["type"]
        check_name(name, kind)
        if kind not in FOLDERS[self.lang]:
            raise VaultError(t("Invalid type or folder. Use move --type to change the type."))
        path = FOLDERS[self.lang][kind] + "/" + name + ".md"
        old = self.graph.names.get(key(name))
        if base is None:
            if old or any(key(p) == key(path) for p in self.files):
                raise Conflict(t("This name already exists."))
        else:
            if not old or old.revision != base or key(old.name) != key(name):
                raise Conflict(t("The vault changed. Read the page again."))
            if old.meta["type"] != kind:
                raise VaultError(t("Invalid type or folder. Use move --type to change the type."))
            path = old.path
            text = preserve(old, text)
            if old.text != text:
                front = header(text)
                text = edit(text, [(*front.spans["updated"], datetime.date.today().isoformat())])
        files = {**self.files, path: text}
        check = path if not old and not force_new else None
        return dict(self.commit(files, dry_run, check_duplicate=check), revision=digest(text.encode()), path=path)

    def move(self, old, new, kind=None, dry_run=False):
        page = self.graph.validate().lookup(old)
        kind = kind or page.meta["type"]
        check_name(new, kind)
        folder = FOLDERS[self.lang][kind]
        path = folder + "/" + new + ".md"
        if key(new) == key(page.name) and new != page.name:
            raise Conflict(t("This name already exists."))
        if key(path) == key(page.path):
            raise Conflict(t("This name already exists."))
        files = {}
        for source in self.graph.pages.values():
            edits = []
            for link in source.links:
                if not link.target or self.graph.resolve(source, link) is not page:
                    continue
                target = (folder + "/" if "/" in link.target else "") + new
                if link.target.casefold().endswith(".md"):
                    target += ".md"
                if link.relation == "superseded_by":
                    value = source.meta["superseded_by"]
                    match = WIKI.fullmatch(value)
                    if match:
                        target = edit(value, [(*match.span(1), target)])
                    target = json.dumps(target, ensure_ascii=False)
                edits.append((link.start, link.end, target))
            if source is page:
                edits.append((*page.header.spans["type"], kind))
            text = edit(source.text, edits)
            if source is page and page.name != new:
                text = header(text).add_alias(text, page.name)
            files[path if source is page else source.path] = text
        if len(files) != len(self.files):
            raise Conflict(t("This name already exists."))
        return dict(self.commit(files, dry_run, (page.path, path)), path=path, revision=digest(files[path].encode()))
