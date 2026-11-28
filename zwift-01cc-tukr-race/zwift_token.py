"""Mint a Zwift API bearer token from Chrome's Keycloak single sign-on cookies.

The script reuses the login of whoever is signed in to zwift.com in Chrome, so
no password or stored token is needed. Requires Chrome on macOS.
"""

import base64
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

COOKIES_DB = Path.home() / "Library/Application Support/Google/Chrome/Default/Cookies"
# Same OAuth client the zwift.com web app uses (see its __NEXT_DATA__).
KEYCLOAK = "https://secure.zwift.com/auth/realms/zwift/protocol/openid-connect"
CLIENT_ID = "zwift-public"
REDIRECT_URI = "https://www.zwift.com/settings/profile"


def _chrome_cookies(hosts):
    """Decrypt Chrome's cookies for the given hosts into a {name: value} dict."""
    password = subprocess.run(
        ["security", "find-generic-password", "-w", "-s", "Chrome Safe Storage"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    key = hashlib.pbkdf2_hmac("sha1", password.encode(), b"saltysalt", 1003, 16)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "Cookies"
        shutil.copy(COOKIES_DB, copy)  # Chrome keeps the live database locked.
        con = sqlite3.connect(copy)
        version = int(con.execute("select value from meta where key = 'version'").fetchone()[0])
        placeholders = ",".join("?" * len(hosts))
        rows = con.execute(
            f"select name, encrypted_value from cookies where host_key in ({placeholders})", hosts
        ).fetchall()
        con.close()
    cookies = {}
    for name, enc in rows:
        decryptor = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).decryptor()
        plain = decryptor.update(enc[3:]) + decryptor.finalize()
        plain = plain[:-plain[-1]]  # strip PKCS#7 padding
        if version >= 24:
            plain = plain[32:]  # newer Chrome prefixes the SHA-256 of the host
        cookies[name] = plain.decode()
    return cookies


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)


def access_token():
    """Bearer token for the Zwift API, via the OAuth code+PKCE flow and Chrome's SSO session."""
    cookies = _chrome_cookies(["secure.zwift.com", ".zwift.com"])
    if "KEYCLOAK_IDENTITY" not in cookies:
        raise RuntimeError("Not signed in to zwift.com in Chrome; open zwift.com and sign in.")
    cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items())

    verifier = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    auth_url = KEYCLOAK + "/auth?" + urllib.parse.urlencode({
        "client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI, "response_type": "code",
        "scope": "openid", "code_challenge": challenge, "code_challenge_method": "S256",
        "state": "s", "nonce": "n",
    })
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(auth_url, headers={"Cookie": cookie_header, "User-Agent": "Mozilla/5.0"})
    try:
        opener.open(req)
        raise RuntimeError("zwift.com session expired; reopen zwift.com in Chrome to refresh it.")
    except urllib.error.HTTPError as e:
        if not 300 <= e.code < 400:
            raise RuntimeError(f"Zwift authorize failed: HTTP {e.code}") from e
        location = e.headers.get("Location", "")
    code = urllib.parse.parse_qs(urllib.parse.urlparse(location).query).get("code", [""])[0]
    if not code:
        raise RuntimeError("zwift.com session expired; reopen zwift.com in Chrome to refresh it.")

    data = urllib.parse.urlencode({
        "grant_type": "authorization_code", "client_id": CLIENT_ID, "code": code,
        "redirect_uri": REDIRECT_URI, "code_verifier": verifier,
    }).encode()
    with urllib.request.urlopen(KEYCLOAK + "/token", data) as resp:
        return json.load(resp)["access_token"]
