"""Wrong animal? in the web app: one tap is the whole task. The picker closes by itself, the card shows the new
animal at once with a spinner on that card only, and nothing else is drawn again; no Undo or Close step after
(fixing again is how a wrong pick is put right). The browser check is tools/screenshots/teach.cjs."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
FIX, APP = (WEB / "fixanimal.js").read_text(), (WEB / "app.js").read_text()


def body(src: str, start: str) -> str:
    i = src.index(start)
    j = src.find("\nfunction ", i + 1)
    k = src.find("\nasync function ", i + 1)
    ends = [x for x in (j, k) if x > 0]
    return src[i:min(ends) if ends else len(src)]


def test_no_undo_or_done_step_after_a_fix():
    for gone in ("fixundo", "doneHtml", "showDone", "restore(", "onUndone"):
        assert gone not in FIX and gone not in APP, gone


def test_the_picker_closes_and_the_card_changes_before_the_server_answers():
    save, put = body(FIX, "async function save("), body(FIX, "async function put(")
    assert save.index("close();") < save.index("put(o, card,")
    assert put.index("o.onPick") < put.index('send("api/v1/corrections"')
    # a failed save puts the card back, and says so with the choice kept
    assert re.search(r"catch \(e\) \{ if \(typeof back === \"function\"\) back\(\); failed\(o, card, p, e\);", put)


def test_a_fix_draws_nothing_again():
    fix = body(APP, "function bindFix(")
    assert "reload(" not in fix and "renderReport(" not in fix and "renderLog(" not in fix
    viewer = APP[APP.index('if ($("lbwrong")) $("lbwrong").onclick'):]
    viewer = viewer[:viewer.index("\n};")]
    assert "reload(" not in viewer and "pickedOnCards(" in viewer
    quiet = body(APP, "async function refreshQuiet(")
    assert "render" not in quiet and "forecast" not in quiet


def test_redraws_keep_cards_that_did_not_change():
    for el in ('setKeeping($("daycard"), h)', 'setKeeping($("photos"), p)'):
        assert el in APP
    assert 'SEEN.has(src)' in APP and 'SEEN.add(im.getAttribute("src"))' in APP
