"""tools/check_version.sh and tools/release.sh, run on throwaway copies of the files that hold the version."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILES = ["pyproject.toml", "src/chforecast/__init__.py", "docker-compose.yml", "deploy/install.sh"]
TOOLS = ["tools/check_version.sh", "tools/release.sh"]

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("git") is None,
                                reason="needs bash and git")


def copy_tree(dst: Path) -> Path:
    for rel in VERSION_FILES + TOOLS:
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst / rel)
    return dst


def current_version() -> str:
    for line in (ROOT / "pyproject.toml").read_text().splitlines():
        if line.startswith("version = "):
            return line.split('"')[1]
    raise AssertionError("no version in pyproject.toml")


def check(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(root / "tools/check_version.sh"), *args], capture_output=True, text=True,
                          env={**os.environ, "CHF_CHECK_ROOT": str(root)})


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1))


def test_repo_versions_agree():
    r = check(ROOT)
    assert r.returncode == 0, r.stderr
    assert check(ROOT, f"v{current_version()}").returncode == 0
    assert check(ROOT, f"refs/tags/v{current_version()}").returncode == 0


def test_tag_mismatch_fails(tmp_path):
    root = copy_tree(tmp_path)
    for tag in ["v99.0.0", current_version(), f"v{current_version()}-rc.1", "refs/tags/v0.0.0"]:
        r = check(root, tag)
        assert r.returncode == 1, tag
        assert "does not match" in r.stderr


@pytest.mark.parametrize("rel,old,new", [
    ("pyproject.toml", 'version = "{v}"', 'version = "9.9.9"'),
    ("src/chforecast/__init__.py", '__version__ = "{v}"', '__version__ = "9.9.9"'),
    ("docker-compose.yml", "${CHF_IMAGE_TAG:-{v}}", "${CHF_IMAGE_TAG:-9.9.9}"),
    ("deploy/install.sh", 'CHF_VERSION="{v}"', 'CHF_VERSION="9.9.9"'),
])
def test_file_mismatch_fails(tmp_path, rel, old, new):
    root = copy_tree(tmp_path)
    v = current_version()
    edit(root / rel, old.replace("{v}", v), new)
    r = check(root)
    assert r.returncode == 1
    assert "9.9.9" in r.stderr
    # the tag check fails too, whichever version the tag names
    assert check(root, f"v{v}").returncode == 1
    assert check(root, "v9.9.9").returncode == 1


def test_missing_version_fails(tmp_path):
    root = copy_tree(tmp_path)
    edit(root / "docker-compose.yml", "${CHF_IMAGE_TAG:-", "${OTHER_TAG:-")
    r = check(root)
    assert r.returncode == 1
    assert "no version found in docker-compose.yml" in r.stderr
    (root / "deploy/install.sh").unlink()
    assert "no version found in deploy/install.sh" in check(root).stderr


def test_non_semver_fails(tmp_path):
    root = copy_tree(tmp_path)
    v = current_version()
    for rel, old, fmt in [("pyproject.toml", 'version = "{v}"', 'version = "{n}"'),
                          ("src/chforecast/__init__.py", '__version__ = "{v}"', '__version__ = "{n}"'),
                          ("docker-compose.yml", "CHF_IMAGE_TAG:-{v}}", "CHF_IMAGE_TAG:-{n}}"),
                          ("deploy/install.sh", 'CHF_VERSION="{v}"', 'CHF_VERSION="{n}"')]:
        edit(root / rel, old.replace("{v}", v), fmt.replace("{n}", "1.2"))
    r = check(root)
    assert r.returncode == 1
    assert "not X.Y.Z" in r.stderr


# ---------------------------------------------------------------------------------------------- release.sh
def git_env() -> dict:
    # an isolated git: no user or system config (signing, hooks), a fixed identity
    return {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, env=git_env(), check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path) -> Path:
    root = copy_tree(tmp_path / "repo")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root


def release(root: Path, version: str, test_cmd: str = "true") -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(root / "tools/release.sh"), version], cwd=root, capture_output=True,
                          text=True, env={**git_env(), "CHF_RELEASE_TEST_CMD": test_cmd})


def test_release_bumps_commits_and_tags(repo):
    r = release(repo, "v2.3.4")
    assert r.returncode == 0, r.stderr
    assert "git push --atomic origin main v2.3.4" in r.stdout
    assert check(repo, "v2.3.4").returncode == 0
    assert git(repo, "log", "-1", "--format=%s") == "Release v2.3.4"
    assert git(repo, "cat-file", "-t", "v2.3.4") == "tag"            # annotated
    assert git(repo, "rev-parse", "v2.3.4^{commit}") == git(repo, "rev-parse", "HEAD")
    assert sorted(git(repo, "show", "--name-only", "--format=", "HEAD").splitlines()) == sorted(VERSION_FILES)
    assert git(repo, "status", "--porcelain") == ""
    assert os.access(repo / "deploy/install.sh", os.X_OK)
    # a pre-release next
    r = release(repo, "2.4.0-rc.1")
    assert r.returncode == 0, r.stderr
    assert check(repo, "v2.4.0-rc.1").returncode == 0


def test_release_same_version_makes_empty_commit(repo):
    v = current_version()
    r = release(repo, v)
    assert r.returncode == 0, r.stderr
    assert git(repo, "log", "-1", "--format=%s") == f"Release v{v}"
    assert git(repo, "show", "--name-only", "--format=", "HEAD") == ""


@pytest.mark.parametrize("bad", ["1.2", "1.2.3.4", "01.2.3", "1.2.3+build", "latest", "v", "1.2.3-"])
def test_release_refuses_bad_version(repo, bad):
    head = git(repo, "rev-parse", "HEAD")
    r = release(repo, bad)
    assert r.returncode != 0
    assert "isn't a version" in r.stderr
    assert git(repo, "rev-parse", "HEAD") == head


def test_release_refuses_dirty_tree(repo):
    head = git(repo, "rev-parse", "HEAD")
    (repo / "pyproject.toml").write_text((repo / "pyproject.toml").read_text() + "\n# local change\n")
    r = release(repo, "3.0.0")
    assert r.returncode != 0 and "isn't clean" in r.stderr
    git(repo, "checkout", "--", "pyproject.toml")
    (repo / "untracked.txt").write_text("x")
    r = release(repo, "3.0.0")
    assert r.returncode != 0 and "isn't clean" in r.stderr
    assert git(repo, "rev-parse", "HEAD") == head
    assert git(repo, "tag") == ""


def test_release_refuses_existing_tag(repo):
    git(repo, "tag", "v3.0.0")
    r = release(repo, "3.0.0")
    assert r.returncode != 0 and "already exists" in r.stderr


def test_release_failing_tests_undo_everything(repo):
    head = git(repo, "rev-parse", "HEAD")
    r = release(repo, "3.0.0", test_cmd="false")
    assert r.returncode != 0 and "tests failed" in r.stderr
    assert git(repo, "rev-parse", "HEAD") == head
    assert git(repo, "status", "--porcelain") == ""
    assert git(repo, "tag") == ""
