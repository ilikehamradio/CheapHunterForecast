"""Connect cloud storage from the web app with rclone, on a server that has no browser.

Sign-in (Dropbox, Google Drive, OneDrive): `rclone config create ... config_is_local=true` starts its sign-in
listener on the server (127.0.0.1:53682) and waits. We follow its local link to get the provider's sign-in URL and
hand that to the user. After approving, their browser is sent to http://localhost:53682/?code=... , which fails to
load on their own computer; they paste that address back, and we pass it on to the waiting rclone on the server.

rclone never gets a chance to open a browser: it runs with a PATH holding only itself. Tokens, and an own OAuth
client's secret, stay in data/rclone/rclone.conf (mode 0600), as rclone keeps them. They are never returned by the
API, and rclone's output is scrubbed of them before it goes into an error message.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

AUTH_PORT = 53682
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
LINK_RE = re.compile(r"http://127\.0\.0\.1:%d/auth\?state=[A-Za-z0-9_-]+" % AUTH_PORT)
OAUTH = {
    # provider: (rclone type, fixed options, label)
    "dropbox": ("dropbox", {}, "Dropbox"),
    "drive": ("drive", {"scope": "drive.readonly"}, "Google Drive (read-only)"),
    "onedrive": ("onedrive", {"access_scopes": "Files.Read Files.Read.All Sites.Read.All offline_access"},
                 "OneDrive (read-only)"),
}
KEYED = {
    # provider: (rclone type, fixed options, fields the user fills in, label)
    "s3": ("s3", {"provider": "Other", "env_auth": "false"},
           ["access_key_id", "secret_access_key", "endpoint", "region"], "S3-compatible (AWS, R2, Wasabi...)"),
    "b2": ("b2", {}, ["account", "key"], "Backblaze B2"),
}
SECRET_FIELDS = {"secret_access_key", "key", "client_secret", "token", "pass", "password"}
GOOGLE_CLIENT_SUFFIX = ".apps.googleusercontent.com"
_SECRET_LINE = re.compile(r"\b(%s)\b(\s*[=:]\s*).*" % "|".join(sorted(SECRET_FIELDS)), re.I)


class ConnectError(Exception):
    pass


class Rclone:
    def __init__(self, data_dir: Path):
        self.dir = data_dir / "rclone"
        self.conf = self.dir / "rclone.conf"
        self.bin_dir = self.dir / "bin"
        self._flow: dict | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ plumbing
    def env(self) -> dict:
        """No DISPLAY and a PATH with only rclone, so nothing can open a browser."""
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.bin_dir.mkdir(exist_ok=True)
        link = self.bin_dir / "rclone"
        real = shutil.which("rclone")
        if real is None:
            raise ConnectError("rclone isn't installed")
        if not link.exists() or os.path.realpath(link) != os.path.realpath(real):
            link.unlink(missing_ok=True)
            link.symlink_to(os.path.realpath(real))
        return {"PATH": str(self.bin_dir), "HOME": str(self.dir), "RCLONE_CONFIG": str(self.conf),
                "LANG": "C.UTF-8"}

    def run(self, *args, timeout=120) -> str:
        env = self.env()
        r = subprocess.run(["rclone", *args], capture_output=True, env=env, timeout=timeout,
                           executable=str(self.bin_dir / "rclone"))
        self.secure()
        if r.returncode:
            raise ConnectError(r.stderr.decode(errors="replace").strip().splitlines()[-1][:300]
                               if r.stderr.strip() else f"rclone {args[0]} failed")
        return r.stdout.decode(errors="replace")

    def secure(self):
        if self.conf.exists():
            os.chmod(self.conf, 0o600)

    # ------------------------------------------------------------------ remotes
    def remotes(self) -> list[dict]:
        """Configured remotes: name, type and whether sign-in finished. No secrets."""
        if not self.conf.exists():
            return []
        dump = json.loads(self.run("config", "dump") or "{}")
        out = []
        for name, opts in sorted(dump.items()):
            typ = opts.get("type", "")
            r = {"name": name, "type": typ, "connected": True}
            if typ in ("dropbox", "drive", "onedrive"):
                # the client id is public (it's in every sign-in URL); the secret is only ever reported as set
                r.update(connected=bool(opts.get("token")), client_id=opts.get("client_id", ""),
                         client_secret_set=bool(opts.get("client_secret")))
            out.append(r)
        return out

    def delete(self, name: str):
        check_name(name)
        self.run("config", "delete", name)

    def create_keyed(self, provider: str, name: str, fields: dict) -> None:
        if provider not in KEYED:
            raise ConnectError(f"unknown provider {provider!r}")
        check_name(name)
        typ, fixed, allowed, _ = KEYED[provider]
        opts = dict(fixed)
        for k in allowed:
            v = str(fields.get(k, "")).strip()
            if v:
                opts[k] = v
        args = ["config", "create", name, typ]
        for k, v in opts.items():
            args += [k, v]
        self.run(*args, "--non-interactive")

    # ------------------------------------------------------------------ sign-in flow
    def start_oauth(self, provider: str, name: str, client_id: str = "", client_secret: str = "") -> str:
        """Start a sign-in. Returns the provider URL the user opens in their own browser."""
        if provider not in OAUTH:
            raise ConnectError(f"unknown provider {provider!r}")
        check_name(name)
        client = own_client(provider, client_id, client_secret)
        with self._lock:
            self._cancel_locked()
            if any(r["name"] == name for r in self.remotes()):
                raise ConnectError(f"a remote called {name!r} already exists: delete it first or pick another name")
            typ, fixed, _ = OAUTH[provider]
            opts = dict(fixed)
            opts.update(client)
            secrets = [v for k, v in opts.items() if k in SECRET_FIELDS]
            args = ["rclone", "config", "create", name, typ]
            for k, v in opts.items():
                args += [k, v]
            args += ["config_is_local", "true"]
            env = self.env()
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                    executable=str(self.bin_dir / "rclone"))
            lines: list[str] = []
            threading.Thread(target=_drain, args=(proc, lines), daemon=True).start()
            link = None
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and proc.poll() is None:
                m = next((LINK_RE.search(x) for x in lines if LINK_RE.search(x)), None)
                if m:
                    link = m.group(0)
                    break
                time.sleep(0.1)
            if link is None:
                proc.kill()
                self._drop_unfinished(name)
                raise ConnectError("rclone didn't start its sign-in: "
                                   + (scrub(" ".join(lines[-3:]), secrets)[:300] or "no output"))
            provider_url = _follow_once(link)
            state = urllib.parse.parse_qs(urllib.parse.urlparse(provider_url).query).get("state", [""])[0]
            self._flow = {"proc": proc, "lines": lines, "name": name, "provider": provider, "state": state,
                          "secrets": secrets, "started": time.monotonic()}
            return provider_url

    def finish_oauth(self, pasted: str) -> dict:
        """The address the user's browser landed on after approving (http://localhost:53682/?code=...&state=...)."""
        with self._lock:
            f = self._flow
            if f is None or f["proc"].poll() is not None:
                self._flow = None
                raise ConnectError("no sign-in is waiting: start again")
            u = urllib.parse.urlparse(pasted.strip())
            if u.hostname not in ("localhost", "127.0.0.1") or u.port != AUTH_PORT:
                raise ConnectError("paste the whole address from the browser's address bar "
                                   f"(it starts with http://localhost:{AUTH_PORT}/ or http://127.0.0.1:{AUTH_PORT}/)")
            q = urllib.parse.parse_qs(u.query)
            if q.get("error"):
                self._cancel_locked()
                raise ConnectError("sign-in was refused: " + q["error"][0])
            if not q.get("code") or q.get("state", [""])[0] != f["state"]:
                raise ConnectError("that address doesn't belong to this sign-in (wrong or missing code/state)")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{AUTH_PORT}{u.path or '/'}?{u.query}", timeout=30).read()
            except urllib.error.URLError as e:
                raise ConnectError(f"couldn't reach the waiting rclone: {e}")
            try:
                f["proc"].wait(timeout=60)
            except subprocess.TimeoutExpired:
                self._cancel_locked()
                raise ConnectError("rclone didn't finish the sign-in")
            self._flow = None
            self.secure()
            if f["proc"].returncode != 0 or not any(r["name"] == f["name"] and r["connected"] for r in self.remotes()):
                self._drop_unfinished(f["name"])
                raise ConnectError("sign-in failed: " + scrub(" ".join(f["lines"][-3:]), f["secrets"])[:300])
            return {"name": f["name"], "provider": f["provider"]}

    def cancel(self):
        with self._lock:
            self._cancel_locked()

    def pending(self) -> dict | None:
        f = self._flow
        if f is None or f["proc"].poll() is not None:
            return None
        return {"name": f["name"], "provider": f["provider"]}

    def _cancel_locked(self):
        f, self._flow = self._flow, None
        if f is None:
            return
        if f["proc"].poll() is None:
            f["proc"].kill()
            f["proc"].wait(timeout=10)
        self._drop_unfinished(f["name"])

    def _drop_unfinished(self, name: str):
        """rclone writes the remote before sign-in finishes: remove it if it never got a token."""
        try:
            if any(r["name"] == name and not r["connected"] for r in self.remotes()):
                self.run("config", "delete", name)
        except ConnectError:
            pass

    # ------------------------------------------------------------------ browsing
    def browse(self, remote: str, path: str = "") -> dict:
        check_name(remote)
        path = clean_path(path)
        target = f"{remote}:{path}"
        items = json.loads(self.run("lsjson", "--max-depth", "1", "--no-modtime", "--no-mimetype", target,
                                    timeout=120) or "[]")
        dirs = sorted(i["Name"] for i in items if i.get("IsDir"))
        jpgs = sum(1 for i in items if not i.get("IsDir") and i["Name"].lower().endswith((".jpg", ".jpeg")))
        return {"path": path, "dirs": dirs, "jpgs": jpgs}


def browse_local(base: Path, path: str = "") -> dict:
    root = base.resolve()
    target = (root / clean_path(path)).resolve()
    if target != root and root not in target.parents:
        raise ConnectError("outside the photo folder")
    if not target.is_dir():
        raise ConnectError("no such folder")
    dirs, jpgs = [], 0
    for e in sorted(target.iterdir()):
        if e.is_dir() and not e.name.startswith("."):
            dirs.append(e.name)
        elif e.suffix.lower() in (".jpg", ".jpeg"):
            jpgs += 1
    return {"path": str(target.relative_to(root)) if target != root else "", "dirs": dirs, "jpgs": jpgs}


def own_client(provider: str, client_id: str = "", client_secret: str = "") -> dict:
    """The rclone options for a user's own OAuth client, or {} for rclone's built-in one."""
    cid, secret = (client_id or "").strip(), (client_secret or "").strip()
    if not cid and not secret:
        return {}
    if not cid or not secret:
        raise ConnectError("give both the client ID and the client secret, or leave both empty")
    if any(c.isspace() for c in cid + secret):
        raise ConnectError("the client ID and secret have no spaces in them")
    if provider == "drive" and not cid.endswith(GOOGLE_CLIENT_SUFFIX):
        raise ConnectError(f"a Google client ID ends in {GOOGLE_CLIENT_SUFFIX}")
    return {"client_id": cid, "client_secret": secret}


def scrub(text: str, secrets=()) -> str:
    """rclone output with secrets taken out, before it goes into an error message."""
    for v in secrets:
        if v:
            text = text.replace(v, "***")
    return _SECRET_LINE.sub(r"\1\2***", text)


def check_name(name: str):
    if not NAME_RE.match(name or ""):
        raise ConnectError("names use letters, digits, - and _ (up to 32)")


def clean_path(path: str) -> str:
    p = PurePosixPath("/" + (path or "").strip().strip("/"))
    if ".." in p.parts:
        raise ConnectError("bad folder path")
    return str(p).lstrip("/")


def _drain(proc, lines):
    for raw in proc.stdout:
        lines.append(raw.decode(errors="replace").rstrip())
        del lines[:-50]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _follow_once(link: str) -> str:
    """rclone's local /auth link answers with a redirect to the provider: return where it points, unvisited."""
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        opener.open(link, timeout=10)
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
            return e.headers["Location"]
        raise ConnectError(f"rclone's sign-in link answered {e.code}")
    raise ConnectError("rclone's sign-in link didn't redirect")
