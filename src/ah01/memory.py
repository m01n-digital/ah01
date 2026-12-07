"""The shared memory: `ah01 --memory`, an Obsidian compatible Markdown vault.

Optional. It is off until `memory_vault` in config.toml (or $AH01_MEMORY_VAULT) names a folder. All
agents and the user read and write the same plain Markdown files, linked with [[wikilinks]]:

    _Start.md                  start page; ah01 only rewrites the part between the auto markers
    Daily/YYYY-MM-DD.md        one file per day with the entries (German vault: Tagebuch/)
    Projects/<name>.md         project hub: back links to the entries, related projects and topics
    Topics/<name>.md           topic hub, the same (German vault: Themen/)
    Concepts/<name>.md         a worked out idea or parked design in full (German vault: Konzepte/),
                               written by `ah01 --memory concept`, never cut down to a line

A folder that already exists in the other language is used as it is: a vault never gets both
Daily/ and Tagebuch/ because the language changed.

Writing: every change takes the exclusive lock <vault>/.ah01-memory.lock and replaces files
atomically, so parallel tabs never break a file. Only lists that ah01 owns are added to (the entries
and related lists of a hub, the auto block of the start page); text of the user is never rewritten.
Nothing is read or written outside the real path of the vault, and no symlink inside it is followed.
An entry that looks like it holds a secret is refused without showing the secret.

Reading (recent, search, links, status) works anywhere, without Rex and without a run. `sync` copies
new decisions and done board items of a run into the diary, exactly once (state in .ah01-sync.json),
as a short entry: each item cut to one line, only the newest few per kind, older ones only counted.
Handover and archiving call it as a best-effort safety net that never stops them. New back links go to
the top of the entries list of a hub, so the newest entry is the first thing a hub shows.
"""
import contextlib
import datetime
import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import threading
import time
import unicodedata

from . import config, protocol, runs
from .i18n import t

START_FILE = "_Start.md"
LOCK_FILE = ".ah01-memory.lock"
SYNC_FILE = ".ah01-sync.json"
AUTO_START = "<!-- ah01:auto:start -->"
AUTO_END = "<!-- ah01:auto:end -->"
FOLDERS = {"daily": {"de": "Tagebuch", "en": "Daily"},
           "projects": {"de": "Projekte", "en": "Projects"},
           "topics": {"de": "Themen", "en": "Topics"},
           "concepts": {"de": "Konzepte", "en": "Concepts"}}
KINDS = ("milestone", "decision", "finding", "blocker", "handover", "note", "concept")
KIND_LABELS = {"milestone": ("Milestone", "Meilenstein"), "decision": ("Decision", "Entscheidung"),
               "finding": ("Finding", "Erkenntnis"), "blocker": ("Blocker", "Stolperfalle"),
               "handover": ("Handover", "Übergabe"), "note": ("Note", "Notiz"),
               "concept": ("Concept", "Konzept")}
# Words written into the vault. They follow the configured language at the time of writing, and both
# forms are recognised when the vault is read.
WORDS = {
    "en": {"project": "Project", "topics": "Topics", "links": "Links", "tags": "Tags", "run": "Run",
           "decision": "Decision", "entries": "Entries", "related": "Related", "recent": "Recent entries",
           "projects": "Projects", "all_topics": "Topics", "none": "(none yet)",
           "start_intro": "Shared memory of all agents. Notes of your own outside the auto block are kept.",
           "hub_intro": "Notes of your own are welcome anywhere outside the two lists.",
           "concepts": "Concepts", "linked": "Linked",
           "concept_created": "Concept saved", "concept_appended": "Concept extended",
           "concept_overwritten": "Concept rewritten",
           "new_decisions": "New decisions", "done_items": "Done", "brief": "Brief",
           "older_decisions": ("… (+{count} older decision)", "… (+{count} older decisions)"),
           "older_done": ("… (+{count} older done item)", "… (+{count} older done items)"),
           "sync_title": {"handover": "Handover sync", "archive": "Archive sync", "manual": "Run sync"}},
    "de": {"project": "Projekt", "topics": "Themen", "links": "Links", "tags": "Tags", "run": "Lauf",
           "decision": "Entscheidung", "entries": "Einträge", "related": "Verwandt", "recent": "Letzte Einträge",
           "projects": "Projekte", "all_topics": "Themen", "none": "(noch keine)",
           "start_intro": "Gemeinsames Gedächtnis aller Agenten. Eigene Notizen außerhalb des Auto-Blocks "
                          "bleiben erhalten.",
           "hub_intro": "Eigene Notizen sind überall außerhalb der beiden Listen willkommen.",
           "concepts": "Konzepte", "linked": "Verknüpft",
           "concept_created": "Konzept gespeichert", "concept_appended": "Konzept ergänzt",
           "concept_overwritten": "Konzept neu geschrieben",
           "new_decisions": "Neue Entscheidungen", "done_items": "Erledigt", "brief": "Steckbrief",
           "older_decisions": ("… (+{count} weitere ältere Entscheidung)",
                               "… (+{count} weitere ältere Entscheidungen)"),
           "older_done": ("… (+{count} weiterer erledigter Punkt)", "… (+{count} weitere erledigte Punkte)"),
           "sync_title": {"handover": "Übergabe-Sync", "archive": "Archiv-Sync", "manual": "Lauf-Sync"}},
}
SECTION_NAMES = {"entries": ("Entries", "Einträge"), "related": ("Related", "Verwandt"),
                 "linked": ("Linked", "Verknüpft")}
OBSIDIAN_APP = {"useMarkdownLinks": False, "newLinkFormat": "shortest"}
GITIGNORE = ".obsidian/workspace*.json\n.obsidian/cache\n.trash/\n.ah01-memory.lock\n.DS_Store\n"
MAX_START_ENTRIES = 15
MAX_NOTE_BYTES = 2 * 1024 * 1024
MAX_NOTES = 20000
MAX_NAME = 100
MAX_TITLE = 200
MAX_TEXT = 20000
# A concept is the place for ideas that are too long for a diary entry or a board line, so its text is
# never shortened: a longer text is refused with an error. The diary only gets a one line excerpt.
MAX_CONCEPT_TEXT = 100_000
MAX_EXCERPT = 160
CONCEPT_STATUS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
DEFAULT_CONCEPT_STATUS = "draft"
UPDATE_TITLE = "Update"
# One sync entry stays short: every item one line of at most MAX_SYNC_ITEM_CHARS, the newest
# MAX_SYNC_DECISIONS decisions and MAX_SYNC_DONE done items, all of it within MAX_SYNC_TEXT characters.
# Older new items are only counted in one line and remembered as synced, never written later.
MAX_SYNC_ITEM_CHARS = 180
MAX_SYNC_DECISIONS = 8
MAX_SYNC_DONE = 8
MAX_SYNC_TEXT = 2400
# A project name taken from the `Project:` field of a brief is short: a name, not a description.
MAX_PROJECT_WORDS = 2
MAX_PROJECT_CHARS = 40
# Folder names that hold projects but are none: a run started in ~/Projects is not the project "Projects".
GENERIC_PROJECT_NAMES = {"project", "projects", "projekt", "projekte", "documents", "dokumente", "desktop",
                         "downloads", "home", "users", "tmp", "temp", "var", "work", "workspace", "workspaces",
                         "code", "dev", "src", "repos", "git"}
PROJECT_FIELD = re.compile(r"^\s*(?:[-*+]\s+)?(?:\*\*|__)?(?:Projekt|Project)(?:\s*(?:&|/|\+|und|and)\s*[^:*\n]{1,30}?)?"
                           r"\s*(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.+?)\s*$", re.I)
BRIEF_PREFIX = re.compile(r"^(?:Steckbrief|Brief)(?:\s*:|\s*[—–]|\s+-)\s*", re.I)
NAME_SEPARATOR = re.compile(r"\s+[—–|-]\s+|:\s")
# Board sections that keep finished work of earlier rounds ("## Erledigt (v0.2.1)", "## Done"). They are
# older than the other sections, and a newer one is put above an older one.
ARCHIVE_SECTION = re.compile(r"^(?:erledigt|done|archiv|archive|abgeschlossen|completed|finished)\b", re.I)
CUT = " […]"              # marks text that was shortened
SYNC_MARK = re.compile(r"<!-- ah01:sync run=(\S+) items=([^ ]*) -->")
LOCK_TIMEOUT_S = 10.0
SAFETY_NET_LOCK_TIMEOUT_S = 0   # a busy vault is skipped at once, never waited for

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
WIKILINK = re.compile(r"\[\[([^\[\]\n]+?)\]\]")
TAG = re.compile(r"(?<![\w/#&])#([^\s#\[\]()<>{}\"'`,.;:!?]+)")
ENTRY_HEAD = re.compile(r"^## (\d{2}:\d{2}) · ([^·]+?) · (.*)$")
FIELD = re.compile(r"^- ([^:\n]{1,20}): (.*)$")
FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.S | re.M)
LEADING_STAMP = re.compile(r"^\[(\d{4}-\d{2}-\d{2})(?: (\d{2}:\d{2}))?\]\s*")
_FORBIDDEN_SPACE = set('*?"<>#^[]')
_FORBIDDEN_DASH = set("/\\|")

# Obvious secrets. A hit refuses the entry; the message names the kind, never the text.
SECRETS = (
    ("private key", re.compile(r"BEGIN [A-Z0-9 ]*PRIVATE KEY")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}")),
    ("GitHub token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}")),
    ("API key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{16,}")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}")),
    ("bearer token", re.compile(r"\b[Bb]earer [A-Za-z0-9._~+/-]{20,}")),
)
# `name = value` with a secret-like name. Whether the value is a secret is decided in _plain_secret: a
# quoted literal or a bare value is, code (a call, an attribute, None) and placeholders are not.
ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|passwort|pwd|api[_-]?key|apikey|secret|token|access[_-]?key|client[_-]?secret)"
    r"\s*=\s*(\"[^\"\n]*\"|'[^'\n]*'|[^\s,;)\]}]+)")
_CODE_WORDS = {"none", "null", "nil", "true", "false", "undefined", "self", "this"}


class VaultError(Exception):
    """A problem with the vault or an entry: message for people, exit code 1."""


class MemoryUsage(Exception):
    """A usage problem of `ah01 --memory`: message to stderr, exit code 2."""


class MemoryHelp(Exception):
    """-h or --help: print the help of the command, exit code 0, change nothing."""

    def __init__(self, command=""):
        super().__init__(command)
        self.command = command


# ---------------------------------------------------------------------------
# Names, links and secrets
# ---------------------------------------------------------------------------

def note_name(raw):
    """A readable file name for a note, as Obsidian shows it: umlauts, spaces and dots (m01n.com) stay.
    Path separators, characters Obsidian or other systems refuse, backticks, control characters, leading
    dots and '..' are removed. Raises VaultError for a name with nothing usable left."""
    text = unicodedata.normalize("NFC", str(raw or "")).strip()
    if text.startswith("[[") and text.endswith("]]"):
        text = link_target(text[2:-2])
    if text.lower().endswith(".md"):
        text = text[:-3]
    out = []
    for char in text:
        if char == "`":
            continue  # code marks of a heading (`foo`) are no part of a file name
        if char in _FORBIDDEN_DASH:
            out.append("-")
        elif char == ":" or char in _FORBIDDEN_SPACE or unicodedata.category(char)[0] in "CZ" and char != " ":
            out.append(" ")
        else:
            out.append(char)
    text = " ".join("".join(out).split())
    while ".." in text:
        text = text.replace("..", ".")
    text = text.lstrip(". -").rstrip(". ")[:MAX_NAME].rstrip(". ")
    if not text:
        raise VaultError(t("{value!r} is not a usable note name.", value=str(raw or "")[:80]))
    return text


def link_target(raw):
    """The note a wikilink points to: [[Note|Alias]], [[Note#Heading]], [[Folder/Note.md]] -> Note."""
    text = str(raw or "").split("|", 1)[0].split("#", 1)[0].split("^", 1)[0].strip()
    text = text.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if text.lower().endswith(".md"):
        text = text[:-3]
    return text


def link_path(raw):
    """The target of a wikilink with its folders kept: [[Own/Manual.md#Part|Alias]] -> Own/Manual."""
    text = str(raw or "").split("|", 1)[0].split("#", 1)[0].split("^", 1)[0].strip()
    text = text.replace("\\", "/").strip().lstrip("/")
    while text.startswith("./"):
        text = text[2:]
    if text.lower().endswith(".md"):
        text = text[:-3]
    return "/".join(part.strip() for part in text.split("/") if part.strip())


def link_paths(text):
    """The targets of all [[wikilinks]], folders kept, in order, without duplicates (compared without case)."""
    seen, out = set(), []
    for match in WIKILINK.finditer(text or ""):
        target = link_path(match.group(1))
        if target and target.casefold() not in seen:
            seen.add(target.casefold())
            out.append(target)
    return out


def wikilinks(text):
    """The targets of all [[wikilinks]] in the text, in order, without duplicates (compared without case)."""
    seen, out = set(), []
    for match in WIKILINK.finditer(text or ""):
        target = link_target(match.group(1))
        if target and target.casefold() not in seen:
            seen.add(target.casefold())
            out.append(target)
    return out


def split_list(values):
    """['A,B', 'C'] -> ['A', 'B', 'C']: repeated and comma separated options, without empty parts."""
    out = []
    for value in values or ():
        for part in str(value).split(","):
            part = part.strip()
            if part.startswith("[[") and part.endswith("]]"):
                part = part[2:-2].strip()
            if part:
                out.append(part)
    return out


def _plain_secret(name, value):
    """True if `value`, assigned to a secret-like `name`, looks like the secret itself."""
    if value[:1] in "\"'":
        inner = value[1:-1].strip()
        return len(inner) >= 3 and inner[:1] not in "<${*" and not inner.startswith("%(")
    if value[:1] in "<${*%" or value.casefold() in _CODE_WORDS:
        return False
    if re.match(r"^[A-Za-z_][\w.]*\(", value):
        return False  # a call: token = next(iterator), secret = load_key()
    if re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+", value):
        return False  # an attribute: token = self.token, key = os.environ
    if len(value) < 3:
        return False
    folded = name.casefold()
    if folded.startswith(("pass", "pwd")) or re.search(r"key|client", folded) or name.isupper():
        return True  # passwords, API and access keys, and SETTINGS=style names: any plain value
    # token, secret: a value with a digit or a long one; a plain word (token = iterator) is code.
    return bool(re.search(r"\d", value)) or len(value) >= 16


def find_secret(*texts):
    """The kind of the first obvious secret in the texts, or None. The secret itself is never returned."""
    for text in texts:
        if not text:
            continue
        for kind, pattern in SECRETS:
            if pattern.search(text):
                return kind
        for match in ASSIGNMENT.finditer(text):
            if _plain_secret(match.group(1), match.group(2)):
                return "password or key in plain text"
    return None


def _check_secret(*texts):
    kind = find_secret(*texts)
    if kind:
        raise VaultError(t("The entry looks like it contains a secret ({kind}). Nothing was written. Remove "
                           "it and log again; secrets belong in a password manager, never in the vault.",
                           kind=kind))


# ---------------------------------------------------------------------------
# The vault on disk: paths, lock, atomic writes
# ---------------------------------------------------------------------------

def vault_path(explicit=None, env=None):
    """The vault to use: an explicit path, otherwise $AH01_MEMORY_VAULT, otherwise memory_vault from
    config.toml. Absolute and with ~ expanded, or "" when no vault is configured."""
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    return config.memory_vault_path(env=env)


def _root(vault):
    """The real path of an existing vault folder."""
    if not vault:
        raise VaultError(t("No memory vault is configured. Create one with: ah01 --memory init PATH --set-config"))
    if os.path.islink(vault.rstrip(os.sep) or vault):
        raise VaultError(t("The memory vault {path} is a symlink. Use the real folder.", path=vault))
    real = os.path.realpath(vault)
    if not os.path.isdir(real):
        raise VaultError(t("The memory vault {path} does not exist. Create it with: ah01 --memory init {path}",
                           path=vault))
    return real


def _inside(root, path):
    real = os.path.realpath(path)
    return real == root or real.startswith(root.rstrip(os.sep) + os.sep)


def _target(root, *parts):
    """The path of a file or folder inside the vault. Every part is one plain name, nothing along the
    way may be a symlink, and the result stays inside the real path of the vault."""
    path = root
    for part in parts:
        if not part or part in (".", "..") or "/" in part or "\\" in part or "\0" in part:
            raise VaultError(t("{name!r} is not allowed as a name in the vault.", name=part))
        path = os.path.join(path, part)
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise VaultError(t("{path} cannot be checked ({error}).", path=path, error=exc.strerror or exc))
        if stat.S_ISLNK(st.st_mode):
            raise VaultError(t("{path} is a symlink. ah01 never follows symlinks inside the vault.", path=path))
    if not _inside(root, path):
        raise VaultError(t("{path} is outside of the vault.", path=path))
    return path


def _folder(root, key, lang, create=False):
    """The name of the daily, projects, topics or concepts folder. A folder that already exists in either language
    is kept; otherwise the one of the language."""
    names = FOLDERS[key]
    other = "en" if lang == "de" else "de"
    for name in (names[lang], names[other]):
        path = os.path.join(root, name)
        if os.path.isdir(path) and not os.path.islink(path):
            return name
    name = names[lang]
    if create:
        _mkdir(root, name)
    return name


class _Journal:
    """What one call changes, so that it can be taken back completely: the exact bytes and permission bits
    of every file before its first change, every file the call created and every folder it made."""

    def __init__(self):
        self.files = {}      # path -> (bytes before, mode) or (None, None) for a file the call created
        self.folders = []

    def note(self, path):
        """Remembers the file as it is now, before its first change in this call."""
        if path in self.files:
            return
        if not os.path.lexists(path):
            self.files[path] = (None, None)
            return
        data = runs.read_regular(path, MAX_NOTE_BYTES)
        if data is None:
            raise VaultError(t("{path} is not a regular file the vault may read (symlink, folder or too large).",
                               path=path))
        self.files[path] = (data, stat.S_IMODE(os.lstat(path).st_mode))

    def created(self, path):
        self.files.setdefault(path, (None, None))

    def rollback(self):
        """Puts every file back as it was and removes what the call created. Best effort, never raises."""
        for path, (data, mode) in reversed(list(self.files.items())):
            try:
                if data is None:
                    _unlink(path)
                else:
                    tmp = _temp(path, data, mode)
                    try:
                        os.replace(tmp, path)
                    except BaseException:
                        _unlink(tmp)
                        raise
            except Exception:
                pass
        for path in reversed(self.folders):
            try:
                os.rmdir(path)
            except OSError:
                pass


_journal_state = threading.local()


def _journal():
    return getattr(_journal_state, "current", None)


def _mkdir(root, *parts):
    path = _target(root, *parts)
    if not os.path.isdir(path):
        try:
            os.mkdir(path, 0o755)
            if _journal() is not None:
                _journal().folders.append(path)
        except FileExistsError:
            pass
        if not os.path.isdir(path) or os.path.islink(path):
            raise VaultError(t("{path} exists and is not a folder.", path=path))
    return path


def _read(path):
    """Text of a regular file inside the vault, "" when it is missing. Never follows a symlink."""
    if not os.path.lexists(path):
        return ""
    data = runs.read_regular(path, MAX_NOTE_BYTES)
    if data is None:
        raise VaultError(t("{path} is not a regular file the vault may read (symlink, folder or too large).",
                           path=path))
    return data.decode("utf-8", errors="replace")


def _temp(path, text, mode=None):
    """A temp file next to `path` with the text. Without `mode` it is created with 0666 minus the process
    umask, the bits a new file of any other tool gets. With `mode` (the bits of the file it replaces) it
    is created owner-only and set to `mode` before the first byte is written, so the content is never
    more open than the file it replaces."""
    folder = os.path.dirname(path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    for _ in range(100):
        tmp = os.path.join(folder, f".{os.path.basename(path)}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        try:
            fd = os.open(tmp, flags, 0o666 if mode is None else 0o600)
            break
        except FileExistsError:
            continue
    else:
        raise VaultError(t("{path} cannot be checked ({error}).", path=path, error="temp file"))
    try:
        if mode is not None:
            os.fchmod(fd, mode)
        with (os.fdopen(fd, "wb") if isinstance(text, bytes)
              else os.fdopen(fd, "w", encoding="utf-8", newline="")) as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        _unlink(tmp)
        raise
    return tmp


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _write(path, text):
    """Replaces the file atomically through a temp file in the same folder. An existing file keeps its
    permission bits, a new one gets 0666 minus the umask."""
    if os.path.islink(path):
        raise VaultError(t("{path} is a symlink. ah01 never follows symlinks inside the vault.", path=path))
    try:
        mode = stat.S_IMODE(os.lstat(path).st_mode)
    except OSError:
        mode = None
    if _journal() is not None:
        _journal().note(path)
    tmp = _temp(path, text, mode)
    try:
        os.replace(tmp, path)
    except BaseException:
        _unlink(tmp)
        raise


def _create(path, text):
    """Writes a new file only if there is none, also on a case-insensitive file system and against a
    writer at the same moment: the complete temp file is hard linked to the name, which fails when any
    file already answers to it. An existing file of the user is never replaced. True if created."""
    if os.path.lexists(path) or _actual_name(os.path.dirname(path), os.path.basename(path)):
        return False
    tmp = _temp(path, text)
    try:
        os.link(tmp, path)
    except FileExistsError:
        return False
    except OSError:  # a file system without hard links: exclusive create, then the text
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o666)
        except FileExistsError:
            return False
        if _journal() is not None:
            _journal().created(path)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
        except BaseException:
            _unlink(path)  # never leave half a file behind
            raise
        return True
    finally:
        _unlink(tmp)
    if _journal() is not None:
        _journal().created(path)
    return True


def _is_regular(path):
    """True for a regular file, not for a symlink, a folder, a FIFO or a device."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _is_md(name):
    """A Markdown note: .md in any case (.md, .MD, .Md), not hidden."""
    return name.lower().endswith(".md") and not name.startswith(".")


def _actual_name(folder, name):
    """The entry of `folder` that is the same file name as `name` without regard to case (and Unicode
    normalisation), or None. On macOS Note.MD and Note.md are one file."""
    wanted = unicodedata.normalize("NFC", name).casefold()
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for entry in sorted(names):
        if unicodedata.normalize("NFC", entry).casefold() == wanted:
            return entry
    return None


def _note_file(root, folder, stem):
    """The path of the note `stem` in `folder` of the vault: an existing file with any case of name or
    extension wins, otherwise <stem>.md."""
    existing = None
    base = os.path.join(root, folder)
    if os.path.isdir(base) and not os.path.islink(base):
        for entry in sorted(os.listdir(base)):
            if _is_md(entry) and unicodedata.normalize("NFC", entry[:-3]).casefold() == \
                    unicodedata.normalize("NFC", stem).casefold():
                existing = entry
                break
    return _target(root, folder, existing or stem + ".md")


@contextlib.contextmanager
def locked(root, timeout=None):
    """Holds the exclusive lock of the vault (flock on .ah01-memory.lock) around a whole read, change
    and replace. It ends with the process. Raises VaultError after `timeout` seconds of waiting."""
    path = _target(root, LOCK_FILE)
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), 0o600)
    except OSError as exc:
        raise VaultError(t("The vault lock {path} cannot be opened ({error}).", path=path,
                           error=exc.strerror or exc))
    try:
        deadline = time.monotonic() + (LOCK_TIMEOUT_S if timeout is None else timeout)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EINTR):
                    raise
                if time.monotonic() >= deadline:
                    raise VaultError(t("Another process is writing to the vault. Try again in a moment."))
                time.sleep(0.01)
        yield
    finally:
        os.close(fd)


def _language(env=None):
    from . import i18n
    return i18n.language(env)


def _words(lang):
    return WORDS["de" if lang == "de" else "en"]


# ---------------------------------------------------------------------------
# Reading the vault
# ---------------------------------------------------------------------------

def _frontmatter_tags(text):
    if not text.startswith("---"):
        return []
    end = text.find("\n---", 3)
    if end < 0:
        return []
    tags, in_list = [], False
    for line in text[3:end].splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "-", "\t")):
            in_list = key.strip() in ("tags", "tag")
            if in_list and value.strip():
                tags += [part.strip(" []\"'#") for part in value.split(",")]
        elif in_list and line.strip().startswith("-"):
            tags.append(line.strip()[1:].strip(" \"'#"))
    return [tag for tag in tags if tag]


def notes(root):
    """Every Markdown note of the vault: dicts with name, rel, text, mtime, links and tags. Hidden folders
    (.obsidian, .git, .trash) and symlinks are skipped."""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not os.path.islink(os.path.join(folder, d)))
        for name in sorted(files):
            if not _is_md(name):
                continue
            path = os.path.join(folder, name)
            data = runs.read_regular(path, MAX_NOTE_BYTES)
            if data is None:
                continue
            text = data.decode("utf-8", errors="replace")
            if folder == root and name.casefold() == START_FILE.casefold():
                # The auto block only mirrors the vault: it is neither a hit nor a link of its own.
                text, _ = _replace_auto_block(text, "")
            try:
                mtime = os.lstat(path).st_mtime
            except OSError:
                continue
            rel = os.path.relpath(path, root)
            found.append({"name": name[:-3], "rel": rel, "key": rel[:-3].replace(os.sep, "/").casefold(),
                          "path": path, "text": text, "mtime": mtime, "links": link_paths(text),
                          "tags": sorted({tag.casefold() for tag in TAG.findall(text) + _frontmatter_tags(text)})})
            if len(found) >= MAX_NOTES:
                return found
    return found


def _index(all_notes):
    """name (casefold) -> note. The shortest path wins, as in Obsidian."""
    index = {}
    for note in sorted(all_notes, key=lambda n: (n["rel"].count(os.sep), n["rel"])):
        index.setdefault(note["name"].casefold(), note)
    return index


class Graph:
    """Resolves wikilinks to notes as Obsidian does: a link with folders ([[Own/Manual]]) names exactly
    that note (also as the end of a longer path), a bare name the note with the shortest path."""

    def __init__(self, all_notes):
        self.notes = all_notes
        self.by_name = _index(all_notes)
        self.by_key = {note["key"]: note for note in all_notes}
        self.backlinks = {}
        for note in all_notes:
            for link in note["links"]:
                target = self.resolve(link)
                key = target["rel"] if target else "?" + link_target(link).casefold()
                self.backlinks.setdefault(key, [])
                if note not in self.backlinks[key]:
                    self.backlinks[key].append(note)

    def resolve(self, link):
        path = link_path(link)
        if not path:
            return None
        key = path.casefold()
        if "/" in key:
            if key in self.by_key:
                return self.by_key[key]
            ends = sorted((note for note in self.notes if note["key"].endswith("/" + key)),
                          key=lambda n: (n["rel"].count(os.sep), n["rel"]))
            return ends[0] if ends else None
        return self.by_name.get(key)

    def linking_to(self, note=None, link=""):
        """The notes that link to `note`, or to the missing note named by `link`."""
        if note is not None:
            return self.backlinks.get(note["rel"], [])
        return self.backlinks.get("?" + link_target(link).casefold(), [])


def _entries_of(text, date, rel):
    out, current = [], None
    for line in text.splitlines():
        line = line.rstrip("\r")
        head = ENTRY_HEAD.match(line)
        if head:
            label = head.group(2).strip()
            kind = next((key for key, forms in KIND_LABELS.items()
                         if label.casefold() in (form.casefold() for form in forms)), "note")
            current = {"date": date, "time": head.group(1), "kind": kind, "title": head.group(3).strip(),
                       "project": "", "project_link": "", "links": [], "file": rel, "order": len(out),
                       "hub_links": [], "sync_run": "", "sync_keys": [], "body": head.group(3)}
            out.append(current)
            continue
        if current is None:
            continue
        if line.startswith("## ") or line.startswith("# "):
            current = None
            continue
        current["body"] += "\n" + line
        mark = SYNC_MARK.search(line)
        if mark:
            current["sync_run"], current["sync_keys"] = mark.group(1), [k for k in mark.group(2).split(",") if k]
        field = FIELD.match(line)
        if field and field.group(1) in ("Project", "Projekt", "Topics", "Themen"):
            role = "projects" if field.group(1) in ("Project", "Projekt") else "topics"
            current["hub_links"] += [(target, role) for target in link_paths(field.group(2))]
        if field and field.group(1) in ("Project", "Projekt") and not current["project"]:
            found = link_paths(field.group(2))
            current["project_link"] = found[0] if found else field.group(2).strip()
            current["project"] = link_target(current["project_link"])
        for target in wikilinks(line):
            if target.casefold() not in (link.casefold() for link in current["links"]):
                current["links"].append(target)
    return out


def entries(root):
    """All entries of the daily files (both language folders), newest first."""
    out = []
    for names in (FOLDERS["daily"]["de"], FOLDERS["daily"]["en"]):
        folder = os.path.join(root, names)
        if not os.path.isdir(folder) or os.path.islink(folder):
            continue
        for name in os.listdir(folder):
            if not (_is_md(name) and DATE.match(name[:-3])):
                continue
            data = runs.read_regular(os.path.join(folder, name), MAX_NOTE_BYTES)
            if data is not None:
                out += _entries_of(data.decode("utf-8", errors="replace"), name[:-3], os.path.join(names, name))
    # Newest first; within one minute the entry further down in the day file is the later one.
    out.sort(key=lambda e: (e["date"], e["time"], e["order"]), reverse=True)
    return out


def _hub_files(root, key):
    """(folder, file name) of every hub of one kind, in both language folders."""
    out = []
    for lang in ("de", "en"):
        folder = FOLDERS[key][lang]
        path = os.path.join(root, folder)
        if os.path.isdir(path) and not os.path.islink(path):
            out += [(folder, name) for name in os.listdir(path)
                    if _is_md(name) and _is_regular(os.path.join(path, name))]
    return sorted(out, key=lambda pair: (pair[1].casefold(), pair[0]))


def _hub_names(root, key):
    return sorted({name[:-3] for _, name in _hub_files(root, key)}, key=str.casefold)


def _hub_path(root, name, keys=("projects", "topics")):
    """(path, kind) of an existing hub with this name (any case of name and extension) among the kinds
    in `keys`, or (None, None)."""
    wanted = unicodedata.normalize("NFC", name).casefold()
    for key in keys:
        for folder, entry in _hub_files(root, key):
            if unicodedata.normalize("NFC", entry[:-3]).casefold() == wanted:
                return _target(root, folder, entry), key
    return None, None


def _link(root, path, counts=None):
    """The wikilink ah01 writes for a note: with its folder and the name as alias, [[Projects/Shop|Shop]].
    It keeps naming exactly this note when a note of the same name appears later (a topic next to a
    project), in Obsidian as in `links` and `search`."""
    stem = os.path.basename(path)[:-3]
    rel = os.path.relpath(path, root)[:-3].replace(os.sep, "/")
    return f"[[{rel}|{stem}]]" if "/" in rel else f"[[{stem}]]"


# ---------------------------------------------------------------------------
# Changing notes without touching the user's text
# ---------------------------------------------------------------------------

def _newline(text):
    """The line ending a note already uses: CRLF or LF."""
    return "\r\n" if "\r\n" in text else "\n"


def _append(text, block):
    """`text` with `block` (lines joined by LF) appended after one blank line. Nothing of `text` changes:
    no trailing blank line is removed, and the block takes the line ending of the note."""
    nl = _newline(text)
    if text and not text.endswith(("\n", "\r")):
        text += nl
    if text.strip() and not text.endswith(nl + nl) and not text.endswith("\n\n"):
        text += nl
    return text + block.replace("\n", nl) + nl


FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
BACK_LINK = re.compile(r"^- \[\[(\d{4}-\d{2}-\d{2})\]\] \((\d{2}:\d{2})\): ")


def _fenced(lines):
    """For every line: True if it belongs to a fenced code block (``` or ~~~, the fences included)."""
    out, fence = [], None
    for line in lines:
        match = FENCE.match(line.rstrip("\r\n"))
        if fence is None:
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = match.group(1)
                out.append(True)
                continue
            out.append(False)
        else:
            out.append(True)
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) \
                    and not match.group(2).strip():
                fence = None
    return out


def _section_bounds(lines, titles):
    """(heading index, end index) of the first `## <title>` with one of the titles, or None. `lines` keep
    their line endings. Headings inside fenced code blocks do not count."""
    wanted = {title.casefold() for title in titles}
    fenced = _fenced(lines)
    for index, line in enumerate(lines):
        bare = line.rstrip("\r\n")
        if not fenced[index] and bare.startswith("## ") and bare[3:].strip().casefold() in wanted:
            end = index + 1
            while end < len(lines) and (fenced[end] or not re.match(r"^#{1,2} ", lines[end])):
                end += 1
            return index, end
    return None


def add_to_section(text, titles, title, line, seen, top=False, rank=None, key=None):
    """Adds `line` to the list under `## <title>` unless `seen(existing line)` is true for a line there.
    The list is the run of bullets in the section, lines in fenced code blocks (an example of the user)
    not counted; the line goes after its last bullet, or with `top` before its first one (right below
    the heading when the list is empty). With `top`, `rank` (line -> sort key or None) and the `key` of
    the new line, the line goes before the first bullet that ranks lower (older), so a late line still
    lands in its place of a newest-first list. A missing section is appended at the end of the note.
    Every other byte of the note stays as it is, line endings included."""
    nl = _newline(text)
    lines = text.splitlines(keepends=True)
    bounds = _section_bounds(lines, titles)
    if bounds is None:
        return _append(text, f"## {title}\n{line}"), True
    head, end = bounds
    fenced = _fenced(lines)
    section = [(index, lines[index].rstrip("\r\n")) for index in range(head + 1, end) if not fenced[index]]
    if any(seen(existing) for _, existing in section):
        return text, False
    bullets = [index for index, existing in section if existing.startswith("- ")]
    if top and rank is not None and key is not None:
        older = [index for index in bullets
                 if rank(lines[index].rstrip("\r\n")) is not None and rank(lines[index].rstrip("\r\n")) < key]
        at = older[0] if older else (bullets[-1] + 1 if bullets else head + 1)
    elif top:
        at = bullets[0] if bullets else head + 1
    else:
        at = bullets[-1] + 1 if bullets else head + 1
    if not lines[at - 1].endswith(("\n", "\r")):
        lines[at - 1] += nl
    lines.insert(at, line + nl)
    return "".join(lines), True


def _replace_auto_block(text, block):
    """The text with the part between the auto markers replaced. Without markers the block is appended.
    Broken markers (start without end, wrong order) leave the text unchanged: (text, False). The text
    outside the markers keeps every byte."""
    start, end = text.find(AUTO_START), text.find(AUTO_END)
    if start < 0 and end < 0:
        return _append(text, block), True
    if start < 0 or end < 0 or end < start or text.count(AUTO_START) != 1 or text.count(AUTO_END) != 1:
        return text, False
    return text[:start] + block.replace("\n", _newline(text)) + text[end + len(AUTO_END):], True


def _auto_block(root, lang):
    words = _words(lang)
    recent = entries(root)[:MAX_START_ENTRIES]
    lines = [AUTO_START, f"## {words['recent']}"]
    for entry in recent:
        label = KIND_LABELS[entry["kind"]][1 if lang == "de" else 0]
        link = entry["project_link"]
        project = (f" ([[{link}|{entry['project']}]])" if "/" in link else f" ([[{link}]])") if link else ""
        lines.append(f"- [[{entry['date']}]] {entry['time']} · {label} · {entry['title']}{project}")
    if not recent:
        lines.append(f"- {words['none']}")
    counts = {}
    for key, title in (("projects", words["projects"]), ("topics", words["all_topics"]),
                       ("concepts", words["concepts"])):
        hubs = [_link(root, os.path.join(root, folder, name), counts) for folder, name in _hub_files(root, key)]
        if key == "concepts" and not hubs:
            continue  # a vault without concepts keeps the start page it had
        lines += ["", f"## {title}", " · ".join(dict.fromkeys(hubs)) if hubs else words["none"]]
    lines.append(AUTO_END)
    return "\n".join(lines)


def _start_text(root, lang):
    words = _words(lang)
    return (f"---\ntype: start\n---\n\n# {os.path.basename(root) or 'ah01'}\n\n{words['start_intro']}\n\n"
            f"{_auto_block(root, lang)}\n")


def _update_start(root, lang):
    """Rewrites the auto block of _Start.md (creates the page if missing). True if it changed."""
    path = _target(root, _actual_name(root, START_FILE) or START_FILE)
    old = _read(path)
    if not old:
        if not os.path.lexists(path):
            _create(path, _start_text(root, lang))
            return True
        _write(path, _start_text(root, lang))  # an empty start page of ours
        return True
    new, ok = _replace_auto_block(old, _auto_block(root, lang))
    if ok and new != old:
        _write(path, new)
        return True
    return False


def _hub_text(name, kind, lang):
    words = _words(lang)
    return (f"---\ntype: {'project' if kind == 'projects' else 'topic'}\n---\n\n# {name}\n\n"
            f"{words['hub_intro']}\n\n## {words['entries']}\n\n## {words['related']}\n")


# ---------------------------------------------------------------------------
# Commands: init, log, sync
# ---------------------------------------------------------------------------

def init_vault(path, git=False, lang=None):
    """Creates the folders, _Start.md, .obsidian/app.json and optionally .gitignore and a git repository.
    Existing files are never replaced. Returns a dict of what was created."""
    if not path:
        raise VaultError(t("No memory vault is configured. Create one with: ah01 --memory init PATH --set-config"))
    lang = lang or _language()
    vault = os.path.abspath(os.path.expanduser(path))
    if os.path.islink(vault):
        raise VaultError(t("The memory vault {path} is a symlink. Use the real folder.", path=vault))
    if os.path.lexists(vault) and not os.path.isdir(vault):
        raise VaultError(t("{path} exists and is not a folder.", path=vault))
    os.makedirs(vault, mode=0o755, exist_ok=True)
    root = _root(vault)
    created = []
    with locked(root):
        for key in ("daily", "projects", "topics", "concepts"):
            for folder_name in FOLDERS[key].values():
                if os.path.islink(os.path.join(root, folder_name)):
                    raise VaultError(t("{path} is a symlink. ah01 never follows symlinks inside the vault.",
                                       path=os.path.join(root, folder_name)))
        for key in ("daily", "projects", "topics", "concepts"):
            name = _folder(root, key, lang)
            if not os.path.isdir(os.path.join(root, name)):
                _mkdir(root, name)
                created.append(name + "/")
        if not os.path.isdir(_target(root, ".obsidian")):
            _mkdir(root, ".obsidian")
        if _create(_target(root, ".obsidian", "app.json"), json.dumps(OBSIDIAN_APP, indent=2) + "\n"):
            created.append(".obsidian/app.json")
        if _create(_target(root, START_FILE), _start_text(root, lang)):
            created.append(START_FILE)
        git_state = None
        if git:
            if _create(_target(root, ".gitignore"), GITIGNORE):
                created.append(".gitignore")
            git_state = _git_init(root)
    return {"vault": root, "created": created, "git": git_state, "language": lang}


def _git_init(root):
    if os.path.lexists(os.path.join(root, ".git")):
        return "exists"
    if not shutil.which("git"):
        return "git not found"
    try:
        result = subprocess.run(["git", "init", "-q", root], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"failed: {exc}"
    return "created" if result.returncode == 0 else f"failed: {(result.stderr or '').strip()[:200]}"


def _clean_line(text, limit):
    return " ".join(str(text or "").split())[:limit]


def _clean_block(text):
    """Multi-line text for the body of an entry: no headings that could end the entry early."""
    lines = [line.rstrip() for line in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    lines = ["\\" + line if line.lstrip().startswith("#") and re.match(r"^\s*#+\s", line) else line
             for line in lines]
    text = "\n".join(lines).strip()
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - len(CUT)].rstrip() + CUT


def _tag(raw):
    tag = re.sub(r"[^\w/-]+", "-", str(raw).strip().lstrip("#"), flags=re.UNICODE).strip("-")
    return tag[:60]


def _when(date, clock):
    now = datetime.datetime.now()
    if date is not None and not (DATE.match(date) and _valid_date(date)):
        raise MemoryUsage(t("--date expects YYYY-MM-DD, not {value!r}.", value=date[:40]))
    if clock is not None and not TIME.match(clock):
        raise MemoryUsage(t("--time expects HH:MM, not {value!r}.", value=clock[:40]))
    return date or now.strftime("%Y-%m-%d"), clock or now.strftime("%H:%M")


def _valid_date(text):
    try:
        datetime.date.fromisoformat(text)
        return True
    except ValueError:
        return False


def _same_note(root, one, other):
    """True if two paths in the vault name the same note (compared without case, as the notes are found)."""
    def rel(path):
        return unicodedata.normalize("NFC", os.path.relpath(path, root)).casefold()
    return rel(one) == rel(other)


def _diary_rank(root, lang, path, minute, all_entries=None):
    """Back link line of the hub at `path` -> (date, time, place in the day file) of its entry, or None.
    Only entries of `minute` (date, time) that link to this hub count, found by the same rule as _heal
    (_entry_hubs), so an entry of the same minute and title in another project, or in a topic that has
    the name of a project, never takes the place of the one of this hub; of two such entries in one hub
    the newer counts. Entries of other minutes need no place: their line ranks by date and time. A back
    link whose entry is not found ranks by date and time only, before the entries of the same minute."""
    places, cache = {}, {}
    for e in all_entries if all_entries is not None else entries(root):  # newest first
        if (e["date"], e["time"]) != tuple(minute):
            continue
        if any(_same_note(root, hub, path) for hub in _entry_hubs(root, lang, e, cache=cache)):
            places.setdefault(f"- [[{e['date']}]] ({e['time']}): {e['title']}", (e["date"], e["time"], e["order"]))

    def rank(line):
        line = line.rstrip()
        for candidate in (line, line.rsplit(" · ", 1)[0]):
            if candidate in places:
                return places[candidate]
        match = BACK_LINK.match(line)
        return (match.group(1), match.group(2), -1) if match else None
    return rank


def _finish_entry(root, lang, date, clock, kind, title, hub_paths, place=None):
    """The links back from the hubs of an entry and the start page. Idempotent: lines that are there
    already are never added twice, so an interrupted entry can be finished later. A back link goes to
    the top of the entries list (newest first); a late one (`place`: date, time and place in the day file
    of the entry) goes below the newer entries. Related hubs are added at the end of their list."""
    words = _words(lang)
    label = KIND_LABELS[kind][1 if lang == "de" else 0]
    back = f"- [[{date}]] ({clock}): {title}"
    suffix = "" if kind == "note" else f" · {label}"
    diary = entries(root) if place is not None else None
    for path in hub_paths:
        text = _read(path)
        rank = _diary_rank(root, lang, path, place[:2], diary) if place is not None else None
        new, _ = add_to_section(text, SECTION_NAMES["entries"], words["entries"], back + suffix,
                                lambda existing: existing.rstrip() == back or existing.startswith(back + " · "),
                                top=True, rank=rank, key=place)
        for other_path in hub_paths:
            if other_path != path:
                other_link = _link(root, other_path)
                target = link_path(other_link[2:-2]).casefold()
                new, _ = add_to_section(
                    new, SECTION_NAMES["related"], words["related"], f"- {other_link}",
                    lambda existing, target=target: target in (link.casefold() for link in link_paths(existing)))
        if new != text:
            _write(path, new)
    _update_start(root, lang)


def log_entry(vault, title, project=None, summary="", decision="", links=(), topics=(), tags=(), kind="note",
              run="", date=None, clock=None, lang=None, timeout=None, marker="", _root_locked=None):
    """Appends an entry to the daily file and links it both ways with its project and topic hubs.

    A hub that is missing is created; a note that already answers to its name (any case of name or
    extension) is taken over as it is and only added to. `marker` is a line ah01 keeps at the end of the
    entry (the fingerprint of a sync). Returns a dict with the daily file, the hubs touched and the
    links of the entry."""
    title = _clean_line(title, MAX_TITLE)
    if not title:
        raise MemoryUsage(t("--title is required and must not be empty."))
    if kind not in KINDS:
        raise MemoryUsage(t("--kind expects one of {kinds}, not {value!r}.", kinds=", ".join(KINDS), value=kind))
    summary, decision = _clean_block(summary), _clean_block(decision)
    _check_secret(title, summary, decision, project or "", run or "", date or "", clock or "", *links, *topics, *tags)
    date, clock = _when(date, clock)
    lang = lang or _language()
    project_name = note_name(project) if project else ""
    topic_names = list(dict.fromkeys(note_name(topic) for topic in topics))
    link_names, date_links = [], []
    for link in links:
        target = link_target(link) if "|" in link or "#" in link else link
        if DATE.match(target.strip()) and _valid_date(target.strip()):
            date_links.append(target.strip())
        else:
            link_names.append(note_name(target))
    inline = [name for name in wikilinks("\n".join((title, summary, decision)))]
    tag_names = [tag for tag in (_tag(raw) for raw in tags) if tag]

    def work(root):
        daily_dir = _folder(root, "daily", lang, create=True)
        words = _words(lang)
        # Hubs: the project, every explicit topic, every --links name that is no note yet. Existing hubs
        # named in the text are linked back as well; other notes of the user are only linked to.
        hubs, created, cache = [], [], {}

        def notes_index():
            if "index" not in cache:
                cache["index"] = _index(notes(root))
            return cache["index"]

        def add(path, key):
            if all(path != existing[0] for existing in hubs):
                hubs.append((path, key))

        def hub(name, key, own=False):
            # A project has its own hub even when a topic of the same name exists. A topic that already
            # is a project hub uses that one, unless the entry names both (`own`): then each has its hub.
            keys = ("projects",) if key == "projects" else (("topics",) if own else ("topics", "projects"))
            path, found = _hub_path(root, name, keys)
            if path is None:
                if key == "topics" and not own and name.casefold() in notes_index():
                    return None  # a note of the user with this name: linked to, never turned into a hub
                folder = _folder(root, key, lang, create=True)
                path, found = _note_file(root, folder, name), key
                if _create(path, _hub_text(name, key, lang)):
                    created.append(os.path.relpath(path, root))
                path = _note_file(root, folder, name)  # whatever file answers to the name now
            add(path, found)
            return path

        project_path = hub(project_name, "projects") if project_name else None
        topic_paths, seen_topics = [], set()
        for name in topic_names + link_names:
            if name.casefold() in seen_topics:
                continue
            seen_topics.add(name.casefold())
            same = bool(project_name) and name.casefold() == project_name.casefold()
            topic_paths.append((name, hub(name, "topics", own=same)))
        # A link with a folder names exactly that note: [[Concepts/Shop]] is no link to the project Shop.
        hub_keys = {folder.casefold(): key for key in ("projects", "topics") for folder in FOLDERS[key].values()}
        for target in link_paths("\n".join((title, summary, decision))):
            folder, _, name = target.rpartition("/")
            if DATE.match(name) or (folder and folder.casefold() not in hub_keys):
                continue
            path, key = _hub_path(root, name, (hub_keys[folder.casefold()],) if folder else ("projects", "topics"))
            if path is not None:
                add(path, key)

        def link(name, path):
            return _link(root, path) if path else f"[[{name}]]"

        label = KIND_LABELS[kind][1 if lang == "de" else 0]
        body = [f"## {clock} · {label} · {title}"]
        if project_name:
            body.append(f"- {words['project']}: {link(project_name, project_path)}")
        shown_topics = [name for name, _ in topic_paths]
        if topic_paths:
            body.append(f"- {words['topics']}: " + ", ".join(link(name, path) for name, path in topic_paths))
        if date_links:
            body.append(f"- {words['links']}: " + ", ".join(f"[[{name}]]" for name in dict.fromkeys(date_links)))
        if tag_names:
            body.append(f"- {words['tags']}: " + " ".join(f"#{tag}" for tag in dict.fromkeys(tag_names)))
        if run:
            body.append(f"- {words['run']}: `{_clean_line(run, 80)}`")
        if summary:
            body += ["", summary]
        if decision:
            body += ["", f"**{words['decision']}:** {decision}"]
        if marker:
            body += ["", marker]

        daily = _note_file(root, daily_dir, date)
        old = _read(daily)
        if not old.strip():
            old = f"---\ndate: {date}\ntype: daily\n---\n\n# {date}\n"
        _write(daily, _append(old, "\n".join(body)))

        _finish_entry(root, lang, date, clock, kind, title, [path for path, _ in hubs])
        return {"vault": root, "file": os.path.relpath(daily, root), "date": date, "time": clock, "kind": kind,
                "title": title, "project": project_name, "topics": shown_topics, "date_links": date_links,
                "inline_links": inline, "tags": tag_names,
                "hubs": [os.path.relpath(path, root) for path, _ in hubs], "created": created}

    if _root_locked is not None:
        return work(_root_locked)
    root = _root(vault)
    with locked(root, timeout):
        return work(root)


# ---------------------------------------------------------------------------
# Concepts: ideas worked out in full
# ---------------------------------------------------------------------------

_YAML_WORDS = {"true", "false", "null", "yes", "no", "on", "off", "y", "n", "~"}
_BLOCK_SCALAR = re.compile(r"[|>][+-]?\d*[+-]?")
LINKS_START = "<!-- ah01:links:start -->"
LINKS_END = "<!-- ah01:links:end -->"
# More bytes than this cannot be a concept of MAX_CONCEPT_TEXT characters (4 bytes at most per character,
# some room for line breaks), so the reading of --file and --stdin stops there and refuses the rest.
MAX_CONCEPT_BYTES = 4 * MAX_CONCEPT_TEXT + 4096


def _yaml(value):
    """A value for the front matter: plain when that is unambiguous, otherwise a double quoted string.
    Words YAML 1.1 reads as a boolean or null (yes, no, on, off, ...) and everything that could be a
    number or a date are quoted, so that every parser reads a string."""
    text = str(value)
    if (re.fullmatch(r"[^\W\d_][\w .&()+/-]*", text, re.UNICODE) and text == text.strip()
            and text.casefold() not in _YAML_WORDS):
        return text
    return json.dumps(text, ensure_ascii=False)


def _split_comment(rest):
    """'value  # comment' -> ('value', '# comment'). A quoted value may contain a #."""
    rest = rest.strip()
    if rest.startswith(('"', "'")):
        quote, at = rest[0], 1
        while at < len(rest):
            if quote == '"' and rest[at] == "\\":
                at += 2
                continue
            if rest[at] == quote:
                if quote == "'" and rest[at + 1:at + 2] == "'":
                    at += 2
                    continue
                break
            at += 1
        value, tail = rest[:at + 1], rest[at + 1:]
        comment = re.match(r"\s+(#.*)$", tail)
        return value, comment.group(1) if comment else ""
    found = re.search(r"(?:^|\s)#", rest)
    if found:
        return rest[:found.start()].strip(), rest[found.start():].strip()
    return rest, ""


def _frontmatter_entry(text, key):
    """(match, lines, first, last) of the top level entry `key:` of the front matter of a note: its line
    and every continuation line (indented lines, a list below it, the lines of a | or > block), or None."""
    match = FRONTMATTER.match(text)
    if not match:
        return None
    lines = match.group(1).splitlines(keepends=True)
    head = re.compile(rf"{re.escape(key)}:(?=[ \t\r\n]|\Z)")
    for first, line in enumerate(lines):
        if not head.match(line):
            continue
        last = first + 1
        while last < len(lines):
            line = lines[last]
            if line[:1] in (" ", "\t") or line.startswith("- ") or line.rstrip("\r\n") == "-":
                last += 1
            elif not line.strip() and next((rest for rest in lines[last:] if rest.strip()), "")[:1] in (" ", "\t"):
                last += 1
            else:
                break
        return match, lines, first, last
    return None


def _frontmatter_value(text, key):
    """The value of `key:` in the front matter of a note (quotes and comment removed; a | or > block read
    as its text on one line), or "" if there is none. Works with LF and CRLF."""
    found = _frontmatter_entry(text, key)
    if not found:
        return ""
    _, lines, first, last = found
    value, _ = _split_comment(lines[first][len(key) + 1:].rstrip("\r\n"))
    if _BLOCK_SCALAR.fullmatch(value):
        return " ".join(line.strip() for line in lines[first + 1:last] if line.strip())
    if value.startswith('"'):
        try:
            return str(json.loads(value))
        except ValueError:
            return value.strip('"')
    if value.startswith("'"):
        return value[1:-1].replace("''", "'")
    return value


def _set_frontmatter(text, key, value):
    """The note with `key: value` in its front matter. The entry is replaced as a whole (a | block or a
    list below it goes with it), a comment on the line and the line ending stay. Without such an entry (or
    without front matter) the note stays as it is: ah01 never adds to the front matter of a note of the user."""
    found = _frontmatter_entry(text, key)
    if not found:
        return text
    match, lines, first, last = found
    _, comment = _split_comment(lines[first][len(key) + 1:].rstrip("\r\n"))
    ending = "\r\n" if lines[first].endswith("\r\n") else "\n"
    lines[first:last] = [f"{key}: {value}" + (f" {comment}" if comment else "") + ending]
    return text[:match.start(1)] + "".join(lines) + text[match.end(1):]


def _excerpt(body):
    """The first line of prose of a text, for the diary: no heading, fence, table or rule."""
    fenced = False
    for line in body.splitlines():
        bare = line.strip()
        if bare.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced or not bare or bare.startswith(("#", "|", "<!--", "---", "===")):
            continue
        return _shorten(re.sub(r"^(?:[-*+>]|\d+[.)])\s+", "", bare), MAX_EXCERPT)
    return ""


def _links_block(words, lines):
    return "\n".join([LINKS_START, f"## {words['linked']}", "", *lines, LINKS_END])


def _concept_text(title, body, status, project, topics, tags, created, updated):
    lines = ["---", "type: concept", f"status: {_yaml(status)}"]
    if project:
        lines.append(f"project: {_yaml(project)}")
    lines += [f"created: {created}", f"updated: {updated}"]
    for key, values in (("topics", topics), ("tags", tags)):
        if values:
            lines += [f"{key}:"] + [f"  - {_yaml(value)}" for value in values]
    lines += ["---", "", f"# {title}", "", body]
    return "\n".join(lines) + "\n"


def _link_lines(items, text):
    """The lines `- Label: [[a]], [[b]]` of the links that `text` does not contain yet. Links are compared by
    their whole target with the folder, so [[Projects/Foo]] never stands in for [[Topics/Foo]]."""
    present = {target.casefold() for target in link_paths(text)}
    out = []
    for label, found in items:
        missing = [item for item in found if link_path(item[2:-2]).casefold() not in present]
        if missing:
            out.append(f"- {label}: " + ", ".join(missing))
    return out


def _add_links(text, words, lines):
    """The lines in the part of the note that ah01 owns (between its markers); a note without that part
    gets it at the end. Broken markers leave the note as it is. The text of the user is never touched."""
    if not lines:
        return text
    start, end = text.find(LINKS_START), text.find(LINKS_END)
    if start < 0 and end < 0:
        return _append(text, _links_block(words, lines))
    if start < 0 or end < start or text.count(LINKS_START) != 1 or text.count(LINKS_END) != 1:
        return text
    nl = _newline(text)
    before = text[:end] if text[:end].endswith("\n") else text[:end] + nl
    return before + nl.join(lines) + nl + text[end:]


def _remove_related(text, words, targets):
    """The hub text without the lines `- [[<target>|name]]` of its Related list. Nothing else changes."""
    lines = text.splitlines(keepends=True)
    bounds = _section_bounds(lines, SECTION_NAMES["related"])
    if bounds is None:
        return text
    head, end = bounds
    fenced = _fenced(lines)
    kept = [line for index, line in enumerate(lines)
            if fenced[index] or not head < index < end
            or not (re.match(r"^- \[\[[^\[\]\n]+\]\]\s*$", line.rstrip("\r\n"))
                    and link_path(line.strip()[4:-2]).casefold() in targets)]
    return "".join(kept)


def _hub_link_for(root, lang, name, keys, key):
    """The link ah01 will write to the hub `name`, also when the hub does not exist yet."""
    path, _ = _hub_path(root, name, keys)
    return _link(root, path or _note_file(root, _folder(root, key, lang), name))


def _read_source(read, path=""):
    """The text of --file or --stdin: at most MAX_CONCEPT_BYTES are read, and more is an error (nothing
    is cut); the bytes must be UTF-8."""
    data = read(MAX_CONCEPT_BYTES + 1)
    if len(data) > MAX_CONCEPT_BYTES:
        raise VaultError(t("The input is longer than the {limit} characters a concept may have. Nothing was "
                           "written and nothing was cut. Split it into several concepts.", limit=MAX_CONCEPT_TEXT))
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if path:
            raise VaultError(t("{path} is not a UTF-8 text file.", path=path))
        raise VaultError(t("The text from stdin is not valid UTF-8. Nothing was written."))


def read_concept_file(path):
    """The text of a file for a concept. A symlink, a folder, a FIFO, a socket or a device is refused
    without opening it for reading (a FIFO would block), only a regular file is read."""
    path = os.path.expanduser(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise VaultError(t("{path} is a symlink. Pass the real file.", path=path))
        raise VaultError(t("The file {path} cannot be read ({error}).", path=path, error=exc.strerror or exc))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise VaultError(t("{path} is not a regular file.", path=path))
    with os.fdopen(fd, "rb") as handle:
        return _read_source(handle.read, path)


def read_concept_stdin():
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return sys.stdin.read(MAX_CONCEPT_BYTES + 1)
    return _read_source(stream.read)


def save_concept(vault, title, body, name="", project=None, topics=(), links=(), tags=(), status="",
                 append=False, overwrite=False, run="", date=None, clock=None, lang=None, timeout=None):
    """Saves a worked out idea, concept or parked design as a note of its own in the concepts folder
    (Concepts/, German vault: Konzepte/), complete and never shortened, and links it both ways.

    The note gets front matter (type, status, project, created, updated, topics, tags), the title, the
    whole text and, at the end, a block with the links to its project, topics and other notes (between
    two ah01 markers: ah01 only ever adds to that block). The diary gets a short entry (kind concept)
    that links the note with a one line excerpt; the project and topic hubs list it under Related, and the
    start page lists it. A note that exists is never replaced silently: without `append` or `overwrite` it
    is an error. `append` adds a dated section `## Update <date> <time>` and leaves everything else as it
    is; `overwrite` writes the whole note anew (created is kept). Either one creates the note when it does
    not exist yet. Everything is checked for secrets first, as it was given. If any step fails, every file
    that was changed is restored byte for byte and every file that was created is removed again. Returns a
    dict with the file, the link, the mode (created, appended, overwritten), the hubs and the diary file."""
    raw_text = str(body or "")
    kind_secret = find_secret(str(title or ""), str(name or ""), str(status or ""), str(project or ""),
                              str(run or ""), str(date or ""), str(clock or ""), raw_text,
                              *(str(item) for item in (*links, *topics, *tags)))
    if kind_secret:
        raise VaultError(t("The concept looks like it contains a secret ({kind}). Nothing was written. Remove "
                           "it and save again; secrets belong in a password manager, never in the vault.",
                           kind=kind_secret))
    title = _clean_line(title, MAX_TITLE)
    if not title:
        raise MemoryUsage(t("--title is required and must not be empty."))
    if append and overwrite:
        raise MemoryUsage(t("--append and --overwrite exclude each other."))
    status = (status or "").strip()
    if status and not CONCEPT_STATUS.match(status):
        raise MemoryUsage(t("--status expects one short word like parked, draft or active, not {value!r}.",
                            value=status[:40]))
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if "\0" in text:
        raise VaultError(t("The concept text contains a NUL character. Nothing was written."))
    if not text.strip():
        raise MemoryUsage(t("The concept text is empty. Pass it with --body, --file or --stdin."))
    if len(text) > MAX_CONCEPT_TEXT:
        raise VaultError(t("The concept text has {count} characters, more than the {limit} a concept may have. "
                           "Nothing was written and nothing was cut. Split it into several concepts.",
                           count=len(text), limit=MAX_CONCEPT_TEXT))
    date, clock = _when(date, clock)
    lang = lang or _language()
    words = _words(lang)
    stem = note_name(name or title)
    project_name = note_name(project) if project else ""
    topic_names = list(dict.fromkeys(note_name(topic) for topic in topics))
    tag_names = list(dict.fromkeys(tag for tag in (_tag(raw) for raw in tags) if tag))
    date_links, link_names = [], []
    for link in links:
        target = link_target(link) if "|" in link or "#" in link else link
        if DATE.match(target.strip()) and _valid_date(target.strip()):
            date_links.append(target.strip())
        else:
            link_names.append(note_name(target))
    root = _root(vault)

    journal = _Journal()
    with locked(root, timeout):
        _journal_state.current = journal
        try:
            return _save_concept_locked(root, lang, words, journal, title, text, stem, project, project_name,
                                        topics, topic_names, links, link_names, date_links, tags, tag_names, status,
                                        append, overwrite, run, date, clock)
        except BaseException:
            _journal_state.current = None
            journal.rollback()
            raise
        finally:
            _journal_state.current = None


def _save_concept_locked(root, lang, words, journal, title, text, stem, project, project_name, topics, topic_names,
                         links, link_names, date_links, tags, tag_names, status, append, overwrite, run, date, clock):
    folder = _folder(root, "concepts", lang, create=True)
    path = _note_file(root, folder, stem)
    stem = os.path.basename(path)[:-3]
    rel = os.path.relpath(path, root)
    old = None
    if os.path.lexists(path):
        if not (append or overwrite):
            raise VaultError(t("The concept {path} already exists. Nothing was changed. Use --append to add a "
                               "dated section or --overwrite to replace it, or pick another --name.", path=rel))
        raw = runs.read_regular(path, MAX_NOTE_BYTES)
        if raw is None:
            raise VaultError(t("{path} is not a regular file the vault may read (symlink, folder or too large).",
                               path=path))
        try:
            old = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise VaultError(t("{path} is not valid UTF-8 text. Nothing was changed.", path=rel))
    mode = "created" if old is None else ("appended" if append else "overwritten")

    # The links of the note, to the hubs as ah01 writes them (see log_entry) and to the other notes.
    link_items = []
    if project_name:
        link_items.append((words["project"], [_hub_link_for(root, lang, project_name, ("projects",), "projects")]))
    topic_links, seen_topics, index = [], set(), {}
    for topic in topic_names + link_names:
        if topic.casefold() in seen_topics:
            continue
        seen_topics.add(topic.casefold())
        own = bool(project_name) and topic.casefold() == project_name.casefold()
        keys = ("topics",) if own else ("topics", "projects")
        hub, _ = _hub_path(root, topic, keys)
        if hub is None and not own:
            index = index or _index(notes(root))
            if topic.casefold() in index:
                topic_links.append(f"[[{topic}]]")  # a note of the user: linked to, never made a hub
                continue
        topic_links.append(_hub_link_for(root, lang, topic, keys, "topics"))
    if topic_links:
        link_items.append((words["topics"], topic_links))
    if date_links:
        link_items.append((words["links"], [f"[[{day}]]" for day in dict.fromkeys(date_links)]))

    if mode == "appended":
        new = _append(old, f"## {UPDATE_TITLE} {date} {clock}\n\n{text}")
        new = _add_links(new, words, _link_lines(link_items, new))
        new = _set_frontmatter(new, "updated", date)
        if status:
            new = _set_frontmatter(new, "status", _yaml(status))
    else:
        created, kept_status = date, DEFAULT_CONCEPT_STATUS
        if mode == "overwritten":
            was = _frontmatter_value(old, "created")
            created = was if DATE.match(was) and _valid_date(was) else date
            was = _frontmatter_value(old, "status")
            kept_status = was if CONCEPT_STATUS.match(was) else DEFAULT_CONCEPT_STATUS
        new = _concept_text(title, text, status or kept_status, project_name, topic_names, tag_names, created, date)
        lines = _link_lines(link_items, new)
        if lines:
            new = _append(new, _links_block(words, lines))
        if mode == "overwritten" and _newline(old) == "\r\n":
            new = new.replace("\n", "\r\n")
    if len(new.encode("utf-8")) > MAX_NOTE_BYTES:
        raise VaultError(t("The concept {path} would become larger than a note may be. Nothing was changed.",
                           path=rel))

    if mode == "created":
        if not _create(path, new):
            raise VaultError(t("The concept {path} already exists. Nothing was changed. Use --append to add a "
                               "dated section or --overwrite to replace it, or pick another --name.", path=rel))
    else:
        _write(path, new)

    # The short link is the one Obsidian writes; with the folder as soon as another note, a day (also one that
    # is only about to be written) or a hub of this call has the same name, so the link can never mean them.
    names = {stem_.casefold() for stem_ in (project_name, *topic_names, *link_names) if stem_}
    clash = (bool(DATE.match(stem)) or stem.casefold() in names
             or any(other["name"].casefold() == stem.casefold() and other["rel"] != rel for other in notes(root)))
    link = _link(root, path) if clash else f"[[{stem}]]"
    excerpt = _excerpt(text)
    entry = log_entry(root, title, project=project, summary=f"{words['concept_' + mode]}: {link}"
                      + ("\n\n" + excerpt if excerpt else ""), links=list(links), topics=list(topics),
                      tags=list(tags), kind="concept", run=run, date=date, clock=clock, lang=lang,
                      _root_locked=root)
    related, hub_rels = _link(root, path), []
    target = link_path(related[2:-2]).casefold()
    if mode == "overwritten":
        previous = _frontmatter_value(old, "project")
        if previous and unicodedata.normalize("NFC", previous).casefold() != \
                unicodedata.normalize("NFC", project_name).casefold():
            old_hub, _ = _hub_path(root, previous, ("projects",))
            if old_hub is not None:
                hub_text = _read(old_hub)
                changed = _remove_related(hub_text, words, {target})
                if changed != hub_text:
                    _write(old_hub, changed)
    for hub_rel in entry["hubs"]:
        hub_path = _target(root, *hub_rel.split(os.sep))
        hub_text = _read(hub_path)
        changed, _ = add_to_section(
            hub_text, SECTION_NAMES["related"], words["related"], f"- {related}",
            lambda existing: target in (item.casefold() for item in link_paths(existing)))
        if changed != hub_text:
            _write(hub_path, changed)
        hub_rels.append(hub_rel)
    return {"vault": root, "file": rel, "name": stem, "link": link, "title": title, "mode": mode,
            "status": _frontmatter_value(new, "status"), "project": project_name, "topics": topic_names,
            "hubs": hub_rels, "diary": entry["file"], "date": date, "time": clock,
            "hubs_created": entry["created"]}


def _hash(text):
    return hashlib.sha256(" ".join(text.split()).casefold().encode("utf-8")).hexdigest()[:20]


def _bus_text(bus_dir, name):
    path = protocol.bus_file(bus_dir, name)
    data = runs.read_regular(path, 4 * 1024 * 1024)
    return "" if data is None else data.decode("utf-8", errors="replace")


def _decisions(text):
    """Top-level bullets of decisions.md, each with its continuation lines folded in."""
    items, current = [], None
    for line in text.splitlines():
        if re.match(r"^[-*] ", line):
            current = [line[2:].strip()]
            items.append(current)
        elif current is not None and line.startswith((" ", "\t")) and line.strip():
            current.append(line.strip())
        else:
            current = None
    return [" ".join(parts) for parts in items if " ".join(parts).strip()]


def _done_items(board_text):
    """The done items of a board, oldest first. A plain board grows downwards, so its order is kept.
    Items in archive sections (ARCHIVE_SECTION) count as older than all others, and of two archive
    sections the lower one is the older: '## Active' over '## Done (v2)' over '## Done (v1)' gives
    v1, v2, active. A ### heading stays part of the ## section above it."""
    current, archived, heading, archive = [], [], None, False
    raw = board_text.splitlines()
    for line, section, found in protocol.scan_board(board_text):
        if found is None:
            level = len(raw[line]) - len(raw[line].lstrip("#")) if line < len(raw) else 2
            if level <= 2:  # a ### heading belongs to its ## section and keeps its kind
                heading, archive = line, bool(ARCHIVE_SECTION.match((section or "").strip("*_ ")))
            continue
        if found[1] != "x":
            continue
        if archive:
            if not archived or archived[-1][0] != heading:
                archived.append((heading, []))
            archived[-1][1].append(found[2])
        else:
            current.append(found[2])
    return [text for _, items in reversed(archived) for text in items] + current


def _with_date_links(text):
    """'[2026-12-03 13:07] text' -> '[[2026-12-03]] 13:07: text', so the entry links the day it names."""
    match = LEADING_STAMP.match(text)
    if not match:
        return text
    clock = f" {match.group(2)}" if match.group(2) else ""
    return f"[[{match.group(1)}]]{clock}: {text[match.end():]}"


def _read_sync_state(root):
    """The sync state of the vault. A missing file is an empty state; a damaged one is an error, never
    silently a fresh start (that would write everything a second time)."""
    path = _target(root, SYNC_FILE)
    raw = _read(path)
    if not raw.strip():
        return path, {"version": 1, "runs": {}}
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("runs", {}), dict):
        raise VaultError(t("{path} is damaged (no valid sync state). Nothing was synced. Repair or delete it: "
                           "entries already in the diary are recognised either way.", path=path))
    data.setdefault("version", 1)
    data.setdefault("runs", {})
    return path, data


def _sync_marker(run_id, keys):
    return f"<!-- ah01:sync run={run_id} items={','.join(keys)} -->"


def _sync_entries(root, run_id):
    """The entries in the day files that carry a sync marker of this run."""
    return [entry for entry in entries(root) if entry["sync_run"] == run_id]


def _entry_hubs(root, lang, entry, create=False, cache=None):
    """The paths of the hubs a diary entry links back from, the one rule for _heal and for the rank of a
    late back link (_diary_rank): the project field -> the project hub, the topics field -> the topic
    hub (or the project hub of that name), a field link with a hub folder -> that note; an inline link
    with a hub folder -> that note, a bare inline link -> the one hub _hub_path finds for it (project
    first), and only if it exists. With `create`, missing hubs of the fields are created; `cache` keeps
    the hub lookups of one pass (only without `create`)."""
    hub_folders = {f.casefold() for key in ("projects", "topics") for f in FOLDERS[key].values()}

    def find(name, keys):
        if cache is None:
            return _hub_path(root, name, keys)[0]
        index = (unicodedata.normalize("NFC", name).casefold(), keys)
        if index not in cache:
            cache[index] = _hub_path(root, name, keys)[0]
        return cache[index]

    paths = []
    for target, role in entry["hub_links"]:
        if "/" in target:
            folder, name = target.rsplit("/", 1)
            if folder.casefold() not in hub_folders:
                continue  # not a hub of ah01
            path = _note_file(root, folder, name)
        else:
            name = target
            path = find(name, ("projects",) if role == "projects" else ("topics", "projects"))
            path = path or _note_file(root, _folder(root, role, lang, create=create), name)
        if create and not os.path.lexists(path):
            _create(path, _hub_text(name, role, lang))
        paths.append(_note_file(root, os.path.dirname(os.path.relpath(path, root)), name))
    # Hubs named inline (title, summary, decision), as log_entry links them: only hubs that exist.
    for target in link_paths(entry["body"]):
        folder, _, name = target.rpartition("/")
        if DATE.match(name) or (folder and folder.casefold() not in hub_folders):
            continue
        path = _note_file(root, folder, name) if folder else find(name, ("projects", "topics"))
        if path is not None and os.path.isfile(path):
            paths.append(path)
    return list(dict.fromkeys(paths))


def _heal(root, lang, entry):
    """Finishes a sync entry that was written to the day file while a later step failed: its hubs (created
    if still missing) get their links back and the start page is brought up to date."""
    _finish_entry(root, lang, entry["date"], entry["time"], entry["kind"], entry["title"],
                  _entry_hubs(root, lang, entry, create=True), place=(entry["date"], entry["time"], entry["order"]))


def _markup_spans(text):
    r"""(start, end, kind) of every part of one line that a cut must never split: a [[wikilink]] ("link"),
    a `code` span ("code") and a backslash escape like \` or \[ ("escape"). As in Markdown, a code span
    opens with a run of backticks and closes with the next run of the same length (`a`, ``a ` b``), a
    run without such a partner is plain text, and outside a code span a backslash escapes the next
    character (\` opens no code span, \[ no link, \\ is one backslash); inside a code span it is literal."""
    spans, i = [], 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            spans.append((i, i + 2, "escape"))
            i += 2
            continue
        if text.startswith("[[", i):
            end = text.find("]]", i + 2)
            if end >= 0:
                spans.append((i, end + 2, "link"))
                i = end + 2
                continue
            i += 2
            continue
        if text[i] == "`":
            j = i
            while j < len(text) and text[j] == "`":
                j += 1
            run, k, close = j - i, j, None
            while close is None:
                k = text.find("`", k)
                if k < 0:
                    break
                m = k
                while m < len(text) and text[m] == "`":
                    m += 1
                if m - k == run:
                    close = m
                k = m
            if close is not None:
                spans.append((i, close, "code"))
                i = close
            else:
                i = j
            continue
        i += 1
    return spans


def _plain(text):
    """The line without link and code marks, for a link or code span that alone is too long: only the
    outer marks go, the content stays as it is. [[Note|Alias]] -> Alias, [[Note]] -> Note, ``rows[0]``
    -> rows[0] (one space just inside both backtick runs is part of the marks, as in Markdown)."""
    out, at = [], 0
    for start, end, kind in _markup_spans(text):
        out.append(text[at:start])
        part = text[start:end]
        if kind == "link":
            part = part[2:-2].split("|", 1)[-1].strip()
        elif kind == "code":
            run = len(part) - len(part.lstrip("`"))
            part = part[run:-run]
            if len(part) > 1 and part.startswith(" ") and part.endswith(" ") and part.strip():
                part = part[1:-1]
        out.append(part)
        at = end
    out.append(text[at:])
    return " ".join("".join(out).split())


def _cut(text, room):
    r"""Where to cut `text` to keep at most `room` characters: before a link, code span or escape that
    the cut would split, and never so that a lone '[' ends the kept text. An escaped \[ at the end is
    no lone '[' and stays; after \\ (one backslash) a '[' is not escaped and goes."""
    spans = _markup_spans(text)
    cut = room
    for start, end, _ in spans:
        if start < cut < end:
            cut = start
            break
    escaped = {end for _, end, kind in spans if kind == "escape"}  # \[ or \  stays whole
    while cut > 0 and cut not in escaped and (text[cut - 1].isspace() or text[cut - 1] == "["):
        cut -= 1
    return cut


def _shorten(text, limit):
    """One line of at most `limit` characters; a cut is marked with CUT. It never splits a [[wikilink]],
    a `code` span (of any number of backticks) or a backslash escape, and leaves no lone '[' behind.
    When a link or code span at the start alone is too long, the line is shortened as plain text
    (see _plain), so it keeps its content."""
    text = _clean_line(text, MAX_NOTE_BYTES)
    if len(text) <= limit:
        return text
    room = max(limit - len(CUT), 0)
    head = text[:_cut(text, room)]
    if not head:
        plain = _plain(text)
        if len(plain) <= limit:
            return plain
        head = plain[:_cut(plain, room)] or plain[:room].rstrip()
    return head + CUT


# ---------------------------------------------------------------------------
# The project of a run, derived for sync
# ---------------------------------------------------------------------------

def _generic_project(name):
    return " ".join(str(name or "").split()).casefold() in GENERIC_PROJECT_NAMES | {runs.PROJECT_FALLBACK}


def _field_project(brief, hubs=()):
    """A short, clear project name from a `Project:` field in the head of the brief, or "". A [[link]]
    counts as the note it names ([[Atlas|Map]] -> Atlas); a field that starts with one names that note. The name of an existing project hub (`hubs`)
    always counts, in its own spelling, also with more words. Otherwise only a name counts
    ('`ah01` (pronounced ...)' -> ah01, 'Kiosk (bakery ...), ...' -> Kiosk), never a description: text
    with a comma or a path, or more than MAX_PROJECT_WORDS words, is no name."""
    known = {unicodedata.normalize("NFC", hub).casefold(): hub for hub in hubs}
    for line in brief.splitlines()[:40]:
        match = PROJECT_FIELD.match(line)
        if not match:
            continue
        first = WIKILINK.match(match.group(1))
        if first and link_target(first.group(1)) and not _generic_project(link_target(first.group(1))):
            target = link_target(first.group(1))  # a link names its note, whatever follows it
            return known.get(unicodedata.normalize("NFC", target).casefold(), target)
        text = WIKILINK.sub(lambda link: link_target(link.group(1)), match.group(1))
        text = text.replace("`", "").split("(", 1)[0]
        text = NAME_SEPARATOR.split(text, 1)[0].split(";", 1)[0]
        text = " ".join(text.split()).strip(" *_[].,;:")
        for candidate in dict.fromkeys((text, text.split(",", 1)[0].strip())):
            if candidate and unicodedata.normalize("NFC", candidate).casefold() in known:
                return known[unicodedata.normalize("NFC", candidate).casefold()]
        if (text and "," not in text and "/" not in text and "\\" not in text and len(text) <= MAX_PROJECT_CHARS
                and len(text.split()) <= MAX_PROJECT_WORDS and not _generic_project(text)):
            return text
    return ""


def _heading_project(heading):
    """The project named by the heading of a brief: without 'Steckbrief:'/'Brief:', backticks and
    (additions), and cut before a subtitle (' — Round 6', ' - ', ' | ', ': ')."""
    text = BRIEF_PREFIX.sub("", heading.strip()).replace("`", "")
    text = re.sub(r"\([^()]*\)", " ", text).split("(", 1)[0]
    text = " ".join(text.split())
    head = NAME_SEPARATOR.split(text, 1)
    if len(head) > 1 and len(head[0].strip(" *_.,;:")) >= 2 and not _generic_project(head[0]):
        text = head[0]
    text = text.strip(" *_.,;:—–|-")
    return "" if not text or _generic_project(text) else text


def _derive_project(manifest, brief, heading, hubs=()):
    """(name, explicit) of the project of a run without --project: `memory_project` of the manifest
    (explicit), else a short `Project:` field of the brief, else the project of the manifest unless it is
    a generic folder (Projects, Desktop, tmp), else the cleaned heading of the brief. `hubs` are the names
    of the existing project hubs, which a `Project:` field may name exactly. (None, False) if nothing is
    usable."""
    explicit = " ".join(str(manifest.get("memory_project") or "").split())
    if explicit:
        return explicit, True
    named = " ".join(str(manifest.get("project") or "").split())
    for candidate in (_field_project(brief, hubs), "" if _generic_project(named) else named,
                      _heading_project(heading)):
        if candidate:
            return candidate, False
    return None, False


def _match_project(root, candidate):
    """The existing project hub a derived name belongs to, so no splinter hub is created: the hub of the
    same name (its spelling kept), else the one hub whose name (3+ characters) starts the candidate as
    whole words ('Kiosk' for 'Kiosk Snake'). With no hub or with two or more such hubs: the candidate."""
    try:
        name = note_name(candidate)
    except VaultError:
        return None
    wanted = unicodedata.normalize("NFC", name).casefold()
    hubs = _hub_names(root, "projects")
    folded = {hub: unicodedata.normalize("NFC", hub).casefold() for hub in hubs}
    for hub in hubs:
        if folded[hub] == wanted:
            return hub
    prefixed = [hub for hub in hubs if len(folded[hub]) >= 3 and wanted.startswith(folded[hub] + " ")]
    return prefixed[0] if len(prefixed) == 1 else name


def sync_run(bus_dir, vault=None, reason="manual", project=None, lang=None, timeout=None, env=None):
    """Writes new decisions and done board items of a run as one short entry into the diary, exactly once.

    Every item is one line of at most MAX_SYNC_ITEM_CHARS characters. Of the new items the newest
    MAX_SYNC_DECISIONS decisions (the last ones of decisions.md) and MAX_SYNC_DONE done items (see
    _done_items) are written, within MAX_SYNC_TEXT characters; older new items are only counted in one
    line ("... (+N older decisions)") and remembered as synced as well, so a later sync never writes
    them as a late dump. The key of an item is the hash of its whole text, as before. The entry carries
    a fingerprint of all its keys, and the remembered state is .ah01-sync.json: a second call with
    nothing new writes nothing and returns synced False, also after the state was lost or a sync
    stopped half way. An item that looks like a secret anywhere in its whole text is skipped and only
    counted.

    Without `project`, the project is derived (see _derive_project) and, unless the manifest names it
    explicitly, matched against the existing project hubs (see _match_project)."""
    if reason not in ("handover", "archive", "manual"):
        raise MemoryUsage(t("--reason expects handover, archive or manual, not {value!r}.", value=reason))
    if not bus_dir:
        raise MemoryUsage(t("No run: pass --bus PATH or run this inside an ah01 run ($BUS_DIR)."))
    bus_dir = os.path.abspath(os.path.expanduser(bus_dir))
    if not os.path.isdir(bus_dir):
        raise VaultError(t("{path} is not a run directory.", path=bus_dir))
    root = _root(vault_path(vault, env))
    lang = lang or _language(env)
    words = _words(lang)
    manifest = runs.read_manifest(bus_dir) or {}
    run_id = re.sub(r"[^\w.-]+", "_", str(manifest.get("run_id") or os.path.basename(bus_dir.rstrip(os.sep))))[:80]
    brief = ""
    for name in (protocol.BRIEF_FILE, *protocol.BRIEF_ALIASES):
        brief = _bus_text(bus_dir, name)
        if brief:
            break
    board_text = ""
    for name in (protocol.BOARD_FILE, *protocol.BOARD_ALIASES):
        board_text = _bus_text(bus_dir, name)
        if board_text:
            break
    heading = next((line.lstrip("#").strip() for line in brief.splitlines() if line.startswith("# ")), "")
    heading = re.sub(r"^(?:Steckbrief|Brief)\s*:\s*", "", heading, flags=re.I).strip()
    derived = not project
    # (key, item as read, text for the diary): the key is the hash of the whole item, the secret check
    # reads the whole item as read, and the diary shows it shortened to one line.
    decisions = [("d:" + _hash(item), item, _with_date_links(_clean_line(item, MAX_NOTE_BYTES)))
                 for item in _decisions(_bus_text(bus_dir, protocol.DECISIONS_FILE))]
    done = [("x:" + _hash(item), item, _clean_line(item, MAX_NOTE_BYTES)) for item in _done_items(board_text)]

    with locked(root, timeout):
        state_path, state = _read_sync_state(root)
        seen = state["runs"].setdefault(run_id, {})
        if not isinstance(seen, dict):
            seen = state["runs"][run_id] = {}
        stored = set(seen.get("items") or [])
        in_diary = _sync_entries(root, run_id)
        known = stored | {key for entry in in_diary for key in entry["sync_keys"]}
        # An entry whose keys the state does not know yet was written by a sync that stopped before its
        # end (a hub or the start page could not be written): finish it now, before anything new.
        interrupted = [entry for entry in in_diary if set(entry["sync_keys"]) - stored]
        for entry in interrupted:
            _heal(root, lang, entry)
        brief_key = "brief:" + _hash(heading) if heading else ""
        brief_line = heading if brief_key and brief_key not in known and not find_secret(heading) else ""
        parts = [f"{words['brief']}: {_shorten(brief_line, MAX_TITLE)}"] if brief_line else []
        groups, skipped = [], 0
        for items, prefix, header, limit, older in ((decisions, "d:", words["new_decisions"], MAX_SYNC_DECISIONS,
                                                     words["older_decisions"]),
                                                    (done, "x:", words["done_items"], MAX_SYNC_DONE, words["older_done"])):
            fresh, taken = [], set()
            for key, whole, text in items:
                if key in known or key in taken:
                    continue
                taken.add(key)
                if find_secret(whole, text):  # the whole item as read, before any limit or change
                    skipped += 1
                    continue
                fresh.append((key, text))
            cut = max(len(fresh) - limit, 0)
            groups.append({"prefix": prefix, "header": header, "older_line": older,
                           "older": fresh[:cut], "shown": fresh[cut:]})

        def summary():
            lines = list(parts)
            for group in groups:
                if group["shown"]:
                    lines += ["", f"**{group['header']}:**"]
                    if group["older"]:
                        count = len(group["older"])
                        lines.append("- " + group["older_line"][0 if count == 1 else 1].format(count=count))
                    lines += [f"- {_shorten(text, MAX_SYNC_ITEM_CHARS)}" for _, text in group["shown"]]
            return "\n".join(lines).strip()

        # Over the budget of one entry: the oldest shown item of the longer list (done items first on a
        # tie) moves to the counted older ones, until the entry fits. Every list keeps its newest item.
        while len(summary()) > MAX_SYNC_TEXT:
            longer = [group for group in groups if len(group["shown"]) > 1]
            if not longer:
                break
            group = max(longer, key=lambda g: (len(g["shown"]), g["prefix"] == "x:"))
            group["older"].append(group["shown"].pop(0))
        by = {group["prefix"]: group for group in groups}
        new_keys = [key for group in groups for key, _ in group["older"] + group["shown"]]
        result = {"synced": False, "run_id": run_id, "vault": root, "reason": reason,
                  "decisions": len(by["d:"]["shown"]), "done": len(by["x:"]["shown"]),
                  "decisions_older": len(by["d:"]["older"]), "done_older": len(by["x:"]["older"]),
                  "secrets_skipped": skipped, "repaired": len(interrupted)}
        if not new_keys:
            remember = known | ({brief_key} if brief_line else set())
            if remember != stored:  # only the brief is new, or the diary knows more than the state
                seen["items"] = sorted(remember)
                _write(state_path, json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            return result
        if derived:
            hubs = _hub_names(root, "projects")
            project, explicit = _derive_project(manifest, brief, heading, hubs)
            if project and not explicit:
                project = _match_project(root, project)
        keys = new_keys + ([brief_key] if brief_line else [])
        topic = runs.topic_of(bus_dir) or heading or run_id
        kind = {"handover": "handover", "archive": "milestone"}.get(reason, "note")
        entry = log_entry(root, f"{_clean_line(topic, 80)} · {words['sync_title'][reason]}", project=project,
                          summary=summary(), kind=kind, run=run_id, lang=lang,
                          marker=_sync_marker(run_id, keys), _root_locked=root)
        seen["items"] = sorted(known | set(keys))
        seen["last"] = runs.iso(time.time())
        _write(state_path, json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        result.update(synced=True, file=entry["file"], title=entry["title"], project=entry["project"])
        return result


def safety_net(bus_dir, reason, env=None):
    """Best-effort sync for handover and archiving: None without a configured, existing vault, otherwise
    the result of sync_run. Never raises: a problem is reported in one line on stderr and returned."""
    try:
        vault = config.memory_vault_path(env=env)
        if not vault or not os.path.isdir(vault) or not bus_dir:
            return None
        return sync_run(bus_dir, vault=vault, reason=reason, timeout=SAFETY_NET_LOCK_TIMEOUT_S, env=env)
    except Exception as exc:  # the safety net never stops a handover or an archive
        message = str(exc) if isinstance(exc, (VaultError, MemoryUsage)) else type(exc).__name__
        try:
            print(t("Note: the memory sync was skipped ({error}).", error=message), file=sys.stderr)
        except Exception:
            pass
        return {"synced": False, "error": message}


# ---------------------------------------------------------------------------
# Commands: recent, search, links, status
# ---------------------------------------------------------------------------

def recent(vault, days=None, limit=10, project=None):
    root = _root(vault)
    found = entries(root)
    if days is not None:
        first = (datetime.date.today() - datetime.timedelta(days=max(days, 1) - 1)).isoformat()
        found = [entry for entry in found if entry["date"] >= first]
    if project:
        wanted = link_target(project.strip().strip("[]")).casefold()
        found = [entry for entry in found if entry["project"].casefold() == wanted
                 or wanted in (link.casefold() for link in entry["links"])]
    return {"vault": root, "entries": found[:max(limit, 0)]}


def _snippet(text, terms):
    for line in text.splitlines():
        folded = line.casefold()
        if line.strip() and not line.startswith(("---", "<!--")) and any(term in folded for term in terms):
            return _clean_line(line, 160)
    return ""


def search(vault, query, depth=1, limit=20):
    """Notes that contain every word of the query (in text, name or tags), plus the notes linked to
    them within `depth` hops, with the reason of each connection."""
    root = _root(vault)
    terms = [term.casefold() for term in str(query or "").split() if term.strip()]
    if not terms:
        raise MemoryUsage(t("search expects a query."))
    all_notes = notes(root)
    graph = Graph(all_notes)
    hits = []
    for note in all_notes:
        haystack = " ".join((note["name"], note["text"], " ".join("#" + tag for tag in note["tags"]))).casefold()
        if all(term.lstrip("#") in note["tags"] or term in haystack for term in terms):
            score = sum(haystack.count(term) for term in terms) + 10 * sum(term in note["name"].casefold()
                                                                           for term in terms)
            hits.append((score, note))
    hits.sort(key=lambda pair: (-pair[0], -pair[1]["mtime"], pair[1]["rel"]))
    hits = [note for _, note in hits[:max(limit, 1)]]
    direct = [{"name": note["name"], "path": note["rel"], "snippet": _snippet(note["text"], terms)} for note in hits]

    known = {note["rel"] for note in hits}
    related, frontier = {}, hits
    for hop in range(1, max(0, min(int(depth), 3)) + 1):
        following = []
        for source in frontier:
            neighbours = [(graph.resolve(target), "out") for target in source["links"]]
            neighbours += [(other, "in") for other in graph.linking_to(source)]
            for other, direction in neighbours:
                if other is None or other["rel"] in known or other["rel"] == source["rel"]:
                    continue
                item = related.get(other["rel"])
                if item is None:
                    item = related[other["rel"]] = {"name": other["name"], "path": other["rel"], "hop": hop, "via": []}
                    following.append(other)
                if hop == item["hop"]:
                    via = {"from": source["name"], "direction": direction}
                    if via not in item["via"]:
                        item["via"].append(via)
        known |= {note["rel"] for note in following}
        frontier = following
    ordered = sorted(related.values(), key=lambda item: (item["hop"], -len(item["via"]), item["path"]))
    return {"vault": root, "query": query, "depth": depth, "hits": direct, "related": ordered[:max(limit, 1) * 3]}


def links(vault, name):
    """Outgoing [[wikilinks]] of a note and the notes that link to it."""
    root = _root(vault)
    target = link_path(name.strip().strip("[]")) or name.strip()
    graph = Graph(notes(root))
    note = graph.resolve(target)
    outgoing = []
    if note is not None:
        for link in note["links"]:
            found = graph.resolve(link)
            outgoing.append({"name": link, "path": found["rel"] if found else None, "exists": found is not None})
    incoming = [{"name": other["name"], "path": other["rel"]} for other in graph.linking_to(note, target)
                if other is not note]
    return {"vault": root, "name": note["name"] if note else link_target(target), "path": note["rel"] if note else None,
            "exists": note is not None, "outgoing": outgoing, "backlinks": incoming}


def status(vault):
    root = _root(vault)
    all_notes = notes(root)
    daily = [note for note in all_notes if DATE.match(note["name"])
             and os.path.dirname(note["rel"]) in FOLDERS["daily"].values()]
    newest = max(all_notes, key=lambda note: note["mtime"], default=None)
    lang = _language()
    return {"vault": root, "exists": True, "notes": len(all_notes), "days": len(daily),
            "projects": len(_hub_names(root, "projects")), "topics": len(_hub_names(root, "topics")),
            "concepts": len(_hub_names(root, "concepts")),
            "entries": len(entries(root)), "links": sum(len(WIKILINK.findall(note["text"])) for note in all_notes),
            "folders": {key: _folder(root, key, lang) for key in FOLDERS},
            "last_update": runs.iso(newest["mtime"]) if newest else None,
            "last_file": newest["rel"] if newest else None,
            "git": os.path.isdir(os.path.join(root, ".git"))}


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def help_text(command=""):
    if command == "init":
        return t("""Usage: ah01 --memory init [PATH] [--git] [--set-config] [--json]

Creates the vault: Daily/ (German: Tagebuch/), Projects/, Topics/, Concepts/ (German: Konzepte/),
_Start.md and a minimal .obsidian/app.json. Existing files are never replaced. PATH defaults to
the configured vault.
  --git          also write .gitignore and run git init
  --set-config   store PATH as memory_vault in config.toml
""")
    if command == "log":
        return t("""Usage: ah01 --memory log --title TEXT [--project NAME] [--summary TEXT] [--decision TEXT]
                        [--links A,B,YYYY-MM-DD] [--topics T1,T2] [--tags t1,t2]
                        [--kind milestone|decision|finding|blocker|handover|note|concept]
                        [--run ID] [--date YYYY-MM-DD] [--time HH:MM] [--json]

Appends a short entry to the daily file and links it both ways: the project and every topic get a
hub note (created if missing) with a back link and their related hubs. [[Links]] in --summary and
--decision count as well. --links, --topics and --tags may repeat or hold a comma separated list.
--run defaults to the run of $BUS_DIR. Entries that look like secrets are refused. An idea or design
worked out in full is no diary entry: save it with ah01 --memory concept.
""")
    if command == "concept":
        return t("""Usage: ah01 --memory concept --title TEXT (--body TEXT | --file PATH | --stdin) [--name NAME]
                           [--project NAME] [--topics T1,T2] [--links A,B] [--tags t1,t2]
                           [--status parked|draft|active] [--append | --overwrite] [--run ID]
                           [--date YYYY-MM-DD] [--time HH:MM] [--json]

Saves a worked out idea, concept or parked design in full as Concepts/NAME.md (German: Konzepte/), for
everything that is too long for a diary entry or a board line. The text is never shortened: more than
100000 characters is an error. Exactly one of --body, --file (UTF-8) or --stdin gives the text. The note
gets front matter (status draft unless set) and ends with links to the project, topics and notes.
The diary gets a short entry with a link and a one line excerpt, the project and topic hubs and the
start page list the concept. NAME defaults to the title. A concept that exists is never replaced
silently: --append adds a dated section "Update DATE TIME", --overwrite writes the whole note anew
(created stays); both create the note if it is missing. Secrets are refused without showing them.
""")
    if command == "recent":
        return t("""Usage: ah01 --memory recent [--days N] [--limit N] [--project NAME] [--json]

The newest entries, newest first (default 10).
""")
    if command == "search":
        return t("""Usage: ah01 --memory search QUERY... [--depth N] [--limit N] [--json]

Full text and tag search over every note, plus the notes connected to each hit by a [[wikilink]] or a
back link (--depth 1 by default, 0 turns it off), with the reason of every connection.
""")
    if command == "links":
        return t("""Usage: ah01 --memory links NAME [--json]

The outgoing [[wikilinks]] of a note and every note that links to it.
""")
    if command == "status":
        return t("""Usage: ah01 --memory status [--json]

Vault path, number of days, projects, topics, concepts and links, and the last change.
""")
    if command == "sync":
        return t("""Usage: ah01 --memory sync [--bus PATH] [--reason handover|archive|manual] [--project NAME] [--json]

Copies new decisions (decisions.md) and done board items (board.md) of a run into the diary as one
entry with project and date links. Repeating it writes nothing new: {"synced": false}. Handover and
archiving do this on their own when a vault is configured.
""")
    return t("""Usage: ah01 --memory init [PATH] [--git] [--set-config] [--json]
       ah01 --memory log --title TEXT [--project NAME] [--summary TEXT] [--decision TEXT] [--links ...]
                         [--topics ...] [--tags ...] [--kind KIND] [--run ID] [--date D] [--time T] [--json]
       ah01 --memory concept --title TEXT (--body TEXT | --file PATH | --stdin) [--name NAME] [--project NAME]
                             [--topics ...] [--links ...] [--tags ...] [--status S] [--append | --overwrite] [--json]
       ah01 --memory recent [--days N] [--limit N] [--project NAME] [--json]
       ah01 --memory search QUERY... [--depth N] [--limit N] [--json]
       ah01 --memory links NAME [--json]
       ah01 --memory status [--json]
       ah01 --memory sync [--bus PATH] [--reason handover|archive|manual] [--json]
       ah01 --memory COMMAND --help

A shared memory for all agents and for you: an Obsidian compatible folder of Markdown notes, linked
with [[wikilinks]]. No database, no Rex needed. Every command takes --vault PATH; otherwise
$AH01_MEMORY_VAULT, otherwise memory_vault in config.toml (set it with ah01 --init --memory-vault PATH).

Log real milestones, decisions and pitfalls right away, short and with [[links]]; no noise, never
secrets. Save worked out ideas and parked concepts in full with concept, never as a one liner. Look
things up before new work with recent and search.
""")


def _parse(argv, command, flags=(), valued=(), repeated=(), positional=0):
    opts, rest, i = {name: [] for name in repeated}, [], 0
    while i < len(argv):
        arg = argv[i]
        name, sep, inline = arg.partition("=")
        if arg in ("-h", "--help"):
            raise MemoryHelp(command)
        if arg in flags:
            opts[arg], i = True, i + 1
        elif name in valued or name in repeated or name == "--vault":
            if sep:
                value, i = inline, i + 1
            elif i + 1 < len(argv):
                value, i = argv[i + 1], i + 2
            else:
                raise MemoryUsage(t("Option {name} expects a value.", name=name))
            if name in repeated:
                opts[name].append(value)
            else:
                opts[name] = value
        elif arg.startswith("-") and arg != "-":
            raise MemoryUsage(t("Unknown option {option}. Help: ah01 --memory {command} --help", option=arg,
                                command=command))
        else:
            rest.append(arg)
            i += 1
    if positional is not None and len(rest) > positional:
        raise MemoryUsage(t("Too many arguments: {args}. Help: ah01 --memory {command} --help",
                            args=" ".join(rest), command=command))
    return opts, rest


def _number(opts, name, default, low=0):
    value = opts.get(name)
    if value is None:
        return default
    try:
        number = int(value)
    except ValueError:
        raise MemoryUsage(t("{name} expects a whole number, not {value!r}.", name=name, value=value))
    if number < low:
        raise MemoryUsage(t("{name} expects a whole number of at least {low}.", name=name, low=low))
    return number


def _print_json(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _cmd_init(argv):
    opts, rest = _parse(argv, "init", flags=("--git", "--set-config", "--json"), positional=1)
    path = rest[0] if rest else (opts.get("--vault") or vault_path())
    result = init_vault(path, git=bool(opts.get("--git")))
    if opts.get("--set-config"):
        try:
            written = config.init(memory_vault=result["vault"])
        except (OSError, ValueError) as exc:
            raise VaultError(t("The config file was not written: {error}", error=exc))
        result["config"] = written["path"]
    if opts.get("--json"):
        _print_json(dict(result, ok=True))
        return 0
    print(t("Vault ready: {path}", path=result["vault"]))
    for name in result["created"]:
        print(t("  created {name}", name=name))
    if not result["created"]:
        print(t("  nothing new, existing files left as they are"))
    if result["git"]:
        print(t("  git: {state}", state=result["git"]))
    if result.get("config"):
        print(t("memory_vault saved in {path}", path=result["config"]))
    elif not config.memory_vault_path():
        print(t("Activate it with: ah01 --init --memory-vault {path}", path=result["vault"]))
    return 0


def _cmd_log(argv):
    opts, _ = _parse(argv, "log", flags=("--json",),
                     valued=("--title", "--project", "--summary", "--decision", "--kind", "--run", "--date", "--time"),
                     repeated=("--links", "--link", "--topics", "--topic", "--tags", "--tag"), positional=0)
    if not opts.get("--title"):
        raise MemoryUsage(t("--title is required and must not be empty."))
    run = opts.get("--run")
    if run is None and os.environ.get("BUS_DIR"):
        manifest = runs.read_manifest(os.environ["BUS_DIR"]) or {}
        run = str(manifest.get("run_id") or os.path.basename(os.environ["BUS_DIR"].rstrip(os.sep)))
    result = log_entry(vault_path(opts.get("--vault")), opts["--title"], project=opts.get("--project"),
                       summary=opts.get("--summary") or "", decision=opts.get("--decision") or "",
                       links=split_list(opts["--links"] + opts["--link"]),
                       topics=split_list(opts["--topics"] + opts["--topic"]),
                       tags=split_list(opts["--tags"] + opts["--tag"]),
                       kind=(opts.get("--kind") or "note").strip().lower(), run=run or "",
                       date=opts.get("--date"), clock=opts.get("--time"))
    if opts.get("--json"):
        _print_json(dict(result, ok=True))
        return 0
    print(t("✓ Logged in {file}: {title}", file=result["file"], title=result["title"]))
    if result["hubs"]:
        print(t("  linked with {hubs}", hubs=", ".join(result["hubs"])))
    return 0


def _concept_source(opts):
    """The text of a concept from exactly one of --body, --file and --stdin."""
    given = [name for name in ("--body", "--file", "--stdin") if opts.get(name) is not None and opts.get(name) is not False]
    if len(given) != 1:
        raise MemoryUsage(t("concept expects exactly one of --body, --file or --stdin."))
    if given[0] == "--body":
        return opts["--body"]
    if given[0] == "--stdin":
        return read_concept_stdin()
    return read_concept_file(opts["--file"])


def _cmd_concept(argv):
    opts, _ = _parse(argv, "concept", flags=("--json", "--stdin", "--append", "--overwrite"),
                     valued=("--title", "--name", "--project", "--status", "--body", "--file", "--run", "--date",
                             "--time"),
                     repeated=("--links", "--link", "--topics", "--topic", "--tags", "--tag"), positional=0)
    if not opts.get("--title"):
        raise MemoryUsage(t("--title is required and must not be empty."))
    if opts.get("--append") and opts.get("--overwrite"):
        raise MemoryUsage(t("--append and --overwrite exclude each other."))
    body = _concept_source(opts)
    run = opts.get("--run")
    if run is None and os.environ.get("BUS_DIR"):
        manifest = runs.read_manifest(os.environ["BUS_DIR"]) or {}
        run = str(manifest.get("run_id") or os.path.basename(os.environ["BUS_DIR"].rstrip(os.sep)))
    result = save_concept(vault_path(opts.get("--vault")), opts["--title"], body, name=opts.get("--name") or "",
                          project=opts.get("--project"), links=split_list(opts["--links"] + opts["--link"]),
                          topics=split_list(opts["--topics"] + opts["--topic"]),
                          tags=split_list(opts["--tags"] + opts["--tag"]), status=opts.get("--status") or "",
                          append=bool(opts.get("--append")), overwrite=bool(opts.get("--overwrite")), run=run or "",
                          date=opts.get("--date"), clock=opts.get("--time"))
    if opts.get("--json"):
        _print_json(dict(result, ok=True))
        return 0
    if result["mode"] == "appended":
        print(t("✓ Concept extended in {file}: {title}", file=result["file"], title=result["title"]))
    elif result["mode"] == "overwritten":
        print(t("✓ Concept rewritten in {file}: {title}", file=result["file"], title=result["title"]))
    else:
        print(t("✓ Concept saved in {file}: {title}", file=result["file"], title=result["title"]))
    print(t("  link {link}", link=result["link"]))
    if result["hubs"]:
        print(t("  linked with {hubs}", hubs=", ".join(result["hubs"])))
    print(t("  diary entry in {file}", file=result["diary"]))
    return 0


def _cmd_recent(argv):
    opts, _ = _parse(argv, "recent", flags=("--json",), valued=("--days", "--limit", "--project"), positional=0)
    days = _number(opts, "--days", None, 1)
    result = recent(vault_path(opts.get("--vault")), days=days, limit=_number(opts, "--limit", 10, 1),
                    project=opts.get("--project"))
    if opts.get("--json"):
        _print_json(result)
        return 0
    if not result["entries"]:
        print(t("No entries yet."))
    for entry in result["entries"]:
        label = KIND_LABELS[entry["kind"]][1 if _language() == "de" else 0]
        project = f" [[{entry['project']}]]" if entry["project"] else ""
        print(f"{entry['date']} {entry['time']}  {label}: {entry['title']}{project}")
    return 0


def _cmd_search(argv):
    opts, rest = _parse(argv, "search", flags=("--json",), valued=("--depth", "--limit"), positional=None)
    result = search(vault_path(opts.get("--vault")), " ".join(rest), depth=_number(opts, "--depth", 1, 0),
                    limit=_number(opts, "--limit", 20, 1))
    if opts.get("--json"):
        _print_json(result)
        return 0
    print(t("Hits for {query!r}: {count}", query=result["query"], count=len(result["hits"])))
    for hit in result["hits"]:
        print(f"  [[{hit['name']}]]  {hit['path']}")
        if hit["snippet"]:
            print(f"      {hit['snippet']}")
    if result["related"]:
        print(t("Connected by links:"))
        for item in result["related"]:
            reasons = "; ".join(t("links to {name}", name=via["from"]) if via["direction"] == "in"
                                else t("linked from {name}", name=via["from"]) for via in item["via"])
            print(f"  [[{item['name']}]]  {item['path']}  ({reasons})")
    return 0 if result["hits"] else 1


def _cmd_links(argv):
    opts, rest = _parse(argv, "links", flags=("--json",), positional=None)
    if not rest:
        raise MemoryUsage(t("links expects the name of a note."))
    result = links(vault_path(opts.get("--vault")), " ".join(rest))
    if opts.get("--json"):
        _print_json(result)
        return 0 if result["exists"] or result["backlinks"] else 1
    if result["exists"]:
        print(f"[[{result['name']}]]  {result['path']}")
    else:
        print(t("No note named {name!r} (yet).", name=result["name"]))
    print(t("Outgoing ({count}):", count=len(result["outgoing"])))
    for link in result["outgoing"]:
        print(f"  → [[{link['name']}]]" + (f"  {link['path']}" if link["path"] else t("  (no note yet)")))
    print(t("Backlinks ({count}):", count=len(result["backlinks"])))
    for link in result["backlinks"]:
        print(f"  ← [[{link['name']}]]  {link['path']}")
    return 0 if result["exists"] or result["backlinks"] else 1


def _cmd_status(argv):
    opts, _ = _parse(argv, "status", flags=("--json",), positional=0)
    vault = vault_path(opts.get("--vault"))
    if not vault or not os.path.isdir(vault):
        result = {"vault": vault or None, "exists": False}
        if opts.get("--json"):
            _print_json(result)
        else:
            print(t("No memory vault is configured. Create one with: ah01 --memory init PATH --set-config")
                  if not vault else t("The memory vault {path} does not exist. Create it with: ah01 --memory init {path}",
                                      path=vault))
        return 1
    result = status(vault)
    if opts.get("--json"):
        _print_json(result)
        return 0
    print(t("Vault: {path}", path=result["vault"]))
    print(t("  days {days} · projects {projects} · topics {topics} · concepts {concepts} · notes {notes} · "
            "entries {entries} · links {links}",
            **{key: result[key] for key in ("days", "projects", "topics", "concepts", "notes", "entries", "links")}))
    if result["last_update"]:
        print(t("  last change {when} ({file})", when=result["last_update"], file=result["last_file"]))
    return 0


def _cmd_sync(argv):
    opts, _ = _parse(argv, "sync", flags=("--json",), valued=("--bus", "--reason", "--project"), positional=0)
    bus = opts.get("--bus") or os.environ.get("BUS_DIR") or ""
    result = sync_run(bus, vault=opts.get("--vault"), reason=(opts.get("--reason") or "manual").strip().lower(),
                      project=opts.get("--project"))
    if opts.get("--json"):
        _print_json(result)
        return 0
    if result["synced"]:
        print(t("✓ Synced into {file}: {decisions} decision(s), {done} done item(s).", file=result["file"],
                decisions=result["decisions"], done=result["done"]))
    else:
        print(t("Nothing new to sync."))
    if result["secrets_skipped"]:
        print(t("Skipped {count} item(s) that look like secrets.", count=result["secrets_skipped"]), file=sys.stderr)
    return 0


COMMANDS = {"init": _cmd_init, "log": _cmd_log, "concept": _cmd_concept, "recent": _cmd_recent, "search": _cmd_search, "links": _cmd_links,
            "status": _cmd_status, "sync": _cmd_sync}


def main(argv=None):
    """`ah01 --memory ...`: argv is everything after --memory."""
    args = list(argv or [])
    first, rest = (args[0] if args else ""), args[1:]
    try:
        if first in ("", "-h", "--help", "help"):
            if first == "help" and rest and rest[0] in COMMANDS:
                print(help_text(rest[0]), end="")
            else:
                print(help_text(), end="")
            return 0
        command = COMMANDS.get(first)
        if command is None:
            raise MemoryUsage(t("Unknown memory command {command!r}. Help: ah01 --memory --help", command=first))
        return command(rest)
    except MemoryHelp as exc:
        print(help_text(exc.command), end="")
        return 0
    except MemoryUsage as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except VaultError as exc:
        print(t("Error: {message}", message=exc), file=sys.stderr)
        return 1
    except OSError as exc:
        print(t("Error: {message}", message=exc.strerror or exc), file=sys.stderr)
        return 1
