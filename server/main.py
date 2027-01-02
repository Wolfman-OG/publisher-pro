"""API server entry point.

Commands:
    publisher-pro-server serve      Run the API (used by the background service)
    publisher-pro-server migrate    Create or upgrade the database
    publisher-pro-server check      Print the database version and exit
    publisher-pro-server version    Print the app version
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from server.config import Settings, load_settings
from server.db import Database, current_revision, head_revision, run_migrations
from shared import APP_NAME, __version__
from shared.logging_setup import setup_logging

log = logging.getLogger("server")


MAX_REQUEST_MB = 512  # a backup file sent for restoring is the largest request


def create_app(settings: Optional[Settings] = None, database: Optional[Database] = None) -> FastAPI:
    settings = settings or load_settings()
    from server.services.companies import CompanyRegistry

    companies = CompanyRegistry(settings, main_database=database or Database(settings.db_url))
    database = companies.main().db
    if settings.pg_bin:
        from server.services import backup as _backup

        _backup.PG_BIN = settings.pg_bin

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        log.info("%s API %s starting", APP_NAME, __version__)
        scheduler = None
        if settings.run_scheduler:
            from server.services.scheduler import BackupScheduler

            from server.addons.webhooks import WebhookDispatcher

            scheduler = BackupScheduler(companies)
            scheduler.start()
            dispatcher = WebhookDispatcher(companies)
            dispatcher.start()
        yield
        if scheduler:
            scheduler.stop()
            dispatcher.stop()
        companies.dispose_all()
        log.info("API stopped")

    app = FastAPI(
        title=f"{APP_NAME} API",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.companies = companies
    app.state.db = database  # the first company

    app.state.max_request_bytes = MAX_REQUEST_MB * 1024 * 1024

    @app.middleware("http")
    async def _limit_size(request: Request, call_next):
        # Refuse oversized requests before reading them (the largest real upload is a
        # QuickBooks Journal or a backup file, well under this).
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > request.app.state.max_request_bytes:
            return JSONResponse({"detail": f"That's too large to send (the limit is {MAX_REQUEST_MB} MB)."},
                                status_code=413)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        # Turn pydantic's error list into one readable message for the client.
        messages = []
        for err in exc.errors():
            msg = str(err.get("msg", "Invalid value"))
            msg = msg.removeprefix("Value error, ")
            field = ".".join(str(p) for p in err.get("loc", []) if p not in ("body",))
            messages.append(f"{field}: {msg}" if field else msg)
        return JSONResponse({"detail": "; ".join(messages)}, status_code=422)

    from server.services import BusinessError

    @app.exception_handler(BusinessError)
    async def _business_error(request: Request, exc: BusinessError):
        return JSONResponse({"detail": exc.message}, status_code=exc.status_code)

    from server.routes import accounts, companies as companies_routes, customers, items, journal, login, system, users

    for module in (system, login, accounts, customers, items, journal, users, companies_routes):
        app.include_router(module.router)
    for name in ("estimates", "invoices", "backups", "sales2", "purchasing", "banking", "inventory", "reports", "tools", "payroll", "migration", "licence", "planning", "assets", "currency", "suppliers", "extras", "inventory2", "online", "country", "addons", "industries"):  # later stages
        try:
            module = __import__(f"server.routes.{name}", fromlist=["router"])
        except ModuleNotFoundError as exc:
            if exc.name != f"server.routes.{name}":
                raise
            continue
        app.include_router(module.router)
    return app


def _cmd_serve(settings: Settings) -> int:
    """This computer's app connects over plain HTTP on 127.0.0.1. With network
    sharing on, other computers connect over TLS on the network port too."""
    import asyncio

    import uvicorn

    setup_logging("api", settings.log_dir, settings.log_level)
    app = create_app(settings)
    common = dict(log_config=None, access_log=False, server_header=False)
    servers = [uvicorn.Server(uvicorn.Config(app, host=settings.host, port=settings.port, **common))]
    if settings.network_enabled:
        if settings.tls_cert.is_file() and settings.tls_key.is_file():
            servers.append(uvicorn.Server(uvicorn.Config(
                app, host="0.0.0.0", port=settings.network_port, lifespan="off",
                ssl_certfile=str(settings.tls_cert), ssl_keyfile=str(settings.tls_key), **common)))
            log.info("Network sharing on: https port %s", settings.network_port)
        else:
            log.error("Network sharing is on but the certificate is missing; only this computer can connect")

    async def run_all():
        await asyncio.gather(*(s.serve() for s in servers))

    asyncio.run(run_all())
    return 0


def set_config_value(path: Path, section: str, key: str, value: str) -> None:
    """Change one setting in server.conf, keeping the comments."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out, current, done = [], None, False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if current == section and not done:
                out.append(f"{key} = {value}")
                done = True
            current = stripped[1:-1]
        elif current == section and not done and stripped.split("=")[0].strip() == key and not stripped.startswith("#"):
            out.append(f"{key} = {value}")
            done = True
            continue
        out.append(line)
    if not done:
        if current != section:
            out += ["", f"[{section}]"]
        out.append(f"{key} = {value}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def _cmd_network(settings: Settings, action: str) -> int:
    """Turn network sharing on or off. Runs as root through Mint's administrator
    password prompt (the Network Sharing screen); restarts the service."""
    import shutil
    import subprocess

    from server.security.tls import fingerprint_file, local_addresses, make_self_signed

    from server.config import DEFAULT_CONFIG_PATH
    from shared.platform_paths import API_SERVICE, WINDOWS

    config = settings.config_file or Path(os.environ.get("PUBLISHER_PRO_CONFIG", str(DEFAULT_CONFIG_PATH)))
    port = settings.network_port
    system_changes = os.environ.get("PUBLISHER_PRO_NO_SYSTEM_CHANGES") != "1"
    if action == "on":
        if not (settings.tls_cert.is_file() and settings.tls_key.is_file()):
            make_self_signed(settings.tls_cert, settings.tls_key, ips=local_addresses())
            if not WINDOWS:
                try:  # the service account must read the key
                    shutil.chown(settings.tls_key, "root", "publisher-pro")
                except (LookupError, PermissionError, OSError):
                    pass
        set_config_value(config, "network", "enabled", "true")
        firewall = "allow"
    elif action == "off":
        set_config_value(config, "network", "enabled", "false")
        firewall = "delete allow"
    else:
        print("Use: publisher-pro-server network on|off|status", file=sys.stderr)
        return 2

    if WINDOWS and system_changes:
        from server.windows_setup import FIREWALL_RULE

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={FIREWALL_RULE}"],
                       capture_output=True, creationflags=flags)
        if action == "on":
            subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", f"name={FIREWALL_RULE}", "dir=in",
                            "action=allow", "protocol=TCP", f"localport={port}", "profile=private,domain"],
                           capture_output=True, creationflags=flags)
        print(f"Firewall: port {port} {'opened' if action == 'on' else 'closed'} (private and work networks)")
        subprocess.run(["net", "stop", API_SERVICE], capture_output=True, creationflags=flags)
        subprocess.run(["net", "start", API_SERVICE], capture_output=True, creationflags=flags)
    elif system_changes:
        if shutil.which("ufw"):
            status = subprocess.run(["ufw", "status"], capture_output=True, text=True).stdout
            if "Status: active" in status:
                subprocess.run(["ufw", *firewall.split(), f"{port}/tcp"], capture_output=True)
                print(f"Firewall: port {port} {'opened' if action == 'on' else 'closed'}")
        if os.path.isdir("/run/systemd/system"):
            subprocess.run(["systemctl", "restart", "publisher-pro-api.service"], check=False)
    print(f"Network sharing {action}")
    if action == "on":
        print(f"Port: {port}")
        print(f"Addresses: {', '.join(local_addresses()) or 'none found'}")
        print(f"Fingerprint: {fingerprint_file(settings.tls_cert)}")
    return 0


def _cmd_migrate(settings: Settings) -> int:
    from server.services.companies import CompanyRegistry

    setup_logging("migrate", None, "INFO")
    logging.getLogger("alembic.runtime.plugins").setLevel(logging.WARNING)
    for cf in CompanyRegistry(settings).all():
        before = current_revision(cf.url)
        run_migrations(cf.url)
        after = current_revision(cf.url)
        label = "Database version" if cf.id == "main" else f"Database version ({cf.name})"
        print(f"{label}: {before or 'empty'} -> {after}")
    return 0


def _cmd_check(settings: Settings) -> int:
    setup_logging("check", None, "WARNING")
    try:
        current = current_revision(settings.db_url)
    except Exception as exc:  # noqa: BLE001
        print(f"Cannot connect to the database: {exc}", file=sys.stderr)
        return 2
    from server.services.companies import CompanyRegistry

    head = head_revision(settings.db_url)
    print(f"App version: {__version__}")
    print(f"Database version: {current or 'empty'} (latest: {head})")
    ok = current == head
    for cf in CompanyRegistry(settings).all()[1:]:
        rev = current_revision(cf.url)
        print(f"  {cf.name}: {rev or 'empty'}")
        ok = ok and rev == head
    return 0 if ok else 1


def _cmd_reset_password(settings: Settings, username: str, company_id: str = "main",
                        password_file: Optional[str] = None) -> int:
    """Set a new password (read from standard input) and unlock the account.

    Used by the "Forgot password?" screen through Mint's administrator password
    prompt (pkexec), so it only works for someone who can administer this computer.
    """
    from sqlalchemy import delete, select

    from server.auth import hash_password
    from server.models import Session, User
    from shared.schemas import check_password_strength

    setup_logging("reset", settings.log_dir, "INFO", to_stderr=False)
    if password_file:
        # Windows: the app starts this elevated (UAC), which can't pass standard input,
        # so it writes the password to a private temporary file that is deleted here.
        pf = Path(password_file)
        try:
            password = pf.read_text(encoding="utf-8").rstrip("\r\n")
        finally:
            pf.unlink(missing_ok=True)
    else:
        password = sys.stdin.readline().rstrip("\n")
    try:
        check_password_strength(password)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    from server.services.companies import CompanyRegistry

    try:
        company = CompanyRegistry(settings).get(company_id)
    except Exception:  # noqa: BLE001
        print(f"There is no company '{company_id}'", file=sys.stderr)
        return 5
    db = Database(company.url)
    try:
        with db.session_factory() as s:
            name = (username or "").strip().lower()
            user = s.scalar(select(User).where(User.username == name))
            if user is None:
                names = ", ".join(s.scalars(select(User.username).order_by(User.username)))
                print(f"There is no user '{name}'. Users: {names or 'none yet'}", file=sys.stderr)
                return 4
            user.password_hash = hash_password(password)
            user.failed_logins = 0
            user.locked_until = None
            user.is_active = True
            s.execute(delete(Session).where(Session.user_id == user.id))
            s.commit()
            logging.getLogger("server").warning("Password reset for %r from this computer", user.username)
            print(f"Password reset for {user.username}")
    finally:
        db.dispose()
    return 0


def _cmd_windows(args) -> int:
    """Run by setup.exe after installing (install-windows) and before removing (uninstall-windows)."""
    from server import windows_setup as ws

    import tempfile

    lay = ws.layout_from_args(args.base, args.app_dir)
    if args.command == "install-windows":
        (lay.base / "logs").mkdir(parents=True, exist_ok=True)
        log_file = lay.base / "logs" / "setup.log"
    else:   # the data folder is about to be cleared: log to the temporary folder
        log_file = Path(tempfile.gettempdir()) / "publisher-pro-uninstall.log"
    logging.basicConfig(filename=str(log_file), level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.command == "install-windows":
            done = ws.install(lay, ws.WINDOWS, __version__)
            print(f"{APP_NAME} {__version__} is set up." + (f" Upgraded from {done['upgraded_from']}."
                                                          if done.get("upgraded_from") else ""))
        else:
            drive = os.environ.get("SystemDrive")
            ws.uninstall(lay, ws.WINDOWS, users_dir=Path(drive + "\\Users") if drive else None)
            print(f"{APP_NAME} and its data have been removed. Backups were kept.")
        return 0
    except ws.SetupError as exc:
        logging.getLogger("server").error("%s failed: %s", args.command, exc)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - the traceback must reach setup.log
        logging.getLogger("server").exception("%s failed", args.command)
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="publisher-pro-server", description=f"{APP_NAME} API server")
    parser.add_argument("command", choices=["serve", "migrate", "check", "version", "reset-password", "network",
                                            "install-windows", "uninstall-windows"],
                        nargs="?", default="serve")
    parser.add_argument("username", nargs="?", help="for reset-password")
    parser.add_argument("company", nargs="?", default="main", help="for reset-password: company id")
    parser.add_argument("--password-file", help="for reset-password: read the new password from this file")
    parser.add_argument("--base", help="Windows: the data folder (default C:\\ProgramData\\Publisher Pro)")
    parser.add_argument("--app-dir", help="Windows: the program folder (default: where this program is)")
    parser.add_argument("--output-file", help="write what this command prints to this file (Windows: used when the "
                                              "app starts it as administrator)")
    args = parser.parse_args(argv)
    if args.output_file:
        out = open(args.output_file, "w", encoding="utf-8")   # noqa: SIM115 - kept open for the command
        sys.stdout = sys.stderr = out

    if args.command == "version":
        print(__version__)
        return 0
    if args.command in ("install-windows", "uninstall-windows"):
        return _cmd_windows(args)
    settings = load_settings()
    if args.command == "migrate":
        return _cmd_migrate(settings)
    if args.command == "check":
        return _cmd_check(settings)
    if args.command == "network":
        return _cmd_network(settings, args.username or "status")
    if args.command == "reset-password":
        return _cmd_reset_password(settings, args.username or "", args.company or "main", args.password_file)
    return _cmd_serve(settings)


if __name__ == "__main__":
    sys.exit(main())
