"""Local HTTP interface for the active conductors in a running Rex server."""
import hashlib
import json
import os
import re
import signal
import socket
import stat
import sys
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__, core, runs
from .host_rex import RexHost
from .i18n import t

TRANSCRIPT_BYTES = 8 * 1024 * 1024
BODY_BYTES = 65536
ASSETS = Path(__file__).with_name("web_assets")
LOOPBACK = ("127.0.0.1", "::1", "localhost")
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
        ".webmanifest": "application/manifest+json; charset=utf-8", ".json": "application/json; charset=utf-8"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
INTERNAL = re.compile(r"<(ADDITIONAL_METADATA|SYSTEM_MESSAGE|USER_SETTINGS_CHANGE|system-reminder|"
                      r"environment_context|permissions instructions|subagent_notification)\b[^>]*>.*?(?:</\1>|$)",
                      re.I | re.S)
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")


def regular_bytes(path, limit, tail=False):
    """Bound both the read and the file type, including special files swapped in during open."""
    try:
        with open(path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                return None
            start = max(0, info.st_size - limit)
            if start:
                if not tail:
                    return None
                stream.seek(start - 1)
                stream.readline(limit + 1)  # start at a complete JSONL record
            offset = stream.tell()
            return offset, stream.read(max(0, info.st_size - offset))
    except (OSError, ValueError):
        return None


def read_object(path):
    data = regular_bytes(path, runs.MAX_MANIFEST_BYTES)
    if data:
        try:
            obj = json.loads(data[1])
            if isinstance(obj, dict):
                return obj
        except (ValueError, RecursionError):
            pass
    return None


def timestamp(value):
    try:
        seconds = runs.epoch(value)
        if seconds is not None:
            return runs.iso(seconds / 1000 if seconds > 10**11 else seconds)
    except (OverflowError, ValueError, OSError):
        pass
    return ""


def text_parts(content, kinds):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p["text"] for p in content if isinstance(p, dict) and
                         p.get("type") in kinds and isinstance(p.get("text"), str))
    return ""


def visible_message(row, agent):
    kind = row.get("type")
    model = row.get("model")
    role, body = "", ""
    if agent == "agy":
        if kind == "USER_INPUT":
            role = "user"
        elif kind == "PLANNER_RESPONSE" and not row.get("tool_calls"):
            role = "assistant"
        body = text_parts(row.get("content"), ("text",))
        if role == "user" and "<USER_REQUEST>" in body:
            body = "\n".join(re.findall(r"<USER_REQUEST>(.*?)</USER_REQUEST>", body, re.S))
    elif agent == "claude":
        msg = row.get("message")
        if isinstance(msg, dict) and msg.get("role") == kind and not (
                row.get("isMeta") or row.get("isCompactSummary") or row.get("isSidechain")):
            role, model = kind, msg.get("model")
            body = text_parts(msg.get("content"), ("text",))
    elif agent == "codex":
        payload = row.get("payload")
        if isinstance(payload, dict):
            model = payload.get("model") or model
            if kind == "event_msg" and payload.get("type") == "user_message":
                role, body = "user", text_parts(payload.get("message"), ("text",))
            elif (kind == "response_item" and payload.get("type") == "message"
                  and payload.get("role") == "assistant" and payload.get("recipient") in (None, "all")
                  and payload.get("channel") in (None, "commentary", "final")
                  and payload.get("phase") in (None, "commentary", *core.CODEX_FINAL_PHASES)):
                role, body = "assistant", text_parts(payload.get("content"), ("output_text", "text"))
    model = model if isinstance(model, str) else ""
    if role not in ("assistant", "user"):
        return None, model
    if role == "user":
        body = INTERNAL.sub("", body).strip()
        if body.startswith(("# AGENTS.md instructions", "<INSTRUCTIONS>", "<turn_aborted>",
                            "<collaboration_mode>", "<user_shell_command>", "[AH01 |",
                            "[SYSTEM WARNING:", "[SYSTEM-WARNUNG:", "[SYSTEM INSTRUCTION",
                            "[SYSTEM-ANWEISUNG", "[Request interrupted by user")):
            return None, model
    body = body.strip()
    if not body:
        return None, model
    stamp = row.get("timestamp") or row.get("created_at") or row.get("createdAt")
    return dict(role=role, text=body, model=model, timestamp=timestamp(stamp)), model


def transcript(entry, agent, limit):
    """Return visible messages (None for an unreadable transcript) and the last reported model."""
    for key in ("transcript_path", "rollout_path"):
        name = entry.get(key)
        if not isinstance(name, str) or not os.path.isabs(name):
            continue
        path = Path(name)
        files = [path]
        if agent == "agy" and path.name == "transcript.jsonl":
            files.insert(0, path.with_name("transcript_full.jsonl"))
        for file in files:
            data = regular_bytes(file, TRANSCRIPT_BYTES, tail=True)
            if data is None:
                continue
            start, raw = data
            end = start + len(raw)
            messages, model = [], ""
            for line in reversed(raw.splitlines(keepends=True)):
                end -= len(line)
                try:
                    row = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict):
                    continue
                msg, reported = visible_message(row, agent)
                model = model or reported
                if msg and len(messages) < limit:
                    msg["id"] = hashlib.sha256(f"{end}:".encode() + line.rstrip(b"\r\n")).hexdigest()[:24]
                    messages.append(msg)
                if len(messages) == limit and (model or agent != "codex"):
                    break
            return messages[::-1], model
    return None, ""


def state_roots(extra):
    paths = (runs.state_dir(), *extra, *os.getenv("AH01_WEB_EXTRA_STATE_DIRS", "").split(os.pathsep))
    return list(dict.fromkeys(Path(p).expanduser().resolve() for p in paths if p))


def bindings(roots):
    result = {}
    for root in roots:
        for path in sorted((root / "bindings").glob("*.json")):
            obj = read_object(path) or {}
            wid = obj.get("window_id") or obj.get("tab_id")
            bus = obj.get("bus_dir")
            if isinstance(wid, str) and wid.startswith("window:") and isinstance(bus, str) and os.path.isabs(bus):
                result.setdefault(wid, []).append((Path(bus), obj))
    return result


def runtime_dir(bus):
    current = bus / runs.RUNTIME
    if current.is_dir():
        return current
    try:
        matches = [p for p in bus.iterdir() if p.is_dir() and not p.is_symlink() and (p / runs.CTX_DIR).is_dir()]
    except OSError:
        return None
    if len(matches) > 1:
        return None
    return matches[0] if matches else current


@dataclass
class Target:
    bus: Path
    binding: dict
    manifest: dict
    block_id: str
    worker_count: int
    entry: dict
    ctx: dict
    title: str
    session_label: str


def candidate(bus, binding, session, window, live_ids):
    manifest = read_object(bus / runs.MANIFEST)
    if not manifest or manifest.get("status") == "archived" or manifest.get("archived_at"):
        return None
    sid, wid = session["session_id"], window["window_id"]
    if (any(v and v != sid for v in (binding.get("session_id"), manifest.get("session_id")))
            or any(v and v != wid for v in (manifest.get("window_id"), manifest.get("tab_id")))
            or binding.get("run_id") and manifest.get("run_id") and binding["run_id"] != manifest["run_id"]):
        return None
    bid = manifest.get("conductor_block_id", manifest.get("regie_pane_id"))
    if not isinstance(bid, str) or not bid.startswith("block:"):
        return None
    block = next((b for b in RexHost.blocks_of(window) if b.get("block_id") == bid), None)
    if not block:
        return None
    label = (block.get("label") or "").strip().lower()
    if label in core.VIEWER_LABELS or core.is_retired_conductor_label(label):
        return None
    runtime = runtime_dir(bus)
    if runtime is None:
        return None
    registry = runtime / "workers.json"
    workers = read_object(registry)
    if workers is None and os.path.lexists(registry):
        return None
    workers = workers or {}
    if bid in workers:
        return None
    key = runs.ctx_key("conductor", "", bid)
    for filename in (key, key.replace("_conductor-", "_dirigent-", 1)):
        entry = read_object(runtime / runs.CTX_DIR / (filename + ".json")) or {}
        if entry:
            break
    if (entry.get("block_id") or entry.get("pane_id") or bid) != bid:
        entry = {}
    ctx = dict(session_id=sid, window_id=wid, block_id=bid, bus_dir=str(bus))
    title = window.get("label") or runs.topic_of(bus) or manifest.get("project") or wid
    return Target(bus, binding, manifest, bid, len(live_ids.intersection(workers)), entry, ctx,
                  title, session.get("label") or sid)


def targets(host, roots, only=None):
    known = bindings(roots)
    listing = host.rex_json(["ls"])
    if not isinstance(listing, dict) or not isinstance(listing.get("sessions"), list):
        raise core.HostError(t("Invalid Rex session list."))
    for session in listing["sessions"]:
        sid = session.get("session_id") if isinstance(session, dict) else None
        if not sid:
            continue
        try:
            layout = host.rex_json(["session", "inspect", sid])
            if not isinstance(layout, dict) or not isinstance(layout.get("windows"), list):
                raise core.HostError(t("Invalid Rex session list."))
            windows = layout["windows"]
        except core.HostError:
            if only and any(b.get("session_id") == sid for _, b in known.get(only, [])):
                raise
            continue
        live_ids = {b.get("block_id") for w in windows for b in host.blocks_of(w)}
        for w in windows:
            wid = w["window_id"]
            if only is not None and only != wid:
                continue
            found = {}
            for bus, binding in known.get(wid, []):
                target = candidate(bus, binding, session, w, live_ids)
                if target:
                    found[bus] = target
            if len(found) == 1:
                yield next(iter(found.values()))


def live_state(host, target):
    data, errors = host.query(target.ctx, target.block_id)
    proc = data.get("process")
    foreground = (proc or {}).get("foreground") or {}
    agent = next((core.AGENT_MAP[name] for field in ("name", "invoked_path", "argv0")
                  if (name := os.path.basename(foreground.get(field) or "").lower()) in core.AGENT_MAP), None)
    records = (data.get("program_status") or {}).get("records") or []
    record = records[0] if records and isinstance(records[0], dict) else {}
    status = record.get("state")
    if errors or status not in ("idle", "done", "working", "blocked"):
        status = "unknown"
    return agent, proc is not None, status, record.get("updated_at")


def describe(host, target, limit):
    foreground, inspected, status, updated = live_state(host, target)
    if inspected and not foreground:
        return None
    entry, manifest = target.entry, target.manifest
    agent = foreground or entry.get("agent") or manifest.get("agent")
    if agent not in core.VALID_AGENTS:
        agent = "unknown"
    messages, reported = transcript(entry, agent, limit)
    model = entry.get("model") or manifest.get("model") or reported or ""
    last = messages[-1] if messages else {}
    preview = dict(role=last["role"], text=last["text"][:240], timestamp=last["timestamp"]) if last else None
    percent = entry.get("percent_used")
    if (type(percent) not in (float, int) or not 0 <= percent <= sys.float_info.max
            or entry.get("status") == "unknown"):
        percent = None
    stamps = [timestamp(v) for v in (last.get("timestamp"), updated, entry.get("measured_at"),
                                     manifest.get("updated_at"), manifest.get("created_at"), target.binding.get("updated_at"))]
    latest = max(filter(None, stamps), key=runs.epoch, default="")
    if not latest:
        latest = runs.iso((target.bus / runs.MANIFEST).stat().st_mtime)
    wid = target.ctx["window_id"]
    info = dict(id=wid, block_id=target.block_id, window_id=wid, session_id=target.ctx["session_id"],
                session_label=target.session_label, title=target.title, agent=agent, model=model,
                status=status, context_percent=float(percent) if percent is not None else None,
                worker_count=target.worker_count, last_message=preview, updated_at=latest)
    return info, messages, bool(foreground)


def same_origin(origin, hosts):
    try:
        parsed = urlsplit(origin)
        if parsed.scheme not in ("https", "http") or parsed.path or parsed.query or parsed.fragment:
            return False
        if parsed.username is not None or not parsed.hostname or re.search(r"[\s,\\]", origin):
            return False
        default = 443 if parsed.scheme == "https" else 80
        port = default if parsed.port is None else parsed.port
        for name in hosts:
            if not name or re.search(r"[\s,/@\\?#]", name):
                continue
            host = urlsplit("//" + name)
            if parsed.hostname == host.hostname and port == (default if host.port is None else host.port):
                return True
    except ValueError:
        pass
    return False


class Failure(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def missing():
    return Failure(404, t("Resource not found."))


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, format, *args):
        pass  # request paths and terminal data stay out of server logs

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP)
        if getattr(self, "path", "").startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def reply(self, status, data, mime="application/json; charset=utf-8", service_worker=False):
        if not isinstance(data, bytes):
            data = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        if service_worker:
            self.send_header("Service-Worker-Allowed", "/")
            self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def asset(self, name, service_worker=False):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or ".." in name or Path(name).suffix not in MIME:
            raise missing()
        data = regular_bytes(self.server.assets / name, 32 * 1024 * 1024)
        if data is None:
            raise missing()
        self.reply(200, data[1], MIME[Path(name).suffix], service_worker)

    def body_text(self):
        if self.headers.get_all("X-Requested-With") != ["ah01-web"]:
            raise Failure(403, t("Request header rejected."))
        origins = self.headers.get_all("Origin") or []
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1:
            raise Failure(403, t("Request host rejected."))
        if self.client_address[0] in ("127.0.0.1", "::1"):
            forwarded = self.headers.get_all("X-Forwarded-Host")
            if forwarded and len(forwarded) == 1:
                hosts.append(forwarded[0])
        if origins and (len(origins) != 1 or not same_origin(origins[0], hosts)):
            raise Failure(403, t("Request origin rejected."))
        if self.headers.get_content_type() != "application/json":
            raise Failure(400, t("Expected a JSON object with non-empty text."))
        sizes = self.headers.get_all("Content-Length") or []
        if self.headers.get("Transfer-Encoding") or len(sizes) != 1 or not re.fullmatch(r"[0-9]+", sizes[0]):
            raise Failure(400, t("Invalid body length."))
        length = sizes[0].lstrip("0") or "0"
        if len(length) > len(str(BODY_BYTES)) or int(length) > BODY_BYTES:
            raise Failure(413, t("Request body too large."))
        try:
            raw = self.rfile.read(int(length))
            body = json.loads(raw.decode("utf-8")) if len(raw) == int(length) else None
            value = body.get("text") if isinstance(body, dict) else None
            if isinstance(value, str) and value.strip() and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", value):
                value.encode("utf-8")
                return value
        except (ValueError, RecursionError):
            pass
        raise Failure(400, t("Expected a JSON object with non-empty text."))

    def route(self, post):
        path, _, query = self.path.partition("?")
        # A loopback listener also checks Host to keep DNS rebinding away from private transcripts.
        if self.server.loopback:
            hosts = self.headers.get_all("Host") or []
            try:
                hostname = urlsplit("//" + hosts[0]).hostname if len(hosts) == 1 else None
            except ValueError:
                hostname = None
            # A proxy can forward its public authority in X-Forwarded-Host while using
            # loopback as its upstream Host. Serve can also preserve its tailnet hostname.
            if hostname not in LOOPBACK and not (hostname and hostname.endswith(".ts.net")):
                raise Failure(403, t("Request host rejected."))
        if not post:
            if path in ("/", "/manifest.webmanifest", "/sw.js"):
                return self.asset("index.html" if path == "/" else path[1:], path == "/sw.js")
            if path.startswith("/assets/"):
                return self.asset(unquote(path[len("/assets/"):]))
            if path == "/api/health":
                return self.reply(200, {"ok": True, "version": __version__})
        host, roots = self.server.rex, self.server.roots
        if not post and path == "/api/conductors":
            items = []
            for target in targets(host, roots):
                result = describe(host, target, 1)
                if result:
                    items.append(result[0])
            items.sort(key=lambda c: (c["status"] not in ("working", "blocked"),
                                      -(runs.epoch(c["updated_at"]) or 0),
                                      c["session_label"], c["title"], c["id"]))
            return self.reply(200, {"conductors": items, "server_time": runs.iso(time.time())})
        match = re.fullmatch(r"/api/conductors/([^/]+)/(messages|send)", path)
        if not match or match[2] != ("send" if post else "messages"):
            raise missing()
        wid = unquote(match[1])
        value = self.body_text() if post else None
        target = next(targets(host, roots, wid), None)
        if not target:
            raise missing()
        if post:
            # Serialize against handover and concurrent pastes, through the separate Enter event.
            with runs.locked_run(target.bus) as locked:
                current = next(targets(host, roots, wid), None) if locked else None
                if not current or current.bus != target.bus:
                    raise missing()
                foreground, inspected, _, _ = live_state(host, current)
                if not inspected:
                    raise core.HostError(t("Could not verify the foreground process."))
                if not foreground:
                    raise missing()
                host.prompt(current.ctx, current.block_id, value)
            return self.reply(200, {"ok": True, "block_id": current.block_id, "window_id": wid})
        try:
            limit = int(parse_qs(query, max_num_fields=32).get("limit", [80])[0])
        except ValueError:
            limit = 80
        result = describe(host, target, min(500, max(1, limit)))
        if not result:
            raise missing()
        info, messages, verified = result
        source = "transcript"
        if messages is None:
            if not verified:
                raise core.HostError(t("Could not verify the foreground process."))
            source = "capture"
            body = ANSI.sub("", "\n".join(host.read(target.ctx, target.block_id, lines=120))).strip()
            messages = []
            if body:
                messages.append(dict(id=hashlib.sha256(body.encode()).hexdigest()[:24], role="assistant",
                                     text=body, timestamp="", model=info["model"]))
        self.reply(200, dict(conductor=info, messages=messages, source=source))

    def dispatch(self, post):
        try:
            self.route(post)
        except Failure as exc:
            self.reply(exc.status, {"error": exc.message})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except (core.HostError, OSError):
            self.reply(502, {"error": t("Rex request failed.")})

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)


def create_server(address, port, roots, host=None, assets=ASSETS):
    class Server(ThreadingHTTPServer):
        address_family = socket.AF_INET6 if ":" in address else socket.AF_INET

    server = Server((address, port), Handler)
    server.rex = host if host is not None else RexHost()
    server.rex.autostart = False
    server.loopback = address.lower() in LOOPBACK
    server.roots, server.assets = roots, Path(assets)
    return server


def main(argv):
    address, port, extra, i = "127.0.0.1", 8787, [], 0
    while i < len(argv):
        name = argv[i].split("=", 1)[0]
        if argv[i] in ("--help", "-h"):
            print(t("Usage: ah01 --web [--host HOST] [--port PORT] [--state-dir PATH]...\n"
                    "Serve conductor chats on 127.0.0.1:8787 by default. Port 0 selects a free port.\n"
                    "Repeat --state-dir to include additional run storage."))
            return 0
        if name not in ("--host", "--port", "--state-dir"):
            print(t("Unknown option: {name}", name=name), file=sys.stderr)
            return 2
        try:
            value, i = core.option_value(argv, i, name)
        except core.UsageError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if not value or value.startswith("--"):
            print(t("Option {name} expects a value.", name=name), file=sys.stderr)
            return 2
        if name == "--host":
            address = value
        elif name == "--state-dir":
            extra.append(value)
        else:
            try:
                port = int(value)
            except ValueError:
                port = -1
            if not 0 <= port <= 65535:
                print(t("Port must be between 0 and 65535."), file=sys.stderr)
                return 2
    if address.lower() not in LOOPBACK:
        print(t("Warning: this server has no authentication. Use 127.0.0.1 with a tunnel or VPN "
                "(for example, tailscale serve)."), file=sys.stderr, flush=True)
    try:
        server = create_server(address, port, state_roots(extra))
    except OSError as exc:
        print(t("Could not start the web server: {error}", error=exc), file=sys.stderr)
        return 1
    with server:
        pretty = "[" + address + "]" if ":" in address else address
        url = f"http://{pretty}:{server.server_port}/"

        def stop(signum, frame):
            raise KeyboardInterrupt

        previous = signal.signal(signal.SIGTERM, stop)
        interrupt = signal.signal(signal.SIGINT, stop)
        try:
            print(t("Conductor chat at {url} (Ctrl+C to stop).", url=url), flush=True)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            signal.signal(signal.SIGTERM, previous)
            signal.signal(signal.SIGINT, interrupt)
    return 0
