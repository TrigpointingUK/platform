#!/usr/bin/env python3
"""Sign-in scenarios for the forum e2e stack. Run through run.sh."""

import argparse
import email.utils
import json
import os
import re
import subprocess
import sys
import time
import traceback
import urllib.parse
from html.parser import HTMLParser
from http.cookies import SimpleCookie

import requests

PROVIDER = "auth.provider.oauth.service.auth0"
LOGIN_START = f"/ucp.php?mode=login&login=external&oauth_service={PROVIDER}"
CALLBACK = f"https://forum.test/ucp.php?mode=login&login=external&oauth_service={PROVIDER}"
COOKIE = "phpbb_e2e"
ARGS = None
IDS = {}

# Messages from language/en/common.php
MSG = {
    "state": "Your sign-in expired or was started in another tab",
    "unverified": "Please verify your email address before signing in",
    "founder_email": "belongs to a forum administrator account",
    "already_linked": "already belongs to a forum account that signs in with a different",
    "inactive": "Your forum account has been deactivated",
    "failed": "signing in did not work",
    "cancelled": "did not complete",
    "founders_only": "only for emergency administrator accounts",
    "reauth_failed": "needs you to confirm your identity again",
    "page_closed": "This page is not available",
    "email_closed": "You cannot change your forum email address here",
}


class Browser:
    """Just enough browser: cookies for forum.test, manual redirects, proxy headers."""

    def __init__(self, ip="198.51.100.7"):
        self.cookies = {}
        self.ip = ip
        self.user_agent = "Mozilla/5.0 (X11; Linux x86_64) tuk-forum-e2e"

    def fetch(self, url, method="GET", data=None):
        url = urllib.parse.urljoin("https://forum.test/", url)
        parts = urllib.parse.urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        headers = {"User-Agent": self.user_agent}

        if parts.netloc == "forum.test":
            # What Cloudflare and the load balancer add in production
            headers.update({"Host": "forum.test", "X-Forwarded-Proto": "https", "CF-Connecting-IP": self.ip})
            if self.cookies:
                headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
            request = requests.Request(method, ARGS.forum + path, data=data, headers=headers).prepare()
            request.url = ARGS.forum + path  # requests decodes escapes such as %5F; send them as written
            response = requests.Session().send(request, allow_redirects=False, timeout=30)
            for raw in response.raw.headers.getlist("Set-Cookie"):
                self.store_cookie(raw)
            location = response.headers.get("Location", "")
            if location.startswith("http://"):
                raise AssertionError(f"plain-http redirect from {url}: {location}")
        elif parts.netloc == ARGS.auth_host:
            response = requests.request(
                method, ARGS.auth + path, data=data, headers=headers, allow_redirects=False, timeout=30, verify=ARGS.ca
            )
        else:
            raise AssertionError(f"request to unexpected host: {url}")

        response.logical_url = url
        return response

    def follow(self, url, method="GET", data=None, max_hops=12):
        hops = []
        response = self.fetch(url, method, data)
        hops.append(response)
        while response.status_code in (301, 302, 303, 307) and "Location" in response.headers:
            if len(hops) > max_hops:
                raise AssertionError("redirect loop: " + " -> ".join(h.logical_url for h in hops[-5:]))
            response = self.fetch(urllib.parse.urljoin(response.logical_url, response.headers["Location"]))
            hops.append(response)
        return response, hops

    def store_cookie(self, raw):
        jar = SimpleCookie()
        jar.load(raw)
        for name, morsel in jar.items():
            expired = morsel.value == ""
            if morsel["expires"]:
                try:
                    stamp = email.utils.parsedate_to_datetime(morsel["expires"].replace("-", " ")).timestamp()
                    expired = expired or stamp < time.time()
                except (TypeError, ValueError):
                    pass
            if expired:
                self.cookies.pop(name, None)
            else:
                self.cookies[name] = morsel.value

    @property
    def sid(self):
        return self.cookies.get(f"{COOKIE}_sid", "")


class Forms(HTMLParser):
    """Collects forms: id -> {action, fields}."""

    def __init__(self, html_text):
        super().__init__()
        self.forms = {}
        self.current = None
        self.feed(html_text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.current = {"action": attrs.get("action", ""), "fields": {}}
            self.forms[attrs.get("id") or f"form{len(self.forms)}"] = self.current
        elif tag == "input" and self.current is not None and attrs.get("name"):
            if attrs.get("type") not in ("checkbox", "submit"):
                self.current["fields"][attrs["name"]] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None


# --- helpers -----------------------------------------------------------------


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def sql(query):
    result = subprocess.run(
        ["docker", "exec", "-e", f"MYSQL_PWD={os.environ['DB_PASS']}", ARGS.mysql,
         "mysql", "-N", "-B", "-uphpbb", "phpbb", "-e", query],
        capture_output=True, text=True, check=True,
    )
    return [line.split("\t") for line in result.stdout.splitlines() if line]


def sql_value(query):
    rows = sql(query)
    return rows[0][0] if rows else None


def set_config(**settings):
    pairs = [str(item) for pair in settings.items() for item in pair]
    subprocess.run(
        ["docker", "exec", "-u", "www-data", ARGS.forum_container, "php", "/e2e/set_config.php", *pairs],
        capture_output=True, text=True, check=True,
    )


def as_identity(**claims):
    requests.post(f"{ARGS.auth}/_test/identity", json=claims, verify=ARGS.ca, timeout=10).raise_for_status()


def auth_log():
    return requests.get(f"{ARGS.auth}/_test/log", verify=ARGS.ca, timeout=10).json()


def identity(sub, email_address, roles=(), verified=True, nickname=None, **extra):
    claims = {"sub": sub, "email": email_address, "email_verified": verified,
              "nickname": nickname if nickname is not None else email_address.split("@")[0],
              "roles": list(roles)}
    claims.update(extra)
    as_identity(**claims)


def session(browser):
    """Make a request, then report who the session belongs to."""
    browser.follow("/viewforum.php?f=2")
    rows = sql(
        "SELECT session_user_id, session_admin, session_autologin, session_ip FROM phpbb_sessions "
        f"WHERE session_id = '{re.sub('[^0-9a-f]', '', browser.sid)}'"
    )
    check(rows, "no session row for the browser's sid")
    user_id, admin, autologin, ip = rows[0]
    return {"user_id": int(user_id), "admin": admin == "1", "autologin": autologin == "1", "ip": ip}


def sign_in(browser, redirect=None):
    url = LOGIN_START + (f"&redirect={urllib.parse.quote(redirect, safe='')}" if redirect else "")
    return browser.follow(url)


def is_admin_member(user_id):
    return sql_value(
        "SELECT COUNT(*) FROM phpbb_user_group ug JOIN phpbb_groups g ON g.group_id = ug.group_id "
        f"WHERE g.group_name = 'ADMINISTRATORS' AND ug.user_id = {int(user_id)}"
    ) == "1"


def mapped_user(sub):
    value = sql_value(
        f"SELECT user_id FROM phpbb_oauth_accounts WHERE provider = '{PROVIDER}' AND oauth_provider_id = '{sub}'"
    )
    return int(value) if value else None


def stop_at_callback(browser):
    """Start an Auth0 sign-in and return the callback URL Auth0 sends back, without visiting it."""
    response = browser.fetch(LOGIN_START)
    check(response.status_code == 302, f"sign-in start returned {response.status_code}")
    authorize = response.headers["Location"]
    response = browser.fetch(authorize)
    check(response.status_code == 302, f"fake Auth0 refused: {response.text[:200]}")
    return response.headers["Location"]


def password_login(browser, username, password):
    """Use the break-glass form as a browser without JavaScript would."""
    page = browser.fetch("/ucp.php?mode=login&local=1")
    check(page.status_code == 200, f"break-glass page returned {page.status_code}")
    form = Forms(page.text).forms["login"]
    action = urllib.parse.urljoin(page.logical_url, form["action"].replace("&amp;", "&"))
    check("local=1" in action, f"break-glass form posts to {action}, which Apache sends to Auth0")
    fields = dict(form["fields"], username=username, password=password, login="Login")
    time.sleep(1.1)  # phpBB rejects a form posted in the same second it was served
    return browser.follow(action, "POST", fields)


# --- scenarios ---------------------------------------------------------------


def test_proxy_headers_ip_and_redirects():
    browser = Browser(ip="203.0.113.10")
    response, _ = browser.follow("/viewforum.php?f=2")
    check(response.status_code == 200, f"forum page returned {response.status_code}")
    check(response.headers.get("X-Frame-Options") == "SAMEORIGIN", "X-Frame-Options missing")
    check("frame-ancestors 'self'" in response.headers.get("Content-Security-Policy", ""), "CSP frame-ancestors missing")
    check(response.headers.get("X-Content-Type-Options") == "nosniff", "nosniff missing")
    check("X-Powered-By" not in response.headers, "X-Powered-By still sent")
    check(session(browser)["ip"] == "203.0.113.10", "phpBB did not take the visitor IP from CF-Connecting-IP")

    response = browser.fetch("/ucp.php?mode=login&redirect=viewtopic.php%3Ft%3D1")
    check(response.status_code == 302, "native login page not redirected")
    location = response.headers["Location"]
    check(location.startswith("https://forum.test/ucp.php?"), f"redirect is not absolute https: {location}")
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)
    check(query.get("mode") == ["login"] and query.get("oauth_service") == [PROVIDER], f"bad redirect {location}")

    for blocked in ("register", "sendpassword", "login_link"):
        check(browser.fetch(f"/ucp.php?mode={blocked}").status_code == 403, f"mode={blocked} not blocked")
    for script in ("ext_diag.php", "ext_auth0_diag.php", "debug_oauth.php", "clear_container_cache.php"):
        check(browser.fetch(f"/{script}").status_code == 404, f"{script} is still served")


def test_auth0_sign_in_returns_to_page():
    identity("auth0|alice", "alice@example.org")
    browser = Browser()
    browser.follow("/viewforum.php?f=2")

    start = browser.fetch(LOGIN_START + "&redirect=viewtopic.php%3Ft%3D1")
    authorize = urllib.parse.urlsplit(start.headers["Location"])
    params = dict(urllib.parse.parse_qsl(authorize.query))
    check(authorize.netloc == ARGS.auth_host and authorize.path == "/authorize", f"not sent to Auth0: {authorize}")
    check(re.fullmatch("[0-9a-f]{64}", params.get("state", "")), f"weak or missing state: {params.get('state')}")
    check(params.get("code_challenge_method") == "S256" and params.get("code_challenge"), "no PKCE challenge")
    check(params.get("redirect_uri") == CALLBACK, f"redirect_uri {params.get('redirect_uri')}")
    check(params.get("scope") == "openid email profile", f"scope {params.get('scope')}")
    stored = sql_value(f"SELECT COUNT(*) FROM phpbb_oauth_states WHERE oauth_state = '{params['state']}'")
    check(stored == "1", "state not stored against the session")

    response, _ = browser.follow(start.headers["Location"])
    check(urllib.parse.urlsplit(response.logical_url).path == "/viewtopic.php", f"landed on {response.logical_url}")
    check("t=1" in response.logical_url, f"did not return to the topic: {response.logical_url}")

    info = session(browser)
    check(info["user_id"] == IDS["alice"], f"signed in as {info['user_id']}, not alice")
    check(not info["autologin"], "session persistent although the board disallows it")
    check(sql_value(f"SELECT COUNT(*) FROM phpbb_oauth_states WHERE oauth_state = '{params['state']}'") == "0",
          "state not consumed")
    check(sql_value("SELECT COUNT(*) FROM phpbb_oauth_tokens") == "0", "Auth0 tokens were stored")
    check(auth_log()["token"][-1].get("code_verifier"), "token request carried no PKCE verifier")


def test_phpbb_oauth_button_uses_registered_callback():
    identity("auth0|alice", "alice@example.org")
    browser = Browser()
    start = browser.fetch("/ucp.php?mode=login&login=external&oauth_service=auth0")
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(start.headers["Location"]).query))
    check(params.get("redirect_uri") == CALLBACK, f"short service name gave redirect_uri {params.get('redirect_uri')}")
    browser.follow(start.headers["Location"])
    check(session(browser)["user_id"] == IDS["alice"], "sign-in through phpBB's own button failed")


def test_login_csrf_is_refused():
    identity("auth0|alice", "alice@example.org")
    attacker = Browser(ip="192.0.2.66")
    callback = stop_at_callback(attacker)

    victim = Browser(ip="198.51.100.20")
    victim.follow("/viewforum.php?f=2")
    response, _ = victim.follow(callback)
    check(MSG["state"] in response.text, "attacker's callback was not refused for the victim")
    check(session(victim)["user_id"] == 1, "victim was signed in to the attacker's account")

    # Missing state, then the real state once it has been spent
    callback = stop_at_callback(victim)
    without_state = re.sub(r"&state=[^&]*", "", callback)
    response, _ = victim.follow(without_state)
    check(MSG["state"] in response.text, "callback without state was accepted")
    response, _ = victim.follow(callback)
    check(MSG["state"] in response.text, "state was usable after a failed attempt")
    check(session(victim)["user_id"] == 1, "victim signed in")


def test_stolen_code_is_useless_with_pkce():
    identity("auth0|alice", "alice@example.org")
    victim = Browser(ip="198.51.100.21")
    victim_code = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(stop_at_callback(victim)).query))["code"]

    identity("auth0|agent", "agent@example.org", roles=["api-admin"])
    attacker = Browser(ip="192.0.2.67")
    own_callback = stop_at_callback(attacker)
    injected = re.sub(r"code=[^&]*", "code=" + victim_code, own_callback)
    response, _ = attacker.follow(injected)
    check(MSG["failed"] in response.text, "injected code was accepted")
    check(session(attacker)["user_id"] == 1, "attacker signed in with a stolen code")


def test_unverified_email_never_links():
    identity("auth0|mallory", "bob@example.org", verified=False, nickname="mallory")
    browser = Browser()
    response, hops = sign_in(browser)
    check(MSG["unverified"] in response.text, "unverified email was not refused")
    check(len(hops) <= 4, "refusal bounced back to Auth0")
    check(mapped_user("auth0|mallory") is None, "unverified identity was linked")
    check(sql_value("SELECT COUNT(*) FROM phpbb_users WHERE username_clean = 'mallory'") == "0", "account created")
    check(session(browser)["user_id"] == 1, "signed in with an unverified email")


def test_verified_email_links_existing_account():
    identity("auth0|bob-new", "Bob@Example.org", nickname="bobby")
    browser = Browser()
    sign_in(browser)
    check(session(browser)["user_id"] == IDS["bob"], "verified email did not reach bob's account")
    check(mapped_user("auth0|bob-new") == IDS["bob"], "link not stored")


def test_founder_and_linked_accounts_are_never_taken_by_email():
    identity("auth0|eve", "founder@example.org", nickname="eve")
    browser = Browser()
    response, _ = sign_in(browser)
    check(MSG["founder_email"] in response.text, "founder account offered for linking")
    check(mapped_user("auth0|eve") is None and session(browser)["user_id"] == 1, "founder account taken")

    identity("auth0|alice-google", "alice@example.org", nickname="alice2")
    browser = Browser()
    response, _ = sign_in(browser)
    check(MSG["already_linked"] in response.text, "second identity silently re-linked alice")
    check(mapped_user("auth0|alice-google") is None and session(browser)["user_id"] == 1, "alice re-linked")
    check(mapped_user("auth0|alice") == IDS["alice"], "alice's own link changed")


def test_new_members_get_accounts_without_exposing_email():
    identity("auth0|newbie", "newbie@example.org", nickname="newbie")
    browser = Browser()
    sign_in(browser)
    user_id = session(browser)["user_id"]
    check(user_id == mapped_user("auth0|newbie") and user_id > 1, "new member not created and linked")
    groups = {row[0] for row in sql(
        "SELECT g.group_name FROM phpbb_user_group ug JOIN phpbb_groups g ON g.group_id = ug.group_id "
        f"WHERE ug.user_id = {user_id}")}
    check({"REGISTERED", "NEWLY_REGISTERED"} <= groups, f"new member groups {groups}")

    identity("auth0|noname", "noname@example.org", nickname="", name="noname@example.org")
    browser = Browser()
    sign_in(browser)
    username = sql_value(f"SELECT username FROM phpbb_users WHERE user_id = {session(browser)['user_id']}")
    check(username.startswith("user_") and "@" not in username, f"username {username!r} exposes the email")


def test_new_member_names_are_stored_escaped():
    # phpBB prints stored usernames as they are, so markup in a nickname must be stored escaped
    identity("auth0|markup", "markup@example.org", nickname="<svg/onload=alert(1)> & co")
    browser = Browser()
    sign_in(browser)
    user_id = session(browser)["user_id"]
    check(user_id == mapped_user("auth0|markup") and user_id > 1, "new member not created and linked")
    username = sql_value(f"SELECT username FROM phpbb_users WHERE user_id = {user_id}")
    check(username == "&lt;svg/onload=alert(1)&gt; &amp; co", f"username stored as {username!r}")
    page, _ = browser.follow(f"/memberlist.php?mode=viewprofile&u={user_id}")
    check("<svg/onload" not in page.text, "the nickname's markup reached the profile page")
    check("&lt;svg/onload=alert(1)&gt; &amp; co" in page.text, "escaped name not shown on the profile page")


def test_shared_email_picks_busiest_account():
    identity("auth0|dup", "dup@example.org", nickname="dupper")
    browser = Browser()
    sign_in(browser)
    check(session(browser)["user_id"] == IDS["dup_big"], "did not choose the account with the most posts")


def test_deactivated_member_is_refused():
    identity("auth0|carol", "carol@example.org")
    browser = Browser()
    response, _ = sign_in(browser)
    check(MSG["inactive"] in response.text, "no deactivation message")
    check(session(browser)["user_id"] == 1, "deactivated member got a session")


def test_roles_add_and_remove_administrators():
    check(is_admin_member(IDS["Teasel"]), "seed: Teasel should start as an administrator")

    identity("auth0|teasel", "teasel@example.org", roles=[])
    browser = Browser()
    sign_in(browser)
    check(session(browser)["user_id"] == IDS["Teasel"], "Teasel not signed in")
    check(not is_admin_member(IDS["Teasel"]), "admin rights kept after the Auth0 role was removed")

    identity("auth0|teasel", "teasel@example.org", roles=["forum-admin"])
    browser = Browser()
    response, _ = sign_in(browser)
    check(is_admin_member(IDS["Teasel"]), "forum-admin role did not grant administrator")
    page, _ = browser.follow("/viewforum.php?f=2")
    check("adm/index.php" in page.text, "new administrator has no ACP link in this session")

    identity("auth0|agent", "agent@example.org", roles=["api-admin"])
    sign_in(Browser())
    check(is_admin_member(IDS["agentmancuso"]), "api-admin should keep administrator")

    identity("auth0|founder2", "founder2@example.org", roles=[])
    browser = Browser()
    sign_in(browser)
    check(session(browser)["user_id"] == IDS["TrigpointingUK"], "linked founder not signed in")
    check(is_admin_member(IDS["TrigpointingUK"]), "a founder's groups were changed")


def test_break_glass_founder_login_and_acp():
    browser = Browser(ip="198.51.100.30")
    page = browser.fetch("/ucp.php?mode=login&local=1")
    check(page.status_code == 200 and 'id="login"' in page.text, "break-glass form missing")
    check("fieldset.fields1 > dl" not in page.text, "break-glass form hidden by CSS")
    check("Emergency sign-in for forum founder accounts only" in page.text, "no break-glass explanation")

    password_login(browser, "TeaselAdmin", "Founder-pass-1")
    check(session(browser)["user_id"] == IDS["TeaselAdmin"], "founder could not use the break-glass form")

    acp = browser.fetch(f"/adm/index.php?sid={browser.sid}")
    check(acp.status_code == 200, f"ACP returned {acp.status_code} for a founder (expected the password form)")
    form = Forms(acp.text).forms["login"]
    credential = form["fields"]["credential"]
    fields = dict(form["fields"], username="TeaselAdmin", login="Login")
    fields[f"password_{credential}"] = "Founder-pass-1"
    time.sleep(1.1)
    response, _ = browser.follow(urllib.parse.urljoin(acp.logical_url, form["action"].replace("&amp;", "&")),
                                 "POST", fields)
    check("/adm/index.php" in response.logical_url and response.status_code == 200, "founder ACP login failed")
    check(session(browser)["admin"], "founder session is not an admin session")


def test_password_form_refuses_everyone_but_founders():
    for username, password in (("dave", "Dave-legacy-1"), ("dave", "wrong"), ("nobody-here", "x"),
                               ("Teasel", "Teasel-legacy-1")):
        browser = Browser(ip="198.51.100.31")
        response, _ = password_login(browser, username, password)
        check(MSG["founders_only"] in response.text, f"{username}: no founders-only refusal")
        check(session(browser)["user_id"] == 1, f"{username} signed in with a password")

    browser = Browser(ip="198.51.100.32")
    response, _ = password_login(browser, "TeaselAdmin", "wrong-password")
    check("incorrect password" in response.text, "founder's wrong password lost phpBB's own message")

    browser = Browser(ip="198.51.100.33")
    response = browser.fetch("/ucp.php?mode=login", "POST", {"username": "dave", "password": "Dave-legacy-1",
                                                             "login": "Login"})
    check(response.status_code == 302 and "login=external" in response.headers.get("Location", ""),
          "password POST without local=1 was not sent to Auth0")


def test_login_link_page_accepts_no_password():
    # phpBB's account-linking page checks a forum password by itself. Apache
    # sees only the raw query string, so send the mode in the ways it misses.
    fields = {"auth_provider": "db", "login": "Login", "login_username": "dave", "login_password": "Dave-legacy-1"}
    for url, extra in (
        ("/ucp.php?login_link_x=1", {"mode": "login_link"}),
        ("/ucp.php?mode=login%5Flink&login_link_x=1", {}),
        ("/ucp.php?mode=x&mod%65=login_link&login_link_x=1", {}),
    ):
        browser = Browser(ip="198.51.100.34")
        browser.follow("/viewforum.php?f=2")
        response, _ = browser.follow(url, "POST", dict(fields, **extra))
        check(session(browser)["user_id"] == 1, f"{url}: signed in with a forum password")
        check(response.status_code == 403 and MSG["page_closed"] in response.text,
              f"{url}: not refused ({response.status_code})")

    for mode in ("register", "sendpassword"):
        response = Browser().fetch("/ucp.php", "POST", {"mode": mode})
        check(response.status_code == 403 and MSG["page_closed"] in response.text, f"mode={mode} not refused")


def replay_sign_in_on_acp(browser, username):
    """Start an ordinary Auth0 sign-in from the ACP's login box and finish it there."""
    acp = (f"/adm/index.php?sid={browser.sid}&mode=login&login=external&oauth_service={PROVIDER}"
           f"&username={username}&credential={'a' * 32}")
    start = browser.fetch(acp)
    check(start.status_code == 302, f"no Auth0 sign-in from the ACP login box ({start.status_code})")
    authorize = start.headers["Location"]
    check("prompt=login" not in authorize, "expected an ordinary sign-in, not a re-authentication")
    callback = browser.fetch(authorize).headers["Location"]
    answer = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(callback).query))
    return browser.follow(acp + "&" + urllib.parse.urlencode({"code": answer["code"], "state": answer["state"]}))[0]


def test_ordinary_sign_in_never_opens_the_acp():
    identity("auth0|founder2", "founder2@example.org", roles=[])
    browser = Browser(ip="198.51.100.45")
    sign_in(browser)
    check(session(browser)["user_id"] == IDS["TrigpointingUK"], "linked founder not signed in")
    response = replay_sign_in_on_acp(browser, "TrigpointingUK")
    check(not session(browser)["admin"], "founder's ACP opened without the password")
    check(MSG["reauth_failed"] in response.text, "founder: no refusal shown")

    # An administrator whose account is not linked is not sent to re-authenticate
    identity("auth0|teasel", "teasel@example.org", roles=["forum-admin"])
    browser = Browser(ip="198.51.100.46")
    sign_in(browser)
    sql(f"DELETE FROM phpbb_oauth_accounts WHERE user_id = {IDS['Teasel']}")
    response = replay_sign_in_on_acp(browser, "Teasel")
    check(not session(browser)["admin"], "unlinked administrator's ACP opened without re-authentication")
    check(MSG["reauth_failed"] in response.text, "administrator: no refusal shown")
    check(mapped_user("auth0|teasel") == IDS["Teasel"], "Teasel's link not restored")


def test_members_cannot_unlink_auth0():
    identity("auth0|alice", "alice@example.org")
    browser = Browser()
    sign_in(browser)
    ucp, _ = browser.follow("/ucp.php?i=ucp_profile&mode=reg_details")
    check(ucp.status_code == 200 and 'name="cur_password"' in ucp.text, "UCP account page did not load")
    check("auth_link" not in ucp.text, "UCP still offers account linking")

    page, _ = browser.follow("/ucp.php?i=ucp_auth_link&mode=auth_link")
    for form in Forms(page.text).forms.values():
        if "form_token" in form["fields"]:
            time.sleep(1.1)
            fields = dict(form["fields"], submit="Unlink", oauth_service=PROVIDER)
            browser.follow("/ucp.php?i=ucp_auth_link&mode=auth_link", "POST", fields)
    check(mapped_user("auth0|alice") == IDS["alice"], "a member unlinked their Auth0 identity")
    check(PROVIDER not in page.text, "the account-linking page still opens")


def change_account_details(browser, **changes):
    url = "/ucp.php?i=ucp_profile&mode=reg_details"
    page, _ = browser.follow(url)
    fields = dict(Forms(page.text).forms["ucp"]["fields"], submit="Submit", **changes)
    time.sleep(1.1)
    return page, browser.follow(url, "POST", fields)[0]


def test_members_cannot_change_their_forum_email():
    identity("auth0|erin", "erin@example.org")
    browser = Browser()
    sign_in(browser)
    check(session(browser)["user_id"] == IDS["erin"], "erin not signed in")

    email_of_erin = f"SELECT user_email FROM phpbb_users WHERE user_id = {IDS['erin']}"
    page, response = change_account_details(browser, cur_password="Erin-legacy-1", email="victim@example.org")
    check(sql_value(email_of_erin) == "erin@example.org", "a member claimed an address without proving it")
    check(MSG["email_closed"] in response.text, "no reason given for the refused address")
    check('name="email"' not in page.text and "erin@example.org" in page.text, "address not shown as plain text")

    # The rest of the page still works, whether or not the address is sent
    hash_of_erin = f"SELECT user_password FROM phpbb_users WHERE user_id = {IDS['erin']}"
    before = sql_value(hash_of_erin)
    change_account_details(browser, cur_password="Erin-legacy-1", email="Erin@Example.org",
                           new_password="Erin-changed-2", password_confirm="Erin-changed-2")
    check(sql_value(hash_of_erin) != before, "account page no longer saves other changes")
    check(sql_value(email_of_erin) == "erin@example.org", "address changed")


def test_first_link_locks_out_the_earlier_holder():
    old_sid = "f" * 32
    sql("INSERT INTO phpbb_sessions (session_id, session_user_id, session_time, session_start, session_ip, "
        f"session_browser, session_page, session_forwarded_for) VALUES ('{old_sid}', {IDS['frank']}, "
        "UNIX_TIMESTAMP(), UNIX_TIMESTAMP(), '192.0.2.70', 'old', '', '')")
    sql(f"INSERT INTO phpbb_sessions_keys (key_id, user_id, last_ip, last_login) VALUES ('{'e' * 32}', "
        f"{IDS['frank']}, '192.0.2.70', UNIX_TIMESTAMP())")
    hash_of_frank = f"SELECT user_password FROM phpbb_users WHERE user_id = {IDS['frank']}"
    before = sql_value(hash_of_frank)

    identity("auth0|frank", "frank@example.org")
    browser = Browser()
    sign_in(browser)
    check(session(browser)["user_id"] == IDS["frank"], "verified email did not reach frank's account")
    check(sql_value(f"SELECT COUNT(*) FROM phpbb_sessions WHERE session_id = '{old_sid}'") == "0",
          "the earlier holder's session survived the first link")
    check(count_for("phpbb_sessions_keys", "user_id", IDS["frank"]) == 0, "the earlier persistent login survived")
    linked = sql_value(hash_of_frank)
    check(linked != before, "the earlier holder's password still works")

    # Only the first link does this
    second = Browser(ip="198.51.100.60")
    sign_in(second)
    check(session(browser)["user_id"] == IDS["frank"], "a later sign-in ended the member's other session")
    check(sql_value(hash_of_frank) == linked, "a later sign-in changed the password")


def test_acp_reauthentication_with_auth0():
    identity("auth0|teasel", "teasel@example.org", roles=["forum-admin"])
    browser = Browser(ip="198.51.100.40")
    sign_in(browser)
    before = session(browser)
    check(before["user_id"] == IDS["Teasel"] and not before["admin"], "normal sign-in failed")
    old_sid = browser.sid

    start = browser.fetch(f"/adm/index.php?sid={old_sid}")
    check(start.status_code == 302, f"ACP did not send the admin to Auth0 ({start.status_code})")
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(start.headers["Location"]).query))
    check(params.get("prompt") == "login" and params.get("max_age") == "0", f"no forced login: {params}")
    check(params.get("state", "").startswith(f"r.{IDS['Teasel']}."), "not a re-authentication state")
    check(sql_value(f"SELECT COUNT(*) FROM phpbb_sessions WHERE session_id = '{old_sid}'") == "0",
          "old session survived the re-authentication start")

    response, _ = browser.follow(start.headers["Location"])
    check("/adm/index.php" in response.logical_url and response.status_code == 200, f"ended at {response.logical_url}")
    after = session(browser)
    check(after["user_id"] == IDS["Teasel"] and after["admin"] and not after["autologin"], f"bad session {after}")
    check(sql_value("SELECT log_operation FROM phpbb_log WHERE log_type = 0 ORDER BY log_id DESC LIMIT 1")
          == "LOG_ADMIN_AUTH_SUCCESS", "ACP sign-in not logged")

    # Auth0 did not make them type their credentials
    identity("auth0|teasel", "teasel@example.org", roles=["forum-admin"], stale_auth_time=True)
    browser = Browser(ip="198.51.100.41")
    sign_in(browser)
    response, _ = browser.follow(f"/adm/index.php?sid={browser.sid}")
    check(MSG["reauth_failed"] in response.text, "stale authentication accepted for the ACP")
    check(sql_value("SELECT log_operation FROM phpbb_log WHERE log_type = 0 ORDER BY log_id DESC LIMIT 1")
          == "LOG_ADMIN_AUTH_FAIL", "failed ACP sign-in not logged")

    # A different person signs in at Auth0
    identity("auth0|teasel", "teasel@example.org", roles=["forum-admin"])
    browser = Browser(ip="198.51.100.42")
    sign_in(browser)
    start = browser.fetch(f"/adm/index.php?sid={browser.sid}")
    identity("auth0|alice", "alice@example.org")
    response, _ = browser.follow(start.headers["Location"])
    check(MSG["reauth_failed"] in response.text and not session(browser)["admin"], "another account opened the ACP")

    # The role was removed in Auth0 since the last sign-in
    identity("auth0|teasel", "teasel@example.org", roles=["forum-admin"])
    browser = Browser(ip="198.51.100.43")
    sign_in(browser)
    start = browser.fetch(f"/adm/index.php?sid={browser.sid}")
    identity("auth0|teasel", "teasel@example.org", roles=[])
    browser.follow(start.headers["Location"])
    info = session(browser)
    check(info["user_id"] == IDS["Teasel"] and not info["admin"], f"demoted admin got an admin session: {info}")
    check(not is_admin_member(IDS["Teasel"]), "demoted admin kept ADMINISTRATORS")

    identity("auth0|teasel", "teasel@example.org", roles=["forum-admin"])
    sign_in(Browser())
    check(is_admin_member(IDS["Teasel"]), "restoring the role did not restore administrator")


def test_founders_with_auth0_keep_password_acp():
    identity("auth0|founder2", "founder2@example.org", roles=[])
    browser = Browser(ip="198.51.100.44")
    sign_in(browser)
    response = browser.fetch(f"/adm/index.php?sid={browser.sid}")
    check(response.status_code == 200 and "password_" in response.text, "founder not offered the password form")


def test_auth0_error_is_shown_not_looped():
    identity("auth0|alice", "alice@example.org", error="access_denied")
    browser = Browser()
    response, hops = sign_in(browser)
    check(response.status_code == 200 and MSG["cancelled"] in response.text, "Auth0 error not shown")
    check(len(hops) <= 4, f"bounced {len(hops)} times")


def test_persistent_sessions_survive_an_ip_change():
    set_config(allow_autologin=1, max_autologin_time=30)
    try:
        identity("auth0|alice", "alice@example.org")
        browser = Browser(ip="198.51.100.50")
        sign_in(browser)
        info = session(browser)
        check(info["user_id"] == IDS["alice"] and info["autologin"], f"sign-in not persistent: {info}")
        check(browser.cookies.get(f"{COOKIE}_k"), "no persistent-login cookie")
        first_sid = browser.sid
        check(session(browser)["user_id"] == IDS["alice"] and browser.sid == first_sid, "session not stable")

        browser.ip = "203.0.113.99"  # ip_check is 4, as on the live board
        info = session(browser)
        check(info["user_id"] == IDS["alice"], "member signed out after an IP change despite persistent login")
        check(info["ip"] == "203.0.113.99", "session does not record the new visitor IP")
    finally:
        set_config(allow_autologin=0, max_autologin_time=1)


def test_unsafe_return_targets_are_ignored():
    identity("auth0|alice", "alice@example.org")
    for target in ("https://evil.example/", "//evil.example/x", "adm/index.php"):
        browser = Browser()
        response, _ = sign_in(browser, redirect=target)
        check(urllib.parse.urlsplit(response.logical_url).netloc == "forum.test", f"{target}: left the forum")
        check("/adm/" not in response.logical_url, f"{target}: sent to the ACP")
        check(session(browser)["user_id"] == IDS["alice"], f"{target}: sign-in failed")


def deprovision(sub, *flags):
    result = subprocess.run(
        ["docker", "exec", "-u", "www-data", ARGS.forum_container,
         "php", "/var/www/html/bin/phpbbcli.php", "teasel:auth0:deprovision", sub, *flags],
        capture_output=True, text=True,
    )
    check(result.returncode == 0, f"deprovision exited {result.returncode}: {result.stdout}{result.stderr}")
    return result.stdout


def count_for(table, column, user_id):
    return int(sql_value(f"SELECT COUNT(*) FROM {table} WHERE {column} = {int(user_id)}"))


def test_deprovision_ends_sessions_and_admin_rights():
    set_config(allow_autologin=1, max_autologin_time=30)
    try:
        identity("auth0|teasel", "teasel@example.org", roles=["forum-admin"])
        browser = Browser()
        sign_in(browser)
        info = session(browser)
        check(info["user_id"] == IDS["Teasel"] and info["autologin"], f"Teasel not signed in persistently: {info}")
        check(is_admin_member(IDS["Teasel"]), "Teasel should be an administrator")
        check(count_for("phpbb_sessions_keys", "user_id", IDS["Teasel"]) > 0, "no persistent-login key")

        out = deprovision("auth0|teasel", "--dry-run")
        check("Dry run" in out and "ADMINISTRATORS" in out, f"dry run output: {out}")
        check(is_admin_member(IDS["Teasel"]), "dry run removed administrator")
        check(session(browser)["user_id"] == IDS["Teasel"], "dry run ended the session")

        deprovision("auth0|teasel")
        check(not is_admin_member(IDS["Teasel"]), "administrator kept after deprovision")
        check(count_for("phpbb_sessions", "session_user_id", IDS["Teasel"]) == 0, "sessions left")
        check(count_for("phpbb_sessions_keys", "user_id", IDS["Teasel"]) == 0, "persistent-login keys left")
        # The cookies still name the old session and key; neither works now
        check(session(browser)["user_id"] == 1, "browser still signed in after deprovision")
    finally:
        set_config(allow_autologin=0, max_autologin_time=1)
        identity("auth0|teasel", "teasel@example.org", roles=["forum-admin"])
        sign_in(Browser())  # role sync puts Teasel back in ADMINISTRATORS

    check(is_admin_member(IDS["Teasel"]), "signing in again with the role did not restore administrator")


def test_deprovision_leaves_founders_groups_and_ignores_unknown_identities():
    identity("auth0|founder2", "founder2@example.org", roles=[])
    browser = Browser()
    sign_in(browser)
    check(session(browser)["user_id"] == IDS["TrigpointingUK"], "linked founder not signed in")

    out = deprovision("auth0|founder2")
    check("founder" in out, f"founder not reported: {out}")
    check(is_admin_member(IDS["TrigpointingUK"]), "a founder's groups were changed")
    check(session(browser)["user_id"] == 1, "founder's session not ended")

    check("Nothing to do" in deprovision("auth0|nobody-here"), "unknown identity not reported")


def main():
    global ARGS, IDS
    parser = argparse.ArgumentParser()
    parser.add_argument("--forum", required=True)
    parser.add_argument("--auth", required=True)
    parser.add_argument("--auth-host", required=True)
    parser.add_argument("--ca", required=True)
    parser.add_argument("--ids", required=True)
    parser.add_argument("--mysql", required=True)
    parser.add_argument("--forum-container", required=True)
    parser.add_argument("-k", "--only", help="run tests whose name contains this")
    ARGS = parser.parse_args()
    IDS = json.load(open(ARGS.ids))

    tests = [(name, fn) for name, fn in globals().items() if name.startswith("test_") and callable(fn)]
    if ARGS.only:
        tests = [(name, fn) for name, fn in tests if ARGS.only in name]

    failures = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as error:  # noqa: BLE001 - report every failure and carry on
            failures += 1
            print(f"FAIL {name}: {error}")
            if os.environ.get("E2E_TRACE"):
                traceback.print_exc()

    print(f"\n{len(tests) - failures} passed, {failures} failed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
