"""The minimum versions in pyproject.toml stay past the known security fixes (checked against the OSV database
2026-12-25), and past what the code itself needs (AsyncSSH's max_auth_tries came in 2.25). A pip install from source
may pick any version at or above a floor; the published image installs current ones."""
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FLOORS = {"fastapi": "0.140", "starlette": "1.3.1", "h11": "0.16", "anyio": "4.14.2", "pillow": "13.0",
          "cryptography": "50", "asyncssh": "2.25"}


def ver(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def floors(deps) -> dict[str, str]:
    out = {}
    for d in deps:
        m = re.match(r"([A-Za-z0-9_.-]+)\s*>=\s*([0-9.]+)", d)
        if m:
            out[m.group(1).lower()] = m.group(2)
    return out


def test_floors_are_past_the_known_fixes():
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    got = floors(meta["dependencies"])
    for name, least in FLOORS.items():
        assert name in got, f"{name} needs a floor in pyproject.toml"
        assert ver(got[name]) >= ver(least), f"{name}>={got[name]} allows versions with known problems: >={least}"
    assert ver(floors(meta["optional-dependencies"]["dev"])["pytest"]) >= ver("9.0.3")


def test_the_installed_asyncssh_has_what_the_inbox_uses():
    import inspect
    import asyncssh
    assert "max_auth_tries" in inspect.signature(asyncssh.SSHServerConnectionOptions.prepare).parameters
