#!/usr/bin/env python3
"""Call Mattia's self-hosted Postflare API. Usage: postflare.py METHOD /api/path [json-body]"""
import json
import sys
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

HOST = "postflare.mattiapapaccioli.com"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        f"https://{HOST}{path}", data=data, method=method,
        headers={"content-type": "application/json", "user-agent": "muse-postflare-client/1.0"} if data
        else {"user-agent": "muse-postflare-client/1.0"},
    )
    add_surrogate_to_request(request, "custom.postflare", allowed_hosts=[HOST])
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=60) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as err:
        raise SystemExit(f"HTTP {err.code}: {err.read().decode(errors='replace')[:500]}")


if __name__ == "__main__":
    method, path = sys.argv[1], sys.argv[2]
    body = json.loads(sys.argv[3]) if len(sys.argv) > 3 else None
    print(json.dumps(call(method, path, body), indent=2))
