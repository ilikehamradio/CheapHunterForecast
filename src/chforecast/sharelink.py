"""“Paste a share link”: read photos from a shared folder link, without signing in, where the storage service
offers an official way to list a shared folder from its link and the storage engine supports it.

classify() looks at the link only (no network) and says what it is: one this server can read, one that needs the
service's own sign-in instead (Google Drive, Dropbox, OneDrive, MEGA, ...), or one it doesn't know.
candidates() turns a readable link into the connection(s) to try, most current first:

| Link | How it's read |
|---|---|
| Nextcloud `https://host/s/TOKEN` (also `/index.php/s/`) | WebDAV at `/public.php/dav/files/TOKEN` (Nextcloud 29+), user `anonymous` + the share password if set |
| ownCloud 10 and older Nextcloud, same link | WebDAV at `/public.php/webdav`, the token as user + the share password |
| Azure Blob container, with a SAS token (`?sv=...&sig=...`) | the SAS URL; without one, a public container by account name |
| Amazon S3 public bucket (`BUCKET.s3.REGION.amazonaws.com`, `s3.REGION.amazonaws.com/BUCKET`) | S3 without keys |
| Google Cloud Storage public bucket (`storage.googleapis.com/BUCKET`) | GCS anonymous access |
| Pixeldrain shared folder (`pixeldrain.com/d/ID`) | Pixeldrain's shared-directory access |
| Internet Archive item (`archive.org/details/ID`) | Internet Archive without keys |

Nothing here scrapes a web page: a link is only ever read through the service's file protocol or API.

A public link lets anyone who has it see the photos, so a link is saved only after the user ticks the disclaimer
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
SEAFILE_PATH = re.compile(r"^(?:/[^/]+)*?/(?P<kind>[dfg])/(?P<token>[0-9a-f]{10,40})/?")


class LinkError(ValueError):
    """A problem with the link. The message never quotes it."""


@dataclass
class Candidate:
    type: str
    opts: dict
    start: str = ""
    secrets: list = field(default_factory=list)


# Links that can't be read without signing in: (host pattern, service, what to offer instead)
# offer: ("oauth", key) a sign-in form, ("form", key) a hand-made form, ("service", type) a generated form, or None.
SIGNIN = (
    (r"(^|\.)(drive|docs)\.google\.com$", "Google Drive", ("oauth", "drive")),
    (r"(^|\.)photos\.google\.com$|^photos\.app\.goo\.gl$", "Google Photos", None),
    (r"(^|\.)dropbox\.com$|^db\.tt$|(^|\.)dropboxusercontent\.com$", "Dropbox", ("oauth", "dropbox")),
    (r"^1drv\.ms$|(^|\.)onedrive\.(live\.)?com$|(^|\.)sharepoint\.com$", "OneDrive", ("oauth", "onedrive")),
    (r"(^|\.)mega\.(nz|io|co\.nz)$", "MEGA", ("service", "mega")),
    (r"(^|\.)icloud\.com$", "iCloud", None),
    (r"(^|\.)box\.com$|(^|\.)box\.net$", "Box", ("service", "box")),
    (r"(^|\.)pcloud\.(link|com)$", "pCloud", ("service", "pcloud")),
    (r"(^|\.)disk\.yandex\.[a-z.]+$|^yadi\.sk$", "Yandex Disk", ("service", "yandex")),
    (r"^k00\.fr$|(^|\.)koofr\.(net|eu)$", "Koofr", ("service", "koofr")),
    (r"(^|\.)jottacloud\.com$|^jotta\.cloud$", "Jottacloud", ("service", "jottacloud")),
    (r"(^|\.)proton\.me$", "Proton Drive", None),
    (r"(^|\.)filen\.io$", "Filen", ("service", "filen")),
    (r"(^|\.)internxt\.com$", "Internxt", ("service", "internxt")),
    (r"(^|\.)gofile\.io$", "Gofile", ("service", "gofile")),
    (r"(^|\.)kdrive\.infomaniak\.com$|(^|\.)infomaniak\.com$", "kDrive", ("service", "kdrive")),
    (r"(^|\.)hidrive\.strato\.com$|(^|\.)hidrive\.(com|de)$", "HiDrive", ("service", "hidrive")),
    (r"(^|\.)zoho\.[a-z.]+$", "Zoho WorkDrive", ("service", "zoho")),
    (r"^gofile\.me$|(^|\.)quickconnect\.to$", "Synology", ("form", "smb")),
    (r"(^|\.)(wetransfer\.com|we\.tl|mediafire\.com|terabox\.com|1024tera\.com|sendspace\.com)$", "", None),
)
# Services whose links need a word on why, and the button that offers the sign-in instead.
WHY = {
    "Filen": ("Filen encrypts everything end to end, public links too. The server can only open Filen files "
              "through a Filen account, not from a link, even one without a password. Connect your Filen account "
              "instead: the next page shows how, and a safer way that keeps your Filen password off this server.",
              "Connect your Filen account instead"),
}
WORKS = ("Nextcloud and ownCloud share links (…/s/…), Azure storage container links, public Amazon S3 and Google "
         "Cloud Storage buckets, Pixeldrain shared folders and Internet Archive items")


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
    if host in ("pixeldrain.com", "pixeldrain.net", "www.pixeldrain.com"):
        m = re.match(r"^/d/([A-Za-z0-9]{4,40})(/.*)?$", path)
        if m and m.group(1) != "me":
            return {**base, "ok": True, "kind": "pixeldrain", "label": "Pixeldrain shared folder", "password": False}
        return {**base, "ok": False, "kind": "unsupported", "service": "Pixeldrain",
                "message": "That's a Pixeldrain link to a file or a list, not a shared folder. Share the folder "
                           "itself: its link looks like pixeldrain.com/d/…"}
    if host in ("archive.org", "www.archive.org"):
        if re.match(r"^/(details|download)/[A-Za-z0-9._-]{1,100}(/.*)?$", path):
            return {**base, "ok": True, "kind": "internetarchive", "label": "Internet Archive item",
                    "password": False}
    if host.endswith(".blob.core.windows.net"):
        if re.match(r"^/[a-z0-9](?:[a-z0-9-]{1,61})[a-z0-9]?(/.*)?$", path):
            sas = "sig" in parse_qs(u.query)
            return {**base, "ok": True, "kind": "azure_sas" if sas else "azure_public",
                    "label": "Azure storage container" + (" link" if sas else " (public)"), "password": False}
    if _s3(host, path):
        return {**base, "ok": True, "kind": "s3_public", "label": "Public Amazon S3 bucket", "password": False}
    if _gcs(host, path):
        return {**base, "ok": True, "kind": "gcs_public", "label": "Public Google Cloud Storage bucket",
                "password": False}
    for rx, service, offer in SIGNIN:
        if re.search(rx, host):
            if not service:
                return {**base, "ok": False, "kind": "unsupported", "service": "",
                        "message": "That's a download page from a file-sending service. The server can't read "
                                   "photos from it. Pick your storage service from the list instead."}
            if offer is None:
                msg = (f"{service} doesn't let other apps read shared albums or folders from a link. Move the "
                       "photos to a storage service from the list and connect that instead.")
            elif service == "Synology":
                msg = ("That's a Synology share link. The server can't read photos through it. Connect to your "
                       "Synology NAS itself instead (a Windows share, SFTP or WebDAV from the list), with an "
                       "account that can only read the camera folder.")
            elif service in WHY:
                msg = WHY[service][0]
            else:
                msg = (f"{service} share links can't be read here without signing in. Sign in to {service} "
                       "instead: it takes a minute, and the server only ever reads.")
            out = {**base, "ok": False, "kind": "signin", "service": service,
                   "offer": {"kind": offer[0], "key": offer[1]} if offer else None, "message": msg}
            if service in WHY:
                out["button"] = WHY[service][1]
            return out
    if NC_PATH.match(path):
        return {**base, "ok": True, "kind": "nextcloud", "label": "Nextcloud or ownCloud share", "password": True}
    m = SEAFILE_PATH.match(path)
    if m:
        what = "one file" if m.group("kind") == "f" else "a folder"
        return {**base, "ok": False, "kind": "signin", "service": "Seafile", "offer": {"kind": "form",
                "key": "seafile"},
                "message": f"That's a Seafile link to {what}. Seafile doesn't offer other apps an official way to "
                           "read a shared link (with or without a password) without signing in, so connect with "
                           "your Seafile account instead (best: an account that can only read the camera "
                           "library)."}
    return {**base, "ok": False, "kind": "unknown", "service": "",
            "message": "The server doesn't know how to read this kind of link. Links that work: " + WORKS
                       + ". For anything else, pick your storage service from the list."}


S3_VHOST = re.compile(r"^(?P<bucket>[a-z0-9][a-z0-9.-]{1,61}[a-z0-9])\.s3(?:[.-](?P<region>[a-z0-9-]+))?"
                      r"\.amazonaws\.com$")
S3_PATH = re.compile(r"^s3(?:[.-](?P<region>[a-z0-9-]+))?\.amazonaws\.com$")


def _s3(host, path):
    m = S3_VHOST.match(host)
    if m:
        region = m.group("region") or ""
        return m.group("bucket"), path.strip("/"), "" if region in ("", "dualstack") else region
    m = S3_PATH.match(host)
    if m and re.match(r"^/[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](/.*)?$", path):
        bucket, _, rest = path.strip("/").partition("/")
        return bucket, rest, m.group("region") or ""
    return None


def _gcs(host, path):
    if host == "storage.googleapis.com" or host == "storage.cloud.google.com":
        b, _, rest = path.strip("/").partition("/")
        return (b, rest) if re.match(r"^[a-z0-9][a-z0-9._-]{1,220}$", b) else None
    if host.endswith(".storage.googleapis.com"):
        return host[:-len(".storage.googleapis.com")], path.strip("/")
    if host == "console.cloud.google.com":
        m = re.match(r"^/storage/browser/([a-z0-9][a-z0-9._-]{1,220})(/.*)?$", path)
        if m:
            return m.group(1), (m.group(2) or "").strip("/")
    return None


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
    if password:
        raise LinkError("this kind of link has no password: leave the password box empty")
    if kind == "pixeldrain":
        m = re.match(r"^/d/([A-Za-z0-9]{4,40})(/.*)?$", path)
        secrets.append(m.group(1))
        return [Candidate("pixeldrain", {"root_folder_id": m.group(1)}, _clean(m.group(2) or ""), secrets)]
    if kind == "internetarchive":
        rest = re.match(r"^/(?:details|download)/(.+)$", path).group(1)
        return [Candidate("internetarchive", {}, _clean(rest), secrets)]
    if kind in ("azure_sas", "azure_public"):
        account = host.split(".")[0]
        start = _clean(path)
        if kind == "azure_sas":
            secrets.append(parse_qs(u.query)["sig"][0])
            return [Candidate("azureblob", {"sas_url": url}, start, secrets)]
        return [Candidate("azureblob", {"account": account}, start, secrets)]
    if kind == "s3_public":
        bucket, rest, region = _s3(host, path)
        opts = {"provider": "AWS", "env_auth": "false", "region": region or "us-east-1", "no_check_bucket": "true"}
        return [Candidate("s3", opts, _clean(bucket + "/" + rest), secrets)]
    if kind == "gcs_public":
        bucket, rest = _gcs(host, path)
        return [Candidate("google cloud storage", {"anonymous": "true"}, _clean(bucket + "/" + rest), secrets)]
    raise LinkError("the server doesn't know how to read this kind of link")


KIND_LABELS = {"webdav": "Nextcloud or ownCloud share", "azureblob": "Azure storage container",
               "s3": "Public Amazon S3 bucket", "google cloud storage": "Public Google Cloud Storage bucket",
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
