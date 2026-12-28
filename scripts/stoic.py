"""Shared by schedule.py and sync.py: config, D1 and Postflare access."""
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

KEYS = ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_API_TOKEN", "POSTFLARE_URL", "POSTFLARE_API_KEY")


class HttpError(Exception):
    def __init__(self, code, message):
        super().__init__(f"HTTP {code}: {message}")
        self.code = code


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # would send the token to another address
        return None


def wrangler_token():
    """The token of the local wrangler login (short-lived, so fetched on every run), or None."""
    try:
        res = subprocess.run(["wrangler", "auth", "token", "--json"], capture_output=True, text=True, timeout=60)
        return json.loads(res.stdout).get("token") if res.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def load_config():
    path = Path(os.environ.get("STOIC_CONFIG", Path.home() / ".config/stoic-quotes/env"))
    config = {}
    if path.exists():
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            sys.exit(f"error: {path} holds tokens: run chmod 600 on it")
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.lstrip().startswith("#"):
                config[key.strip()] = " ".join(shlex.split(value, comments=True))
    config.update({k: v for k, v in os.environ.items() if k.startswith(("CF_", "POSTFLARE_"))})
    if not config.get("CF_API_TOKEN"):
        config["CF_API_TOKEN"] = wrangler_token()
    missing = [k for k in KEYS if not config.get(k)]
    if missing:
        sys.exit(f"error: {', '.join(missing)} not set in {path} (see env.example)")
    return config


def request(token, method, url, body=None):
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "stoic-quotes"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as res:
            return json.load(res)
    except urllib.error.HTTPError as err:
        raise HttpError(err.code, err.read().decode(errors="replace")[:500]) from None


class Client:
    def __init__(self, config):
        self.config = config
        base = config.get("CF_API_BASE", "https://api.cloudflare.com/client/v4")
        self.d1_url = f"{base}/accounts/{config['CF_ACCOUNT_ID']}/d1/database/{config['CF_D1_DATABASE_ID']}/query"

    def d1(self, sql, *params):
        """Runs one statement; returns (rows, number of changed rows)."""
        res = request(self.config["CF_API_TOKEN"], "POST", self.d1_url, {"sql": sql, "params": [str(p) for p in params]})
        if not res.get("success"):
            raise RuntimeError(f"D1: {res.get('errors')}")
        return res["result"][0]["results"], res["result"][0]["meta"]["changes"]

    def postflare(self, method, path, body=None):
        return request(self.config["POSTFLARE_API_KEY"], method, f"{self.config['POSTFLARE_URL'].rstrip('/')}/api{path}", body)

    def account(self):
        """The Postflare id of the Threads account."""
        wanted = self.config.get("POSTFLARE_ACCOUNT_ID")
        found = [a for a in self.postflare("GET", "/accounts")
                 if a["provider"] == "threads" and wanted in (None, "", a["id"])]
        if len(found) != 1:
            sys.exit(f"error: {len(found)} matching Threads accounts in Postflare, set POSTFLARE_ACCOUNT_ID to the right one")
        if found[0]["status"] != "active":
            sys.exit(f"error: the Threads account needs attention in Postflare ({found[0]['status']})")
        return found[0]["id"]


def same_words(text):
    """The words of a text without case, accents and punctuation: equal for two versions of one sentence."""
    text = unicodedata.normalize("NFKD", text).lower().replace("'", "").replace("\u2019", "")
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c))))


def sql_time(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
