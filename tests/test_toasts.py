"""Every change the web app sends to the server goes through the toast helper (webapp/toast.js), so every button
gives feedback: a green toast when it worked (its options name it, ok: "Time zone saved"; ok: null when the page
shows it otherwise), a red one with the server's message when it didn't. A new button that calls fetch itself, or
leaves out ok:, fails here. The browser check (tools/screenshots/layout.cjs) shows the toasts themselves."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
FILES = {p.name: p.read_text() for p in sorted(WEB.glob("*.js"))}
TOAST = FILES["toast.js"]
CHANGE = re.compile(r'"(POST|PUT|PATCH|DELETE)"')
# where the page shows a failed change itself instead of a toast, and why
TOAST_OFF = {
    "copies.js": 1,    # deleting copies: the dialog itself ends with what was deleted, what stays and why (doneHtml)
    "app.js": 1,       # signing in: "Wrong token." under the token field
    "setup.js": 1,     # the setup wizard: one alert line on each step (role="alert"), and each step moves on when saved
    "upload.js": 7,    # an upload run (start, the "already there?" check, each photo, finish, Stop) and the summary after a
                       # reload (closing the old batch): one toast or banner sums the run up at the end (drawDone, resumed);
                       # Keep uploads on this server: its error shows in the dialog, with Try again (drawFix)
    "fixanimal.js": 2,  # Wrong animal?: what a fix would change (the picker opens without it), and the fix itself: the card says
                       # it wasn't saved, with Try again, or a toast says why it can't be (failed)
    "gallery-save.js": 1,  # asking for one zip of the picked photos: the Gallery's bar says why not, with Try again
    "same.js": 1,      # after "Not an animal" is saved: asking for more photos of the same thing, in the background; nothing
                       # is lost when the server can't say, so nothing is shown
    "folders.js": 1,   # moving loose photos (tidy): the write warning comes back when needed, else one error toast
}


def _literal(src, start):
    """The object literal that starts at src[start] == "{", skipping strings."""
    depth, i, q = 0, start, None
    while i < len(src):
        c = src[i]
        if q:
            if c == "\\":
                i += 1
            elif c == q:
                q = None
        elif c in "\"'`":
            q = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if not depth:
                return src[start:i + 1]
        i += 1
    raise AssertionError("unclosed options at " + src[start:start + 80])


def _changes(src):
    """Each request option object whose method is a change (POST, PUT, PATCH, DELETE)."""
    out = []
    for m in re.finditer(r"\bmethod:\s*", src):
        before = src[:m.start()].rstrip()
        if not before.endswith("{"):
            continue                                   # toast.js's own fetch call: method is passed through
        lit = _literal(src, len(before) - 1)
        value = re.match(r"\{\s*method:\s*([^,}]*)", lit).group(1)
        if CHANGE.search(value):
            out.append(lit)
    return out


def test_only_the_toast_helper_talks_to_the_server():
    for name, src in FILES.items():
        if name == "toast.js":
            continue
        assert "XMLHttpRequest" not in src, name
        calls = [src[m.start():m.start() + 200] for m in re.finditer(r"\bfetch\(", src)]
        if name == "howto-page.js":
            # the How to page only reads its own static file (static/howto.json): nothing to toast, no token
            assert calls == [c for c in calls if c.startswith('fetch("static/howto.json"')] and len(calls) == 1, calls
            continue
        if name == "guest.js":
            # the shared view only reads (GET, with the share key in a header), so it has nothing to toast
            assert calls and all("method" not in c.split(");")[0] for c in calls), calls
            continue
        if name in ("gallery-save.js", "gallery-view.js"):
            # reading a photo's file (GET, only the Gallery's own routes): the bar or the open photo says what went wrong
            # (a share key's zip is a POST that changes nothing: it takes a list; the bar says how it went)
            assert calls and all(c.startswith('fetch(G + "zip", {method: "POST", ok: null') or "method" not in c.split(");")[0]
                                 and c.startswith(("fetch(G + id", "fetch(host.url(", "fetch(url, Object.assign({credentials")) for c in calls), calls
            continue
        assert not calls, f"{name} calls fetch itself: use window.chfToast.send (or its api() wrapper)"


def test_every_wrapper_is_the_toast_helper():
    for name in ("app.js", "models.js", "setup.js", "storage.js", "teach.js", "upload.js"):
        assert "window.chfToast.send(" in FILES[name], name


def test_every_change_names_its_success_toast():
    found = 0
    for name, src in FILES.items():
        if name == "toast.js":
            continue
        for lit in _changes(src):
            found += 1
            assert re.search(r"[{,]\s*ok\s*[:,}]", lit), f"{name}: a change without ok: (its success toast): {lit[:160]}"
    assert found >= 45, found        # every Settings, setup and Teach action


def test_toasts_off_only_where_the_page_shows_the_error():
    for name, src in FILES.items():
        if name != "toast.js":
            assert src.count("toast: false") == TOAST_OFF.get(name, 0), name


def test_the_helper_toasts_errors_and_network_failures():
    # errors of a change always toast, unless toast: false; success only when ok: names it; GETs never toast
    assert 'change && opts.toast !== false && !e.toasted' in TOAST
    assert "change && opts.ok" in TOAST
    assert "Couldn’t reach the server" in TOAST and "Couldn’t save" in TOAST
    assert "AbortController" in TOAST              # a change that hangs gives up and says so
    # announced: one polite live region, errors as alerts; green for done, red for a problem, with a close button
    assert 'setAttribute("aria-live", "polite")' in TOAST
    assert 'kind === "err" ? "alert" : "status"' in TOAST
    assert 'aria-label", "Close"' in TOAST
    # success stays 6 s, about 1 s per 15 characters for a long one, at most 12 s; errors 8 s; both wait while
    # the pointer is on them or they have the keyboard focus
    assert re.search(r"OK_MS = 6000, OK_MAX_MS = 12000, OK_CHARS_PER_S = 15, ERR_MS = 8000", TOAST)
    assert "Math.min(OK_MAX_MS, Math.max(OK_MS," in TOAST
    assert all(e in TOAST for e in ("onmouseenter", "onmouseleave", '"focusin"', '"focusout"'))
    assert 'btn.disabled = true' in TOAST           # no double clicks while it runs
    css = (WEB / "app.css").read_text()
    assert ".toast.ok{background:#1a7f37}" in css and ".toast.err{background:#b3261e}" in css
    page = (WEB / "index.html").read_text()
    assert page.index("static/toast.js") < page.index("static/app.js")


def test_plain_wording_gets_the_message_and_the_error():
    # plain(message, error): a wording that looks at the error (a backup's password problem, a 401) takes it as the
    # second argument and words the message from the first, never error.message from the first ("undefined")
    assert "opts.plain(e.message, e)" in TOAST
    backup = FILES["backup.js"]
    assert backup.count("(m, e) => pwText(e,") == 2
    assert backup.count("e => pwText(e,") == 0      # no one-argument e => ... left


def test_no_answer_tells_every_listener_and_the_next_answer_says_its_back():
    """F31: one shared "can't reach the server" state. A request with no answer at all (no network, the server down)
    calls the onNet listeners with false, once; the next answer of any kind (even an error) calls them with true.
    A slow change that times out may still be running, so it isn't "down"; a GET gives up after a minute."""
    import json
    import shutil
    import subprocess
    import pytest
    if not shutil.which("node"):
        pytest.skip("needs node")
    js = r"""
globalThis.window = globalThis;
globalThis.document = {body: null, addEventListener() {}};
let answer = "down";
globalThis.fetch = async () => { if (answer === "down") throw new TypeError("Failed to fetch");
  return {status: answer, ok: answer === 200, statusText: "", json: async () => ({detail: "nope"})}; };
require(process.argv[1]);
const T = window.chfToast, seen = [];
T.onNet(up => seen.push(up));
(async () => {
  const out = {};
  try { await T.send("api/v1/status"); } catch (e) { out.msg = e.message; out.status = e.status; }
  try { await T.send("api/v1/status"); } catch (e) { /* still down: told once */ }
  out.down = T.reachable();
  answer = 500; try { await T.send("api/v1/status"); } catch (e) { out.err = e.message; }
  out.back = T.reachable();
  answer = 200; await T.send("api/v1/health");
  out.seen = seen;
  console.log(JSON.stringify(out));
})();
"""
    r = subprocess.run(["node", "-e", js, str(WEB / "toast.js")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["msg"] == "Couldn’t reach the server. Check your connection, then try again." and out["status"] == 0
    assert out["down"] is False and out["back"] is True and out["seen"] == [False, True]
    assert out["err"] == "nope"
    assert "GET_TIMEOUT = 60e3" in TOAST and "(change ? TIMEOUT : GET_TIMEOUT)" in TOAST
    assert "if (!late || !change) net(false)" in TOAST


def test_cards_that_cant_load_say_so_with_try_again():
    """F31: no card stays "Loading…" for good when the server doesn't answer: Settings' loaders are guarded and the
    cards that caught errors before now offer Try again; the page shows the banner and keeps trying."""
    app = FILES["app.js"]
    assert "function loadFailed(el, e, retry)" in TOAST and "Try again" in TOAST
    assert 'guard(loadProps, "props")' in app and 'guard(loadServer, "server", "updcard")' in app
    assert "Can’t reach your server right now." in app and "Trying again every 30 seconds." in app and "Try now" in app
    assert "TOAST.onNet(netChange)" in app
    for name, n in (("app.js", 4), ("upload.js", 1), ("folders.js", 1), ("storage.js", 2)):
        assert FILES[name].count("loadFailed(") >= n, name
    # no card load leaves a bare error without a way to try again
    for name in ("upload.js", "folders.js", "storage.js"):
        assert not re.search(r"catch \((e|err)\) \{ (el|x)\.innerHTML = '<p class=\"err\">' \+ esc\((e|err)\.message\)", FILES[name]), name
