"""Command-line entry point for opening Formularly equations and registration.

Usage examples::

    python -m equation_editor.eqopen open "formularly://open?token=fq1..."
    python -m equation_editor.eqopen link --id eq_ABC123DEF456 --doc paper.docx
    python -m equation_editor.eqopen parse "formularly://equation/eq_ABC123DEF456" --verify
    python -m equation_editor.eqopen register --platform windows --out build/windows
    python -m equation_editor.eqopen settings set open-mode window
    python -m equation_editor.eqopen serve --port 8000

The ``open`` command is what a system URL handler or the desktop shell calls
for ``formularly://`` links and equation files. It forwards the request to an
already-running instance over the single-instance socket; if none is running
it records the request as pending, opens the web app with the token in the
fragment, and exits. Invalid, expired or already-used tokens exit non-zero with
a message on stderr and a JSON error object on stdout when ``--json`` is set.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import __version__
from . import linux as linux_mod
from . import macos as macos_mod
from . import registry as registry_mod
from .broker import BrokerError, OpenBroker
from .instance import (
    InstanceError,
    InstanceServer,
    InstanceTimeout,
    PendingStore,
    read_instance,
    send_to_instance,
)
from .links import OpenLink, build_web_url, parse_link, parse_token_or_link
from .settings import SettingsError, SettingsStore, runtime_dir
from .tokens import TokenCodec, TokenError

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_REJECTED = 2
EXIT_ALREADY_USED = 3
EXIT_TIMEOUT = 4
EXIT_ERROR = 5


def _configure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(errors="replace")
        except Exception:
            pass


def _json_out(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=True, indent=2, sort_keys=True)


def _print_result(obj: Dict[str, Any], as_json: bool, text: str) -> None:
    if as_json:
        sys.stdout.write(_json_out(obj) + "\n")
    else:
        sys.stdout.write(text + "\n")


def _fail(code: int, error_code: str, message: str, *, as_json: bool = False) -> int:
    if as_json:
        sys.stdout.write(_json_out({"ok": False, "error": message, "code": error_code}) + "\n")
    else:
        sys.stderr.write(f"formularly-open: {message}\n")
    return code


def _new_broker() -> OpenBroker:
    store = SettingsStore()
    codec = TokenCodec.from_config()
    return OpenBroker(codec=codec, settings_store=store)


def _pending_record_from_request(result: Dict[str, Any], *, source: str = "cli") -> Dict[str, Any]:
    return {
        "requestId": result.get("requestId"),
        "token": result.get("token"),
        "equationId": result.get("equationId"),
        "document": result.get("document"),
        "rev": result.get("rev"),
        "mode": result.get("mode"),
        "host": result.get("host"),
        "action": result.get("action", "open"),
        "source": result.get("source", source),
        "payload": result.get("payload"),
        "createdAt": result.get("createdAt", time.time()),
        "expiresAt": result.get("expiresAt"),
        "protocolUrl": result.get("url"),
        "webUrl": result.get("webUrl"),
    }


def _ensure_pending(store: PendingStore, token: str, record: Dict[str, Any]) -> None:
    if any(entry.get("token") == token for entry in store.list()):
        return
    store.append(record)


def _web_url_for(token: str, store: SettingsStore, broker: OpenBroker) -> str:
    settings = store.load()
    base = store.web_base(settings)
    return build_web_url(token, base)


# -- commands --------------------------------------------------------------

def cmd_link(args: argparse.Namespace, opener: Optional[Callable[[str], Any]] = None) -> int:
    broker = _new_broker()
    try:
        result = broker.request_open(
            equation_id=args.id,
            document=args.doc,
            rev=args.rev,
            mode=args.mode,
            host=args.host,
            action=args.action,
            source="cli",
            payload=None,
            ttl=args.ttl,
            web_base=args.base,
        )
    except (BrokerError, TokenError, SettingsError) as exc:
        code = getattr(exc, "code", "error")
        return _fail(EXIT_USAGE, code, str(exc), as_json=args.json)
    if args.json:
        sys.stdout.write(_json_out(result) + "\n")
    elif args.url == "web":
        sys.stdout.write(result["webUrl"] + "\n")
    elif args.url == "both":
        sys.stdout.write(result["url"] + "\n" + result["webUrl"] + "\n")
    else:
        sys.stdout.write(result["url"] + "\n")
    return EXIT_OK


def cmd_parse(args: argparse.Namespace) -> int:
    try:
        token, link = parse_token_or_link(args.target)
    except TokenError as exc:
        return _fail(EXIT_REJECTED, exc.code, str(exc), as_json=args.json)
    out: Dict[str, Any] = {"ok": True, "token": token, "link": link.to_dict() if link else None}
    if args.verify:
        if not token:
            return _fail(EXIT_REJECTED, "no_token", "The link names an equation id rather than a token", as_json=args.json)
        try:
            codec = TokenCodec.from_config()
            parsed = codec.verify(token)
            out["verified"] = True
            out.update(parsed.to_dict())
        except TokenError as exc:
            return _fail(EXIT_REJECTED, exc.code, str(exc), as_json=args.json)
    if args.json:
        sys.stdout.write(_json_out(out) + "\n")
    else:
        target_desc = link.url if link else token
        sys.stdout.write(f"target: {target_desc}\n")
        if token:
            sys.stdout.write(f"token: {token}\n")
        if out.get("verified"):
            sys.stdout.write(f"equation: {out['equationId']} rev {out.get('rev')} mode {out.get('mode')} host {out.get('host')}\n")
    return EXIT_OK


def cmd_open(args: argparse.Namespace, opener: Optional[Callable[[str], Any]] = None) -> int:
    store = SettingsStore()
    broker = _new_broker()
    try:
        token, link = parse_token_or_link(args.target, local_web=False)
    except TokenError as exc:
        return _fail(EXIT_REJECTED, exc.code, str(exc), as_json=args.json)

    if token is not None and args.mode:
        # Re-mint with the requested opening mode while preserving the target.
        try:
            parsed = broker.codec.verify(token)
        except TokenError as exc:
            status = EXIT_ALREADY_USED if exc.code == "expired" else EXIT_REJECTED
            return _fail(status, exc.code, str(exc), as_json=args.json)
        try:
            minted = broker.request_open(
                equation_id=parsed.equation_id, document=parsed.document, rev=parsed.rev,
                mode=args.mode, host=parsed.host, action=parsed.action, source="cli", persist=True,
            )
        except (BrokerError, TokenError) as exc:
            return _fail(EXIT_REJECTED, getattr(exc, "code", "error"), str(exc), as_json=args.json)
        token = minted["token"]
        equation_id = minted["equationId"]
        document = minted["document"]
        rev = minted["rev"]
        mode = minted["mode"]
        web_url = minted["webUrl"]
        protocol_url = minted["url"]
    elif token is not None:
        try:
            resolved = broker.resolve(token)
        except BrokerError as exc:
            status = EXIT_ALREADY_USED if exc.code in ("expired", "already_consumed") else EXIT_REJECTED
            return _fail(status, exc.code, exc.message, as_json=args.json)
        if resolved.get("consumed"):
            return _fail(EXIT_ALREADY_USED, "already_consumed", "This open link has already been used", as_json=args.json)
        equation_id = resolved["equationId"]
        document = resolved.get("document")
        rev = resolved.get("rev")
        mode = resolved.get("mode")
        if args.mode:
            mode = args.mode
        web_url = _web_url_for(token, store, broker)
        protocol_url = link.url if link and link.kind == "protocol" else f"formularly://open?token={token}"
    else:
        # Id-only link: mint a token bound to this machine.
        try:
            minted = broker.request_open(
                equation_id=link.equation_id, document=link.document, rev=link.rev,
                mode=args.mode or link.mode or "auto", host="cli", action="open", source="cli", persist=True,
            )
        except (BrokerError, TokenError) as exc:
            return _fail(EXIT_REJECTED, getattr(exc, "code", "error"), str(exc), as_json=args.json)
        token = minted["token"]
        equation_id = minted["equationId"]
        document = minted["document"]
        rev = minted["rev"]
        mode = minted["mode"]
        web_url = minted["webUrl"]
        protocol_url = minted["url"]

    request = {"action": "open", "token": token}
    result: Dict[str, Any] = {
        "ok": True, "equationId": equation_id, "document": document, "rev": rev,
        "mode": mode, "token": token, "url": protocol_url, "webUrl": web_url,
    }
    if args.dry_run:
        result["dryRun"] = True
        _print_result(result, args.json, f"Would open {equation_id} ({mode}) -> {web_url}")
        return EXIT_OK

    response = None
    try:
        reuse = store.load().reuse_instance
    except SettingsError as exc:
        return _fail(EXIT_ERROR, "settings_error", str(exc), as_json=args.json)
    if reuse:
        try:
            response = send_to_instance(request)
        except InstanceTimeout as exc:
            return _fail(EXIT_TIMEOUT, "instance_timeout", str(exc), as_json=args.json)
        except InstanceError as exc:
            return _fail(EXIT_ERROR, "instance_error", str(exc), as_json=args.json)

    if response is not None:
        if not response.get("ok"):
            code = response.get("code", "instance_error")
            status = EXIT_ALREADY_USED if code in ("already_consumed", "expired") else EXIT_ERROR
            return _fail(status, code, response.get("error", "The running instance rejected the request"), as_json=args.json)
        try:
            PendingStore().remove_token(token)
        except InstanceError:
            pass
        result.update({"via": "instance", "focused": bool(response.get("focused", True))})
        _print_result(result, args.json,
                      f"Opened {equation_id} in the running Formularly instance ({mode}).")
        return EXIT_OK

    # No running instance: keep enough information for the app to pick the
    # request up when it starts, then open the web app at the token.
    try:
        pending = PendingStore()
        _ensure_pending(pending, token, _pending_record_from_request({
            "requestId": None, "token": token, "equationId": equation_id, "document": document,
            "rev": rev, "mode": mode, "host": "cli", "action": "open", "source": "cli",
        }))
    except InstanceError as exc:
        return _fail(EXIT_ERROR, "pending_error", str(exc), as_json=args.json)
    opened = False
    if not args.no_browser:
        try:
            (opener or webbrowser.open)(web_url)
            opened = True
        except Exception as exc:  # report instead of silently claiming success
            result["browserError"] = str(exc)
    result.update({"via": "web", "launched": opened})
    _print_result(result, args.json,
                  f"Opened {equation_id} in the Formularly web app -> {web_url}")
    return EXIT_OK


def cmd_open_file(args: argparse.Namespace, opener: Optional[Callable[[str], Any]] = None) -> int:
    raw = Path(args.path).expanduser()
    if raw.suffix.lower() not in (".eqe", ".fqeq"):
        return _fail(EXIT_USAGE, "unsupported_file", "Only .eqe and .fqeq files are Formularly equations", as_json=args.json)
    if not raw.exists():
        return _fail(EXIT_USAGE, "file_not_found", f"File not found: {raw}", as_json=args.json)
    path = str(raw.resolve())
    if args.dry_run:
        result = {"ok": True, "path": path, "dryRun": True}
        _print_result(result, args.json, f"Would open {path}")
        return EXIT_OK
    try:
        response = send_to_instance({"action": "open_file", "path": path})
    except InstanceTimeout as exc:
        return _fail(EXIT_TIMEOUT, "instance_timeout", str(exc), as_json=args.json)
    except InstanceError:
        response = None
    if response is not None and response.get("ok"):
        result = {"ok": True, "path": path, "via": "instance", "focused": True}
        _print_result(result, args.json, f"Opened {path} in the running Formularly instance.")
        return EXIT_OK
    try:
        PendingStore().append({"kind": "file", "path": path, "source": "cli", "createdAt": time.time()})
    except InstanceError as exc:
        return _fail(EXIT_ERROR, "pending_error", str(exc), as_json=args.json)
    result = {"ok": True, "path": path, "via": "pending", "queued": True}
    _print_result(result, args.json, f"Queued {path} for the next Formularly start.")
    return EXIT_OK


def cmd_register(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    platforms = ["windows", "macos", "linux"] if args.platform == "all" else [args.platform]
    written: Dict[str, List[str]] = {}
    try:
        if "windows" in platforms:
            files = registry_mod.write_windows_artifacts(out_dir / "windows", args.exe or registry_mod.DEFAULT_EXE,
                                                         app_version=args.version or registry_mod.APP_VERSION)
            written["windows"] = [str(p) for p in files]
        if "macos" in platforms:
            files = macos_mod.write_macos_artifacts(
                out_dir / "macos", bundle_id=args.bundle_id or macos_mod.BUNDLE_ID,
                app_name=args.app_name or "Formularly", executable=args.executable or "Formularly",
                version=args.version or macos_mod.APP_VERSION,
            )
            written["macos"] = [str(p) for p in files]
        if "linux" in platforms:
            files = linux_mod.write_linux_artifacts(out_dir / "linux", args.exe or linux_mod.DEFAULT_EXE)
            written["linux"] = [str(p) for p in files]
    except (OSError, ValueError) as exc:
        return _fail(EXIT_ERROR, "register_error", str(exc), as_json=args.json)
    result = {"ok": True, "platforms": platforms, "files": written}
    if args.json:
        sys.stdout.write(_json_out(result) + "\n")
    else:
        for platform in platforms:
            for path in written[platform]:
                sys.stdout.write(path + "\n")
    return EXIT_OK


def cmd_settings(args: argparse.Namespace) -> int:
    store = SettingsStore()
    try:
        if args.action in (None, "get"):
            data = store.load().to_dict()
        elif args.action == "set":
            if not args.key:
                return _fail(EXIT_USAGE, "missing_key", "settings set needs a key", as_json=args.json)
            key = args.key
            value = args.value
            if key in ("open-mode", "openMode"):
                mode = value
                if mode not in ("panel", "window"):
                    return _fail(EXIT_USAGE, "invalid_mode", "open-mode must be panel or window", as_json=args.json)
                store.set_open_mode(mode)
            elif key in ("port",):
                store.update(port=int(value))
            elif key in ("token-ttl", "tokenTtl"):
                store.update(tokenTtl=int(value))
            elif key in ("reuse-instance", "reuseInstance"):
                if value not in ("true", "false"):
                    return _fail(EXIT_USAGE, "invalid_value", "reuse-instance must be true or false", as_json=args.json)
                store.update(reuseInstance=value == "true")
            elif key in ("host",):
                store.update(host=value)
            else:
                return _fail(EXIT_USAGE, "unknown_key", f"Unknown settings key: {key}", as_json=args.json)
            data = store.load().to_dict()
        else:
            return _fail(EXIT_USAGE, "unknown_action", "Use settings get or settings set", as_json=args.json)
    except (SettingsError, ValueError, OSError) as exc:
        return _fail(EXIT_USAGE, getattr(exc, "key", None) or "settings_error", str(exc), as_json=args.json)
    if args.json:
        sys.stdout.write(_json_out({"ok": True, "settings": data}) + "\n")
    else:
        sys.stdout.write(_json_out(data) + "\n")
    return EXIT_OK


def cmd_pending(args: argparse.Namespace) -> int:
    store = PendingStore()
    try:
        if args.action in (None, "list"):
            entries = store.list()
            result = {"ok": True, "pending": entries}
            text = f"{len(entries)} pending open(s)"
        elif args.action == "take":
            entries = store.take()
            result = {"ok": True, "taken": entries}
            text = f"Took {len(entries)} pending open(s)"
        elif args.action == "clear":
            count = store.clear()
            result = {"ok": True, "cleared": count}
            text = f"Cleared {count} pending open(s)"
        else:
            return _fail(EXIT_USAGE, "unknown_action", "Use pending list, take or clear", as_json=args.json)
    except InstanceError as exc:
        return _fail(EXIT_ERROR, "pending_error", str(exc), as_json=args.json)
    _print_result(result, args.json, text)
    return EXIT_OK


def cmd_instance(args: argparse.Namespace) -> int:
    if args.action == "stop":
        try:
            response = send_to_instance({"action": "shutdown"})
        except (InstanceError, InstanceTimeout) as exc:
            return _fail(EXIT_ERROR, "instance_error", str(exc), as_json=args.json)
        if response is None:
            result = {"ok": True, "running": False}
            _print_result(result, args.json, "No running Formularly instance.")
            return EXIT_OK
        if not response.get("ok"):
            return _fail(EXIT_ERROR, response.get("code", "instance_error"),
                         response.get("error", "The running instance refused to stop"), as_json=args.json)
        result = {"ok": True, "running": True, "response": response}
        _print_result(result, args.json, "Asked the running instance to stop.")
        return EXIT_OK
    try:
        record = read_instance()
    except InstanceError as exc:
        return _fail(EXIT_ERROR, "instance_error", str(exc), as_json=args.json)
    alive = False
    mode = None
    if record is not None:
        try:
            response = send_to_instance({"action": "ping"}, timeout=1.0)
            alive = bool(response and response.get("ok"))
            mode = (response or {}).get("mode")
        except (InstanceError, InstanceTimeout):
            alive = False
    result = {
        "ok": True, "running": alive,
        "pid": record.pid if record else None,
        "address": record.address if record else None,
        "started": record.started if record else None,
        "mode": mode,
    }
    _print_result(result, args.json, f"running: {alive}" + (f" (pid {record.pid})" if record else ""))
    return EXIT_OK


def cmd_serve(args: argparse.Namespace) -> int:
    from .server_api import OpenApi, make_open_server
    broker = _new_broker()
    api = OpenApi(broker=broker, settings_store=broker.settings_store,
                  launcher=(lambda req: webbrowser.open(req["webUrl"])) if args.open_browser else None)
    server = make_open_server(api, host=args.host, port=args.port, quiet=args.quiet)
    host, port = server.server_address[:2]
    sys.stdout.write(f"Formularly open service {__version__} -> http://{host}:{port}/\n")
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="formularly-open", description="Open Formularly equations from links and documents")
    parser.add_argument("--version", action="version", version=f"Formularly eqopen {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_open = sub.add_parser("open", help="Open a formularly:// or web link, token, or equation id")
    p_open.add_argument("target")
    p_open.add_argument("--mode", choices=("panel", "window"), default=None, help="Override the opening mode")
    p_open.add_argument("--no-browser", action="store_true", help="Do not open the web app when no instance is running")
    p_open.add_argument("--dry-run", action="store_true", help="Validate and print the plan without acting")
    p_open.add_argument("--json", action="store_true")

    p_file = sub.add_parser("open-file", help="Open an .eqe/.fqeq equation file")
    p_file.add_argument("path")
    p_file.add_argument("--dry-run", action="store_true")
    p_file.add_argument("--json", action="store_true")

    p_link = sub.add_parser("link", help="Mint a signed open link for an equation")
    p_link.add_argument("--id", required=True, help="Equation id (for example eq_ABC123DEF456)")
    p_link.add_argument("--doc", default=None, help="Document path or document id")
    p_link.add_argument("--rev", type=int, default=None)
    p_link.add_argument("--mode", choices=("panel", "window", "auto"), default="auto")
    p_link.add_argument("--host", default="cli")
    p_link.add_argument("--action", choices=("open", "edit"), default="open")
    p_link.add_argument("--ttl", type=int, default=None, help="Lifetime in seconds (default from settings)")
    p_link.add_argument("--base", default=None, help="Web base URL (default from settings)")
    p_link.add_argument("--url", choices=("protocol", "web", "both"), default="protocol")
    p_link.add_argument("--json", action="store_true")

    p_parse = sub.add_parser("parse", help="Parse a link or token and optionally verify it")
    p_parse.add_argument("target")
    p_parse.add_argument("--verify", action="store_true")
    p_parse.add_argument("--json", action="store_true")

    p_reg = sub.add_parser("register", help="Write per-system registration artifacts")
    p_reg.add_argument("--platform", choices=("windows", "macos", "linux", "all"), required=True)
    p_reg.add_argument("--out", required=True)
    p_reg.add_argument("--exe", default=None, help="Path to the Formularly executable / launcher")
    p_reg.add_argument("--executable", default=None, help="macOS bundle executable name")
    p_reg.add_argument("--bundle-id", default=None)
    p_reg.add_argument("--app-name", default=None)
    p_reg.add_argument("--version", default=None)
    p_reg.add_argument("--json", action="store_true")

    p_set = sub.add_parser("settings", help="Read or change opening settings")
    p_set.add_argument("action", nargs="?", choices=("get", "set"), default="get")
    p_set.add_argument("key", nargs="?", default=None)
    p_set.add_argument("value", nargs="?", default=None)
    p_set.add_argument("--json", action="store_true")

    p_pending = sub.add_parser("pending", help="Inspect opens queued while the app was closed")
    p_pending.add_argument("action", nargs="?", choices=("list", "take", "clear"), default="list")
    p_pending.add_argument("--json", action="store_true")

    p_inst = sub.add_parser("instance", help="Inspect the running single-instance endpoint")
    p_inst.add_argument("action", nargs="?", choices=("status", "stop"), default="status")
    p_inst.add_argument("--json", action="store_true")

    p_serve = sub.add_parser("serve", help="Run the standalone open API service")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=0)
    p_serve.add_argument("--quiet", action="store_true")
    p_serve.add_argument("--open-browser", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None, *, opener: Optional[Callable[[str], Any]] = None) -> int:
    _configure_streams()
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return int(exc.code or 0)
    if not args.command:
        parser.print_help()
        return EXIT_OK
    if args.command == "open":
        return cmd_open(args, opener=opener)
    if args.command == "open-file":
        return cmd_open_file(args, opener=opener)
    if args.command == "link":
        return cmd_link(args, opener=opener)
    if args.command == "parse":
        return cmd_parse(args)
    if args.command == "register":
        return cmd_register(args)
    if args.command == "settings":
        return cmd_settings(args)
    if args.command == "pending":
        return cmd_pending(args)
    if args.command == "instance":
        return cmd_instance(args)
    if args.command == "serve":
        return cmd_serve(args)
    return EXIT_USAGE
