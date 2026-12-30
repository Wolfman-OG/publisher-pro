"""Talks to the API server over HTTP."""

from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

log = logging.getLogger(__name__)

DEFAULT_SERVER_URL = "http://127.0.0.1:8765"


class ApiError(Exception):
    """A readable error for showing to the user."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ServerUnreachable(ApiError):
    pass


class ApiClient:
    def __init__(self, base_url: str = DEFAULT_SERVER_URL, timeout: float = 10.0,
                 transport: Optional[httpx.BaseTransport] = None, pinned_pem: Optional[str] = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.pinned_pem = pinned_pem
        self.timeout = timeout
        self._transport = transport
        self.token: Optional[str] = None
        self.company_id: str = "main"  # which company file (X-Company header)
        self.user: Optional[dict] = None
        self.company: Optional[dict] = None
        self._http = self._make_http()

    def _make_http(self) -> httpx.Client:
        verify = True
        if self.base_url.startswith("https://") and self.pinned_pem:
            from shared.tls import pinned_context

            verify = pinned_context(self.pinned_pem)  # trust only this server's certificate
        # trust_env=False: never send local traffic through a system proxy.
        return httpx.Client(base_url=self.base_url, timeout=self.timeout, transport=self._transport,
                            trust_env=False, verify=verify)

    def reconfigure(self, base_url: str, pinned_pem: Optional[str] = None) -> None:
        """Point at another server (Connect to another computer)."""
        self._http.close()
        self.base_url = base_url.rstrip("/")
        self.pinned_pem = pinned_pem
        self.token = None
        self.company_id = "main"
        self._http = self._make_http()

    @property
    def is_remote(self) -> bool:
        from urllib.parse import urlparse

        return (urlparse(self.base_url).hostname or "") not in ("127.0.0.1", "localhost", "::1")

    def close(self) -> None:
        self._http.close()

    # -- low level -----------------------------------------------------------
    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = kwargs.pop("headers", {})
        headers["X-Company"] = self.company_id
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            response = self._http.request(method, path, headers=headers, **kwargs)
        except httpx.TransportError as exc:
            log.warning("Server unreachable at %s: %s", self.base_url, exc)
            if "CERTIFICATE_VERIFY_FAILED" in str(exc):
                raise ServerUnreachable(
                    f"The server at {self.base_url} has a different security certificate from the one you "
                    "trusted. If its certificate was renewed, connect to it again; otherwise ask your "
                    "administrator."
                ) from exc
            raise ServerUnreachable(
                f"Cannot reach the accounting server at {self.base_url}."
            ) from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text or response.reason_phrase
            raise ApiError(str(detail), response.status_code)
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    # -- generic helpers used by the screens -------------------------------
    def get(self, path: str, **params: Any) -> Any:
        params = {k: v for k, v in params.items() if v is not None}
        return self._request("GET", path, params=params)

    def post(self, path: str, body: Any = None, timeout: Optional[float] = None) -> Any:
        extra = {"timeout": timeout} if timeout else {}   # for slow jobs, such as making a company
        return self._request("POST", path, json=body if body is not None else {}, **extra)

    def delete(self, path: str) -> Any:
        return self._request("DELETE", path)

    def put(self, path: str, body: Any) -> Any:
        return self._request("PUT", path, json=body)

    def get_bytes(self, path: str, **params: Any) -> bytes:
        """For PDFs and backup files."""
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        headers["X-Company"] = self.company_id
        try:
            response = self._http.get(path, params=params, headers=headers, timeout=120)
        except httpx.TransportError as exc:
            raise ServerUnreachable(f"Cannot reach the accounting server at {self.base_url}.") from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise ApiError(str(detail), response.status_code)
        return response.content

    def post_bytes(self, path: str, body: Any) -> bytes:
        """POST that returns a file (a PDF preview)."""
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        headers["X-Company"] = self.company_id
        try:
            response = self._http.post(path, json=body, headers=headers, timeout=120)
        except httpx.TransportError as exc:
            raise ServerUnreachable(f"Cannot reach the accounting server at {self.base_url}.") from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise ApiError(str(detail), response.status_code)
        return response.content

    # -- endpoints -----------------------------------------------------------
    def health(self) -> dict:
        try:
            return self._request("GET", "/api/health")
        except ApiError as exc:
            if exc.status_code == 503:
                raise ApiError("The server is running but cannot reach its database.", 503) from exc
            raise

    def companies(self) -> list[dict]:
        return self._request("GET", "/api/companies")

    def needs_setup(self) -> bool:
        return bool(self._request("GET", "/api/setup/status")["needs_setup"])

    def setup(self, company: dict, admin: dict) -> None:
        self._request("POST", "/api/setup", json={"company": company, "admin": admin})

    def login(self, username: str, password: str) -> dict:
        data = self._request("POST", "/api/auth/login", json={"username": username, "password": password})
        self.token = data["token"]
        self.user = data["user"]
        self.company = data["company"]
        return data

    def me(self) -> dict:
        return self._request("GET", "/api/auth/me")

    def change_password(self, current: str, new: str) -> None:
        self._request("POST", "/api/auth/change-password",
                      json={"current_password": current, "new_password": new})

    def logout(self) -> None:
        if self.token:
            try:
                self._request("POST", "/api/auth/logout")
            except ApiError as exc:  # already expired or server down: still log out locally
                log.info("Logout request failed: %s", exc)
        self.token = None
        self.user = None
        self.company = None
