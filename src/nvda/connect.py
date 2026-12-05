"""Live page with a pop-up that points the running agent at the instructor's server.

Off unless CONNECT_PASSWORD is set. The saved connection (including the token) lives only on the
state volume, readable by the service user, and is never logged or returned.
"""
import hmac
import json
import os
import time
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from nvda import config

FIELDS = ("market_api_url", "market_api_token", "session_id")


class Rejected(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def check_password(supplied: object) -> None:
    expected = os.environ.get("CONNECT_PASSWORD", "")
    if not expected:
        raise Rejected(404, "the connect page is not enabled")
    if not hmac.compare_digest(str(supplied or "").encode(), expected.encode()):
        time.sleep(1)  # slow down guessing
        raise Rejected(401, "wrong password")


def validate(body: dict) -> dict:
    values = {name: str(body.get(name) or "").strip() for name in FIELDS}
    if not all(values.values()) or any(len(v) > 500 for v in values.values()):
        raise Rejected(422, "URL, token and session ID are all required")
    try:  # refuse anything the HTTP client could not use, before it is saved
        parts = urlsplit(values["market_api_url"])
        _ = parts.port  # raises on a non-numeric or out-of-range port
        httpx.URL(values["market_api_url"])
        values["market_api_token"].encode("ascii")
    except (ValueError, httpx.InvalidURL) as error:
        raise Rejected(422, "the URL or token is not usable") from error
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.username:
        raise Rejected(422, "the URL must start with http:// or https:// and carry no password")
    return values


def apply(settings: config.Settings, values: dict) -> config.Settings:
    if not settings.roll_no:
        raise Rejected(409, "ROLL_NO is not set on the server")
    return replace(settings, mode="replay", api_url=values["market_api_url"].rstrip("/"),
                   token=values["market_api_token"], session_id=values["session_id"])


def path(state_dir: Path) -> Path:
    return state_dir / "connection.json"


def save(state_dir: Path, values: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    temporary = state_dir / "connection.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(values, handle)
    os.replace(temporary, path(state_dir))


def saved(state_dir: Path) -> dict | None:
    try:
        body = json.loads(path(state_dir).read_text(encoding="utf-8"))
        return validate(body) if isinstance(body, dict) else None
    except (OSError, ValueError):
        return None


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NVDA Market Intelligence</title>
<style>body{font-family:system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem}
pre{background:#f3f3f3;padding:1rem;overflow:auto}
input{display:block;width:100%;margin:.3rem 0 1rem}
button{padding:.5rem 1rem}</style></head><body>
<h1>NVDA Market Intelligence</h1>
<p>Research simulation, not investment advice.</p>
<button id="open">Connect to a prediction server</button>
<h2>Agent status</h2><pre id="status">loading</pre>
<h2>Latest prediction</h2><pre id="latest">loading</pre>
<dialog id="box"><form id="form">
<h2>Connection details</h2>
<label>Server URL<input name="market_api_url" type="url" required></label>
<label>API token<input name="market_api_token" type="password" required autocomplete="off"></label>
<label>Session ID<input name="session_id" required></label>
<label>Page password<input name="password" type="password" required></label>
<p id="note" role="alert"></p>
<button type="submit">Start predicting</button> <button type="button" id="close">Close</button>
</form></dialog>
<script>
const $=id=>document.getElementById(id);
$("open").onclick=()=>$("box").showModal(); $("close").onclick=()=>$("box").close();
$("form").onsubmit=async e=>{e.preventDefault(); $("note").textContent="Connecting...";
 const r=await fetch("connect",{method:"POST",headers:{"Content-Type":"application/json"},
  body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});
 const b=await r.json(); $("note").textContent=b.message;
 if(r.ok){e.target.reset(); setTimeout(()=>$("box").close(),1500)}};
async function show(id,url){const r=await fetch(url);
 $(id).textContent=JSON.stringify(await r.json(),null,2)}
function tick(){show("status","agent/status"); show("latest","prediction/latest")}
tick(); setInterval(tick,5000);
</script></body></html>
"""
