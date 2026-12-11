#!/usr/bin/env python3
"""Stand-in for Auth0, used only by the forum's end-to-end tests.

Implements just enough of /authorize and /oauth/token to drive phpBB's
OAuth sign-in, and is stricter than Auth0 where that helps the tests:
it insists on PKCE (S256), checks the code verifier, refuses reused or
expired codes and requires an exact callback-URL match.

The test driver chooses who "signs in" next with POST /_test/identity and
reads what the forum sent with GET /_test/log. ID tokens are not signed:
the forum takes them straight from the token endpoint and does not check
signatures (OpenID Connect Core 3.1.3.7).
"""

import argparse
import base64
import hashlib
import json
import secrets
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
STATE = {
    "identity": {},
    "codes": {},
    "authorize": [],
    "token": [],
}
CONFIG = {}


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_id_token(claims):
    header = {"alg": "RS256", "typ": "JWT", "kid": "e2e"}
    return ".".join(
        [
            b64url(json.dumps(header).encode()),
            b64url(json.dumps(claims).encode()),
            b64url(b"not-signed"),
        ]
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "fake-auth0"

    def log_message(self, fmt, *args):
        if CONFIG.get("verbose"):
            super().log_message(fmt, *args)

    def send_json(self, status, body):
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length).decode() if length else ""

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query, keep_blank_values=True))
        if url.path == "/authorize":
            self.authorize(query)
        elif url.path == "/_test/log":
            with LOCK:
                self.send_json(200, {"authorize": STATE["authorize"], "token": STATE["token"]})
        else:
            self.send_json(404, {"error": "not_found"})

    def do_POST(self):
        url = urllib.parse.urlsplit(self.path)
        body = self.read_body()
        if url.path == "/oauth/token":
            self.token(dict(urllib.parse.parse_qsl(body, keep_blank_values=True)))
        elif url.path == "/_test/identity":
            with LOCK:
                STATE["identity"] = json.loads(body or "{}")
            self.send_json(200, {"ok": True})
        elif url.path == "/_test/reset":
            with LOCK:
                STATE["authorize"].clear()
                STATE["token"].clear()
            self.send_json(200, {"ok": True})
        else:
            self.send_json(404, {"error": "not_found"})

    def authorize(self, q):
        with LOCK:
            STATE["authorize"].append(q)
            identity = dict(STATE["identity"])

        if q.get("client_id") != CONFIG["client_id"]:
            return self.send_json(400, {"error": "unknown client"})
        if q.get("redirect_uri") not in CONFIG["callbacks"]:
            return self.send_json(400, {"error": "Callback URL mismatch", "redirect_uri": q.get("redirect_uri")})
        if q.get("response_type") != "code" or not q.get("state"):
            return self.send_json(400, {"error": "invalid_request"})
        if q.get("code_challenge_method") != "S256" or not q.get("code_challenge"):
            return self.send_json(400, {"error": "PKCE required by this fake"})

        sep = "&" if "?" in q["redirect_uri"] else "?"
        if identity.get("error"):
            params = {"error": identity["error"], "error_description": "refused by test", "state": q["state"]}
            return self.redirect(q["redirect_uri"] + sep + urllib.parse.urlencode(params))

        now = int(time.time())
        fresh_login = q.get("prompt") == "login" or q.get("max_age") == "0"
        if fresh_login and not identity.get("stale_auth_time"):
            auth_time = now
        else:
            auth_time = now - int(identity.get("sso_age", 3600))

        code = secrets.token_urlsafe(24)
        with LOCK:
            STATE["codes"][code] = {
                "redirect_uri": q["redirect_uri"],
                "challenge": q["code_challenge"],
                "identity": identity,
                "auth_time": auth_time,
                "issued": now,
                "used": False,
            }
        self.redirect(q["redirect_uri"] + sep + urllib.parse.urlencode({"code": code, "state": q["state"]}))

    def token(self, form):
        with LOCK:
            STATE["token"].append({k: v for k, v in form.items() if k != "client_secret"})
            grant = STATE["codes"].get(form.get("code", ""))
            if grant and not grant["used"]:
                grant["used"] = True
            elif grant:
                grant = "reused"

        if form.get("grant_type") != "authorization_code":
            return self.send_json(400, {"error": "unsupported_grant_type"})
        if form.get("client_id") != CONFIG["client_id"] or form.get("client_secret") != CONFIG["client_secret"]:
            return self.send_json(401, {"error": "access_denied", "error_description": "bad client credentials"})
        if grant is None or grant == "reused" or time.time() - grant["issued"] > 60:
            return self.send_json(403, {"error": "invalid_grant", "error_description": "bad code"})
        if form.get("redirect_uri") != grant["redirect_uri"]:
            return self.send_json(403, {"error": "invalid_grant", "error_description": "redirect_uri differs"})
        verifier = form.get("code_verifier", "")
        if b64url(hashlib.sha256(verifier.encode()).digest()) != grant["challenge"]:
            return self.send_json(403, {"error": "invalid_grant", "error_description": "PKCE verification failed"})

        identity = grant["identity"]
        now = int(time.time())
        claims = {
            "iss": CONFIG["issuer"],
            "aud": CONFIG["client_id"],
            "iat": now,
            "exp": now + 36000,
            "sub": identity.get("sub", "auth0|nobody"),
            "auth_time": grant["auth_time"],
        }
        for name in ("email", "email_verified", "nickname", "name"):
            if name in identity:
                claims[name] = identity[name]
        if "roles" in identity:
            claims[CONFIG["roles_claim"]] = identity["roles"]
        claims.update(identity.get("id_token_overrides", {}))

        self.send_json(
            200,
            {
                "access_token": secrets.token_urlsafe(16),
                "id_token": make_id_token(claims),
                "token_type": "Bearer",
                "expires_in": 86400,
                "scope": "openid email profile",
            },
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--client-secret", required=True)
    parser.add_argument("--callback", action="append", required=True)
    parser.add_argument("--roles-claim", default="https://trigpointing.uk/roles")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    CONFIG.update(
        issuer=args.issuer,
        client_id=args.client_id,
        client_secret=args.client_secret,
        callbacks=set(args.callback),
        roles_claim=args.roles_claim,
        verbose=args.verbose,
    )

    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(args.cert, args.key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
