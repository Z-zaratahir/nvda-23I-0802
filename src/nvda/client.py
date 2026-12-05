"""HTTP client for the instructor contract. The token is sent in a header and never logged."""
import math
from dataclasses import dataclass

import httpx

TIMEOUT = 5.0
MAX_RETRY_AFTER = 300.0


@dataclass(frozen=True)
class Reply:
    status: int | None  # None: transport error
    body: object = None
    raw: bytes = b""
    retry_after: float | None = None
    error: str | None = None


class MarketClient:
    def __init__(self, base_url: str, token: str, http: httpx.Client | None = None):
        self._http = http or httpx.Client(base_url=base_url, timeout=TIMEOUT)
        self._headers = {"Authorization": f"Bearer {token}"}

    def _call(self, method: str, path: str, **kwargs) -> Reply:
        headers = {**self._headers, **kwargs.pop("headers", {})}
        try:
            response = self._http.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as error:
            return Reply(None, error=type(error).__name__)
        try:
            body = response.json()
        except ValueError:
            body = None
        try:
            retry_after = float(response.headers["Retry-After"])
        except (KeyError, ValueError):
            retry_after = None
        if retry_after is not None:
            retry_after = (min(retry_after, MAX_RETRY_AFTER)
                           if math.isfinite(retry_after) and retry_after >= 0 else None)
        error = None
        if response.status_code >= 400:
            code = body.get("error_code") if isinstance(body, dict) else None
            error = f"http_{response.status_code}" + (f":{code}" if code else "")
        return Reply(response.status_code, body, response.content, retry_after, error)

    def session(self) -> Reply:
        return self._call("GET", "/v1/session")

    def bars(self, limit: int) -> Reply:
        return self._call("GET", "/v1/bars", params={"limit": limit})

    def post(self, path: str, payload: str) -> Reply:
        """Send the stored text unchanged so that a retry is byte-identical."""
        return self._call("POST", path, content=payload.encode("utf-8"),
                          headers={"Content-Type": "application/json"})
