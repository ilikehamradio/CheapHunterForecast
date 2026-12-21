"""Connect cloud storage from the web app with rclone, on a server that has no browser.

Sign-in (Dropbox, Google Drive, OneDrive): `rclone config create ... config_is_local=true` starts its sign-in
listener on the server (127.0.0.1:53682) and waits. We follow its local link to get the provider's sign-in URL and
hand that to the user. After approving, their browser is sent to http://localhost:53682/?code=... , which fails to
load on their own computer; they paste that address back, and we pass it on to the waiting rclone on the server.

rclone never gets a chance to open a browser: it runs with a PATH holding only itself. Tokens, and an own OAuth
client's secret, stay in data/rclone/rclone.conf (mode 0600), as rclone keeps them. They are never returned by the
API, and rclone's output is scrubbed of them before it goes into an error message.

Password and key sources (Nextcloud, ownCloud, WebDAV, Seafile, SFTP, FTP, SMB, S3, B2: providers.py, and "Other",
a pasted rclone section): `rclone config create ... --non-interactive --obscure`, then one listing of the first
folder as the connection test; a remote that fails it is removed again. SFTP host keys are trusted on first use only
after the user confirms the fingerprint (hostkey.py); they and any private key go in data/rclone/ssh (mode 0600).
"""
from __future__ import annotations

import configparser
import json
import logging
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

from . import catalog, hostkey, providers, sharelink

log = logging.getLogger(__name__)

AUTH_PORT = 53682
NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]{0,31}$")   # no leading "-": rclone would read it as a flag
LINK_RE = re.compile(r"http://127\.0\.0\.1:%d/auth\?state=[A-Za-z0-9_-]+" % AUTH_PORT)
OAUTH = {
    # provider: (rclone type, fixed options, label)
    "dropbox": ("dropbox", {}, "Dropbox"),
    "drive": ("drive", {"scope": "drive.readonly"}, "Google Drive (read-only)"),
    "onedrive": ("onedrive", {"access_scopes": "Files.Read Files.Read.All Sites.Read.All offline_access"},
                 "OneDrive (read-only)"),
}
SECRET_FIELDS = {"secret_access_key", "key", "client_secret", "token", "pass", "password", "key_file_pass",
                 "key_pem", "library_key", "auth_token", "bearer_token", "session_token", "password2", "api_key",
                 "access_token", "refresh_token", "sse_customer_key", "app_password", "sas_url", "2fa",
                 "otp_secret_key", "mailbox_password", "api_secret", "permanent_token", "connection_string",
                 "access_grant", "passphrase", "config_credentials", "client_certificate_password",
                 "application_credential_secret", "auth_token", "trust_token", "cookies", "master_key",
                 "session_id", "mnemonic"}
# a link connection's address and folder id are its secret too (whoever has them can read the photos)
LINK_SECRET_FIELDS = {"url", "sas_url", "user", "root_folder_id", "pass"}
PROXY_ENV = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy")
FLOW_TTL = 30 * 60                  # an unfinished connection is dropped after half an hour
MAX_STEPS = 25
GOOGLE_CLIENT_SUFFIX = ".apps.googleusercontent.com"
_SECRET_LINE = re.compile(r"\b(%s)\b(\s*[=:]\s*).*" % "|".join(sorted(SECRET_FIELDS, key=len, reverse=True)), re.I)
_URL_USERINFO = re.compile(r"(?<=://)[^/\s@]+@")
NET_FLAGS = ("--contimeout", "15s", "--timeout", "60s", "--retries", "1", "--low-level-retries", "2")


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
            raise ConnectError("this server is missing its storage connector: update or reinstall CheapHunter Forecast")
        if not link.exists() or os.path.realpath(link) != os.path.realpath(real):
            link.unlink(missing_ok=True)
            link.symlink_to(os.path.realpath(real))
        env = {"PATH": str(self.bin_dir), "HOME": str(self.dir), "RCLONE_CONFIG": str(self.conf),
               "LANG": "C.UTF-8"}
        env.update({k: os.environ[k] for k in PROXY_ENV if k in os.environ})   # a proxy the server must use
        return env

    def run(self, *args, timeout=120, secrets=()) -> str:
        """rclone's output. A failure raises ConnectError with rclone's last line, scrubbed of secrets: the ones
        given, the ones in rclone.conf, and anything that looks like one."""
        env = self.env()
        r = subprocess.run(["rclone", *args], capture_output=True, env=env, timeout=timeout,
                           executable=str(self.bin_dir / "rclone"))
        self.secure()
        out = r.stdout.decode(errors="replace")
        err = ""
        if r.returncode:
            err = (r.stderr.decode(errors="replace").strip().splitlines() or [f"rclone {args[0]} failed"])[-1]
        elif args[:2] == ("config", "create") and out.lstrip().startswith("{"):
            try:                                        # --non-interactive reports a refused option here
                err = json.loads(out).get("Error") or ""
            except ValueError:
                pass
        if err:
            raise ConnectError(friendly(scrub(err, [*secrets, *conf_secrets(self.conf)]))[:300])
        return out
    def secure(self):
        if self.conf.exists():
            os.chmod(self.conf, 0o600)

    @property
    def ssh_dir(self) -> Path:
        return self.dir / "ssh"

    def info(self) -> list:
        """Every service the engine supports, with its options (`rclone config providers`), read once."""
        if not hasattr(self, "_info"):
            try:
                info = json.loads(self.run("config", "providers"))
            except ValueError:
                raise ConnectError("this server's storage connector didn't list its services: update or "
                                   "reinstall CheapHunter Forecast")
            if not isinstance(info, list):
                raise ConnectError("this server's storage connector didn't list its services")
            self._info = info
        return self._info

    def backends(self) -> dict:
        """{rclone type: {option: is_secret}}, from rclone itself."""
        if not hasattr(self, "_backends"):
            self._backends = {b["Name"]: {o["Name"]: bool(o.get("IsPassword") or o.get("Sensitive")
                                                          or o["Name"] in SECRET_FIELDS)
                                          for o in b.get("Options", [])} for b in self.info()}
        return self._backends

    def free_name(self, base: str) -> str:
        """An internal connection name nobody has to see or type: the service's name, numbered if taken."""
        base = re.sub(r"[^a-z0-9]", "", (base or "").lower())[:24] or "storage"
        if base.startswith(sharelink.PREFIX) and base != sharelink.PREFIX:
            base = "x" + base
        taken = set(json.loads(self.run("config", "dump") or "{}")) if self.conf.exists() else set()
        n, i = base, 2
        while n in taken:
            n, i = f"{base}{i}", i + 1
        return n

    # ------------------------------------------------------------------ remotes
    def remotes(self) -> list[dict]:
        """Configured remotes: name, type, whether sign-in finished, and what identifies it. No secrets."""
        if not self.conf.exists():
            return []
        dump = json.loads(self.run("config", "dump") or "{}")
        out = []
        for name, opts in sorted(dump.items()):
            typ = opts.get("type", "")
            r = {"name": name, "type": typ, "connected": True}
            if sharelink.is_link_remote(name):
                label, host = sharelink.describe(opts)
                r.update(label=label, detail=host, secret_set=True, share_link=True,
                         can_password=typ == "webdav", has_password=bool(opts.get("pass")))
            elif typ in ("dropbox", "drive", "onedrive"):
                # the client id is public (it's in every sign-in URL); the secret is only ever reported as set
                r.update(connected=bool(opts.get("token")), client_id=opts.get("client_id", ""),
                         client_secret_set=bool(opts.get("client_secret")), label=type_label(typ, opts))
            else:
                r.update(label=type_label(typ, opts), detail=describe(opts),
                         secret_set=any(opts.get(k) for k in SECRET_FIELDS) or bool(opts.get("key_file")))
                if typ in self._oauth_types() and not opts.get("token"):
                    r["connected"] = False
            out.append(r)
        return out

    def exists(self, name: str) -> bool:
        return bool(self.conf.exists() and name in json.loads(self.run("config", "dump") or "{}"))

    def delete(self, name: str):
        check_name(name)
        self.run("config", "delete", name)
        for ext in (".key", ".known_hosts"):
            (self.ssh_dir / (name + ext)).unlink(missing_ok=True)

    def _create(self, name: str, typ: str, opts: dict, secrets=(), obscure=True):
        args = ["config", "create", name, typ, "--non-interactive"]
        if obscure:          # always for our forms; a pasted section is left to rclone, as it may be obscured already
            args.append("--obscure")
        self.run(*args, *option_args(opts), secrets=secrets)

    def add(self, provider: str, name: str, fields: dict) -> dict:
        """Check the form, create the remote, and list its first folder ("Test connection"). If that fails, the
        remote is removed again and the error (scrubbed) is raised. Returns {name, start, listing}. Without a name,
        one is made up (users never see it)."""
        try:
            plan = providers.build(provider, fields)
        except providers.FormError as e:
            raise ConnectError(str(e))
        name = name or self.free_name(provider)
        check_name(name)
        if sharelink.is_link_remote(name):
            raise ConnectError("that name is kept for share links")
        if self.exists(name):
            raise ConnectError(f"a connection called {name!r} already exists: remove it first or pick another name")
        opts = dict(plan.opts)
        if plan.type == "sftp":
            opts.update(self._sftp_files(name, plan, fields))
        return self._create_and_test(name, plan.type, opts, plan.start, plan.secrets, obscure=True)

    def add_raw(self, name: str, text: str) -> dict:
        """"Other": a pasted rclone config section, checked against rclone's own backend and option list."""
        try:
            pasted_name, opts = providers.parse_section(text)
            typ, opts, secrets = providers.check_section(opts, self.backends())
            name = (name or "").strip() or pasted_name or self.free_name(typ)
            check_name(name)
            if sharelink.is_link_remote(name):
                raise providers.FormError("that name is kept for share links: pick another")
        except providers.FormError as e:
            raise ConnectError(scrub(str(e)))
        if self.exists(name):
            raise ConnectError(f"a connection called {name!r} already exists: remove it first or pick another name")
        return self._create_and_test(name, typ, opts, "", secrets, obscure=False)

    def _create_and_test(self, name, typ, opts, start, secrets, obscure) -> dict:
        try:
            self._create(name, typ, opts, secrets, obscure)
            listing = self.browse(name, start, secrets=secrets)
        except (ConnectError, subprocess.TimeoutExpired) as e:
            try:
                self.delete(name)
            except ConnectError:
                pass
            msg = "it took too long to answer. Check the address, then try again" \
                if isinstance(e, subprocess.TimeoutExpired) else str(e)
            raise ConnectError("Couldn't connect: " + scrub(msg, secrets))
        return {"name": name, "start": listing["path"], "listing": listing}

    # ------------------------------------------------------------------ share links
    def add_link(self, url: str, password: str = "", plain_ok: bool = False) -> dict:
        """A pasted share link (sharelink.py): try its connections, most current first, and keep the first that
        lists. The link, its token and password are secrets: never returned, scrubbed from every message."""
        try:
            info = sharelink.classify(url)
            cands = sharelink.candidates(url, password)
        except sharelink.LinkError as e:
            raise ConnectError(scrub(str(e), [url, password]))
        if info["plain"] and not plain_ok:
            raise ConnectError(providers.plain_warning("http", info["host"])["warning"] + providers.PLAIN_ACK)
        name = self.free_name(sharelink.PREFIX)
        errors = []
        for c in cands:
            try:
                out = self._create_and_test(name, c.type, c.opts, c.start, c.secrets, obscure=True)
                return {**out, "kind": info["kind"], "label": info["label"], "host": info["host"]}
            except ConnectError as e:
                errors.append(scrub(str(e), c.secrets))
        if info["kind"] == "nextcloud" and any(_REFUSED in e for e in errors):
            raise ConnectError("Wrong password for this link: check it with whoever shared it, and type it again"
                               if password else
                               "This link needs a password: type it in the “Link password” box and try again")
        raise ConnectError(errors[0] if len(set(errors)) == 1 else
                           errors[-1] + (" The link may have expired or been removed."
                                         if info["kind"] == "nextcloud" else ""))

    def set_link_password(self, name: str, password: str) -> dict:
        """A new password for a saved Nextcloud/ownCloud share link (blank keeps the saved one). The connection
        is tested with it; if that fails, the old password is put back."""
        if not sharelink.is_link_remote(name):
            raise ConnectError("not a share link")
        dump = json.loads(self.run("config", "dump") or "{}")
        opts = dump.get(name)
        if not opts or opts.get("type") != "webdav":
            raise ConnectError("this kind of link has no password")
        if not isinstance(password, str) or not password:
            return {"ok": True, "changed": False}
        if len(password) > 300 or re.search(r"[\x00-\x1f\x7f]", password):
            raise ConnectError("that password has line breaks in it or is too long")
        new_style = "/public.php/dav/files/" in opts.get("url", "")
        old = {k: opts.get(k, "") for k in ("user", "pass")}
        upd = {"pass": password}
        if new_style:
            upd["user"] = "anonymous"
        self.run("config", "update", name, "--non-interactive", "--obscure", *option_args(upd), secrets=[password])
        try:
            self.browse(name, "", secrets=[password])
        except (ConnectError, subprocess.TimeoutExpired) as e:
            back = {"pass": old["pass"]}
            if new_style:
                back["user"] = old["user"]
            self.run("config", "update", name, "--non-interactive", "--no-obscure", *option_args(back),
                     secrets=[password])
            if isinstance(e, ConnectError) and _REFUSED in str(e):
                raise ConnectError("Wrong password for this link: the saved one was kept")
            raise ConnectError("Couldn't connect with that password, so the saved one was kept: "
                               + scrub(str(e), [password]))
        return {"ok": True, "changed": True}

    # ------------------------------------------------------------------ any other service: generated forms
    def _oauth_types(self) -> set:
        if not hasattr(self, "_info"):
            return set()
        return {b["Name"] for b in self._info if catalog.is_oauth(b)}

    def catalog(self) -> list:
        return catalog.entries(self.info())

    def form(self, typ: str) -> dict:
        try:
            return catalog.form(self.info(), typ)
        except catalog.CatalogError as e:
            raise ConnectError(str(e))

    def config_start(self, typ: str, fields: dict) -> dict:
        """Start connecting a service from its generated form. Saves what was typed, then follows the questions
        the service asks (a code, a choice, a browser sign-in) one step at a time: config_answer and
        finish_oauth go on. Returns the next step: {"step": "question"|"oauth"|"done", ...}."""
        try:
            opts, secrets = catalog.check_values(self.info(), typ, fields)
        except catalog.CatalogError as e:
            raise ConnectError(str(e))
        prefix = next((b.get("Prefix") for b in self.info() if b["Name"] == typ), "") or typ
        with self._lock:
            self._cancel_locked()
            name = self.free_name(prefix)
            args = ["config", "create", name, typ, "--non-interactive", "--obscure", *option_args(opts)]
            self._flow = {"kind": "config", "name": name, "type": typ, "secrets": list(secrets), "steps": 0,
                          "started": time.monotonic(), "step": "starting", "provider": typ,
                          "label": catalog.label_of(typ)}
            return self._config_run(args)

    def config_answer(self, value) -> dict:
        with self._lock:
            f = self._live_flow("config")
            if f.get("step") != "question":
                raise ConnectError("nothing is waiting for an answer: start again")
            try:
                v = catalog.check_answer(f["question"], value)
            except catalog.CatalogError as e:
                raise ConnectError(str(e))
            if v:                                     # any answer (a code, a token) stays out of messages and logs
                f["secrets"].append(v)
            return self._config_run(["config", "update", f["name"], "--continue", "--state", f["state"],
                                     "--result", v, "--non-interactive"])

    def config_current(self) -> dict | None:
        """The step a connection in progress waits on (to pick it up again after a page reload)."""
        f = self._flow
        if not f or f.get("kind") != "config" or self._expired(f):
            return None
        out = {"step": f["step"], "type": f["type"], "label": f["label"]}
        if f["step"] == "question":
            out["question"] = f["question"]
        if f["step"] == "oauth":
            out["auth_url"] = f["auth_url"]
        return out

    def _live_flow(self, kind: str) -> dict:
        f = self._flow
        if f is None or f.get("kind") != kind or self._expired(f):
            self._cancel_locked()
            raise ConnectError("that connection timed out or was cancelled: start again")
        return f

    @staticmethod
    def _expired(f: dict) -> bool:
        return time.monotonic() - f.get("started", 0) > FLOW_TTL

    def _config_run(self, args: list) -> dict:
        """One step of the engine's question-and-answer setup. Any failure removes the half-made connection."""
        f = self._flow
        f["steps"] += 1
        try:
            if f["steps"] > MAX_STEPS:
                raise ConnectError("the service kept asking questions: start again")
            r = subprocess.run(["rclone", *args], capture_output=True, env=self.env(), timeout=180,
                               executable=str(self.bin_dir / "rclone"))
            self.secure()
            if r.returncode:
                err = (r.stderr.decode(errors="replace").strip().splitlines() or [""])[-1]
                raise ConnectError(friendly(scrub(err, [*f["secrets"], *conf_secrets(self.conf)])))
            try:
                out = json.loads(r.stdout.decode(errors="replace") or "{}")
            except ValueError:
                raise ConnectError("the service's answer wasn't understood: start again")
            return self._config_next(out)
        except subprocess.TimeoutExpired:
            self._cancel_locked()
            raise ConnectError("the service took too long to answer: check your internet connection and start "
                               "again")
        except ConnectError:
            self._cancel_locked()
            raise

    def _config_next(self, out: dict) -> dict:
        f = self._flow
        state, opt, err = out.get("State") or "", out.get("Option"), out.get("Error") or ""
        if not state:
            if err:
                raise ConnectError(friendly(scrub(err, [*f["secrets"], *conf_secrets(self.conf)])))
            name, secrets = f["name"], f["secrets"]
            try:
                listing = self.browse(name, "", secrets=secrets)
            except (ConnectError, subprocess.TimeoutExpired) as e:
                msg = "it took too long to answer" if isinstance(e, subprocess.TimeoutExpired) else str(e)
                raise ConnectError("Couldn't connect: " + scrub(msg, secrets))
            self._flow = None
            return {"step": "done", "name": name, "start": listing["path"], "listing": listing}
        if not opt:                                   # nothing to ask: go on with the default
            return self._config_run(["config", "update", f["name"], "--continue", "--state", state, "--result", "",
                                     "--non-interactive"])
        if opt.get("Name") == "config_is_local":       # a browser sign-in: run it like the Dropbox one
            return self._config_oauth(state)
        f.update(step="question", state=state, question=catalog.question(opt, scrub(err, f["secrets"])))
        return {"step": "question", "question": f["question"]}

    def _config_oauth(self, state: str) -> dict:
        f = self._flow
        args = ["rclone", "config", "update", f["name"], "--continue", "--state", state, "--result", "true",
                "--non-interactive"]
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env(),
                                executable=str(self.bin_dir / "rclone"))
        lines: list[str] = []
        out: list[bytes] = []
        threading.Thread(target=_drain, args=(proc, lines, "stderr"), daemon=True).start()
        reader = threading.Thread(target=_collect, args=(proc, out), daemon=True)
        reader.start()
        f.update(proc=proc, lines=lines, out=out, reader=reader)
        link = self._wait_link(proc, lines)
        if link is None:
            raise ConnectError("the sign-in didn't start: start again")
        provider_url = _follow_once(link)
        f.update(step="oauth", auth_url=provider_url,
                 state_param=urllib.parse.parse_qs(urllib.parse.urlparse(provider_url).query).get("state", [""])[0])
        return {"step": "oauth", "auth_url": provider_url}

    @staticmethod
    def _wait_link(proc, lines, seconds=20):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and proc.poll() is None:
            m = next((LINK_RE.search(x) for x in list(lines) if LINK_RE.search(x)), None)
            if m:
                return m.group(0)
            time.sleep(0.1)
        return None

    def _sftp_files(self, name: str, plan, fields: dict) -> dict:
        """Trust on first use, confirmed: the host key is read again now and must be the one the user confirmed.
        It goes into a known_hosts file of this remote's own, and the private key (if any) into a key file; both
        mode 0600 in /data/rclone/ssh, named in rclone.conf relative to it so a restored backup still works."""
        want = str(fields.get("host_key_fingerprint") or "").strip()
        if not want:
            raise ConnectError("check the server's key fingerprint first")
        try:
            key = hostkey.scan(plan.host, plan.port)
        except hostkey.HostKeyError as e:
            raise ConnectError(str(e))
        if key["fingerprint"] != want:
            raise ConnectError("the server's key changed since you checked it: check the fingerprint again")
        self.env()
        self.ssh_dir.mkdir(exist_ok=True)
        os.chmod(self.ssh_dir, 0o700)
        _write_private(self.ssh_dir / f"{name}.known_hosts", hostkey.known_hosts_line(plan.host, plan.port, key))
        out = {"known_hosts_file": "${RCLONE_CONFIG_DIR}/ssh/%s.known_hosts" % name,
               "host_key_algorithms": key["algorithm"]}
        if plan.key_pem:
            _write_private(self.ssh_dir / f"{name}.key", plan.key_pem)
            out["key_file"] = "${RCLONE_CONFIG_DIR}/ssh/%s.key" % name
        return out

    # ------------------------------------------------------------------ sign-in flow
    def start_oauth(self, provider: str, name: str, client_id: str = "", client_secret: str = "") -> str:
        """Start a sign-in. Returns the provider URL the user opens in their own browser."""
        if provider not in OAUTH:
            raise ConnectError(f"unknown provider {provider!r}")
        client = own_client(provider, client_id, client_secret)
        with self._lock:
            self._cancel_locked()
            name = name or self.free_name(provider)
            check_name(name)
            if sharelink.is_link_remote(name):
                raise ConnectError("that name is kept for share links")
            if any(r["name"] == name for r in self.remotes()):
                raise ConnectError(f"a connection called {name!r} already exists: remove it first")
            typ, fixed, _ = OAUTH[provider]
            opts = dict(fixed)
            opts.update(client)
            secrets = [v for k, v in opts.items() if k in SECRET_FIELDS]
            args = ["rclone", "config", "create", name, typ, *option_args({**opts, "config_is_local": "true"})]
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
                log.info("sign-in didn't start: %s", scrub(" ".join(lines[-3:]), secrets)[:300])
                raise ConnectError("the sign-in didn't start. Try again in a minute")
            provider_url = _follow_once(link)
            state = urllib.parse.parse_qs(urllib.parse.urlparse(provider_url).query).get("state", [""])[0]
            self._flow = {"kind": "oauth", "proc": proc, "lines": lines, "name": name, "provider": provider,
                          "state": state, "secrets": secrets, "started": time.monotonic(), "step": "oauth",
                          "label": OAUTH[provider][2]}
            return provider_url

    def finish_oauth(self, pasted: str) -> dict:
        """The address the user's browser landed on after approving (http://localhost:53682/?code=...&state=...)."""
        with self._lock:
            f = self._flow
            if f is None or f.get("proc") is None or f["proc"].poll() is not None or f.get("step") != "oauth":
                self._cancel_locked()
                raise ConnectError("no sign-in is waiting: start again")
            want = f["state_param"] if f["kind"] == "config" else f["state"]
            self._deliver_code(pasted, want)
            if f["kind"] == "config":
                try:
                    f["proc"].wait(timeout=120)
                except subprocess.TimeoutExpired:
                    self._cancel_locked()
                    raise ConnectError("the sign-in didn't finish: start again")
                f["reader"].join(timeout=10)
                if f["proc"].returncode:
                    self._cancel_locked()
                    raise ConnectError("the sign-in didn't work: start again, and approve the access on the "
                                       "service's page")
                f.pop("proc", None)
                try:
                    out = json.loads(b"".join(f["out"]).decode(errors="replace") or "{}")
                except ValueError:
                    self._cancel_locked()
                    raise ConnectError("the service's answer wasn't understood: start again")
                f["steps"] += 1
                try:
                    return self._config_next(out)
                except ConnectError:
                    self._cancel_locked()
                    raise
            try:
                f["proc"].wait(timeout=60)
            except subprocess.TimeoutExpired:
                self._cancel_locked()
                raise ConnectError("the sign-in didn't finish: start again")
            self._flow = None
            self.secure()
            if f["proc"].returncode != 0 or not any(r["name"] == f["name"] and r["connected"] for r in self.remotes()):
                self._drop_unfinished(f["name"])
                log.info("sign-in failed: %s", scrub(" ".join(f["lines"][-3:]), f["secrets"])[:300])
                raise ConnectError("the sign-in didn't work: start again, and approve the access on the "
                                   "service's page")
            return {"step": "done", "name": f["name"], "provider": f["provider"], "start": ""}

    @staticmethod
    def _deliver_code(pasted: str, want_state: str):
        u = urllib.parse.urlparse((pasted or "").strip())
        try:
            port = u.port
        except ValueError:
            port = None
        if u.hostname not in ("localhost", "127.0.0.1") or port != AUTH_PORT:
            raise ConnectError("paste the whole address from the browser's address bar "
                               f"(it starts with http://localhost:{AUTH_PORT}/ or http://127.0.0.1:{AUTH_PORT}/)")
        q = urllib.parse.parse_qs(u.query)
        if q.get("error"):
            raise ConnectError("the service said no to the sign-in. Start again and choose Allow (or Accept)")
        if not q.get("code") or q.get("state", [""])[0] != want_state:
            raise ConnectError("that address doesn't belong to this sign-in: start again and paste the newest one")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{AUTH_PORT}{u.path or '/'}?{u.query}", timeout=30).read()
        except urllib.error.URLError:
            raise ConnectError("the sign-in had already stopped waiting: start again")

    def cancel(self):
        with self._lock:
            self._cancel_locked()

    def pending(self) -> dict | None:
        f = self._flow
        if f is None or self._expired(f):
            return None
        if f["kind"] == "oauth" and f["proc"].poll() is not None:
            return None
        return {"kind": f["kind"], "provider": f["provider"], "label": f["label"], "step": f.get("step")}

    def _cancel_locked(self):
        f, self._flow = self._flow, None
        if f is None:
            return
        if f.get("proc") is not None and f["proc"].poll() is None:
            f["proc"].kill()
            f["proc"].wait(timeout=10)
        if f.get("kind") == "config":                 # made by this flow and never finished: remove it
            try:
                if self.exists(f["name"]):
                    self.run("config", "delete", f["name"])
            except ConnectError:
                pass
        else:
            self._drop_unfinished(f["name"])

    def _drop_unfinished(self, name: str):
        """rclone writes the remote before sign-in finishes: remove it if it never got a token."""
        try:
            if any(r["name"] == name and not r["connected"] for r in self.remotes()):
                self.run("config", "delete", name)
        except ConnectError:
            pass

    # ------------------------------------------------------------------ browsing
    def browse(self, remote: str, path: str = "", secrets=()) -> dict:
        check_name(remote)
        path = clean_path(path)
        target = f"{remote}:{path}"
        items = json.loads(self.run("lsjson", "--max-depth", "1", "--no-modtime", "--no-mimetype", *NET_FLAGS,
                                    target, timeout=120, secrets=secrets) or "[]")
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
    for v in sorted((str(v) for v in secrets if v and len(str(v)) >= 3), key=len, reverse=True):
        text = text.replace(v, "***")
    text = _URL_USERINFO.sub("***@", text)
    return _SECRET_LINE.sub(r"\1\2***", text)


def conf_secrets(conf: Path) -> list[str]:
    """The secret values in rclone.conf (as stored: obscured passwords, keys, tokens), to scrub from messages."""
    out = []
    try:
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        cp.read(conf)
    except (OSError, configparser.Error):
        return out
    for sec in cp.sections():
        out += [v for k, v in cp[sec].items() if k in SECRET_FIELDS and v]
        if sharelink.is_link_remote(sec):
            out += [v for k, v in cp[sec].items() if k in LINK_SECRET_FIELDS and v and v != "anonymous"]
    return out


FRIENDLY = (
    ("knownhosts: key mismatch", "the server's identity (host key) isn't the one you trusted. If you changed or "
                                 "reinstalled that server, remove this connection and add it again; otherwise "
                                 "someone may be pretending to be your server"),
    ("knownhosts: key is unknown", "the server's identity (host key) isn't the one you trusted. Remove this "
                                   "connection and add it again"),
    ("unable to authenticate", "the server said no to the user name, password or key. Check them and try again"),
    ("530 ", "the FTP server said no to the user name or password. Check them and try again"),
    ("failed to verify certificate", "the server's security certificate isn't trusted (self-signed, or made for "
                                     "another name). For your own NAS, tick “self-signed certificate”"),
    ("x509", "the server's security certificate isn't trusted. For your own NAS, tick “self-signed certificate”"),
    ("401 Unauthorized", "the service said no to the user name or password. Check them (an app password, if the "
                         "service gives you one) and try again"),
    ("InvalidAccessKeyId", "the storage doesn't know that access key ID. Copy it again from your provider"),
    ("SignatureDoesNotMatch", "the secret key is wrong. Copy it again from your provider"),
    ("AccessDenied", "the storage said this key or link isn't allowed to read that folder"),
    ("403", "the service said this account or link isn't allowed to read that folder"),
    ("Forbidden", "the service said this account or link isn't allowed to read that folder"),
    ("404", "nothing was found at that address. Check it (or the link), then try again"),
    ("not found", "nothing was found there. Check the address or link, then try again"),
    ("NoSuchBucket", "there's no bucket with that name. Check it, then try again"),
    ("connection refused", "nothing answered at that address. Check the address and port, and that the server "
                           "is on"),
    ("no such host", "that server's name couldn't be found. Check the address for typos"),
    ("i/o timeout", "the server didn't answer in time. Check the address, and that the server is on"),
    ("deadline exceeded", "the service didn't answer in time. Try again in a minute"),
    ("network is unreachable", "this server can't reach the internet right now. Check its connection"),
    ("2fa", "the service needs a fresh two-step sign-in code. Start again and type the newest code"),
    ("password", "the service said no to the password. Check it and try again"),
    ("token", "the sign-in has expired or was withdrawn. Remove this connection and connect again"),
    ("rate", "the service is limiting requests right now. Wait a few minutes, then try again"),
)
_REFUSED = "said no to the user name or password"
GENERIC = "the service didn't accept the connection. Check what you typed (address, user name, password) and try again"


_LOG_PREFIX = re.compile(r"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d )?([A-Z]+ ?: )?(Fatal error: )?"
                         r"(Failed to create file system for \"[^\"]*\": )?(NewFs: )?")


def friendly(msg: str) -> str:
    """A plain explanation of the engine's last error line, with what to do next. The raw line (already scrubbed
    of secrets by the caller) goes to the server log only, never to the user."""
    msg = _LOG_PREFIX.sub("", (msg or "").strip(), count=1)
    if msg:
        log.info("storage engine said: %s", msg[:300])
    for needle, text in FRIENDLY:
        if needle.lower() in msg.lower():
            return text
    return GENERIC


def type_label(typ: str, opts: dict) -> str:
    if typ in OAUTH:
        return OAUTH[typ][2].replace(" (read-only)", "")
    if typ == "webdav":
        return {"nextcloud": "Nextcloud", "owncloud": "ownCloud"}.get(opts.get("vendor", ""), "Web folder (WebDAV)")
    if typ == "s3":
        return dict(providers.S3_PROVIDERS).get(opts.get("provider", ""), "S3")
    spec = next((v for v in providers.PROVIDERS.values() if v.type == typ), None)
    return spec.label if spec else catalog.label_of(typ)


def describe(opts: dict) -> str:
    """user@host:port or the address, from the options that aren't secret."""
    if opts.get("host"):
        hp = opts["host"] + (":" + opts["port"] if opts.get("port") else "")
        return (opts["user"] + "@" if opts.get("user") else "") + hp
    parts = [scrub(opts[k]) for k in ("url", "endpoint", "account", "library", "region") if opts.get(k)]
    if not parts:
        parts = [opts[k] for k in ("user", "username", "email", "apple_id", "login") if opts.get(k)][:1]
    return " · ".join(parts)


def _write_private(path: Path, text: str):
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def option_args(opts: dict) -> list:
    """`-- key value ...` for `rclone config create/update`, after its flags: past the `--`, a value starting with
    "-" (a password, or an obscured one, which is random base64url) is never read as a flag."""
    return ["--", *(x for kv in opts.items() for x in kv)]


def check_name(name: str):
    if not NAME_RE.match(name or ""):
        raise ConnectError("names use letters, digits, - and _ (up to 32), and don't start with -")


def clean_path(path: str) -> str:
    p = PurePosixPath("/" + (path or "").strip().strip("/"))
    if ".." in p.parts:
        raise ConnectError("bad folder path")
    return str(p).lstrip("/")


def _drain(proc, lines, stream="stdout"):
    for raw in getattr(proc, stream):
        lines.append(raw.decode(errors="replace").rstrip())
        del lines[:-50]


def _collect(proc, out):
    for raw in proc.stdout:
        out.append(raw)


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
        raise ConnectError(f"the sign-in didn't start (error {e.code}): try again")
    raise ConnectError("the sign-in didn't start: try again")


def link_name(spec: str) -> str:
    """The share-link connection a photo source reads from, or ""."""
    if not (spec or "").startswith("rclone:"):
        return ""
    name = spec[len("rclone:"):].split(":", 1)[0]
    return name if sharelink.is_link_remote(name) else ""


def source_text(spec: str, data_dir: Path) -> str:
    """The photo source in plain words: "Dropbox · folder Trailcams", "Nextcloud · cloud.example.com · folder
    Cams", "Folder on this server: /photos". Reads rclone.conf directly (no secret is ever part of it)."""
    spec = spec or ""
    if spec.startswith("local:"):
        return "Folder on this server: " + spec[len("local:"):]
    if not spec.startswith("rclone:"):
        return "not set"
    name, _, path = spec[len("rclone:"):].partition(":")
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(data_dir / "rclone" / "rclone.conf")
    except (OSError, configparser.Error):
        pass
    opts = dict(cp[name]) if cp.has_section(name) else {}
    if sharelink.is_link_remote(name):
        label, detail = sharelink.describe(opts)
    elif opts:
        label, detail = type_label(opts.get("type", ""), opts), describe(opts)
    else:
        label, detail = "a connection that was removed", ""
    folder = path.strip("/")
    return " · ".join(x for x in (label, detail, "folder " + folder if folder else "top folder") if x)
