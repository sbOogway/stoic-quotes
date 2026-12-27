"""Shared by schedule.py and sync.py: config, D1 and Postflare access."""
import json
import os
import shlex
import stat
import sys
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
        """The Threads account: (Postflare id, D1 id)."""
        wanted = self.config.get("POSTFLARE_ACCOUNT_ID")
        found = [a for a in self.postflare("GET", "/accounts")
                 if a["provider"] == "threads" and wanted in (None, "", a["id"])]
        if len(found) != 1:
            sys.exit(f"error: {len(found)} matching Threads accounts in Postflare, set POSTFLARE_ACCOUNT_ID to the right one")
        [account] = found
        username = account.get("username") or account["name"]
        if account["status"] != "active":
            sys.exit(f"error: @{username} needs attention in Postflare ({account['status']})")
        self.d1("INSERT OR IGNORE INTO accounts (platform, username) VALUES ('threads', ?)", username)
        rows, _ = self.d1("SELECT id FROM accounts WHERE platform = 'threads' AND username = ?", username)
        return account["id"], rows[0]["id"]


def sql_time(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
