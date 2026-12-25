"""Settings, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo


def _f(name, default=None):
    v = os.environ.get(name)
    return float(v) if v not in (None, "") else default


def _i(name, default):
    v = os.environ.get(name)
    return int(v) if v not in (None, "") else default


def _b(name, default):
    v = os.environ.get(name)
    return default if v in (None, "") else v.strip().lower() in ("1", "true", "yes", "on")


def _md(name):
    """A season date (month-day, "11-15"), or "" if it isn't set or isn't a date."""
    from .fcmodel import md_text
    return md_text(os.environ.get(name, ""))


def _list(name):
    from .models import clean_species_off
    return clean_species_off(os.environ.get(name, ""))


@dataclass
class Settings:
    data_dir: Path = Path("/data")
    # photo source: "local:/photos" (a mounted folder) or "rclone:remote:path" (any rclone remote)
    source: str = "local:/photos"
    lat: float | None = None
    lon: float | None = None
    tz: str = "America/Denver"
    poll_minutes: int = 5
    visit_gap_minutes: int = 10
    min_animal_conf: float = 0.6
    # after the species model changes (BioCLIP to BioCLIP 2): boxes the old one was less sure of are checked again
    recheck_below: float = 0.6
    repeat_filter: bool = True            # don't count static false triggers the camera sees again and again
    camera_clock: str = "local"           # default for new cameras: local | always_dst | always_std
    weather_enabled: bool = True
    # species that don't live where the cameras are: the classifier never picks them (models.mask_head)
    species_off: list = field(default_factory=list)
    public_url: str = ""
    # private and local ranges: a proxy in Docker (NPM, Caddy, Traefik) works without settings (firstrun.py)
    trusted_proxies: str = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8,fc00::/7,::1"
    setup_allow_lan: bool = True          # first-run setup without the code from a private (home network) address
    api_token: str = ""                    # empty: generated on first start and kept in data_dir
    cert_fingerprint: str = ""             # optional sha256 of a self-signed cert, put in the pairing QR code
    allowed_origins: str = ""              # comma-separated origins allowed to call /api/v1 from a browser (CORS)
    # storage on the server itself (storage.py, sftp.py, sdcard.py): all off until turned on in Settings
    sftp_enabled: bool = False             # the built-in SFTP inbox
    sftp_mode: str = "upload"              # upload (upload only) | readwrite (inside the inbox)
    sftp_port: int = 2222                  # the port people connect to (docker-compose.yml maps it to 2222)
    sd_import: bool = False                # copy camera SD cards by themselves (needs the sdcard add-on)
    # Expert: how hard photos are read from a connected photo source (sources/pool.py, warmup.py)
    photo_reads: int = 0                   # photos read from it at once (0: 2 for SFTP, 4 for others); the rest wait
    thumb_warmup: bool = True              # background thumbnails on (off: none are made ahead)
    thumb_warmup_mb_s: float = 0.0         # they read at most this fast (MB/s); 0: automatic (warmup.DEFAULT_MB_S)
    # opt-in: ask GitHub once a day whether a newer release is out (updates.py). Off: nothing is contacted
    update_check: bool = False
    # optional season dates (month-day, e.g. "11-15"), used by the forecast only if its self-check finds they help
    season_opener: str = ""
    rut_peak: str = ""
    models_dir: Path = field(default=None)  # type: ignore[assignment]
    backup_dir: Path = field(default=None)  # type: ignore[assignment]

    def __post_init__(self):
        if self.models_dir is None:
            self.models_dir = self.data_dir / "models"
        if self.backup_dir is None:
            self.backup_dir = self.data_dir / "backups"

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "forecast.db"

    @property
    def has_location(self) -> bool:
        return self.lat is not None and self.lon is not None

    @classmethod
    def from_env(cls) -> "Settings":
        data = Path(os.environ.get("DATA_DIR", "/data"))
        models = os.environ.get("MODELS_DIR")
        return cls(
            data_dir=data,
            source=os.environ.get("PHOTO_SOURCE", "local:/photos"),
            lat=_f("LAT"), lon=_f("LON"),
            tz=os.environ.get("TZ") or "America/Denver",
            poll_minutes=_i("POLL_MINUTES", 5),
            visit_gap_minutes=_i("VISIT_GAP_MINUTES", 10),
            min_animal_conf=_f("MIN_ANIMAL_CONF", 0.6),
            recheck_below=_f("RECHECK_BELOW", 0.6),
            repeat_filter=_b("REPEAT_FILTER", True),
            camera_clock=os.environ.get("CAMERA_CLOCK", "local"),
            weather_enabled=_b("WEATHER_ENABLED", True),
            species_off=_list("SPECIES_OFF"),
            public_url=os.environ.get("PUBLIC_URL", "").strip().rstrip("/"),  # https only for pairing (pairing.py)
            trusted_proxies=os.environ.get("TRUSTED_PROXIES", "").strip() or cls.trusted_proxies,
            setup_allow_lan=_b("SETUP_ALLOW_LAN", True),
            api_token=os.environ.get("API_TOKEN", ""),
            cert_fingerprint=os.environ.get("CERT_FINGERPRINT", ""),
            allowed_origins=os.environ.get("ALLOWED_ORIGINS", ""),
            sftp_enabled=_b("SFTP_ENABLED", False),
            sftp_mode="readwrite" if os.environ.get("SFTP_MODE", "").strip().lower() == "readwrite" else "upload",
            sftp_port=_i("SFTP_PORT", 2222),
            sd_import=_b("SD_IMPORT", False),
            photo_reads=max(0, min(16, _i("PHOTO_READS", 0))),
            # in older setups THUMB_WARMUP_MB_S=0 turned them off: still does when THUMB_WARMUP isn't set
            thumb_warmup=_b("THUMB_WARMUP", os.environ.get("THUMB_WARMUP_MB_S", "").strip() not in ("0", "0.0")),
            thumb_warmup_mb_s=max(0.0, _f("THUMB_WARMUP_MB_S", 0.0)),
            update_check=_b("UPDATE_CHECK", False),
            season_opener=_md("SEASON_OPENER"),
            rut_peak=_md("RUT_PEAK"),
            models_dir=Path(models) if models else data / "models",
            backup_dir=Path(os.environ["BACKUP_DIR"].strip()) if os.environ.get("BACKUP_DIR", "").strip() else None,
        )
