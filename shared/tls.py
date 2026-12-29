"""Checking a network-mode server by its certificate fingerprint (used by both
the server and the desktop app)."""

from __future__ import annotations

import hashlib
import socket
import ssl
from pathlib import Path


def fingerprint(pem: str) -> str:
    """SHA-256 of the certificate, grouped for reading aloud: 'AB12 CD34 …' (16 groups)."""
    der = ssl.PEM_cert_to_DER_cert(pem)
    digest = hashlib.sha256(der).hexdigest().upper()
    return " ".join(digest[i:i + 4] for i in range(0, len(digest), 4))


def fingerprint_file(cert_path: Path) -> str:
    return fingerprint(Path(cert_path).read_text(encoding="ascii"))


def pinned_context(pem: str) -> ssl.SSLContext:
    """Trust exactly this certificate and nothing else. The host name isn't checked
    (the address may change on a home or office network); the pin is what matters."""
    ctx = ssl.create_default_context(cadata=pem)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def fetch_certificate(host: str, port: int, timeout: float = 8.0) -> str:
    """The certificate a server presents, before we decide whether to trust it."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            der = tls.getpeercert(binary_form=True)
    return ssl.DER_cert_to_PEM_cert(der)
