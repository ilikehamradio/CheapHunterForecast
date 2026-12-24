"""“Paste a share link”: read photos from a Nextcloud or ownCloud shared folder link, without signing in. The
share's owner decides what it holds and can add a password, an expiry date, or cancel it at any time.

classify() looks at the link only (no network) and says what it is: a Nextcloud or ownCloud share this server can
read, a Google Drive or OneDrive link (offered the read-only sign-in instead), a Synology link (offered the NAS
itself), or a link to a service this server doesn't support (other cloud services, buckets, file-sending sites).
candidates() turns a readable link into the connections to try, most current first:

| Link | How it's read |
|---|---|
| Nextcloud `https://host/s/TOKEN` (also `/index.php/s/`) | WebDAV at `/public.php/dav/files/TOKEN` (Nextcloud 29+), user `anonymous` + the share password if set |
| ownCloud 10 and older Nextcloud, same link | WebDAV at `/public.php/webdav`, the token as user + the share password |

Nothing here scrapes a web page: a link is only ever read through the service's file protocol.

A public link lets anyone who has it see the photos, so a link is saved only after the user checks the disclaimer
(DISCLAIMER, versioned): admin_web records when and which version; a link source whose acceptance is missing or
older than DISCLAIMER_VERSION is paused until it's accepted again (service.Service._open_source).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlsplit

PREFIX = "publink"                  # internal names of link connections: publink, publink2, ...
DISCLAIMER_VERSION = 1
DISCLAIMER = {
    "version": DISCLAIMER_VERSION,
    "title": "Read this first: public share links",
    "points": [
        "Anyone who has a public link can see every photo in that folder. Links get forwarded, leaked and found "
        "by search engines. CheapHunter Forecast doesn't create, control or protect the link: your storage service "
        "does.",
        "You alone decide to share your photos this way, and you're solely responsible for who can see them. That "
        "includes any locations, people, vehicles or property in the photos and in their hidden details (for "
        "example the GPS position some cameras save in each photo).",
        "Some states restrict using, sharing or sending trail-camera images or live game information for hunting. "
        "You're responsible for following your state's laws and regulations. Check them.",
        "A password helps, but anyone who has both the link and the password can see these photos.",
        "Only use links to photos you own or have permission to use.",
        "CheapHunter Forecast is provided as is, without warranty, under the GPL-3.0-or-later license. Its authors "
        "aren't liable for how you share your data. This is not legal advice.",
        "Safer choices: a share with a password or an expiry date, or a private connection to your storage (pick "
        "your service from the list instead).",
    ],
    "accept": "I've read this. I'm responsible for who can see these photos and for following my state's laws.",
}
REMINDER = ("Your photos come from a public share link: anyone who has the link can see them. You're responsible "
            "for who has it and for following your state's laws.")

MAX_URL = 2000
CTRL = re.compile(r"[\x00-\x20\x7f]")
NC_PATH = re.compile(r"^(?P<base>(?:/[^/]+)*?)/(?:index\.php/)?s/(?P<token>[A-Za-z0-9]{5,64})/?(?:download/?)?$")


class LinkError(ValueError):
    """A problem with the link. The message never quotes it."""


@dataclass
class Candidate:
    type: str
    opts: dict
    start: str = ""
    secrets: list = field(default_factory=list)


# Links this server doesn't read: (host pattern, service, what to offer instead: ("oauth", key) a read-only sign-in,
# ("form", key) a hand-made form, or None)
OTHER = (
    (r"(^|\.)(drive|docs)\.google\.com$", "Google Drive", ("oauth", "drive")),
    (r"^1drv\.ms$|(^|\.)onedrive\.(live\.)?com$|(^|\.)sharepoint\.com$", "OneDrive", ("oauth", "onedrive")),
    (r"^gofile\.me$|(^|\.)quickconnect\.to$", "Synology", ("form", "smb")),
    (r"\.s3([.-][a-z0-9-]+)?\.amazonaws\.com$|^s3([.-][a-z0-9-]+)?\.amazonaws\.com$", "Amazon S3", ("form", "s3")),
    (r"(^|\.)photos\.google\.com$|^photos\.app\.goo\.gl$", "Google Photos", None),
    (r"(^|\.)storage\.(googleapis|cloud\.google)\.com$|^console\.cloud\.google\.com$", "Google Cloud Storage",
     None),
    (r"(^|\.)dropbox\.com$|^db\.tt$|(^|\.)dropboxusercontent\.com$", "Dropbox", None),
    (r"(^|\.)mega\.(nz|io|co\.nz)$", "MEGA", None),
    (r"(^|\.)icloud\.com$", "iCloud", None),
    (r"(^|\.)box\.com$|(^|\.)box\.net$", "Box", None),
    (r"(^|\.)pcloud\.(link|com)$", "pCloud", None),
    (r"(^|\.)disk\.yandex\.[a-z.]+$|^yadi\.sk$", "Yandex Disk", None),
    (r"^k00\.fr$|(^|\.)koofr\.(net|eu)$", "Koofr", None),
    (r"(^|\.)jottacloud\.com$|^jotta\.cloud$", "Jottacloud", None),
    (r"(^|\.)proton\.me$", "Proton Drive", None),
    (r"(^|\.)filen\.io$", "Filen", None),
    (r"(^|\.)zoho\.[a-z.]+$", "Zoho WorkDrive", None),
    (r"\.blob\.core\.windows\.net$", "Azure storage", None),
    (r"^(www\.)?pixeldrain\.(com|net)$", "Pixeldrain", None),
    (r"^(www\.)?archive\.org$", "Internet Archive", None),
    (r"(^|\.)(wetransfer\.com|we\.tl|mediafire\.com|terabox\.com|1024tera\.com|sendspace\.com|gofile\.io)$",
     "", None),
)
WORKS = "Nextcloud and ownCloud share links (they look like https://cloud.example.com/s/…)"
WHY = ("This server only connects where you can give limited, cancelable access: a Nextcloud or ownCloud share "
       "(which its owner can password-protect, give an expiry date or cancel), or a connection from the list.")


def _parse(url) -> tuple:
    if not isinstance(url, str) or not url.strip():
        raise LinkError("paste the whole link, starting with https://")
    url = url.strip()
    if len(url) > MAX_URL:
        raise LinkError("that link is too long")
    if CTRL.search(url):
        raise LinkError("that link has spaces or line breaks in it: copy it again, as one line")
    try:
        u = urlsplit(url)
        u.port
    except ValueError:
        raise LinkError("that isn't a web link")
    if u.scheme.lower() not in ("http", "https") or not u.hostname:
        raise LinkError("paste the whole link, starting with https://")
    if u.username is not None or u.password is not None:
        raise LinkError("leave the user name and password out of the link; the password has its own box")
    return url, u, u.hostname.lower()


def classify(url) -> dict:
    """What a pasted link is, without contacting anything. Never echoes the link."""
    url, u, host = _parse(url)
    path = unquote(u.path or "/")
    base = {"host": host, "plain": u.scheme.lower() == "http"}
    for rx, service, offer in OTHER:
        if not re.search(rx, host):
            continue
        if offer and offer[0] == "oauth":
            msg = (f"{service} share links can't be read here. Sign in to {service} instead: the server asks only "
                   "for read-only access, and you can cancel it at any time in your account's settings.")
        elif service == "Synology":
            msg = ("That's a Synology share link, which this server doesn't read. Connect to your Synology NAS "
                   "itself instead (a Windows share, SFTP or WebDAV from the list), with an account that can only "
                   "read the camera folder.")
        elif service == "Amazon S3":
            msg = ("Public bucket links aren't supported. Connect the bucket with a key that can only read it "
                   "instead (S3-compatible storage in the list). " + WHY)
        else:
            msg = ((f"{service} isn't supported" if service else "Download pages from file-sending services aren't "
                    "supported") + ". " + WHY)
        return {**base, "ok": False, "kind": "signin" if offer else "unsupported", "service": service,
                "offer": {"kind": offer[0], "key": offer[1]} if offer else None, "message": msg}
    if NC_PATH.match(path):
        return {**base, "ok": True, "kind": "nextcloud", "label": "Nextcloud or ownCloud share", "password": True}
    return {**base, "ok": False, "kind": "unknown", "service": "", "offer": None,
            "message": "This kind of link isn't supported. Links that work: " + WORKS + ". " + WHY}


def _clean(p: str) -> str:
    parts = [x for x in (p or "").split("/") if x and x != "."]
    if ".." in parts:
        raise LinkError("that link points outside its folder")
    return "/".join(parts)


def candidates(url, password: str = "") -> list[Candidate]:
    """The connections to try for a readable link, most current first. Secrets: the link, its token, the
    password."""
    c = classify(url)
    if not c["ok"]:
        raise LinkError(c["message"])
    url, u, host = _parse(url)
    if password is not None and not isinstance(password, str):
        raise LinkError("password: expected text")
    password = password or ""
    if re.search(r"[\x00-\x1f\x7f]", password):
        raise LinkError("password: no line breaks")
    if len(password) > 300:
        raise LinkError("password is too long")
    path = unquote(u.path or "/")
    kind = c["kind"]
    secrets = [url] + ([password] if password else [])
    if kind == "nextcloud":
        m = NC_PATH.match(path)
        token = m.group("token")
        root = f"{u.scheme}://{u.netloc}{m.group('base')}"
        start = _clean(parse_qs(u.query).get("path", [""])[0])
        secrets.append(token)
        new = {"url": f"{root}/public.php/dav/files/{token}/", "vendor": "other"}
        if password:
            new.update(user="anonymous", **{"pass": password})
        old = {"url": f"{root}/public.php/webdav/", "vendor": "other", "user": token}
        if password:
            old["pass"] = password
        return [Candidate("webdav", new, start, secrets), Candidate("webdav", old, start, secrets)]
    raise LinkError("the server doesn't know how to read this kind of link")


# Kinds of saved link connections, for their label (all but webdav were possible before only Nextcloud and ownCloud
# links were supported: connect.problem() marks those as no longer supported).
KIND_LABELS = {"webdav": "Nextcloud or ownCloud share", "azureblob": "Azure storage container",
               "s3": "public Amazon S3 bucket", "google cloud storage": "public Google Cloud Storage bucket",
               "pixeldrain": "Pixeldrain shared folder", "internetarchive": "Internet Archive item"}
KIND_HOSTS = {"s3": "amazonaws.com", "google cloud storage": "storage.googleapis.com",
              "pixeldrain": "pixeldrain.com", "internetarchive": "archive.org"}


def is_link_remote(name: str) -> bool:
    return bool(re.fullmatch(PREFIX + r"\d*", name or ""))


def describe(opts: dict) -> tuple[str, str]:
    """(label, host) of a saved link connection: never the link or its token."""
    typ = opts.get("type", "")
    host = ""
    for k in ("url", "sas_url"):
        if opts.get(k):
            try:
                host = urlsplit(opts[k]).hostname or ""
            except ValueError:
                host = ""
    if not host and typ == "azureblob" and opts.get("account"):
        host = opts["account"] + ".blob.core.windows.net"
    return "Shared link · " + KIND_LABELS.get(typ, "folder"), host or KIND_HOSTS.get(typ, "")


def ack_ok(ack: dict | None) -> bool:
    return bool(ack) and ack.get("version") == DISCLAIMER_VERSION and bool(ack.get("accepted_at"))
