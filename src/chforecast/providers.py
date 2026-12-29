"""The guided photo-source forms that sign in with a password or key (the read-only Google Drive and OneDrive
sign-ins are in connect.py).

Only services where the user can give this server limited, cancelable access are offered, plus their own hardware
(docs/sources.md, "Why only these?"): a NAS or server over SFTP, SMB or WebDAV, Nextcloud and ownCloud with an app
password, and S3-compatible or B2 buckets with a read-only key limited to one bucket.

Each provider is a form spec the web app renders (PROVIDERS, served without any value) and a builder that turns the
filled-in form into rclone options. Builders check every value first and their errors never quote a secret. rclone
itself stores the remote: `rclone config create --obscure` (connect.Rclone.create_remote), so passwords land in
rclone.conf obscured the way rclone requires. Obscuring is not encryption: anyone with the file can reveal them,
which is why /data/rclone is mode 0700, rclone.conf 0600, and backups 0600.

The server only lists and reads. Where rclone has a switch for it, the remote is set up so rclone doesn't try more
(SFTP runs no shell commands on the server and checks no hashes; S3 never tries to create the bucket).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from urllib.parse import urlsplit

from .pairing import local_host

HOST_RE = re.compile(r"^[A-Za-z0-9._%:-]{1,253}$")
SHARE_RE = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]{1,80}$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
KEY_BEGIN = re.compile(r"-----BEGIN (OPENSSH|RSA|EC|DSA|ENCRYPTED)? ?PRIVATE KEY-----")
MAX_KEY = 16 * 1024
YES = (True, "true", "1", "on", "yes")


class FormError(ValueError):
    """A problem with what was typed. The message never contains a secret."""


@dataclass(frozen=True)
class F:
    name: str
    label: str
    kind: str = "text"          # text, password (a secret), number, select, check, textarea (a secret: SFTP key)
    required: bool = False
    default: str = ""
    placeholder: str = ""
    help: str = ""
    choices: tuple = ()         # (value, label) for select

    @property
    def secret(self) -> bool:
        return self.kind in ("password", "textarea")


@dataclass(frozen=True)
class Spec:
    label: str
    type: str                   # rclone backend
    group: str
    fields: tuple
    note: str = ""
    docs: str = ""              # anchor in docs/sources.md
    hostkey: bool = False       # SFTP: confirm the server's key first
    plain: str = ""             # "http": may be asked to send things unencrypted, with a warning
    extra: dict = field(default_factory=dict)
    blurb: str = ""             # one line in the "Choose your storage" list
    tip: str = ""               # one line: the limited login to use (docs: "Use a limited login")

    def out(self) -> dict:
        d = asdict(self)
        d["fields"] = [{**asdict(f), "secret": f.secret} for f in self.fields]
        d.pop("extra")
        return d


def _url_field(ph):
    return F("url", "Server address", required=True, placeholder=ph)


USER = F("user", "User name", required=True)
S3_PROVIDERS = (("Other", "Other S3-compatible (Backblaze B2's S3 address, ...)"), ("AWS", "Amazon S3"),
                ("Cloudflare", "Cloudflare R2"), ("Minio", "MinIO"), ("Wasabi", "Wasabi"),
                ("DigitalOcean", "DigitalOcean Spaces"), ("Hetzner", "Hetzner Object Storage"),
                ("IDrive", "IDrive e2"), ("Scaleway", "Scaleway"), ("Synology", "Synology C2"),
                ("Ceph", "Ceph"), ("Storj", "Storj (S3 gateway)"))

# The one-line least-privilege tip under each form.
def _tip(what: str) -> str:
    return "Tip: use " + what + "If this server is ever lost or stolen, you cancel just that one."

PROVIDERS: dict[str, Spec] = {
    "nextcloud": Spec(
        "Nextcloud", "webdav", "Nextcloud or ownCloud", docs="nextcloud", plain="http",
        blurb="Your own Nextcloud, or a provider's (Hetzner Storage Share, ...).",
        fields=(_url_field("https://cloud.example.com/remote.php/dav/files/USER/"), USER,
                F("pass", "App password", "password", required=True,
                  help="Nextcloud → Personal settings → Security → Devices & sessions → Create new app password.")),
        note="An app password also works with two-factor sign-in. The address is shown in Nextcloud's Files app → "
             "Files settings → WebDAV.",
        tip=_tip("an app password (Settings → Security → “Create new app password”), not your main "
                 "password. "),
        extra={"vendor": "nextcloud"}),
    "owncloud": Spec(
        "ownCloud", "webdav", "Nextcloud or ownCloud", docs="owncloud", plain="http",
        blurb="Your own ownCloud server.",
        fields=(_url_field("https://cloud.example.com/remote.php/dav/files/USER/"), USER,
                F("pass", "App password", "password", required=True,
                  help="ownCloud → Settings → Security → App passcodes → Create new app passcode.")),
        note="Use an app password, not your login password: you can cancel it alone. The address is shown in the "
             "Files app's settings (gear icon, bottom left) under WebDAV.",
        tip=_tip("an app password (ownCloud → Settings → Security), not your main password. "),
        extra={"vendor": "owncloud"}),
    "webdav": Spec(
        "Web folder (WebDAV)", "webdav", "Your own server or NAS", docs="webdav", plain="http",
        blurb="A NAS or server that shares folders over the web (WebDAV).",
        fields=(_url_field("https://dav.example.com/photos/"), F("user", "User name"),
                F("pass", "Password", "password"),
                F("bearer_token", "Access token (instead of a password)", "password",
                  help="Only if your server gave you a token instead of a password.")),
        note="Many NAS boxes (Synology, QNAP, TrueNAS) can share folders this way: turn on their WebDAV service, "
             "then paste its address here.",
        tip=_tip("a user that can only read the photo folder, not your main password. ")),
    "sftp": Spec(
        "SFTP (secure file transfer)", "sftp", "Your own server or NAS", docs="sftp-ssh", hostkey=True,
        blurb="A NAS, Raspberry Pi or Linux computer you can log in to with SSH.",
        fields=(F("host", "Server", required=True, placeholder="nas.example.lan or 192.168.50.20"),
                F("port", "Port", "number", default="22"), USER,
                F("pass", "Password", "password", help="Or use a private key below."),
                F("key_pem", "Private key (OpenSSH or PEM)", "textarea",
                  placeholder="-----BEGIN OPENSSH PRIVATE KEY-----",
                  help="Paste it or load the file. It stays on this server, readable only by the server itself."),
                F("key_file_pass", "Key passphrase", "password")),
        note="The first time, the server shows the SFTP server's key fingerprint. Check it against the one your "
             "server shows, then confirm: from then on a different key is refused, so nobody can pretend to be "
             "your server.",
        tip=_tip("a read-only user limited to the photo folder, with a key login, not your main "
                 "password. ")),
    "smb": Spec(
        "Windows share / NAS share (SMB)", "smb", "Your own server or NAS", docs="smb--samba-windows-share-nas",
        blurb="A shared folder on a NAS or a Windows PC.",
        fields=(F("host", "Server", required=True, placeholder="nas.example.lan or 192.168.50.20"),
                F("share", "Share", placeholder="photos", help="Leave empty to choose from the server's shares."),
                F("user", "User name"), F("pass", "Password", "password"),
                F("domain", "Domain or workgroup", placeholder="WORKGROUP"),
                F("port", "Port", "number", default="445")),
        note="A shared folder on a NAS or a Windows PC, the same one you open from File Explorer.",
        tip=_tip("a read-only user, not your main password. ")),
    "s3": Spec(
        "S3-compatible (AWS, R2, Wasabi, MinIO, ...)", "s3", "Bucket storage (S3)",
        docs="s3-compatible-storage",
        blurb="Amazon S3, Cloudflare R2, Wasabi, MinIO and other bucket storage.",
        plain="http",
        fields=(F("provider", "Provider", "select", default="Other", choices=S3_PROVIDERS),
                F("endpoint", "Storage address (endpoint)", placeholder="s3.us-west-004.backblazeb2.com",
                  help="Your provider shows it next to your bucket. Not needed for Amazon S3. "
                       "R2: https://ACCOUNT_ID.r2.cloudflarestorage.com"),
                F("region", "Region", placeholder="us-east-1 (R2: auto)"),
                F("access_key_id", "Access key ID", required=True),
                F("secret_access_key", "Secret access key", "password", required=True),
                F("bucket", "Bucket", placeholder="optional: start in this bucket")),
        note="Use a key that can only read this one bucket: it needs only s3:ListBucket and s3:GetObject.",
        tip=_tip("a read-only key limited to the one bucket, not your main key. ")),
    "b2": Spec(
        "Backblaze B2", "b2", "Bucket storage (S3)", docs="backblaze-b2",
        blurb="Backblaze's bucket storage.",
        fields=(F("account", "Key ID", required=True), F("key", "Application key", "password", required=True),
                F("bucket", "Bucket", placeholder="optional: start in this bucket")),
        note="Backblaze → Application Keys → Add a New Application Key: pick the bucket and Read Only.",
        tip=_tip("a read-only key limited to the one bucket, not your main key. ")),
}
GROUPS = ("On this server", "Your own server or NAS", "Nextcloud or ownCloud", "Bucket storage (S3)", "Cloud sign-in, read-only")
# What a refusal or a no-longer-supported connection points to instead (the same list as the picker).
SWITCH_TO = ("a drive plugged into this server, its SFTP inbox or SD-card import (Settings → Photos & storage), "
             "your own server or NAS (SFTP, SMB or WebDAV), Nextcloud or ownCloud (an app password or a share "
             "link), S3-compatible or Backblaze B2 storage (a read-only key for one bucket), Google Drive "
             "(read-only) or OneDrive (read-only)")
WHY_ONLY = "this server only connects where you can give limited, cancelable access, or to your own hardware"
NOT_OFFERED = "That service isn't supported: " + WHY_ONLY + ". Supported: " + SWITCH_TO + "."


# ---------------------------------------------------------------------------- warnings
PLAIN = {
    ("http", "lan"): "Plain http:// to a private or local address: your password and photos travel unencrypted on "
                     "your home network, where any device on it could read them. Prefer https://.",
    ("http", "public"): "Plain http:// to an address that isn't a private or local IP: your password and photos "
                        "would travel unencrypted across the internet, where anyone along the way could read them "
                        "and log in to your storage. Use https://.",
}
PLAIN_ACK = " To use it anyway, check “Send it unencrypted”."


def plain_warning(kind: str, host: str) -> dict:
    """How strongly to warn about plain http:// (`kind` is kept for the API: everything is http now)."""
    level = "lan" if local_host(host.strip("[]")) else "public"
    return {"level": level, "warning": PLAIN[("http", level)]}


# ---------------------------------------------------------------------------- checks
def _val(f: dict, name: str, label: str, required=False, max_len=300) -> str:
    v = f.get(name, "")
    if isinstance(v, bool) or v is None:
        v = ""
    if not isinstance(v, (str, int)):
        raise FormError(f"{label}: expected text")
    v = str(v).strip()
    if CTRL_RE.search(v):
        raise FormError(f"{label}: no line breaks or control characters")
    if len(v) > max_len:
        raise FormError(f"{label} is too long")
    if required and not v:
        raise FormError(f"{label} is needed")
    return v


def _host(f: dict) -> str:
    v = _val(f, "host", "Server", required=True, max_len=253)
    if "/" in v or "@" in v:
        raise FormError("Server: just the name or IP address, without sftp://, a user or a folder")
    v = v[1:-1] if v.startswith("[") and v.endswith("]") else v
    if not HOST_RE.match(v):
        raise FormError("Server: letters, digits, dots and dashes only (or an IP address)")
    return v


def _port(f: dict, default: int | None) -> int | None:
    v = _val(f, "port", "Port", max_len=5)
    if not v:
        return default
    if not v.isdigit() or not 1 <= int(v) <= 65535:
        raise FormError("Port: a number from 1 to 65535")
    return int(v)


def _url(f: dict, name="url", label="Server address", required=True) -> str:
    v = _val(f, name, label, required=required, max_len=500)
    if not v:
        return v
    try:
        u = urlsplit(v)
        u.port
    except ValueError:
        raise FormError(f"{label}: not a web address")
    if u.scheme.lower() not in ("http", "https") or not u.hostname:
        raise FormError(f"{label}: start it with https:// (or http://)")
    if u.username is not None or u.password is not None:
        raise FormError(f"{label}: leave the user name and password out of the address; use their own boxes")
    return v


def _check(f: dict, name: str) -> bool:
    return f.get(name, False) in YES


def _plain_gate(f: dict, kind: str, host: str):
    if not _check(f, "plain_ok"):
        raise FormError(plain_warning(kind, host)["warning"] + PLAIN_ACK)


def _http_gate(f: dict, url: str):
    u = urlsplit(url if "://" in url else "https://" + url)
    if u.scheme.lower() == "http":
        _plain_gate(f, "http", u.hostname or "")


@dataclass
class Plan:
    type: str
    opts: dict                      # rclone options, in order
    start: str = ""                 # folder the picker opens first (SMB share, bucket)
    key_pem: str = ""               # SFTP private key, written to /data/rclone/ssh/<name>.key
    host: str = ""                  # SFTP: whose host key to check
    port: int = 0
    secrets: list = field(default_factory=list)


def build(provider: str, f: dict) -> Plan:
    if provider not in PROVIDERS:
        raise FormError(NOT_OFFERED)
    if not isinstance(f, dict):
        raise FormError("fields: expected an object")
    spec = PROVIDERS[provider]
    secrets = [str(f.get(x.name)) for x in spec.fields if x.secret and isinstance(f.get(x.name), str) and f.get(x.name)]
    plan = globals()["_" + spec.type](spec, f)
    plan.secrets = secrets
    return plan


def _webdav(spec: Spec, f: dict) -> Plan:
    url = _url(f)
    _http_gate(f, url)
    fd = {x.name: x for x in spec.fields}
    user = _val(f, "user", fd["user"].label, required=fd["user"].required)
    pw = _val(f, "pass", fd["pass"].label, required=fd["pass"].required)
    bearer = _val(f, "bearer_token", "Bearer token", max_len=4000)
    if pw and bearer:
        raise FormError("give a password or a bearer token, not both")
    vendor = spec.extra.get("vendor", "other")
    if vendor == "nextcloud" and "/remote.php/dav/files/" not in urlsplit(url).path:
        raise FormError("Server address: Nextcloud's ends in /remote.php/dav/files/USER/ (copy it from Files → "
                        "Files settings → WebDAV)")
    opts = {"url": url, "vendor": vendor}
    opts.update({k: v for k, v in (("user", user), ("pass", pw), ("bearer_token", bearer)) if v})
    return Plan("webdav", opts)


def _sftp(spec: Spec, f: dict) -> Plan:
    host, port = _host(f), _port(f, 22)
    user = _val(f, "user", "User name", required=True)
    pw = _val(f, "pass", "Password")
    key = f.get("key_pem", "") or ""
    if not isinstance(key, str):
        raise FormError("Private key: expected text")
    key = key.replace("\r\n", "\n").replace("\r", "\n").strip()
    key_pass = _val(f, "key_file_pass", "Key passphrase")
    if key:
        if len(key) > MAX_KEY:
            raise FormError("Private key: that's too long for a key")
        if "PuTTY-User-Key-File" in key:
            raise FormError("Private key: that's a PuTTY key; export it in OpenSSH format with PuTTYgen first")
        if not KEY_BEGIN.match(key) or "PRIVATE KEY-----" not in key.splitlines()[-1]:
            raise FormError("Private key: paste the whole private key, from -----BEGIN to -----END (not the .pub file)")
        key += "\n"
    elif key_pass:
        raise FormError("a key passphrase needs a private key")
    if not pw and not key:
        raise FormError("give a password or a private key")
    opts = {"host": host, "user": user}
    if port != 22:
        opts["port"] = str(port)
    if pw:
        opts["pass"] = pw
    if key_pass:
        opts["key_file_pass"] = key_pass
    # read-only and polite: no shell commands on the server (rclone otherwise probes the shell), no hash checks
    opts.update(shell_type="none", disable_hashcheck="true")
    return Plan("sftp", opts, key_pem=key, host=host, port=port)


def _smb(spec: Spec, f: dict) -> Plan:
    host, port = _host(f), _port(f, 445)
    share = _val(f, "share", "Share", max_len=80).strip("/\\")
    if share and not SHARE_RE.match(share):
        raise FormError("Share: just the share's name, without slashes")
    user, pw = _val(f, "user", "User name"), _val(f, "pass", "Password")
    domain = _val(f, "domain", "Domain", max_len=64)
    opts = {"host": host}
    if port != 445:
        opts["port"] = str(port)
    opts.update({k: v for k, v in (("user", user), ("pass", pw), ("domain", domain)) if v})
    return Plan("smb", opts, start=share)


def _bucket(f: dict) -> str:
    b = _val(f, "bucket", "Bucket", max_len=255).strip("/")
    if b and (".." in b.split("/") or "\\" in b):
        raise FormError("Bucket: a bucket name, optionally with a folder")
    return b


def _s3(spec: Spec, f: dict) -> Plan:
    provider = _val(f, "provider", "Provider") or "Other"
    if provider not in dict(S3_PROVIDERS):
        raise FormError("Provider: choose one from the list (or Other)")
    endpoint = _val(f, "endpoint", "Storage address", max_len=300)
    if endpoint:
        if "://" in endpoint:
            _url({"e": endpoint}, "e", "Storage address")
        elif "/" in endpoint or "@" in endpoint or " " in endpoint:
            raise FormError("Storage address: a name such as s3.example.com, or an https:// address")
        _http_gate(f, endpoint)
    elif provider != "AWS":
        raise FormError("Storage address is needed for this provider: copy it from your provider's bucket page")
    region = _val(f, "region", "Region", max_len=64)
    opts = {"provider": provider, "env_auth": "false",
            "access_key_id": _val(f, "access_key_id", "Access key ID", required=True, max_len=200),
            "secret_access_key": _val(f, "secret_access_key", "Secret access key", required=True, max_len=200)}
    if endpoint:
        opts["endpoint"] = endpoint
    if region:
        opts["region"] = region
    opts["no_check_bucket"] = "true"        # a read-only key can't create buckets; don't let rclone try
    return Plan("s3", opts, start=_bucket(f))


def _b2(spec: Spec, f: dict) -> Plan:
    opts = {"account": _val(f, "account", "Key ID", required=True, max_len=200),
            "key": _val(f, "key", "Application key", required=True, max_len=200)}
    return Plan("b2", opts, start=_bucket(f))


def specs_out() -> dict:
    return {k: v.out() for k, v in PROVIDERS.items()}
