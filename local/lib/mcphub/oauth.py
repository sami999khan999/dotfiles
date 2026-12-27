"""oauth.py — signing in to an MCP server on the internet, once for every agent (MCP's authorization: OAuth 2.1 with PKCE,
the app registered with the server as you sign in). The tokens stay in ~/.local/share/mcphub/auth, only yours to read."""
import base64, hashlib, hmac, http.server, json, os, re, secrets, subprocess, threading, time, urllib.error, urllib.parse, urllib.request

import hublib

WAIT = 300   # s to sign in, in the browser


class Trouble(Exception):
    pass


def _safe(url):
    u = urllib.parse.urlsplit(url or "")
    if u.scheme != "https" and not (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")):
        raise Trouble("its sign-in address isn't secure (https)")
    return url


def _ask(url, data=None, form=False):
    """JSON from an address; None: nothing there."""
    head = {"Accept": "application/json", "User-Agent": "mcp-hub"}
    if data is not None:
        head["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
        data = urllib.parse.urlencode(data).encode() if form else json.dumps(data).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(_safe(url), data, head), timeout=20) as r:
            return json.loads(r.read(1 << 20))
    except urllib.error.HTTPError as e:
        if data is None:
            return None
        try:
            said = json.loads(e.read(1 << 16))
            why = said.get("error_description") or said.get("error") or ""
        except ValueError:
            why = ""
        raise Trouble(str(why)[:200] or f"it answered {e.code}") from None
    except (OSError, ValueError) as e:
        if data is None:
            return None
        raise Trouble(str(getattr(e, "reason", e))[:200]) from None


def _find(url, header):
    """Who signs people in for this server: (its metadata, the resource, the scope)."""
    u = urllib.parse.urlsplit(url)
    root, path = f"{u.scheme}://{u.netloc}", u.path.rstrip("/")
    told = re.search(r'resource_metadata="?([^",\s]+)', header or "")
    wanted = re.search(r'scope="([^"]+)"', header or "")
    about = None
    for a in ([told[1]] if told else []) + [f"{root}/.well-known/oauth-protected-resource{path}", f"{root}/.well-known/oauth-protected-resource"]:
        about = _ask(a)
        if about:
            break
    about = about or {}
    who = (about.get("authorization_servers") or [root])[0].rstrip("/")
    w = urllib.parse.urlsplit(who)
    base, sub = f"{w.scheme}://{w.netloc}", w.path.rstrip("/")
    for a in (f"{base}/.well-known/oauth-authorization-server{sub}", f"{base}/.well-known/openid-configuration{sub}",
              f"{who}/.well-known/openid-configuration"):
        meta = _ask(a)
        if meta and meta.get("token_endpoint"):
            break
    else:   # (as MCP's first servers were)
        meta = {"authorization_endpoint": f"{base}/authorize", "token_endpoint": f"{base}/token", "registration_endpoint": f"{base}/register"}
    return meta, about.get("resource") or url, wanted[1] if wanted else " ".join(about.get("scopes_supported") or [])


DONE = """<!doctype html><meta charset=utf-8><title>%s</title><body style="background:#16161e;color:#c0caf5;font:16px system-ui;
display:grid;place-items:center;height:100vh;margin:0"><p>%s"""


def sign_in(sid, url, header="", show=None, stop=None):
    """Opens the browser on the server's own page and waits for it to send you back. show(url): instead of the browser;
    stop: a threading.Event that gives up."""
    meta, resource, scope = _find(url, header)
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    got = {}

    class Back(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            if not self.path.startswith("/callback") or not hmac.compare_digest(q.get("state", ""), state):
                self.send_error(404)
                return
            got.update(q)
            ok = "code" in q
            page = (DONE % (("Signed in", "Signed in. You can close this tab.") if ok else ("Not signed in", "It said no. You can close this tab."))).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *_):
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Back) as srv:
        back = f"http://127.0.0.1:{srv.server_port}/callback"
        if not meta.get("registration_endpoint"):
            raise Trouble("it doesn't let apps sign in by themselves: make a token on its site and add it as a header")
        app = _ask(meta["registration_endpoint"], {"client_name": "MCP hub", "redirect_uris": [back], "response_types": ["code"],
                                                   "grant_types": ["authorization_code", "refresh_token"], "token_endpoint_auth_method": "none"})
        ask = {"response_type": "code", "client_id": app["client_id"], "redirect_uri": back, "state": state, "resource": resource,
               "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(), "code_challenge_method": "S256"}
        if scope:
            ask["scope"] = scope
        page = _safe(meta["authorization_endpoint"])
        page += ("&" if "?" in page else "?") + urllib.parse.urlencode(ask)
        (show or (lambda p: subprocess.Popen(["xdg-open", p], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))(page)
        srv.timeout, end = 1, time.monotonic() + WAIT
        while not got:
            if time.monotonic() > end or stop and stop.is_set():
                raise Trouble("nobody signed in" if not (stop and stop.is_set()) else "stopped")
            srv.handle_request()
    if "code" not in got:
        raise Trouble(got.get("error_description") or got.get("error") or "it said no")
    if got.get("iss") and meta.get("issuer") and got["iss"].rstrip("/") != meta["issuer"].rstrip("/"):
        raise Trouble("the answer came from somewhere else")
    keep = {"client_id": app["client_id"], "client_secret": app.get("client_secret"), "token_endpoint": meta["token_endpoint"], "resource": resource, "url": url}
    _keep(sid, keep, _token(keep, {"grant_type": "authorization_code", "code": got["code"], "redirect_uri": back, "code_verifier": verifier}))


def _token(a, data):
    data |= {"client_id": a["client_id"], "resource": a["resource"], **({"client_secret": a["client_secret"]} if a.get("client_secret") else {})}
    t = _ask(a["token_endpoint"], data, form=True)
    if not t.get("access_token"):
        raise Trouble("it gave no token")
    return t


def _keep(sid, a, t):
    hublib.write(f"{hublib.AUTH}/{sid}.json", {**a, "access": t["access_token"], "refresh": t.get("refresh_token") or a.get("refresh"),
                                               "until": time.time() + float(t["expires_in"]) if t.get("expires_in") else None})


def token(sid, url, refused=None):
    """The token to send, renewed if it's old; None: not signed in. refused: the one the server just turned down."""
    a = hublib._read(f"{hublib.AUTH}/{sid}.json", None)
    if not a or a.get("url") != url:   # (its address was changed: the token isn't for whoever is there now)
        return None
    if a["access"] != refused and (not a["until"] or a["until"] > time.time() + 60):
        return a["access"]
    with hublib.locked(f"auth-{sid}"):   # once, whoever asks: a refresh token is often good for one use
        now = hublib._read(f"{hublib.AUTH}/{sid}.json", a)
        if now["access"] != a["access"]:
            return now["access"]
        if not a.get("refresh"):
            return None
        try:
            _keep(sid, a, _token(a, {"grant_type": "refresh_token", "refresh_token": a["refresh"]}))
        except Trouble:
            return None
    return hublib._read(f"{hublib.AUTH}/{sid}.json", a)["access"]
