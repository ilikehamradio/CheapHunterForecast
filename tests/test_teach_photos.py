"""Teach's pictures: the whole animal is always in them, which one is meant is outlined, a photo that can't be opened is
an answer the page can act on (503, never kept), and a photo with several animals is asked about one animal at a time."""
import io
import json
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from chforecast import teach
from tests.test_teach import A, client, clf, svc  # noqa: F401 (fixtures)

WEB = Path(teach.__file__).parent / "webapp"
JS, CSS = (WEB / "teach.js").read_text(), (WEB / "app.css").read_text()
W, H = 1600, 900
RED, LINE = (255, 0, 0), (255, 210, 74)

BOXES = {"wide": (.05, .4, .9, .2), "left": (0, .4, .2, .2), "right": (.8, .4, .2, .2), "top": (.4, 0, .2, .2), "bottom": (.4, .8, .2, .2),
         "corner": (.85, .85, .15, .15), "whole": (0, 0, 1, 1), "tiny": (.7, .3, .01, .015), "tall": (.45, .1, .1, .8)}


@pytest.mark.parametrize("name", BOXES)
def test_the_whole_box_and_its_surroundings_are_in_the_picture(name):
    x, y, w, h = BOXES[name]
    l, t, r, b = teach.view_area([BOXES[name]], W, H)
    assert 0 <= l < r <= W and 0 <= t < b <= H
    # the box and 40% of its size on every side, as far as the photo goes
    assert l <= max(0, (x - .4 * w) * W) + 1 and t <= max(0, (y - .4 * h) * H) + 1
    assert r >= min(W, (x + 1.4 * w) * W) - 1 and b >= min(H, (y + 1.4 * h) * H) - 1
    assert r - l >= W / 4 and b - t >= H / 4                             # a far-off animal still has surroundings
    assert (3 / 4 if name == "tall" else 4 / 3) - .02 <= (r - l) / (b - t) <= 16 / 9 + .02


def photo(boxes=(), size=(W, H)):
    im = Image.new("RGB", size, (40, 90, 40))
    for x, y, w, h in boxes:
        im.paste(RED, (round(x * size[0]), round(y * size[1]), round((x + w) * size[0]), round((y + h) * size[1])))
    return im


def count(im, want, near=60):
    return sum(n for n, c in im.convert("RGB").getcolors(1 << 24) if all(abs(a - b) < near for a, b in zip(c, want)))


@pytest.mark.parametrize("view", ["", "all", "photo"])
@pytest.mark.parametrize("name", ["wide", "corner", "whole", "tiny"])
def test_the_outline_covers_none_of_the_animal(name, view):
    box = BOXES[name]
    plain, area = teach.crop_jpeg(photo([box]), box, [box], view, outline=False)
    lined, same = teach.crop_jpeg(photo([box]), box, [box], view)
    plain, lined = (Image.open(io.BytesIO(d)) for d in (plain, lined))
    assert area == same and plain.size == lined.size and max(plain.size) <= teach.VIEWS[view]
    assert count(plain, LINE) == 0 and count(lined, LINE) > 100
    if name != "whole":                          # nothing is left outside a box that is the photo: drawn at its edge
        assert count(lined, RED) >= .97 * count(plain, RED) - 4 * (name != "tiny") * max(plain.size)
    # the area says where the box is in the picture
    px = plain.convert("RGB").load()
    cx, cy = (box[0] + box[2] / 2 - area[0]) / area[2] * plain.width, (box[1] + box[3] / 2 - area[1]) / area[3] * plain.height
    assert px[int(cx), int(cy)][0] > 180


def add_boxes(con, path, boxes, vec=True):
    """The photo's boxes replaced by these: [(x, y, w, h, label)]; their det_ids."""
    pid, blob = con.execute("SELECT p.photo_id, e.vec FROM photos p JOIN detections USING (photo_id) JOIN embeddings e USING (det_id) WHERE path = ?", (path,)).fetchone()
    ids = []
    with con:
        con.execute("DELETE FROM detections WHERE photo_id = ?", (pid,))
        for *b, lab in boxes:
            ids.append(con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                                   "VALUES (?, 'animal', 0.9, ?, ?, ?, ?, ?, 0.8, 'model')", (pid, *b, lab)).lastrowid)
            if vec:
                con.execute("INSERT INTO embeddings (det_id, vec) VALUES (?, ?)", (ids[-1], blob))
    return pid, ids


def crop(client, det, q=""):
    r = client.get(f"/web/api/teach/crop/{det}{q}", headers=A)
    return r, Image.open(io.BytesIO(r.content)) if r.status_code == 200 else None


HERD = [(.05, .3, .2, .4, "doe"), (.3, .35, .15, .3, "doe"), (.5, .35, .15, .3, "doe"), (.7, .6, .08, .15, "raccoon"), (.85, .6, .08, .15, "raccoon")]


def test_a_picture_of_two_animals_holds_both_and_outlines_the_one_asked(client, svc, source):
    pid, (a, b) = add_boxes(svc.reader(), "cam/r00.jpg", HERD[:2])
    source.files["cam/r00.jpg"] = jpeg(photo([HERD[0][:4], HERD[1][:4]]))
    seen = {}
    for det in (a, b):
        r, im = crop(client, det, "?view=all")
        seen[det] = r.content
        area = [float(v) for v in r.headers["X-CHF-Area"].split(",")]
        for x, y, w, h, _ in HERD[:2]:
            assert area[0] <= x and area[1] <= y and area[0] + area[2] >= x + w and area[1] + area[3] >= y + h
    assert seen[a] != seen[b]
    clean = {crop(client, det, "?view=all&outline=0")[0].content for det in (a, b)}
    assert len(clean) == 1                                               # the same clean picture for either
    r, im = crop(client, a, "?view=photo")
    assert im.size == (1600, 900) and r.headers["X-CHF-Area"] == "0.00000,0.00000,1.00000,1.00000"
    r, im = crop(client, a, "?view=small")
    assert im.width == im.height and "X-CHF-Area" not in r.headers       # the lists' small squares, as before
    assert client.get(f"/web/api/teach/crop/{a}?view=junk", headers=A).status_code == 422


def jpeg(im, **kw):
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92, **kw)
    return buf.getvalue()


def test_a_photo_stored_sideways_is_shown_upright_without_its_hidden_details(client, svc, source):
    box = (.6, .1, .2, .2)                                               # in the photo as shown: tall, 900 x 1600
    pid, (det,) = add_boxes(svc.reader(), "cam/r00.jpg", [(*box, "doe")])
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "SecretMaker"
    source.files["cam/r00.jpg"] = jpeg(photo([box], (900, 1600)).transpose(Image.Transpose.ROTATE_90), exif=exif, comment=b"SecretNote")
    for view in ("", "all", "photo"):
        r, im = crop(client, det, f"?view={view}&outline=0")
        assert b"Secret" not in r.content and not im.getexif()
        ax, ay, aw, ah = (float(v) for v in r.headers["X-CHF-Area"].split(","))
        x, y = (box[0] + box[2] / 2 - ax) / aw * im.width, (box[1] + box[3] / 2 - ay) / ah * im.height
        assert im.convert("RGB").getpixel((int(x), int(y)))[0] > 180, view
        if view == "photo":
            assert im.size == (900, 1600)


def test_a_photo_that_cant_be_opened_is_a_503_in_plain_words_never_kept(client, svc, source, caplog):
    det = svc.reader().execute("SELECT det_id FROM detections JOIN photos USING (photo_id) WHERE path = 'cam/r00.jpg'").fetchone()[0]
    good, read = source.files["cam/r00.jpg"], source.read

    def bad(kind):
        r = client.get(f"/web/api/teach/crop/{det}?view=all&outline=0", headers=A)
        assert r.status_code == 503 and r.json() == {"detail": "This photo can't be opened right now."}, kind
        assert r.headers["cache-control"] == "no-store"
        assert svc.photo_trouble.kind == kind
    source.files["cam/r00.jpg"] = b"\xff\xd8 not a photo"
    bad("unreadable")
    source.files["cam/r00.jpg"] = good[:len(good) // 2]                  # cut off halfway
    bad("unreadable")
    del source.files["cam/r00.jpg"]
    bad("missing")

    def offline(path):
        raise OSError("//nas/secret-share/" + path)
    source.read = offline
    bad("source_error")
    assert "secret-share" not in caplog.text
    source.read, source.files["cam/r00.jpg"] = read, good
    r, _ = crop(client, det)
    assert r.status_code == 200 and "private" in r.headers["cache-control"] and svc.photo_trouble.kind is None
    r = client.get("/web/api/teach/crop/999999", headers=A)
    assert r.status_code == 404 and r.headers["cache-control"] == "no-store"
    assert svc.reader().execute("SELECT count(*) FROM user_labels").fetchone()[0] == 0


def test_the_photo_is_read_on_the_photo_threads(client, svc, source):
    names, read = [], source.read
    source.read = lambda p: names.append(threading.current_thread().name) or read(p)
    det = svc.reader().execute("SELECT min(det_id) FROM detections").fetchone()[0]
    assert crop(client, det)[0].status_code == 200 and names and all(n.startswith("photo") for n in names)


@pytest.mark.parametrize("box", [(5, 5, .2, .2), (-.5, .2, .4, .2), (.2, .2, 0, .3), (.2, .2, -.1, .3), (float("inf"), .2, .2, .2), ("x", .2, .2, .2)])
def test_a_box_that_shows_nothing_is_never_asked_about(client, svc, box):
    pid, (junk, fine) = add_boxes(svc.reader(), "cam/r00.jpg", [(*box, "doe"), HERD[1]])
    for q in ("", "?view=all", "?view=photo", "?view=small"):
        assert crop(client, junk, q)[0].status_code == 503
        assert crop(client, fine, q)[0].status_code == 200
    assert [c["det_id"] for c in client.get(f"/web/api/teach/photo/{pid}", headers=A).json()["crops"]] == [fine]
    assert junk not in [c["det_id"] for c in client.get("/web/api/teach/next?limit=48", headers=A).json()["crops"]]


def test_a_photos_boxes_say_where_they_are_and_which_are_the_same_animal(client, svc):
    twin = (.06, .31, .2, .4, "raccoon")                                 # a second box on the first animal
    pid, ids = add_boxes(svc.reader(), "cam/r00.jpg", [*HERD, twin, (.9, .8, .3, .3, "doe")])
    crops = {c["det_id"]: c for c in client.get(f"/web/api/teach/photo/{pid}", headers=A).json()["crops"]}
    assert len(crops) == 7 and [crops[ids[0]][k] for k in "xywh"] == [.05, .3, .2, .4]
    assert crops[ids[0]]["same"] == [ids[5]] and crops[ids[5]]["same"] == [ids[0]] and crops[ids[1]]["same"] == []
    assert crops[ids[6]]["x"] + crops[ids[6]]["w"] == pytest.approx(1)   # over the edge: clipped to the photo
    many = [(.08 * i, .5, .06, .1, "doe") for i in range(12)]
    pid, ids = add_boxes(svc.reader(), "cam/r01.jpg", many)
    assert len(client.get(f"/web/api/teach/photo/{pid}", headers=A).json()["crops"]) == 12
    pid, _ = add_boxes(svc.reader(), "cam/r02.jpg", [])
    assert client.get(f"/web/api/teach/photo/{pid}", headers=A).json() == {"crops": [], "waiting": 0}


def test_two_deer_standing_close_are_both_asked_about(client, svc):
    """The counting rule: heavy overlap is one animal only when the server sees two species there."""
    front, behind = (.3, .3, .3, .4, "doe"), (.32, .3, .2, .38, "buck")   # nearly all of the second is inside the first
    pid, (a, b) = add_boxes(svc.reader(), "cam/r01.jpg", [front, behind])
    crops = {c["det_id"]: c for c in client.get(f"/web/api/teach/photo/{pid}", headers=A).json()["crops"]}
    assert crops[a]["same"] == crops[b]["same"] == []
    client.post("/web/api/teach/label", headers=A, json={"det_id": a, "label": "doe"})
    assert b in [c["det_id"] for c in client.get("/web/api/teach/next?limit=48", headers=A).json()["crops"]]


def test_next_leaves_out_photos_passed_over_and_second_boxes_on_a_named_animal(client, svc):
    def nxt(q=""):
        return client.get("/web/api/teach/next?limit=48" + q, headers=A).json()["crops"]
    every = nxt()
    drop = [c["photo_id"] for c in every[:3]]
    assert not {c["photo_id"] for c in nxt("&skip_photos=" + ",".join(map(str, drop)) + ",x,-1,,%C2%B2")} & set(drop)
    pid, (a, twin) = add_boxes(svc.reader(), "cam/b00.jpg", [HERD[0], (.06, .31, .2, .4, "raccoon")])
    label = lambda d, lab: client.post("/web/api/teach/label", headers=A, json={"det_id": d, "label": lab})
    assert pid in {c["photo_id"] for c in nxt()}
    label(a, "buck")
    assert pid not in {c["photo_id"] for c in nxt()}
    label(a, "none")                                                     # that box was a stray: the other still counts
    assert twin in {c["det_id"] for c in nxt()}


def test_a_photos_counts_are_right_after_naming_each_animal(client, svc):
    con = svc.reader()
    pid, ids = add_boxes(con, "cam/b00.jpg", HERD)
    names = ["buck", "doe", "doe", "turkey", "turkey"]
    if "turkey" not in svc.classifier.head()[0]:
        names[3:] = ["raccoon", "raccoon"]
    other = names[-1]
    for det, lab in zip(ids, names):
        assert client.post("/web/api/teach/label", headers=A, json={"det_id": det, "label": lab}).status_code == 200
    count_ = lambda: dict(con.execute("SELECT label, count FROM sightings WHERE photo_id = ?", (pid,)).fetchall())
    assert count_() == {"buck": 1, "doe": 2, other: 2}
    v = con.execute("SELECT animals_max, bucks, does FROM visits WHERE best_photo_id = ?", (pid,)).fetchone()
    assert json.loads(v["animals_max"]) == {"buck": 1, "doe": 2, other: 2} and (v["bucks"], v["does"]) == (1, 2)
    client.post("/web/api/teach/label", headers=A, json={"det_id": ids[2], "label": "none"})
    assert count_() == {"buck": 1, "doe": 1, other: 2}
    # the photo is checked again halfway: its boxes are gone, the page is told, nothing else changes
    with con:
        con.execute("DELETE FROM detections WHERE det_id = ?", (ids[4],))
    assert client.post("/web/api/teach/label", headers=A, json={"det_id": ids[4], "label": "doe"}).status_code == 404
    assert crop(client, ids[4], "?view=all")[0].status_code == 404


# ---- the page
NODE = r"""
globalThis.window = globalThis; globalThis.addEventListener = () => {}; globalThis.document = {getElementById: () => null};
require(FILE); const T = window.chfTeach;
const c = (det_id, x, o) => ({det_id, x, y: .4, w: .1, h: .2, label: null, same: [], ...o});
const run = (crops, first, say, fresh) => { const P = T.arrange(crops, first, fresh), asked = []; let it;
  while ((it = T.nextOf(P.items)) && asked.length < 30) { asked.push([it.det_id, it.k]); it.done = true; it.ans = (say || {})[it.det_id] || "doe"; } return {n: P.n, asked}; };
const five = [c(1, .8), c(2, .6), c(3, .1), c(4, .3), c(5, .45)], twins = [c(1, .1, {same: [2]}), c(2, .11, {same: [1]}), c(3, .5)];
const P = T.arrange(twins, 1), big = T.arrange([c(1, .1, {w: .8, h: .5, y: .2}), c(2, .3), c(3, .9, {w: .01, h: .01})], 1).items, at = (x, y) => (T.hit(big, [0, 0, 1, 1], x, y, 1000, 500) || {}).det_id;
console.log(JSON.stringify({
  five: run(five, 4), one: run([c(1, .1)], 1), none: run([], 1), twelve: run([...Array(12)].map((_, i) => c(i, i / 12)), 0).asked.length,
  twins: run(twins, 1), stray: run(twins, 1, {1: "none"}), skipped: run(twins, 1, {1: "skip"}),
  labeled: run([c(1, .1, {label: "buck"}), c(2, .5)], 2), again: run([c(1, .1, {label: "buck"}), c(2, .5)], 1, {}, true),
  junk: run([null, c(1, "x"), c(2, .1, {w: 0}), c(3, NaN), c(4, .2, {same: "x"}), c(4, .3), {}], 9), notalist: run("x", 1),
  drawn: [T.drawn(P.items, P.items[0]).map(x => x.det_id), T.drawn(P.items, P.items[2]).map(x => x.det_id)],
  hits: [at(350, 250), at(150, 150), at(925, 215), at(5, 5)],
  tooSoon: [T.tooSoon({detail: 1}, 150), T.tooSoon({detail: 1}, 600), T.tooSoon({detail: 0}, 150)],
  touching: [T.touching(c(1, .1), c(2, .15)), T.touching(c(1, .1), c(2, .5))],
  near: [T.closeUp(c(1, .1), [0, 0, 1, 1]), T.closeUp(c(2, .8), [0, 0, 1, 1]), T.closeUp(c(3, .1, {w: .3}), [0, 0, 1, 1]), T.closeUp(c(4, .1, {h: .6}), [0, 0, 1, 1]), T.closeUp(c(5, .4, {y: .1}), [.3, 0, .3, .3])],
  nearClear: Array.from({length: 80}, (_, i) => c(9, i / 100, {w: .2})).every(b => { const z = T.closeUp(b, [0, 0, 1, 1]); return z.wide >= .35 && (z.side === "left" ? z.wide + .01 < b.x : 1 - z.wide - .01 > b.x + b.w); }),
  areas: ["0.1,0.2,0.5,0.5", null, "", "a,b,c,d", "0,0,0,1", "1,2"].map(T.areaOf),
}));"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_which_animal_is_asked_about_next():
    r = subprocess.run(["node", "-e", NODE.replace("FILE", json.dumps(str(WEB / "teach.js")))], capture_output=True, text=True, check=True)
    o = json.loads(r.stdout)
    assert o["five"] == {"n": 5, "asked": [[4, 1], [3, 2], [5, 3], [2, 4], [1, 5]]}        # the server's pick, then left to right
    assert o["one"] == {"n": 1, "asked": [[1, 1]]} and o["none"] == {"n": 0, "asked": []} and o["twelve"] == 12
    assert o["twins"] == {"n": 2, "asked": [[1, 1], [3, 2]]} == o["skipped"]                # one animal, asked once
    assert o["stray"]["asked"] == [[1, 1], [2, 1], [3, 2]]                                   # the first box was nothing
    assert o["labeled"]["asked"] == [[2, 1]] and len(o["again"]["asked"]) == 2               # a photo picked to be fixed: all
    assert o["junk"] == {"n": 1, "asked": [[4, 1]]} and o["notalist"]["n"] == 0
    assert o["drawn"] == [[1, 3], [1, 3]]
    assert o["hits"] == [2, 1, 3, None]                          # the small one inside the big one; a fingertip near a tiny one
    assert o["tooSoon"] == [True, False, False]                  # the second tap of a double tap isn't the next animal's answer
    assert o["touching"] == [True, False]                        # its answer would cover the animal asked about: a check mark only
    near = [z and [z["side"], round(z["wide"], 2)] for z in o["near"]]
    assert near == [["right", .46], ["left", .46], None, None, None]     # a small animal gets a close-up; a large one doesn't
    assert o["nearClear"] is True                                # beside the animal asked about, never over it
    assert o["areas"] == [[.1, .2, .5, .5]] + [[0, 0, 1, 1]] * 5


def test_no_answer_is_blue_and_none_is_live_before_the_picture():
    assert re.search(r"btn\(\"buck\"\) \+ btn\(\"doe\"\) \+ btn\(\"fawn\"\)", JS) and "btn(\"buck\", " not in JS
    assert "data-label=\"' + k + '\" disabled>" in JS                    # off until draw() has a photo
    assert "await im.decode()" in JS and "?view=all&outline=0" in JS
    # a photo that can't be opened: no label is saved on the way past it
    step = JS[JS.index("async function step()"):JS.index("function again()")]
    assert "save(" not in step and "POST" not in step and "failed.add" in step
    assert "object-fit:contain" in CSS and ".tcrop" not in CSS


def test_a_double_tap_and_a_slow_save_cant_answer_for_another_animal():
    assert 'root.querySelector(".tbtns").addEventListener("click", e => { if (tooSoon(e, performance.now())) e.stopPropagation(); }, true)' in JS
    tap = JS[JS.index("async function tap("):JS.index("function nextPhoto()")]
    assert '$("tundo").disabled = true' in tap and '$("tundo").disabled = !last.length' in tap
    assert 'waiting ? "What is this animal?" : "Nothing to label right now"' in JS
    assert ".task{min-height:46px" in CSS                                # a phone: "Animal 2 of 5" on its own line moves no button


def test_the_photo_and_its_answers_come_first():
    """The words about teaching are under the answers, the page opens at Teach's own top, and a notice that comes in
    above it moves nothing on the screen."""
    shell = JS[JS.index("function shell()"):JS.index("const NONE")]
    assert shell.index('id="tq"') < shell.index('id="tpic"') < shell.index('class="tbtns"') < shell.index('id="tabout"')
    assert "Name the animals in your own photos" in shell and "a wrong label hurts more than a missing one" in shell
    app = (WEB / "app.js").read_text()
    go = app[app.index("function openTeach()"):app.index("const view = ()")]
    assert go.index("watchTabs()") < go.index("el.scrollIntoView()") and "!moved" in go
    ban = app[app.index("function renderBanners()"):app.index("function drawBanners()")]
    assert "scrollY > 0" in ban and "scrollBy(0, by)" in ban
    assert "#view-teach{min-height:100vh}" in CSS


def test_wide_screens_get_two_columns_and_narrow_ones_one():
    app = (WEB / "app.js").read_text()
    wide = "".join(re.findall(r"@media \(min-width:1100px\)\{(.*?)\n?\}\n", CSS, re.S))
    assert "#week:has(>.wkcard.facts:not([hidden]))" in wide and ".tcols{grid-template-columns" in wide and ".setpart" in wide
    outside = re.sub(r"@media \(min-width:1100px\)\{.*?\}\}?\n", "", CSS)
    assert ".tcols{display:grid;gap:var(--s4);grid-template-columns:minmax(0,1fr)}" in outside
    # sections of several cards come as two stacks; one card stays one column
    for sec, two in (("status", 1), ("photos", 1), ("cameras", 1), ("advanced", 1), ("location", 0), ("sharing", 0), ("backup", 0), ("help", 0)):
        body = app[app.index(f'setSection("{sec}"'):]
        assert bool(re.match(r'setSection\("\w+", "[^"]*",\s*\[card\(', body)) == bool(two), sec
