"""Append-only per-run journal. All projections use one locked, bounded snapshot."""
import contextlib
from datetime import datetime, timezone
import fcntl
import json
import os
import stat

from . import protocol
from .memory_model import find_secret

_TYPES = {"spawn", "task", "ack", "prompt", "ask", "answer", "report", "verdict",
          "correction", "decision", "close", "handover"}
_PREFIX = {"ask": "Q", "correction": "C", "verdict": "V"}
_MAX_BYTES = 16 * 1024 * 1024
_MAX_LINE = 1024 * 1024


def events_path(bus_dir):
    return os.path.join(bus_dir, protocol.EVENTS_FILE)


@contextlib.contextmanager
def _journal(bus_dir, *, writing=False):
    flags = os.O_NOFOLLOW | os.O_NONBLOCK | (os.O_RDWR | os.O_APPEND if writing else os.O_RDONLY)
    directory = os.open(bus_dir, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        try:
            fd = os.open(protocol.EVENTS_FILE, flags, dir_fd=directory)
        except FileNotFoundError:
            if not writing:
                raise
            # Race only for exclusive creation. A competing creator may already have won.
            try:
                fd = os.open(protocol.EVENTS_FILE, flags | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
            except FileExistsError:
                fd = os.open(protocol.EVENTS_FILE, flags, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "a+b" if writing else "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise ValueError("Expected a private regular event journal.")
        fcntl.flock(fd, fcntl.LOCK_EX if writing else fcntl.LOCK_SH)
        if writing:
            os.fchmod(fd, 0o600)
        stream.seek(0)
        yield stream


def _read(stream):
    """A torn line is never rewritten. The next writer separates it with a newline."""
    records = []
    size = 0
    separator = b""
    while line := stream.readline(_MAX_LINE + 1):
        size += len(line)
        if size > _MAX_BYTES or len(line) > _MAX_LINE:
            raise ValueError("Event journal exceeds the size limit.")
        separator = b"" if line.endswith(b"\n") else b"\n"
        try:
            event = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            # Also skip fragments left before a subsequent successful append.
            continue
        if (not isinstance(event, dict) or type(event.get("seq")) is not int
                or event["seq"] <= (records[-1]["seq"] if records else 0)
                or not all(isinstance(event.get(k), str) for k in ("ts", "type", "actor", "target", "task", "id"))
                or not isinstance(event.get("data"), dict)):
            raise ValueError("Invalid event record or sequence.")
        records.append(event)
    return records, size, separator


def _next_id(records, prefix):
    highest = 0
    for event in records:
        key = event["id"]
        if key.startswith(prefix) and key[1:].isdecimal() and len(key) <= 19:
            highest = max(highest, int(key[1:]))
    return prefix + str(highest + 1)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def append_event(bus_dir, event_type, *, actor="", target="", task="", event_id="", data=None,
                 check_secrets=True):
    """Allocate both sequence and ID under the append lock. Never echo a rejected payload."""
    if event_type not in _TYPES or not all(isinstance(s, str) for s in (actor, target, task, event_id)):
        raise ValueError("Invalid event type or fields.")
    if task:
        protocol.parse_task_ref(task)
    if data is not None and not isinstance(data, dict):
        raise ValueError("Expected an object for event data.")
    event = dict(type=event_type, actor=actor, target=target, task=task, id=event_id, data=data or {})
    payload = json.dumps(event, ensure_ascii=False, allow_nan=False)
    if len(payload.encode()) > _MAX_LINE:
        raise ValueError("Event too large.")
    event = json.loads(payload)  # Check and write the same snapshot, including nested user data.
    if check_secrets and (find_secret(payload) or any(find_secret(s) for s in _strings(event))):
        raise ValueError("Possible secret detected in event.")
    with _journal(bus_dir, writing=True) as stream:
        records, size, separator = _read(stream)
        if event_type in _PREFIX:
            if not event_id:
                event["id"] = _next_id(records, _PREFIX[event_type])
            elif any(e["type"] == event_type and e["id"] == event_id for e in records):
                raise ValueError("Duplicate event ID.")
        event["seq"] = records[-1]["seq"] + 1 if records else 1
        event["ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        line = json.dumps(event, ensure_ascii=False, allow_nan=False).encode() + b"\n"
        if len(line) > _MAX_LINE or size + len(separator) + len(line) > _MAX_BYTES:
            raise ValueError("Event journal exceeds the size limit.")
        stream.write(separator + line)
        stream.flush()
        os.fsync(stream.fileno())
    return event


def read_events(bus_dir, *, since_seq=0, types=None, limit=None):
    """Return matching records after since_seq in sequence order, oldest first."""
    try:
        with _journal(bus_dir) as stream:
            records, _, _ = _read(stream)
    except FileNotFoundError:
        return []
    if types is not None:
        types = {types} if isinstance(types, str) else set(types)
    selected = [e for e in records if e["seq"] > since_seq and (types is None or e["type"] in types)]
    return selected if limit is None else selected[:max(0, limit)]


def last_seq(bus_dir):
    records = read_events(bus_dir)
    return records[-1]["seq"] if records else 0


def _open_questions(records):
    answered = {e["id"] for e in records if e["type"] == "answer"}
    return [e for e in records if e["type"] == "ask" and e["id"] not in answered]


def open_questions(bus_dir):
    return _open_questions(read_events(bus_dir))


def find_answer(bus_dir, question_id):
    return next((e for e in reversed(read_events(bus_dir, types="answer")) if e["id"] == question_id), None)


def _pending_acks(records):
    # Walk backwards: an old ack cannot acknowledge a later dispatch, even on a retry.
    acknowledged = set()
    pending = []
    for event in reversed(records):
        kind, worker = event["type"], event["target"]
        if kind == "ack":
            worker = event["actor"] or worker
            if event["id"]:
                acknowledged.add((worker, "correction", event["id"]))
            elif event["task"]:
                acknowledged.add((worker, "task", event["task"]))
        elif worker and kind in ("task", "correction"):
            ref = event["task"] if kind == "task" else event["id"]
            if (worker, kind, ref) not in acknowledged:
                pending.append(event)
    return pending[::-1]


def pending_acks(bus_dir):
    return _pending_acks(read_events(bus_dir))


def _binding(event):
    data = event["data"]
    task = event["task"]
    rev = protocol.parse_task_ref(task)[1] if task else None
    return dict(task=task, task_file=data.get("task_file", ""), rev=rev if rev is not None else data.get("rev"),
                attempt=data.get("attempt", 1), profile=data.get("profile", ""), ts=event["ts"])


def latest_binding(bus_dir, worker_name):
    return next((_binding(e) for e in reversed(read_events(bus_dir, types="task"))
                 if e["target"] == worker_name), None)


def review_round(bus_dir, builder_name, task_base=""):
    base = task_base.partition("@")[0]
    return sum(1 for e in read_events(bus_dir, types="verdict")
               if e["target"] == builder_name and e["data"].get("status") == "revision"
               and (not base or e["task"].partition("@")[0] == base))


def handover_snapshot(bus_dir, *, workers=None):
    """Use a single sequence boundary for all fields. A close retires the active binding."""
    records = read_events(bus_dir)
    bindings = {}
    for e in records:
        worker = e["target"]
        if e["type"] == "task" and worker and (workers is None or worker in workers):
            bindings[worker] = _binding(e)
        elif e["type"] == "close":
            bindings.pop(worker, None)
    return dict(last_seq=records[-1]["seq"] if records else 0,
                open_questions=_open_questions(records), pending_acks=_pending_acks(records),
                active_bindings=bindings, recent_reports=[e for e in records if e["type"] == "report"][-10:],
                recent_corrections=[e for e in records if e["type"] == "correction"][-10:])
