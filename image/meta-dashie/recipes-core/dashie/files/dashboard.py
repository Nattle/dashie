"""Shared address policy and reachability checks for PC and kiosk."""
import http.client
import re
import ssl
from urllib.parse import urlsplit

DEFAULT_URL = "http://homeassistant.local:8123"
FALLBACK_URL = "http://homeassistant.local"


def endpoint(url):
    if len(url) > 512 or re.search(r'[^a-zA-Z0-9.:/_-]', url):
        raise ValueError("Use a short URL without credentials or query strings")
    u = urlsplit(url)
    if (u.scheme not in ("http", "https") or not u.hostname or (":" in u.netloc and not u.port)
            or len(u.hostname) > 253
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                   for label in u.hostname.removesuffix(".").split("."))):
        raise ValueError("Enter an HTTP or HTTPS address and optional port")
    return u.hostname, u.port or (443 if u.scheme == "https" else 80)


def reachable(url):
    host, port = endpoint(url)
    u = urlsplit(url)
    if u.scheme == "https":
        conn = http.client.HTTPSConnection(host, port, timeout=6, context=ssl.create_default_context())
    else:
        conn = http.client.HTTPConnection(host, port, timeout=6)
    try:
        conn.request("GET", u.path or "/")
        with conn.getresponse() as response:
            if not 200 <= response.status < 400 and response.status != 401:
                raise OSError(f"HTTP {response.status}")
    finally:
        conn.close()


def select_url(url):
    # Only the standard local address opts into port discovery.
    choices = (url, FALLBACK_URL) if url.rstrip("/") == DEFAULT_URL else (url,)
    for candidate in choices:
        try:
            reachable(candidate)
            return candidate
        except (OSError, http.client.HTTPException):
            if candidate == choices[-1]:
                raise
