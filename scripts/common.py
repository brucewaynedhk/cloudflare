from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TIMEOUT = 30


def load_dotenv(root: Path = ROOT, allowed_keys=None) -> dict[str, str]:
    env = os.environ.copy()
    env_file = root / ".env"
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, value = stripped.partition("=")
            key = key.strip()
            if allowed_keys is not None and key not in allowed_keys:
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            env.setdefault(key, value)
    return env


def get_env(name: str, root: Path = ROOT) -> str:
    val = load_dotenv(root, {name}).get(name)
    if not val:
        raise RuntimeError(f"Missing {name}")
    return val


def cf_request(
    token: str,
    method: str,
    path_or_url: str,
    payload: dict | None = None,
    params: dict | None = None,
    timeout: int = DEFAULT_TIMEOUT,
):
    url = path_or_url if path_or_url.startswith("https://") else f"https://api.cloudflare.com/client/v4/{path_or_url.lstrip('/')}"
    if params:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{urllib.parse.urlencode(params)}"
    headers = {"Authorization": f"Bearer {token}"}
    data_bytes = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data_bytes = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"Cloudflare API HTTP {err.code} on {method} {url}: {body}") from err
    if not data.get("success"):
        raise RuntimeError(f"Cloudflare API error on {method} {url}: {data.get('errors')}")
    return data["result"]


def cf_get(token: str, path_or_url: str, params: dict | None = None, timeout: int = DEFAULT_TIMEOUT):
    return cf_request(token, "GET", path_or_url, params=params, timeout=timeout)


def cf_patch(token: str, path_or_url: str, payload: dict, timeout: int = DEFAULT_TIMEOUT):
    return cf_request(token, "PATCH", path_or_url, payload=payload, timeout=timeout)


def cf_get_zone(token: str, domain: str):
    zones = cf_get(token, "zones", {"name": domain})
    return next((z for z in zones if z.get("name") == domain), None)
