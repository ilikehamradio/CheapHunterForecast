"""The Gallery page (webapp/gallery.js, gallery-view.js, gallery-save.js): its layout, dates, paging, picking and
messages worked out in node, and how it's wired into the page."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src/chforecast/webapp"
APP, INDEX, CSS = ((WEB / n).read_text() for n in ("app.js", "index.html", "app.css"))


def js(body):
    if not shutil.which("node"):
        pytest.skip("node isn't installed")
    files = "".join(f"require({json.dumps(str(WEB / n))});" for n in ("gallery-save.js", "gallery-fix.js", "gallery-view.js", "gallery.js"))
    out = subprocess.run(["node", "-e", files + "const G=chfGallery,V=chfGalleryView,S=chfGallerySave;"
                          "const out=(()=>{" + body + "})();console.log(JSON.stringify(out))"],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


DAYS = 'const day=(d,count)=>({d,count,items:[],cursor:null}), ph=(id,ts)=>({id,ts,camera:"c"});'


def test_every_day_has_its_place_before_any_photo_is_known():
    r = js(DAYS + """const days=[day("2026-11-03",7),day("2026-11-02",1),day("",3)], L=G.layout(days,390,true);
      return {L, tops:days.map(d=>d.top), starts:days.map(d=>d.start), hs:days.map(d=>d.h),
        at:[0,6,7,8,10].map(n=>G.dayAt(days,n,"start")), rows:G.rowsIn(L,days[0],0,200), none:G.rowsIn(L,days[0],-900,-500)}""")
    assert r["L"]["cols"] == 3 and r["L"]["total"] == 11
    assert r["starts"] == [0, 7, 8] and r["at"] == [0, 0, 1, 2, 2]
    assert r["tops"] == [0, r["hs"][0], r["hs"][0] + r["hs"][1]] and r["L"]["height"] == sum(r["hs"])
    assert r["rows"][0] == 0 and r["rows"][1] % 3 == 0 or r["rows"][1] == 7
    assert r["none"] == [0, 0]


def test_a_wide_window_gets_more_columns_and_no_photos_is_no_height():
    r = js(DAYS + 'return [G.layout([day("2026-11-03",9)],1400,false).cols, G.layout([],1400,false).height, G.layout([day("",1)],0,true).cols]')
    assert r[0] >= 6 and r[1] == 0 and r[2] == 3


def test_day_names_and_wrong_clocks():
    r = js("""const t="2026-12-28"; return [G.dayName("2026-12-28",t),G.dayName("2026-12-27",t),G.dayName("2026-11-02",t),
      G.dayName("2025-11-02",t),G.dayName("",t),G.shortDay("2026-01-09"),G.clockTime("2026-01-09T00:05:00"),G.clockTime("2026-01-09T13:30:00"),
      G.oddClock("2000-01-01",t),G.oddClock("2041-05-05",t),G.oddClock("2026-12-29",t),G.oddClock("",t)]""")
    assert r == ["Today", "Yesterday", "Monday, November 2", "Sunday, November 2, 2025", "No date", "Jan 9, 2026",
                 "12:05 AM", "1:30 PM", True, True, False, False]


def test_the_calendar_month():
    weeks = js('return G.month("2026-02", new Map([["2026-02-14", 5]]))')
    cells = [c for w in weeks for c in w if c]
    assert all(len(w) == 7 for w in weeks) and len(cells) == 28 and sum(c["n"] for c in cells) == 5


def test_pages_land_in_their_days_and_changed_counts_are_noticed():
    r = js(DAYS + """const o={};
      let d=[day("2026-11-03",2),day("2026-11-02",2)];
      o.first=G.absorb(d,0,[ph(1,"2026-11-03T10:00:00"),ph(2,"2026-11-03T09:00:00"),ph(3,"2026-11-02T09:00:00")],"c1"); o.cur=[d[0].cursor,d[1].cursor];
      o.second=G.absorb(d,1,[ph(4,"2026-11-02T08:00:00")],null); o.n=d.map(x=>x.items.length);
      d=[day("2026-11-03",3),day("2026-11-02",1)];
      o.fewer=G.absorb(d,0,[ph(1,"2026-11-03T10:00:00"),ph(3,"2026-11-02T09:00:00")],null); o.counts=d.map(x=>x.count);
      d=[day("2026-11-03",1)]; o.unknown=G.absorb(d,0,[ph(1,"2026-11-03T10:00:00"),ph(9,"2026-10-01T10:00:00")],"x");
      d=[day("2026-11-03",1),day("",2)]; o.undated=G.absorb(d,1,[ph(7,null),ph(8,null)],null); o.last=d[1].items.length;
      d=[day("2026-11-03",4)]; o.empty=G.absorb(d,0,[],null); o.left=d[0].count;
      return o""")
    assert r["first"] is False and r["cur"] == [None, "c1"] and r["second"] is False and r["n"] == [2, 2]
    assert r["fewer"] is True and r["counts"] == [2 - 1, 1]
    assert r["unknown"] == "days" and r["undated"] is False and r["last"] == 2
    assert r["empty"] is True and r["left"] == 0


def test_a_selection_stops_at_50_and_says_how_many_are_left_out():
    r = js("""const have=new Map([...Array(48).keys()].map(i=>[i,1])); const f=G.fits(have,[1,100,101,102,103]);
      return [G.LIMIT,f.add,f.left,G.fits(new Map(),[1,2]).left]""")
    assert r == [50, [100, 101], 2, 0]


def test_the_open_photo_fits_zooms_around_a_spot_and_turns_on_a_swipe():
    r = js("""const f=V.fitBox(1.5,390,700),t=V.fitBox(.5,390,700),z=V.about({s:1,x:0,y:0},2,100,50);
      return [f.w,f.h,t.h,z,V.reach(390,2,390),V.reach(100,1,390),V.swiped(-200,400,390),V.swiped(200,400,390),V.swiped(-60,80,390),V.swiped(-60,900,390),V.swiped(5,5,390)]""")
    assert r[:3] == [390, 260, 700] and r[3] == {"s": 2, "x": -100, "y": -50}
    assert r[4:6] == [195, 0] and r[6:] == [1, -1, 1, 0, 0]


def test_what_a_save_says():
    r = js("""const w="This photo's file is damaged."; return [S.said(1,[],"saved"),S.said(12,[],"saved"),S.said(11,[{why:w}],"saved"),
      S.said(0,[{why:w}],"saved"),S.said(0,[{why:w},{why:w}],"saved"),S.said(3,[{}],"saved"),
      S.nameIn('attachment; filename="a b.jpg"'),S.nameIn("attachment; filename*=utf-8''b%C3%A9.jpg"),S.nameIn(null),S.nameIn("attachment; filename*=utf-8''%")]""")
    assert r[:3] == ["1 photo saved.", "12 photos saved.", "11 saved, 1 couldn’t be: its file is damaged."]
    assert r[3].startswith("The photo couldn’t be: its") and r[4].startswith("All 2 couldn’t be: a file") and r[5] == "3 saved, 1 couldn’t be."
    assert r[6:] == ["a b.jpg", "bé.jpg", None, None]


def test_the_page_has_its_own_tab_and_a_standard_shared_view_has_none():
    assert '<a href="#gallery" data-view="gallery">Gallery</a>' in INDEX and 'id="view-gallery"' in INDEX
    order = [INDEX.index(f"static/{n}.js") for n in ("toast", "gallery-save", "gallery-view", "gallery", "app")]
    assert order == sorted(order)
    guest = APP[APP.index("async function startGuest"):]
    assert 'if (can("gallery")) guestGallery(); else { drop($("view-gallery")); drop(document.querySelector(\'nav.tabs a[data-view="gallery"]\')); }' in guest
    assert "window.chfGallery.hide()" in re.search(r"function showLogin\(\).*", APP)[0]      # nothing stays after signing out


def test_the_state_law_line_is_beside_share_and_there_is_a_place_for_a_notice():
    save, grid, view = ((WEB / n).read_text() for n in ("gallery-save.js", "gallery.js", "gallery-view.js"))
    assert "check your state’s regulations" in save
    assert "chfGallerySave.LAW" in grid and "chfGallerySave.LAW" in view
    assert '<div id="gnotice" hidden></div>' in grid


def test_only_this_server_is_asked():
    for n in ("gallery-save.js", "gallery.js", "gallery-view.js", "gallery-fix.js"):
        assert not re.search(r"https?://", (WEB / n).read_text()), n


def test_a_privileged_key_gets_its_pictures_with_the_key_in_a_header():
    # every request of the Gallery goes through one place (net), which the shared view replaces: the key in a header, never
    # in an address; Save, Share, Select and the full-size zoom only when the key has them
    save, grid, view, guest = ((WEB / n).read_text() for n in ("gallery-save.js", "gallery.js", "gallery-view.js", "guest.js"))
    assert save.count("fetch(") - save.count("net.fetch(") == 1 and "fetch(" not in grid and view.count("fetch(") == view.count("net.fetch(") == 1
    assert not re.search(r"img\.src = (thumbUrl|host\.url)", grid + view)
    assert 'asGuest({ask: GUEST.ask' in APP and 'save: can("save")' in APP and "law: GUEST.SAVE_LINE" in APP
    assert "net.save ? '<button" in grid and "!root.chfGallerySave.net.save) return" in grid and "s.hi && root.chfGallerySave.net.save) sharpen" in view
    from chforecast import access
    assert json.dumps(access.SAVE_LINE) in guest and json.dumps(access.SAVE_NOTICE) in guest


def test_leaving_the_gallery_gives_the_browser_its_scrolling_back():
    """The Gallery places its own page (scrollRestoration "manual"); every other tab needs the browser's, for Back and reload."""
    code = re.sub(r"//.*", "", (WEB / "gallery.js").read_text())
    hide = code[code.index("function hide()"):code.index("function refresh()")]
    assert 'history.scrollRestoration = "auto"' in hide


def test_what_sharing_says_a_key_can_do():
    intro = APP[APP.index("Give a hunting buddy a key"):][:600]
    assert "web page" in intro and "or this web app" not in intro     # a shared key opens the web page too
    assert "everything there" not in intro and "only what you check" in intro and "start unchecked" in intro


def test_an_empty_answer_names_the_animal_in_plain_words():
    r = js("""return [G.emptyWords("Buck","buck",0),G.emptyWords("All deer","deer_all",1),G.emptyWords("No animal","none",0),
      G.emptyWords("People or vehicles","people",2)]""")
    assert r == ["No buck photos yet.", "No deer photos from this camera yet.", "Every photo has an animal in it.",
                 "No photos of people or vehicles from these cameras yet."]


def test_wrong_animal_on_the_open_photo_is_about_that_photo_unless_the_visit_is_picked():
    r = js("""const F=chfGalleryFix, a=(label,count)=>({label,name:label,count:count||1}), v={group:"deer_all",start:"s",end:"e",cameras:["c"],photos:3};
      const words=P=>P.labels.map(x=>x.label).join("+");
      return {one:F.aims(5,{animals:[a("doe",2)],visit:null}), mixed:F.aims(5,{animals:[a("doe"),a("turkey")],visit:null}),
        visit:F.aims(5,{animals:[a("doe"),a("buck")],visit:v}), again:F.aims(5,{animals:[a("doe")],visit:v},9), none:F.aims(5,{animals:[],visit:null}),
        says:[F.says({animals:[a("doe")]},words),F.says({animals:[],said:"Not an animal"},words),F.says({animals:[],said:null},words)]}""")
    assert r["one"]["target"] == {"photo_id": 5, "from": "doe"} and r["one"]["most"] == 2 and r["one"]["kinds"] is None
    assert r["mixed"]["target"] == {"photo_id": 5} and [k["label"] for k in r["mixed"]["kinds"]] == ["doe", "turkey"]
    assert r["visit"]["only"] is True and r["visit"]["target"] == r["visit"]["photo"] == {"photo_id": 5, "from": "deer_all"}
    assert r["visit"]["whole"]["target"] == {"card": {"group": "deer_all", "start": "s", "end": "e", "cameras": ["c"]}}
    assert r["again"]["target"] == {"correction_id": 9} and "whole" not in r["again"]
    assert r["none"]["target"] == {"photo_id": 5} and r["none"]["most"] == 1
    assert r["says"] == ["doe", "Checked by you: not an animal", "No animal found"]


def test_the_open_photo_uses_the_season_logs_picker_and_only_for_the_owner():
    fix, view, grid = ((WEB / n).read_text() for n in ("gallery-fix.js", "gallery-view.js", "gallery.js"))
    assert "chfFix.inside(" in fix and "chfSame.offer(" in fix and "api/v1/corrections" not in fix     # the one picker, not another
    assert re.search(r"fix: \(\) => GUEST \? null : \{", APP)
    assert "root.chfGalleryFix.bind(" in view and "host.fix()" in view and 'id="gvwhat" hidden' in view
    assert INDEX.index("static/gallery-fix.js") < INDEX.index("static/gallery-view.js")
    # Back closes the picker, then the photo
    assert "if (root.chfGalleryFix.isOpen()) root.chfGalleryFix.close(true); else root.chfGalleryView.close(true);" in grid


def test_a_server_that_ignores_the_filter_never_shows_its_photos_as_the_picked_animals():
    grid = (WEB / "gallery.js").read_text()
    assert "r.animal === animal" in grid and grid.count("if (unfiltered(r)) return;") == 2


def test_the_arrows_of_the_open_photo_have_their_own_room():
    # they covered the animal in a photo: the stage leaves a strip under it on an upright phone, else a margin at each side
    view, css = (WEB / "gallery-view.js").read_text(), (WEB / "app.css").read_text()
    side, strip = (int(re.search(n + r" = (\d+)", view).group(1)) for n in ("SIDE", "STRIP"))
    assert "X = f.offsetHeight || under ? 0 : SIDE;" in view and "(under ? STRIP : 0)" in view
    assert ".gvstage{position:absolute;overflow:hidden;" in css                 # a zoomed photo stays out of there too
    wide = re.search(r"\.gview \.gvprev,\.gview \.gvnext\{position:absolute;top:50%;[^}]*width:(\d+)px", css)
    assert int(wide.group(1)) + 6 <= side and ".gview .gvprev{left:6px}.gview .gvnext{right:6px}" in css
    phone = re.search(r"@media \(max-width:759px\) and \(min-height:481px\)\{\.gview \.gvprev,\.gview \.gvnext\{([^}]*)\}", css).group(1)
    assert "bottom:calc(var(--gvbot,140px) + 6px)" in phone and int(re.search(r"height:(\d+)px", phone).group(1)) + 6 <= strip
    assert 'matchMedia("(max-width:759px) and (min-height:481px)")' in view


def test_no_outline_stays_on_a_button_or_list_after_a_tap():
    theme, css = (WEB / "theme.js").read_text(), (WEB / "app.css").read_text()
    assert 'addEventListener("pointerdown", () => { document.documentElement.dataset.pointer = "";' in theme
    assert "delete document.documentElement.dataset.pointer" in theme              # the keyboard gets it back
    assert "html[data-pointer] :focus-visible:not(input,textarea){outline:none!important}" in css
