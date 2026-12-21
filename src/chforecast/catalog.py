"""The "Choose your storage" list and the forms for services without a hand-made form, built from the storage
engine's own description of every service it supports (`rclone config providers`, JSON).

Each service becomes an entry (a friendly name, a short description, a group, whether it signs in through the
browser) and a form: required questions first, the rest folded under "More options", password boxes for secrets,
examples as dropdowns, defaults filled in, and the engine's help text shortened into plain words. Nothing here
contacts anything: it only reshapes that description.

Left out of the list: services that would read this server's own disk, wrap other connections by path, keep
things in memory, or can't usefully hold trail-camera photos, and every option that runs a program, reads a file on
this server or uses the server's own cloud identity. The same checks run again on what the browser sends back
(check_values), so a form can't be edited into one of them.

User-facing text never names the engine: help that mentions it, its command-line flags or its config file is
reworded or dropped (plain()).
"""
from __future__ import annotations

import re

from . import providers

# Not offered at all: this server's own disk, wrappers of other connections, memory, read-only web indexes and
# archive readers, datasets, and services whose official interface can no longer read a user's own photos.
HIDDEN = {"local", "alias", "union", "combine", "chunker", "hasher", "crypt", "compress", "cache", "memory",
          "tardigrade", "archive", "http", "doi",
          # Google Photos' API only lets other apps see photos those apps uploaded themselves (since 2025)
          "google photos",
          # no official way in for other apps (the engine uses their private web interfaces): left out on purpose,
          # so the server doesn't sign in where the service hasn't said other apps may (still possible through the
          # Expert box for someone who accepts that)
          "iclouddrive", "protondrive"}
# Services with a form of their own (providers.py, connect.OAUTH): listed through that form instead.
DEDICATED = {"dropbox": ("oauth", "dropbox"), "drive": ("oauth", "drive"), "onedrive": ("oauth", "onedrive"),
             "webdav": ("form", "webdav"), "seafile": ("form", "seafile"), "sftp": ("form", "sftp"),
             "ftp": ("form", "ftp"), "smb": ("form", "smb"), "s3": ("form", "s3"), "b2": ("form", "b2")}

GROUPS = ("Cloud sign-in", "Your own server or NAS", "Object storage", "More services")
# kept short on purpose: the best-known services up top, everything else under "More services" (and the search)
SIGNIN = {"box", "pcloud", "mega", "koofr", "jottacloud", "yandex", "filen",
          "internxt", "kdrive", "hidrive", "zoho"}
OBJECT = {"azureblob", "google cloud storage"}
NAS = {"hdfs"}

LABELS = {
    "pcloud": "pCloud", "koofr": "Koofr / Digi Storage", "mega": "MEGA",
    "jottacloud": "Jottacloud", "yandex": "Yandex Disk", "zoho": "Zoho WorkDrive", "box": "Box",
    "google cloud storage": "Google Cloud Storage", "hidrive": "HiDrive (STRATO)",
    "mailru": "Mail.ru Cloud", "putio": "put.io", "premiumizeme": "premiumize.me", "sharefile": "Citrix ShareFile",
    "azureblob": "Azure Blob Storage", "azurefiles": "Azure Files", "fichier": "1Fichier", "filen": "Filen",
    "internxt": "Internxt Drive", "kdrive": "Infomaniak kDrive", "pikpak": "PikPak", "seafile": "Seafile",
    "oracleobjectstorage": "Oracle Object Storage", "swift": "OpenStack Swift", "hdfs": "Hadoop (HDFS)",
    "storj": "Storj", "sia": "Sia", "filefabric": "Enterprise File Fabric", "huaweidrive": "Huawei Drive",
    "internetarchive": "Internet Archive", "linkbox": "Linkbox", "opendrive": "OpenDrive", "pixeldrain": "Pixeldrain",
    "quatrix": "Quatrix", "sugarsync": "SugarSync", "ulozto": "Uloz.to", "gofile": "Gofile", "filelu": "FileLu",
    "filescom": "Files.com", "netstorage": "Akamai NetStorage", "qingstor": "QingStor", "cloudinary": "Cloudinary",
    "imagekit": "ImageKit", "dosya": "dosya.dev", "drime": "Drime", "shade": "Shade", "smb": "SMB"}
BLURBS = {
    "pcloud": "Swiss cloud storage. Sign in with your pCloud account.",
    "box": "Business cloud storage. Sign in with your Box account.",
    "mega": "Encrypted cloud storage. Your MEGA email and password.",
    "jottacloud": "Norwegian cloud storage. Uses a one-time code from Jottacloud's website.",
    "yandex": "Sign in with your Yandex account.", "zoho": "Sign in with your Zoho account.",
    "koofr": "Koofr, Digi Storage and other Koofr-based storage.",
    "filen": "Encrypted cloud storage. Your Filen email, password and API key.",
    "internxt": "Encrypted cloud storage. Your Internxt email and password.",
    "google cloud storage": "Google's bucket storage for businesses (not Google Drive).",
    "azureblob": "Microsoft's bucket storage for businesses.",
    "hdfs": "A Hadoop cluster on your own network.",
    "pixeldrain": "File sharing site. Your account, or a shared folder.",
    "internetarchive": "Items on archive.org.",
}
DOCS = {"google cloud storage": "googlecloudstorage", "oracleobjectstorage": "oracleobjectstorage"}
DOCS_BASE = "https://rclone.org/"          # the engine's per-service setup notes, opened in the user's browser

# Per-service words on top of the engine's own: steps to get what the form asks for, a warning about what the
# server gets, and a note (a safer way). Steps may hold `code` and https:// links, nothing else.
STEPS = {
    "filen": ("Get your API key in 3 steps", (
              "Download the Filen CLI from https://github.com/FilenCloudDienste/filen-cli (open Releases and pick "
              "the file for your computer).",
              "Install it, then open a terminal and run `filen export-api-key`.",
              "Sign in with your Filen email and password when it asks. Copy the key it shows and paste it below "
              "as the API key.")),
}
WARN = {
    "filen": "This gives the server full access to your whole Filen account: your email, password and API key are "
             "kept on the server. Filen has no read-only option.",
}
NOTES = {
    "filen": "Safer: sync the camera folder from Filen to a NAS or PC with the Filen CLI (cloud to local), then "
             "connect that computer here with SFTP or a Windows share (SMB) and a read-only user. Your Filen "
             "password then never reaches this server.",
}
# One line under every form that asks for a password or a secret key (not the browser sign-ins: their password
# never reaches the server). Services with no limited login get their own words above instead (TIPS[...] = "").
TIP = ("Tip: if the service offers an app password or a read-only key, use that, not your main password. If this "
       "server is ever lost or stolen, you cancel just that one.")
TIPS = {"filen": ""}

# Options never shown or accepted: run a program, read a file or socket on this server, use the server's own
# cloud identity, or are filled in by sign-in itself. And options that only matter when writing.
DENIED = re.compile(r"(^ssh$|_command$|^server_command$|_file$|_path$|_dir$|socket|ccache|(^|_)proxy$|^env_auth$|"
                    r"(^|_)msi(_|$)|^use_emulator$|^use_az$|^token$|^auth_url$|^token_url$|^client_credentials$|"
                    r"^config_|^description$|^encoding$|^tokenurl$)", re.I)
NOISE = re.compile(r"(upload|chunk|cutoff|_acl$|storage_class|hard_delete|trashed|server_side|concurrency|"
                   r"leave_parts|memory_limit|^debug$|copy|versions|disable_|mtime|^location$|^tier$|"
                   r"^archive_tier|^public_access|_batch|^pacer|^list_|storage_policy|item_derive|access_tier|"
                   r"directory_markers|^tpslimit)", re.I)
MASK = re.compile(r"(pass|secret|key|token|grant|credential|sas_url|connection_string|2fa)", re.I)
IDENTITY = {"user", "username", "email", "apple_id", "account", "login", "client_id"}
DROP_HELP = re.compile(r"internal use only|set automatically|cleanup command|don't set this", re.I)
HELP = {
    "client_id": "Only if you made your own app with this service. Leave it empty normally.",
    "client_secret": "Only if you made your own app with this service. Leave it empty normally.",
    ("pcloud", "hostname"): "Leave it as it is: your region is picked up when you sign in.",
    ("mega", "2fa"): "Only if your MEGA account asks for a code from an authenticator app. Type the current code.",
    ("filen", "api_key"): "The key from step 3 above. It works like your password: keep it secret.",
}
NAMES = {
    "user": "User name", "username": "User name", "pass": "Password", "password": "Password", "email": "Email",
    "api_key": "API key", "2fa": "Two-step sign-in code", "otp_secret_key": "Two-step sign-in secret key",
    "mailbox_password": "Mailbox password (only for a two-password account)", "hostname": "Region",
    "region": "Region", "endpoint": "Server address", "url": "Address",
    "client_id": "Your own app's ID (optional)", "client_secret": "Your own app's secret (optional)",
    "root_folder_id": "Folder ID", "account": "Account name", "key": "Key", "provider": "Service",
    "access_key_id": "Access key ID", "secret_access_key": "Secret key",
    "namenode": "Name node address(es)", "permanent_token": "Permanent token", "api_password": "API password",
}
MAX_VALUE = 16 * 1024
CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class CatalogError(ValueError):
    """A problem with what was sent. The message never contains a value."""


# ---------------------------------------------------------------------------- plain words
_FLAG = re.compile(r"`?(?<![\w/])--[a-z0-9][a-z0-9-]*(?:[ =][^\s`]+)?`?", re.I)
_MDLINK = re.compile(r"\[([^\]]+)\]\((?:/[^)]*|https?://rclone\.org[^)]*)\)")
_ENGINE = ((re.compile(r"\bpassword for rclone\s*\(?generate", re.I), "app password for this server: generate"),
           (re.compile(r"\brclone\.conf\b|\bconfig(?:uration)? file\b", re.I), "the server's settings"),
           (re.compile(r"\brclone (?:config|authorize|lsd|ls|mount|serve|copy|sync|backend)\b[^.]*", re.I), ""),
           (re.compile(r"\b(?:for|by|to) rclone\b", re.I), "for this server"),
           (re.compile(r"\brclone's\b", re.I), "this server's"),
           (re.compile(r"\brclone\b", re.I), "this server"))
_SKIP = re.compile(r"leave blank normally|internal use only|set automatically|^see (?:the )?(?:docs|https?:)|"
                   r"command line|environment variable|^properties:|^example:|(?<![\w/])--[a-z]|\boauth\b|"
                   r"\bmount(?:ing)?\b.*\bvfs\b|this flag", re.I)
_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def plain(text: str, limit: int = 220) -> str:
    """The engine's help in plain words: its first paragraphs, without flags, markdown, the engine's name, and
    lines meant for programmers; cut at a sentence end near `limit`."""
    out: list[str] = []
    for para in re.split(r"\n\s*\n", (text or "").strip()):
        p = " ".join(para.split())
        p = " ".join(x for x in _SENT.split(p) if not _SKIP.search(x))
        if not p:
            continue
        p = _MDLINK.sub(r"\1", p)
        p = _FLAG.sub("", p).replace("`", "")
        for rx, sub in _ENGINE:
            p = rx.sub(sub, p)
        p = re.sub(r"\s+([.,;:])", r"\1", re.sub(r"\s{2,}", " ", p)).strip(" ,;")
        if p:
            out.append(p)
        if sum(map(len, out)) >= limit:
            break
    s = " ".join(out)
    if len(s) > limit:
        cut = max(s.rfind(". ", 0, limit), s.rfind("? ", 0, limit))
        s = s[:cut + 1] if cut > 40 else s[:limit].rsplit(" ", 1)[0] + "…"
    return s


def _label(o: dict) -> str:
    name = o["Name"]
    if name in NAMES:
        return NAMES[name]
    first = plain((o.get("Help") or "").split("\n")[0], 80).rstrip(".")
    if first and len(first) <= 48:
        return first[0].upper() + first[1:]
    return name.replace("_", " ").capitalize()


def _help(o: dict, label: str, typ: str = "") -> str:
    if (typ, o["Name"]) in HELP or o["Name"] in HELP:
        return HELP.get((typ, o["Name"])) or HELP[o["Name"]]
    h = plain(o.get("Help") or "")
    first = h.split(". ")[0].rstrip(".")
    if first.lower() == label.lower() or first.lower() == label.lower().split(" (")[0]:
        h = h[len(first):].lstrip(". ")
    return h


def _choices(o: dict) -> list:
    out = []
    for e in o.get("Examples") or []:
        v = str(e.get("Value", ""))
        lab = plain((e.get("Help") or v).split("\n")[0], 90).rstrip(".") or v or "(none)"
        out.append([v, lab])
    return out


# ---------------------------------------------------------------------------- the list
def by_type(info: list) -> dict:
    return {b["Name"]: b for b in info}


def is_oauth(b: dict) -> bool:
    """Signs in through the browser: has the standard sign-in options (client ID + token)."""
    names = {o["Name"]: o for o in b.get("Options", [])}
    return "token" in names and "client_id" in names and (names["client_id"].get("Help") or "").startswith("OAuth")


def label_of(typ: str, b: dict | None = None) -> str:
    if typ in LABELS:
        return LABELS[typ]
    d = (b or {}).get("Description") or typ
    return d if len(d) <= 32 else typ.capitalize()


def offered(b: dict) -> bool:
    return not (b.get("Hide") or b["Name"] in HIDDEN or b["Name"] in DEDICATED)


def group_of(typ: str, oauth: bool) -> str:
    if typ in OBJECT:
        return "Object storage"
    if typ in NAS:
        return "Your own server or NAS"
    return "Cloud sign-in" if typ in SIGNIN else "More services"


def docs_url(typ: str) -> str:
    return DOCS_BASE + DOCS.get(typ, typ.replace(" ", "")) + "/"


def entries(info: list) -> list[dict]:
    """Every service the generated forms offer, sorted by name within the groups (no form fields)."""
    out = []
    for b in info:
        if not offered(b):
            continue
        typ, oauth = b["Name"], is_oauth(b)
        label = label_of(typ, b)
        desc = b.get("Description") or ""
        blurb = BLURBS.get(typ) or (plain(desc, 90) if desc.lower() != label.lower() and len(desc) > len(label)
                                     else ("Sign in with your " + label + " account." if oauth else ""))
        out.append({"type": typ, "label": label, "blurb": blurb, "group": group_of(typ, oauth), "oauth": oauth,
                    "docs": docs_url(typ)})
    return sorted(out, key=lambda e: (GROUPS.index(e["group"]), e["label"].lower()))


# ---------------------------------------------------------------------------- one service's form
def visible(o: dict) -> bool:
    return not (int(o.get("Hide") or 0) & 1) and not DENIED.search(o["Name"]) and not DROP_HELP.search(
        o.get("Help") or "")


def is_secret(o: dict) -> bool:
    return bool(o.get("IsPassword") or (o.get("Sensitive") and o["Name"] not in IDENTITY))


def field(o: dict, oauth: bool = False, typ: str = "") -> dict:
    label = _label(o)
    otype = o.get("Type") or "string"
    secret = is_secret(o)
    choices = _choices(o)
    if otype == "bool":
        kind = "check"
        choices = []
    elif choices and not secret:
        kind = "select"
    elif secret and MASK.search(o["Name"]):
        kind = "password"
    else:
        kind = "text"
    default = "" if secret else str(o.get("DefaultStr") or "")
    # browser sign-in services: the sign-in is the form; only a choice without a default (a region) stays on top
    advanced = bool(o.get("Advanced")) or (oauth and not o.get("Required") and not (choices and not default))
    return {"name": o["Name"], "label": label, "kind": kind, "required": bool(o.get("Required")) and not advanced,
            "advanced": advanced, "default": default, "help": _help(o, label, typ), "choices": choices,
            "exclusive": bool(o.get("Exclusive")),
            # what the form starts with: the default, else the first example of a choice (a region, a sub-service)
            "preset": default or (choices[0][0] if kind == "select" and not advanced else ""),
            "provider": o.get("Provider") or "", "secret": secret,
            "obscured": bool(o.get("IsPassword"))}


def form(info: list, typ: str) -> dict:
    """The generated form for one service: {type, label, blurb, oauth, docs, note, fields}."""
    b = by_type(info).get(typ)
    if b is None or not offered(b):
        raise CatalogError("that service isn't offered here")
    oauth = is_oauth(b)
    fields = [field(o, oauth, typ) for o in b.get("Options", []) if visible(o) and not NOISE.search(o["Name"])]
    fields.sort(key=lambda f: (f["advanced"], f["name"] != "provider", not f["required"]))
    e = next(x for x in entries([b]))
    asks_secret = any(f["kind"] == "password" and not f["advanced"] for f in fields)
    return {**e, "note": NOTES.get(typ, ""), "steps_title": STEPS.get(typ, ("", ()))[0],
            "steps": list(STEPS.get(typ, ("", ()))[1]), "warn": WARN.get(typ, ""),
            "tip": TIPS.get(typ, TIP) if asks_secret and not oauth else "", "fields": fields}


def applies(cond: str, provider: str) -> bool:
    """An option meant only for some sub-providers ("koofr", "other", "!a,b")."""
    if not cond:
        return True
    neg = cond.startswith("!")
    hit = provider in [x.strip() for x in cond.lstrip("!").split(",")]
    return hit != neg


def check_values(info: list, typ: str, values: dict) -> tuple[dict, list]:
    """(options to save, secret values) from a filled-in generated form, checked against the same rules the form
    was built with. Errors name the field, never its value."""
    if not isinstance(values, dict):
        raise CatalogError("fields: expected an object")
    f = form(info, typ)
    by_name: dict[str, list] = {}
    for x in f["fields"]:
        by_name.setdefault(x["name"], []).append(x)
    provider = str(values.get("provider") or "") if "provider" in by_name else ""
    opts, secrets = {}, []
    for k, v in values.items():
        if k not in by_name:
            raise CatalogError(f"{typ} has no setting called {k!r}"[:100] if re.fullmatch(r"\w{1,40}", str(k))
                               else "unknown setting")
        cands = [x for x in by_name[k] if applies(x["provider"], provider)] or by_name[k]
        x = cands[0]
        if isinstance(v, bool):
            v = "true" if v else "false"
        elif isinstance(v, (int, float)):
            v = str(v)
        elif v is None:
            v = ""
        elif not isinstance(v, str):
            raise CatalogError(f"{x['label']}: expected text")
        v = v.strip() if not x["secret"] else v
        if CTRL.search(v) or "\n" in v or "\r" in v:
            raise CatalogError(f"{x['label']}: no line breaks or control characters")
        if len(v) > MAX_VALUE:
            raise CatalogError(f"{x['label']} is too long")
        if x["kind"] == "check" and v not in ("true", "false", ""):
            raise CatalogError(f"{x['label']}: on or off")
        if v and x["exclusive"] and x["choices"] and v not in [c[0] for c in x["choices"]]:
            raise CatalogError(f"{x['label']}: choose one from the list")
        if not v or (v == x["default"] and not x["required"]):
            continue
        opts[k] = v
        if x["secret"]:
            secrets.append(v)
    for x in f["fields"]:
        if x["required"] and applies(x["provider"], provider) and not opts.get(x["name"]) and not x["default"]:
            raise CatalogError(f"{x['label']} is needed")
    return opts, secrets


# ---------------------------------------------------------------------------- questions asked while connecting
def question(opt: dict, error: str = "") -> dict:
    """One question the engine asks while connecting (a code, a choice, a second password), as a form field."""
    o = dict(opt or {})
    o.setdefault("Name", "answer")
    q = field(o)
    q["help"] = plain(o.get("Help") or "", 420)
    first = (o.get("Help") or "").split("\n")[0]
    if o["Name"] not in NAMES and first:
        lab = plain(first, 90).rstrip(".:")
        q["label"] = lab if 0 < len(lab) <= 70 else q["label"]
        if q["help"].lower().startswith(q["label"].lower()):
            q["help"] = q["help"][len(q["label"]):].lstrip(".: ")
    q["required"] = bool(o.get("Required"))
    q["error"] = plain(error or "", 200)
    q["default"] = "" if q["secret"] else str(o.get("DefaultStr") if o.get("DefaultStr") is not None
                                                else o.get("Default") if o.get("Default") is not None else "")
    q["type"] = o.get("Type") or "string"
    return q


def check_answer(q: dict, value) -> str:
    if isinstance(value, bool):
        value = "true" if value else "false"
    if value is None:
        value = ""
    if not isinstance(value, (str, int, float)):
        raise CatalogError("answer: expected text")
    v = str(value)
    v = v if q.get("secret") else v.strip()
    if CTRL.search(v) or "\n" in v or len(v) > MAX_VALUE:
        raise CatalogError("answer: one line of text")
    if q.get("kind") == "check" and v not in ("true", "false"):
        raise CatalogError("answer: yes or no")
    if v and q.get("exclusive") and q.get("choices") and v not in [c[0] for c in q["choices"]]:
        raise CatalogError("choose one from the list")
    if not v and q.get("required") and not q.get("default"):
        raise CatalogError("an answer is needed")
    return v


def dedicated_entries() -> list[dict]:
    """The hand-made forms, in the same shape as entries(), for one mixed list."""
    from .connect import OAUTH
    out = [{"key": k, "kind": "oauth", "type": v[0], "label": v[2].replace(" (read-only)", ""),
            "blurb": OAUTH_BLURBS.get(k, ""), "group": "Cloud sign-in", "oauth": True} for k, v in OAUTH.items()]
    for k, spec in providers.PROVIDERS.items():
        out.append({"key": k, "kind": "form", "type": spec.type, "label": spec.label, "blurb": spec.blurb,
                    "group": spec.group, "oauth": False})
    return out


OAUTH_BLURBS = {"dropbox": "Sign in with your Dropbox account.",
                "drive": "Sign in with your Google account. Read-only.",
                "onedrive": "Sign in with your Microsoft account. Read-only."}
