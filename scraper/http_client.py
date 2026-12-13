"""Cliente HTTP liviano con encabezados de navegador y fallback a curl."""

from __future__ import annotations

import shutil
import subprocess
from typing import Optional

try:
    import requests
except ImportError:
    requests = None

from .config import REQUEST_TIMEOUT_SECONDS, USER_AGENT

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
}

_CURL_BIN = shutil.which("curl.exe") or shutil.which("curl")


def _fetch_with_curl(url: str, timeout: int) -> Optional[str]:
    if not _CURL_BIN:
        return None
    try:
        res = subprocess.run(
            [
                _CURL_BIN,
                "-s",
                "-L",
                "--compressed",
                "--max-time",
                str(timeout),
                "-A",
                USER_AGENT,
                "-H",
                "Accept-Language: es-AR,es;q=0.9,en;q=0.8",
                url,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=timeout + 3,
        )
        if res.returncode == 0 and res.stdout:
            return res.stdout
    except Exception:
        return None
    return None


def fetch_text(
    url: str,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
    session: Optional["requests.Session"] = None,
    prefer_curl: bool = False,
) -> Optional[str]:
    """Descarga HTML/XML como texto UTF-8 con manejo seguro de errores."""
    if prefer_curl:
        text = _fetch_with_curl(url, timeout)
        if text:
            return text

    if requests is not None:
        try:
            client = session or requests
            resp = client.get(
                url,
                headers=DEFAULT_HEADERS,
                timeout=timeout,
                allow_redirects=True,
            )
            if resp.status_code == 200 and resp.text:
                if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
                    resp.encoding = resp.apparent_encoding or "utf-8"
                return resp.text
            if resp.status_code in (403, 406, 429):
                return _fetch_with_curl(url, timeout)
            return None
        except Exception:
            return _fetch_with_curl(url, timeout)

    return _fetch_with_curl(url, timeout)
