import pytest

from freefall.assistant import login

OUT = """Label -  other@example.com
Issuer -  Other
Your Code: 111111

Label -  fkfz62@durham.ac.uk
Issuer -  Durham University
Your Code: 667173

"""
CFG = {**login.DEFAULTS, "clicks": {"account": [1, 2], "no_app": [3, 4]},
       "delays": {"page": 0, "after_click": 0, "after_code": 0}}


def test_code_is_chosen_by_label_not_position():
    assert login.parse_code(OUT, "fkfz62@durham.ac.uk") == "667173"
    assert login.parse_code(OUT, "nobody@durham.ac.uk") is None


def test_waits_out_a_code_about_to_expire():
    slept = []
    ran = []
    login.twofa_code(CFG, run=lambda *a, **k: ran.append(1) or type("R", (), {"stdout": OUT})(),
                     sleep=slept.append, now=lambda: 28.0)
    assert slept and slept[0] > 2 and ran


class Fake:
    def __init__(self, titles):
        self.titles, self.log = list(titles), []

    def front(self):
        return ("Firefox", self.titles.pop(0) if len(self.titles) > 1 else self.titles[0])

    def click(self, x, y): self.log.append(("click", x, y))
    def type(self, text): self.log.append(("type", len(text)))
    def press(self, key): self.log.append(("press", key))


def go(mac, **kw):
    return login.run(CFG, mac=mac, sleep=lambda s: None, password=lambda c: "pw",
                     code=lambda c: "123456", say=lambda *a, **k: None, **kw)


def test_signed_in_does_nothing():
    mac = Fake(["Blackboard Learn"])
    assert go(mac) is False and mac.log == []


def test_full_sequence_then_success():
    mac = Fake(["Sign in to your account"] * 4 + ["Blackboard Learn"])
    assert go(mac) is True
    assert [e[0] for e in mac.log] == ["click", "type", "press", "click", "type", "press"]


def test_stops_if_page_changes_before_typing_password():
    mac = Fake(["Sign in to your account", "Some other page"])
    with pytest.raises(login.LoginStop):
        go(mac)
    assert ("type", 2) not in mac.log and all(e[0] != "type" for e in mac.log)


def test_does_not_retry_when_still_signed_out():
    mac = Fake(["Sign in to your account"])
    with pytest.raises(login.LoginStop, match="did not retry"):
        go(mac)
    assert sum(e[0] == "type" for e in mac.log) == 2


# --- text lookup ---
from types import SimpleNamespace

from freefall.assistant import locate


def table(*items, truncated=False):
    return SimpleNamespace(truncated=truncated, elements={i: {"role": r, "title": t} for i, r, t in items})


def test_exact_and_partial_name_press_the_one_match():
    t = table((1, "AXLink", "Applied Security"), (2, "AXLink", "Grades"))
    assert locate.find("click applied security", t).text == "1"
    t = table((7, "AXLink", "COMP3562 Applied Security 2025-26"), (8, "AXLink", "Grades"))
    assert locate.find("open the applied security module", t).text == "7"


def test_several_matches_lists_them_instead_of_guessing():
    t = table((1, "AXLink", "Applied Security Lab"), (2, "AXLink", "Applied Security Lecture"))
    got = locate.find("click applied security", t)
    assert got.kind == "clarify" and "Lab" in got.text and "Lecture" in got.text


def test_exact_beats_partial_and_unsafe_requests_fall_through():
    t = table((1, "AXLink", "Security"), (2, "AXLink", "Applied Security"))
    assert locate.find("click security", t).text == "1"
    assert locate.find("click security and then delete it", t) is None
    assert locate.find("click security", table((1, "AXLink", "Security"), truncated=True)) is None


def test_transcribe_presses_openwhispr_hotkey(monkeypatch):
    from freefall import assistant
    monkeypatch.setattr(assistant, "OPENWHISPR_ENV", __import__("pathlib").Path("/nonexistent"))
    assert assistant.dictation_keys() == ("fn", "f5")
    for phrase in ("transcribe this", "Transcribe", "start dictation", "dictate", "please transcribe that."):
        assert assistant.TRANSCRIBE.fullmatch(phrase), phrase
    assert not assistant.TRANSCRIBE.fullmatch("transcribe this video and email it")


# --- OCR matching (synthetic screen, no capture) ---
from freefall.assistant import ocr


def word(t, x, y=100, w=60, h=14):
    return {"t": t, "x": x, "y": y, "w": w, "h": h}


SCREEN = {"screen": [1440, 900], "lines": [
    {"line": "Applied Security", "words": [word("Applied", 100), word("Security", 170)]},
    {"line": "Grades", "words": [word("Grades", 400, 300)]},
    {"line": "Delete account", "words": [word("Delete", 100, 500), word("account", 170, 500)]},
]}


def test_ocr_clicks_the_centre_of_a_unique_phrase():
    assert ocr.plan(SCREEN, "click applied security") == ("click", 165, 107, "Applied Security")


def test_ocr_prefers_whole_line_and_reports_ambiguity():
    two = {"lines": SCREEN["lines"] + [{"line": "Applied Security", "words": [word("Applied", 100, 700), word("Security", 170, 700)]}]}
    assert ocr.plan(two, "click applied security")[0] == "say"
    inside = {"lines": [{"line": "COMP3562 Applied Security 2025", "words": [word("COMP3562", 10), word("Applied", 100), word("Security", 170), word("2025", 240)]},
                        {"line": "Applied Security", "words": [word("Applied", 100, 300), word("Security", 170, 300)]}]}
    assert ocr.plan(inside, "click applied security")[:1] == ("click",) and ocr.plan(inside, "click applied security")[2] == 307


def test_ocr_never_clicks_risky_or_compound_or_missing_text():
    assert ocr.plan(SCREEN, "click delete account") is None
    assert ocr.plan(SCREEN, "click applied security and then grades") is None
    assert ocr.plan(SCREEN, "click nonsense words") is None
    assert ocr.plan(SCREEN, "click ab") is None


def test_shazam_phrases():
    from freefall.assistant import shazam
    for phrase in ("Shazam this", "shazam", "Shazam that song", "what song is this", "what's this song", "what's playing", "identify this song"):
        assert shazam.REQUEST.fullmatch(phrase), phrase
    for phrase in ("play something", "what's the weather", "shazam this and email it"):
        assert not shazam.REQUEST.fullmatch(phrase), phrase


def test_cancelling_shazam_kills_the_shortcut(monkeypatch, tmp_path):
    import asyncio
    from freefall.assistant import shazam

    killed = []

    class Proc:
        returncode = None
        async def wait(self): await asyncio.sleep(30)
        async def communicate(self): return (b"Shazam shortcut\n", b"")
        def kill(self): killed.append(1)

    async def fake_exec(*a, **k): return Proc()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    async def go():
        task = asyncio.create_task(shazam.run_shortcut("Shazam shortcut"))
        await asyncio.sleep(0.05)
        task.cancel()
        try: await task
        except asyncio.CancelledError: pass

    asyncio.run(go())
    assert killed == [1]


def test_latest_tag_reads_a_copy_and_newer_entry_wins(tmp_path):
    import sqlite3
    from freefall.assistant import shazam

    db = tmp_path / "ShazamDataModel.sqlite"
    con = sqlite3.connect(db)
    con.execute("create table ZSHTAGRESULTMO (ZDATE real, ZTRACKNAME text, ZSUBTITLE text)")
    con.execute("insert into ZSHTAGRESULTMO values (100.0, 'Old Song', 'Old Artist')")
    con.commit()
    assert shazam.latest_tag(db) == (100.0, "Old Song", "Old Artist")
    con.execute("insert into ZSHTAGRESULTMO values (200.0, 'The Cure', 'Olivia Rodrigo')")
    con.commit(); con.close()
    assert shazam.latest_tag(db)[1:] == ("The Cure", "Olivia Rodrigo")
    assert shazam.latest_tag(tmp_path / "missing.sqlite") is None


# --- downloads: Instagram and confirmation ---
def test_instagram_links_and_tokens():
    from freefall.assistant import download as d

    for url in ("https://www.instagram.com/reel/C1abc23DEf/", "https://instagram.com/reels/C1abc23DEf/?igsh=x",
                "https://www.instagram.com/someone/p/C1abc23DEf/", "https://www.instagram.com/tv/C1abc23DEf"):
        assert d.source(url) == ("instagram", "C1abc23DEf"), url
    assert d.source("ig:C1abc23DEf") == ("instagram", "C1abc23DEf")
    assert d.source("B402rKl4bUg") == ("youtube", "B402rKl4bUg")
    assert d.source("https://youtu.be/B402rKl4bUg") == ("youtube", "B402rKl4bUg")
    for bad in ("https://instagram.com.evil.test/reel/C1abc23DEf/", "http://www.instagram.com/reel/C1abc23DEf/",
                "https://www.instagram.com/explore/", "ig:../../etc", ""):
        assert d.source(bad) is None, bad


def test_instagram_command_line_and_cookie_opt_in():
    from freefall.assistant import download as d

    args = d.arguments("yt-dlp", "C1abc23DEf", "mp4", "instagram")
    assert args[-1] == "https://www.instagram.com/p/C1abc23DEf/" and args[args.index("-t") + 1] == "mp4"
    assert "--cookies-from-browser" not in args
    assert d.arguments("yt-dlp", "C1abc23DEf", "mp4", "instagram", "firefox")[-6:-4] == ["--cookies-from-browser", "firefox"] or \
        "--cookies-from-browser" in d.arguments("yt-dlp", "C1abc23DEf", "mp4", "instagram", "firefox")
    assert "--cookies-from-browser" not in d.arguments("yt-dlp", "C1abc23DEf", "mp4", "instagram", "evil; rm")
    assert "--cookies-from-browser" not in d.arguments("yt-dlp", "B402rKl4bUg", "mp4", "youtube", "firefox")


def test_download_this_reel_means_mp4():
    from freefall.assistant import download as d

    m = d.REQUEST.fullmatch("download this reel")
    assert m and d.requested_format(m) == "mp4"


# --- placing windows, and chaining transcribe ---
def test_place_phrases_and_display_choice():
    from freefall.assistant import place

    assert place.parse("open Claude on the second monitor") == ("Claude", "second")
    assert place.parse("Open Obsidian on my other screen") == ("Obsidian", "other")
    assert place.parse("move this window to the second display") == (None, "second")
    assert place.parse("move Claude to the left screen") == ("Claude", "left")
    assert place.parse("open Claude") is None
    assert place.parse("open Claude on the second monitor and delete it") is None
    ds = [{"main": True, "x": 0, "y": 0, "w": 2056, "h": 1329}, {"main": False, "x": 2056, "y": 97, "w": 1366, "h": 1024}]
    assert place.pick("second", ds)["x"] == 2056 and place.pick("main", ds)["x"] == 0
    assert place.pick("left", ds)["x"] == 0 and place.pick("right", ds)["x"] == 2056
    assert place.pick("second", ds[:1]) is None and place.pick("third", ds) is None
    assert place.valid_app("Claude") and not place.valid_app("-a evil") and not place.valid_app("a;b")
