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


# ----------------------------------------------------------------------- release.sh: the generated docs
NODE = shutil.which("node")
# a stand-in for tools/docs/build.mjs: the "guide" and the "bundle" are copies of the How-to source, plus a new
# picture, so the test sees what was rebuilt, committed and undone
FAKE_BUILD = """import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
const src = readFileSync('docs/howto/a.md', 'utf8');
writeFileSync('docs/user-guide.md', 'guide: ' + src);
mkdirSync('src/chforecast/webapp/howto', { recursive: true });
writeFileSync('src/chforecast/webapp/howto.json', JSON.stringify({ src }) + '\\n');
writeFileSync('src/chforecast/webapp/howto/new.webp', 'x');
if (process.env.FAKE_BUILD_FAIL) process.exit(1);
"""


@pytest.fixture
def docs_repo(tmp_path) -> Path:
    root = copy_tree(tmp_path / "repo")
    v = current_version()
    (root / "tools/docs").mkdir(parents=True)
    (root / "tools/docs/build.mjs").write_text(FAKE_BUILD)
    (root / "docs/howto").mkdir(parents=True)
    (root / "docs/howto/a.md").write_text(f"VERSION=v{v}\n![Version 9.9.9 is out (you have {v})](x.webp)\n")
    (root / "docs/howto/b.md").write_text("no version here\n")
    (root / "docs/user-guide.md").write_text(f"guide: VERSION=v{v}\n![Version 9.9.9 is out (you have {v})](x.webp)\n")
    (root / "src/chforecast/webapp/howto").mkdir(parents=True)
    (root / "src/chforecast/webapp/howto.json").write_text("{}\n")
    (root / "src/chforecast/webapp/howto/old.webp").write_text("o")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    return root


def release_env(root: Path, version: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(root / "tools/release.sh"), version], cwd=root, capture_output=True,
                          text=True, env={**git_env(), "CHF_RELEASE_TEST_CMD": "true", **env})


@pytest.mark.skipif(not NODE, reason="needs Node.js")
def test_release_rebuilds_and_commits_the_generated_docs(docs_repo):
    v = current_version()
    r = release_env(docs_repo, "7.8.9")
    assert r.returncode == 0, r.stderr
    assert "Rebuilding the generated docs" in r.stdout
    src = f"VERSION=v7.8.9\n![Version 9.9.9 is out (you have {v})](x.webp)\n"   # the screenshot's alt text stays
    assert (docs_repo / "docs/howto/a.md").read_text() == src
    assert (docs_repo / "docs/user-guide.md").read_text() == "guide: " + src
    assert "7.8.9" in (docs_repo / "src/chforecast/webapp/howto.json").read_text()
    committed = set(git(docs_repo, "show", "--name-only", "--format=", "HEAD").splitlines())
    assert {"docs/howto/a.md", "docs/user-guide.md", "src/chforecast/webapp/howto.json",
            "src/chforecast/webapp/howto/new.webp"} <= committed
    assert git(docs_repo, "status", "--porcelain") == ""


@pytest.mark.skipif(not NODE, reason="needs Node.js")
@pytest.mark.parametrize("env,message", [({"FAKE_BUILD_FAIL": "1"}, "build.mjs failed"),
                                         ({}, "tests failed")])
def test_release_failure_undoes_the_generated_docs(docs_repo, env, message):
    head = git(docs_repo, "rev-parse", "HEAD")
    r = release_env(docs_repo, "7.8.9", **env, **({} if env else {"CHF_RELEASE_TEST_CMD": "false"}))
    assert r.returncode != 0 and message in r.stderr
    assert git(docs_repo, "rev-parse", "HEAD") == head
    assert git(docs_repo, "status", "--porcelain", "--untracked-files=all") == ""
    assert not (docs_repo / "src/chforecast/webapp/howto/new.webp").exists()
    assert git(docs_repo, "tag") == ""


def test_release_without_node_fails_clearly_when_the_docs_need_rebuilding(docs_repo):
    head = git(docs_repo, "rev-parse", "HEAD")
    r = release_env(docs_repo, "7.8.9", CHF_RELEASE_NODE="/nonexistent/node")
    assert r.returncode != 0 and "Node.js" in r.stderr
    assert git(docs_repo, "rev-parse", "HEAD") == head
    assert git(docs_repo, "status", "--porcelain", "--untracked-files=all") == ""


def test_release_without_node_is_fine_when_no_how_to_changes(docs_repo):
    # the same version: nothing in the How-to sources moves, so nothing needs rebuilding
    r = release_env(docs_repo, current_version(), CHF_RELEASE_NODE="/nonexistent/node")
    assert r.returncode == 0, r.stderr
    assert "Rebuilding" not in r.stdout


def test_auto_patch_pushes_once_and_dispatches_tag(repo, tmp_path):
    git(repo, "branch", "-m", "master")
    origin = tmp_path / "origin.git"
    git(repo, "init", "--bare", str(origin))
    git(repo, "remote", "add", "origin", str(origin))
    for name, body in [("node", "exit 0"), ("gh", 'echo "$@" >> "$DISPATCH"')]:
        command = tmp_path / name
        command.write_text("#!/bin/sh\n" + body + "\n")
        command.chmod(0o755)
    log = tmp_path / "calls"

    def run(sha):
        subprocess.run(["bash", str(ROOT / "tools/auto_patch.sh")], cwd=repo, check=True,
                       env={**git_env(), "PATH": f"{tmp_path}:{os.environ['PATH']}",
                            "DISPATCH": str(log), "GITHUB_SHA": sha})

    before = git(repo, "rev-parse", "HEAD")
    prefix, patch = current_version().split("-")[0].rsplit(".", 1)
    if "-" in current_version():
        run(before)
        assert not log.exists()
        return
    tag = f"v{prefix}.{int(patch) + 1}"
    run(before)
    after = git(repo, "rev-parse", "HEAD")
    assert before != after
    assert git(origin, "rev-parse", "master") == git(origin, "rev-parse", tag + "^{commit}") == after
    run(before)
    run(after)
    assert log.read_text().splitlines() == [f"workflow run image.yml --ref {tag}"]
