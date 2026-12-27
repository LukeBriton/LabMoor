"""Single-loopback HTTP adapter. No directory handler, request logs, cookies or CORS."""

from __future__ import annotations

import platform
import re
import socket
import sqlite3
import struct
import sys
import threading
import time
import webbrowser
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from ..execution import codec
from ..private import Problem, Record, decode, encode, local_file, require
from ..research import access
from ..research.exposure import code
from ..snapshot import policy
from . import revisit
from .console import ConsoleRequest, Reopen
from .pairing import Session
from .service import Authorizer, Service

# Fetch port blocking for non-privileged HTTP ports. Some Windows dynamic
# ranges include these values. Do not listen or issue pairing data on them.
BLOCKED_PORTS = frozenset(
    {
        1719,
        1720,
        1723,
        2049,
        3659,
        4045,
        5060,
        5061,
        6000,
        6566,
        6665,
        6666,
        6667,
        6668,
        6669,
        6697,
        10080,
    }
)
MAX_BINDS = 8

STATIC = Path(__file__).with_name("static")
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
    **{
        "/" + name + ".js": (name + ".js", "text/javascript; charset=utf-8")
        for name in (
            "app",
            "agent",
            "api",
            "returnkey",
            "browser",
            "common",
            "dashboard",
            "recovery",
            "compose",
            "experiments",
            "matrix",
            "arguments",
            "charts",
            "dialogs",
            "templates",
            "logbook",
            "metrics",
            "compare",
            "reportlibrary",
            "reportseries",
            "library",
            "training",
            "transfer",
            "controller",
            "planner",
            "grids",
            "monitor",
            "paired",
            "screening",
            "watch",
            "measurements",
            "filepreview",
            "eventpreview",
            "alignment",
            "cohort",
            "selection",
            "racing",
        )
    },
}
CSP = (
    "default-src 'none'; base-uri 'none'; connect-src 'self'; frame-ancestors 'none'; "
    "form-action 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "object-src 'none'; font-src 'self'"
)
LIMIT = 128 * 1024
CONNECTIONS = 12
Request = socket.socket | tuple[bytes, socket.socket]


def _byte_fields(container: str, row: Record) -> tuple[str, ...]:
    """Only transport byte counters. Metric names and other numeric fields stay untouched."""
    if container in ("files", "items") and "can_locate" in row and "kind" in row:
        return ("bytes", "pending")
    if container in ("sync", "totals") and "verified_bytes" in row:
        return ("pending_bytes", "verified_bytes")
    if container == "storage" and "filesystem" in row:
        return ("free_bytes",)
    if container == "charge" and "attempts" in row and "deployments" in row:
        return ("bytes",)
    if container == "budget" and "limit" in row and "remaining" in row:
        return (
            "storage",
            "shortfall",
            "over_limit_bytes",
            "base_shortfall_bytes",
            "declared",
            "pending_bytes",
        )
    return ()


def _browser_counts(row: Record, container: str = "") -> Record:
    """Preserve exact counts before JSON reaches the browser's Number parser."""
    result = dict(row)
    for key, value in row.items():
        if type(value) is dict:
            result[key] = _browser_counts(value, "charge" if container == "breakdown" else key)
        elif type(value) is list:
            result[key] = [
                _browser_counts(item, key) if type(item) is dict else item for item in value
            ]
        elif type(value) is int and value >= 2**53 and key in _byte_fields(container, row):
            result[key] = str(value)
    return result


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = False
    request_queue_size = 16
    session: Session
    app: Service

    def __init__(self, home: Path, port: int, authorize: Authorizer | None):
        self.slots = threading.BoundedSemaphore(CONNECTIONS)
        self.terminal: Reopen | None = None
        self.inbox: revisit.Inbox | None = None
        self.auto_open = False
        super().__init__(("127.0.0.1", port), self.handler())
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        try:
            self.app = Service(home, authorize)
            self.session = Session(home, self.origin)
        except BaseException:
            self.server_close()
            raise

    def handler(self) -> type[Handler]:
        return Handler

    def action(self, name: str, args: Record, authorization: str) -> Record:
        self.session.verify(authorization)
        if name == "locate" and type(args) is dict and type(args.get("bytes")) is str:
            # The original checkpoint comparison still requires an exact integer match.
            raw = args["bytes"]
            require(
                re.fullmatch(r"[1-9][0-9]{15,18}", raw) and 2**53 <= int(raw) < 2**63,
                "CHECKPOINT_CHANGED",
                3,
            )
            args = dict(args, bytes=int(raw))
        return _browser_counts(self.app.handle(name, args))

    def asset(self, name: str) -> bytes:
        return (STATIC / name).read_bytes()

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()
        require(self.server_port not in BLOCKED_PORTS, "BROWSER_PORT_BLOCKED", 3)

    def service_actions(self) -> None:
        self.session.expire()
        self.app.reader.expire()
        request = self.terminal.requested() if self.terminal is not None else ConsoleRequest.NONE
        if request == ConsoleRequest.NONE and self.inbox is not None:
            self.inbox.poll(lambda: open_return(self))
        elif request == ConsoleRequest.OPEN:
            open_return(self)
        elif request == ConsoleRequest.REPAIR:
            try:
                self.reopen()
            except Problem as exc:
                print(
                    "Request in progress. Wait for it to finish before entering R again."
                    if exc.code == "WORKBENCH_BUSY"
                    else "Cannot pair again. Check the private controller and restart locally.",
                    file=sys.stderr,
                    flush=True,
                )
            except (OSError, sqlite3.Error, RuntimeError, ValueError):
                print(
                    "Cannot pair again. Check local files and restart.", file=sys.stderr, flush=True
                )
            else:
                open_page(self)

    def reopen(self) -> None:
        """Called only on the local accept loop. A partially read request counts as busy."""
        require(self.app.authorize is None, "INTERACTIVE_ONLY", 3)
        with self.exclusive(in_request=False):
            self._replace_session()

    def _replace_session(self) -> None:
        require(self.app.authorize is None, "INTERACTIVE_ONLY", 3)
        app = Service(self.app.home)
        session = Session(self.app.home, self.origin)
        try:
            self.app.reader.close()
            self.app.reviews.clear()
            self.session.close()
            self.app, self.session = app, session
        except BaseException:
            session.close()
            raise

    @contextmanager
    def exclusive(self, *, in_request: bool) -> Iterator[None]:
        """Reserve all slots except the one held by a desktop request, if any."""
        reserved = 0
        try:
            for _ in range(CONNECTIONS - int(in_request)):
                require(self.slots.acquire(blocking=False), "WORKBENCH_BUSY", 3)
                reserved += 1
            yield
        finally:
            for _ in range(reserved):
                self.slots.release()

    def process_request(self, request: Request, client_address: Any) -> None:
        if client_address[0] != "127.0.0.1" or not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request: Request, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Never echo request data, stack frames, paths or raw transport errors to the console.
        return


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 8.0
    protocol_version = "HTTP/1.0"

    def setup(self) -> None:
        super().setup()
        if sys.platform == "linux" and platform.release().endswith("-Microsoft"):
            # WSL1 may stall in poll(POLLOUT) before sending even an empty response.
            # Preserve bounded reads and writes with kernel timers on blocking sockets.
            interval = struct.pack("@ll", int(self.timeout), 0)
            for option in (socket.SO_SNDTIMEO, socket.SO_RCVTIMEO):
                self.connection.setsockopt(socket.SOL_SOCKET, option, interval)
            self.connection.setblocking(True)

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        self.reply(code, dict(error="BAD_REQUEST"))

    def send(self, status: int, mime: str, body: bytes) -> None:
        self.close_connection = True
        self.send_response_only(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Connection", "close")
        self.end_headers()
        if getattr(self, "command", None) != "HEAD":
            self.wfile.write(body)

    def reply(self, status: int, data: Record) -> None:
        self.send(status, "application/json; charset=utf-8", encode(data))
        if status >= 400 and getattr(self, "command", None) == "POST":
            # Closing TCP with unread POST data can reset a valid 401/403 reply.
            # Half-close first, then discard at most one bounded frame without parsing it.
            with suppress(OSError):
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
                remaining = LIMIT
                deadline = time.monotonic() + 0.1
                while remaining and (wait := deadline - time.monotonic()) > 0:
                    self.connection.settimeout(wait)
                    chunk = self.connection.recv(min(8192, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)

    def header(self, name: str) -> str:
        items = self.headers.get_all(name) or []
        return items[0] if len(items) == 1 else ""

    def trusted(self) -> bool:
        return (
            self.header("Host") == self.server.host
            and self.request_version in ("HTTP/1.0", "HTTP/1.1")
            and not self.headers.get_all("Transfer-Encoding")
            and not self.headers.get_all("Expect")
            and not self.headers.get_all("Content-Encoding")
            and self.requestline.split()[1] == self.path
        )

    def do_GET(self) -> None:
        if not self.trusted() or self.headers.get_all("Content-Length"):
            self.reply(403, dict(error="REQUEST_DENIED"))
            return
        if self.path not in FILES:
            self.reply(404, dict(error="NOT_FOUND"))
            return
        filename, mime = FILES[self.path]
        try:
            body = self.server.asset(filename)
        except OSError:
            self.reply(500, dict(error="ASSET_MISSING"))
            return
        self.send(200, mime, body)

    def do_POST(self) -> None:
        if (
            not self.trusted()
            or self.path not in ("/v1/pair", "/v1/action", "/v1/session")
            or (
                self.path == "/v1/session"
                and (
                    self.headers.get_all("Cookie")
                    or len(self.headers.get_all("Authorization") or []) > 1
                )
            )
            or self.header("Origin") != self.server.origin
            or self.header("X-LabMoor") != "workbench"
            or self.header("Content-Type").lower() != "application/json"
            or (
                self.headers.get_all("Sec-Fetch-Site")
                and self.header("Sec-Fetch-Site") != "same-origin"
            )
        ):
            self.reply(403, dict(error="REQUEST_DENIED"))
            return
        length = self.header("Content-Length")
        if not re.fullmatch("[1-9][0-9]{0,5}", length) or int(length) > LIMIT:
            self.reply(413, dict(error="REQUEST_LIMIT"))
            return
        try:
            if self.path == "/v1/action":
                self.server.session.verify(self.header("Authorization"))
            raw = self.rfile.read(int(length))
            require(len(raw) == int(length), "INVALID_REQUEST")
            body = decode(raw, "INVALID_REQUEST")
            if self.path == "/v1/session":
                result = self.server.session.browser(body, self.header("Authorization"))
            elif self.path == "/v1/pair":
                codec.fields(body, "code")
                result = dict(bearer=self.server.session.pair(body["code"]))
            else:
                codec.fields(body, "action args")
                result = self.server.action(
                    body["action"], body["args"], self.header("Authorization")
                )
        except Problem as exc:
            status = (
                401
                if exc.code in ("PAIRING_DENIED", "PAIRING_EXPIRED", "SESSION_REQUIRED")
                else 400
            )
            self.reply(status, dict(error=code(exc.code)))
            return
        except (ValueError, TypeError, RecursionError, OverflowError):
            self.reply(400, dict(error="INVALID_REQUEST"))
            return
        except (OSError, RuntimeError, sqlite3.Error):
            self.reply(500, dict(error="LOCAL_IO"))
            return
        except Exception:
            self.reply(500, dict(error="LOCAL_ERROR"))
            return
        self.reply(200, dict(result=result))


def bind_loopback(home: Path, port: int, authorize: Authorizer | None) -> Server:
    if not port:
        for _ in range(MAX_BINDS - 1):
            try:
                return Server(home, 0, authorize)
            except Problem as exc:
                if exc.code != "BROWSER_PORT_BLOCKED":
                    raise
    return Server(home, port, authorize)


@contextmanager
def serving(home: Path, port: int = 0, *, authorize: Authorizer | None = None) -> Iterator[Server]:
    require(type(port) is int and (port == 0 or 1024 <= port <= 65535), "INVALID_PORT")
    require(port not in BLOCKED_PORTS, "BROWSER_PORT_BLOCKED", 3)
    root = local_file(home).absolute()
    require(root.is_dir(), "CONTROLLER_MISSING", 3)
    policy.tree(root)
    with access.local_lock(root, "workbench"), bind_loopback(root, port, authorize) as server:
        try:
            yield server
        finally:
            server.session.close()
            server.app.reader.close()


def open_return(server: Server) -> str:
    """Return through the original browser without issuing a new pairing file."""
    if server.app.authorize is not None or not server.session.remembered():
        print("No remembered browser. Use R + Enter to pair again.", file=sys.stderr, flush=True)
        return revisit.MISSING
    url = server.origin + "/"
    try:
        if server.auto_open and webbrowser.open(url, new=2, autoraise=True):
            return revisit.OPENED
    except (OSError, webbrowser.Error):
        pass
    print("Open in the remembered browser:", url, file=sys.stderr, flush=True)
    return revisit.FAILED


def open_page(server: Server) -> None:
    page = server.session.launcher
    try:
        opened = server.auto_open and webbrowser.open(page.as_uri(), new=2, autoraise=True)
    except (OSError, webbrowser.Error):
        opened = False
    if not opened:
        print(
            "Open within 3 minutes under the private controller root",
            page.relative_to(server.app.home).as_posix(),
            file=sys.stderr,
            flush=True,
        )


def run(home: Path, port: int, auto_open: bool) -> bool:
    """Return True only if an existing workbench accepted a browser return."""
    eligible = auto_open and port == 0
    with ExitStack() as stack:
        try:
            server = stack.enter_context(serving(home, port))
        except Problem as exc:
            if not eligible or exc.code != "CONTROLLER_BUSY":
                raise
            from . import managed

            managed.return_to_running(home)
            return True
        server.terminal = Reopen()
        server.auto_open = auto_open
        server.inbox = stack.enter_context(revisit.listening(server.app.home, eligible))
        print("LabMoor", server.origin, "· Ctrl+C to close", file=sys.stderr, flush=True)
        if server.terminal.enabled:
            print(
                "O + Enter to return in a remembered browser. "
                "R + Enter to open a new tab and revoke the previous session.",
                file=sys.stderr,
                flush=True,
            )
        open_page(server)
        try:
            server.serve_forever(poll_interval=0.4)
        except KeyboardInterrupt:
            pass
    return False
