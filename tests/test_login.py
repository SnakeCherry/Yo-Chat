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

    def front_bounds(self): return [0, 0, 2056, 1329]
    def main_frame(self): return [0, 0, 2056, 1329]
    def find(self, text):  # the password page appears once the account has been clicked
        clicked = any(e[0] == "click" for e in self.log)
        return [5, 5] if clicked == (text == "enter password") or text == login.DEFAULTS["texts"]["account"] else None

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
    mac = Fake(["Sign in to your account"] * 6 + ["Blackboard Learn"])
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


def test_ocr_offers_every_place_the_phrase_appears():
    two = {"lines": SCREEN["lines"] + [{"line": "Applied Security", "words": [word("Applied", 100, 700), word("Security", 170, 700)]}]}
    assert [m["y"] for m in ocr.plan(two, "click applied security")[2]] == [107, 707]
    inside = {"lines": [{"line": "COMP3562 Applied Security 2025", "words": [word("COMP3562", 10), word("Applied", 100), word("Security", 170), word("2025", 240)]},
                        {"line": "Applied Security", "words": [word("Applied", 100, 300), word("Security", 170, 300)]}]}
    # a mention inside a longer line is offered too; the unattended sign-in still takes only the whole line
    assert [m["y"] for m in ocr.plan(inside, "click on applied security")[2]] == [107, 307]
    assert [m[2] for m in ocr.matches(inside, "applied security")] == [307]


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


def test_rebuild_phrases_and_script_found():
    from freefall.assistant import rebuild

    for phrase in ("rebuild", "Rebuild yourself", "rebuild Yo Chat.", "please rebuild the app"):
        assert rebuild.REQUEST.fullmatch(phrase), phrase
    for phrase in ("rebuild the database", "rebuild this and open claude", "build"):
        assert not rebuild.REQUEST.fullmatch(phrase), phrase
    assert rebuild.script() is not None


# --- Firefox somewhere else: find the targets by their words ---
class Scripted:
    """Pages advance on every click and on Return, like the real sign-in."""
    PAGES = [
        {"pick an account", "fkfz62@durham.ac.uk"}, {"enter password"}, {"use my outlook mobile app right now"},
        {"verify your identity", "verification code"}, {"enter code"},
    ]

    def __init__(self, bounds=(2056, 97, 1366, 1024), missing=()):
        self.i, self.log, self.bounds, self.missing = 0, [], list(bounds), set(missing)

    def front(self): return ("Firefox", "Sign in to your account" if self.i < 5 else "Blackboard Learn")
    def front_bounds(self): return self.bounds
    def main_frame(self): return [0, 0, 2056, 1329]

    def find(self, text):
        page = self.PAGES[self.i] if self.i < 5 else set()
        return [2100 + len(text), 300 + self.i] if text in page and text not in self.missing else None

    def click(self, x, y): self.log.append(("click", x, y)); self.i += 1
    def type(self, text): self.log.append(("type", len(text)))
    def press(self, key):
        self.log.append(("press", key))
        if key == "return" and self.i in (1, 4): self.i += 1


def go_text(mac):
    return login.run(CFG, mac=mac, sleep=lambda s: None, password=lambda c: "pw", code=lambda c: "123456",
                     say=lambda *a, **k: None)


def test_second_monitor_uses_text_and_clicks_where_it_found_it():
    mac = Scripted()
    assert go_text(mac) is True
    kinds = [e[0] for e in mac.log]
    assert kinds == ["click", "type", "press", "click", "click", "type", "press"]
    assert all(e[1] >= 2056 for e in mac.log if e[0] == "click")  # on the second display


def test_text_path_stops_instead_of_guessing_when_a_page_never_shows():
    with pytest.raises(login.LoginStop, match="did not type your password"):
        go_text(Scripted(missing={"enter password"}))
    mac = Scripted(missing={"enter code"})
    with pytest.raises(login.LoginStop, match="code page"):
        go_text(mac)
    assert ("type", 6) not in mac.log


def test_window_in_the_calibrated_place_takes_the_fast_path():
    assert login.same_place([0, 0, 2056, 1329], [0, 0, 2056, 1329])
    assert login.same_place([3, 0, 2056, 1329], [0, 0, 2056, 1329])
    assert not login.same_place([2056, 97, 1366, 1024], [0, 0, 2056, 1329])
    assert not login.same_place(None, [0, 0, 2056, 1329])


# --- pausing the mpv.app that plays local songs ---
def test_mpv_pause_and_resume_by_signal():
    import signal
    from freefall.assistant import mpvcontrol as m

    sent = []
    state = {}

    def kill(pid, sig): sent.append((pid, sig)); state[pid] = sig == signal.SIGSTOP

    args = dict(list_pids=lambda: [11, 12], stopped=lambda p: state.get(p, False), kill=kill)
    assert m.apply("pause", **args) == "paused" and sent == [(11, signal.SIGSTOP), (12, signal.SIGSTOP)]
    assert m.apply("pause", **args) == "already paused"
    sent.clear()
    assert m.apply("play", **args) == "resumed" and {s for _, s in sent} == {signal.SIGCONT}
    assert m.apply("resume", **args) is None          # nothing stopped: fall through
    assert m.apply("pause", list_pids=lambda: [], stopped=lambda p: False, kill=kill) is None  # no mpv: fall through
    for phrase in ("pause", "Pause the music.", "resume", "play", "continue playback", "unpause it"):
        assert m.COMMAND.fullmatch(phrase), phrase
    assert not m.COMMAND.fullmatch("pause the video and email it")


def test_take_a_photo_phrases():
    from freefall.assistant import photobooth as p

    for phrase in ("take a photo", "Take a photo.", "take a picture of me", "take a selfie", "snap a photo",
                   "open Photo Booth and take a photo", "open photobooth then take a picture"):
        assert p.REQUEST.fullmatch(phrase), phrase
    for phrase in ("open photo booth", "take a screenshot", "take a photo and send it", "take note"):
        assert not p.REQUEST.fullmatch(phrase), phrase


def test_password_is_never_typed_if_the_account_click_does_nothing():
    class Stuck(Fake):
        def find(self, text):
            return None if text == "enter password" else [5, 5]

    mac, said = Stuck(["Sign in to your account"]), []
    with pytest.raises(login.LoginStop, match="did not type your password"):
        login.run(CFG, mac=mac, sleep=lambda s: None, password=lambda c: "pw", code=lambda c: "123456",
                  say=said.append)
    assert [e[0] for e in mac.log] == ["click", "click"]  # fixed position, then the name read off the page


def test_maximised_window_on_the_main_display_counts_as_in_place():
    main = [0, 0, 2056, 1329]
    assert login.in_place([0, 39, 2056, 1199], None, main)          # below the menu bar, above the Dock
    assert not login.in_place([2056, 97, 1366, 1024], None, main)   # second monitor
    assert not login.in_place([0, 39, 1000, 1199], None, main)      # half width


def test_account_is_clicked_once_the_page_has_drawn():
    class Slow(Fake):
        reads = 0
        def front_bounds(self): return [2056, 97, 1366, 1024]  # elsewhere, so the text path
        def find(self, text):
            self.reads += 1
            if self.reads < 6:
                return None  # nothing drawn yet
            clicked = any(e[0] == "click" for e in self.log)
            if text in ("pick an account", login.DEFAULTS["texts"]["account"]):
                return None if clicked else [7, 8]
            return [9, 9] if clicked else None

    mac = Slow(["Sign in to your account"])
    with pytest.raises(login.LoginStop):
        go(mac)
    assert mac.log[0] == ("click", 7, 8)


def test_every_sign_in_phrase_can_match_its_own_line():
    from freefall.assistant import ocr

    for phrase in login.DEFAULTS["texts"].values():
        words = [{"t": t, "x": i * 10, "y": 0, "w": 8, "h": 8} for i, t in enumerate(phrase.split())]
        assert ocr.matches({"lines": [{"line": phrase, "words": words}]}, phrase), phrase


def test_take_a_photo_alongside_another_command():
    from freefall.assistant import photobooth as p

    assert p.split("Take a photo and play The Cure.") == "play The Cure"
    assert p.split("take a photo, then play The Cure") == "play The Cure"
    assert p.split("play The Cure and take a selfie") == "play The Cure"
    assert p.split("open Photo Booth and take a photo and play Lovesong") == "play Lovesong"
    for phrase in ("take a photo", "open Photo Booth and take a photo", "take a photo and send it",
                   "play Simon and Garfunkel"):
        assert p.split(phrase) is None, phrase


def test_close_photo_booth_and_its_mishearings():
    from freefall.assistant import photobooth as p

    for phrase in ("close photo booth", "Close photogram.", "quit the photo boot", "close photobooth app"):
        assert p.CLOSE.fullmatch(p.heard(phrase)), phrase
    assert p.heard("open photogram and take a photo") == "open Photo Booth and take a photo"
    assert p.heard("play photograph") == "play photograph"
    for phrase in ("close this window", "close photos", "close photoshop"):
        assert not p.CLOSE.fullmatch(p.heard(phrase)), phrase


def test_blackboard_inside_a_longer_request_is_found_and_opened_last():
    from types import SimpleNamespace as S

    board = S(kind="open", text="https://blackboard.durham.ac.uk/")
    reels = S(kind="open", text="https://www.instagram.com/reels/")
    assert login.opens_blackboard(board) and not login.opens_blackboard(reels)
    assert login.blackboard_last((board, reels)) == (reels, board)


def test_gate_lets_the_pause_command_through_and_nothing_else():
    import asyncio
    from types import SimpleNamespace as S
    from freefall.safety.gate import SafetyGate

    gate = SafetyGate(None)
    space = S(verb="press", args={"keys": ["space"]}, raw="press space")
    gate.window_action = "pause"
    assert asyncio.run(gate.assess(space)).action == "allow"
    gate.window_action = None
    assert asyncio.run(gate.assess(space)).action != "allow"


def test_volume_keys_need_no_risk_score():
    import asyncio
    from types import SimpleNamespace as S
    from freefall.safety.gate import SafetyGate

    gate = SafetyGate(None)
    for key in ("volumeup", "volumedown"):
        cmd = S(verb="press", args={"keys": [key]}, raw="press " + key)
        assert asyncio.run(gate.assess(cmd)).action == "allow"


def test_everyday_requests_are_looked_up_locally():
    import datetime
    from freefall.assistant import quick

    assert quick.rewrite("make it louder") == quick.rewrite("Turn it up a bit.") == "volume up"
    assert quick.rewrite("turn the volume down a bit") == "volume down"
    assert quick.rewrite("minimise") == "minimise this" and quick.rewrite("full screen") == "full screen this"
    assert quick.rewrite("minimise the video") == "minimise the video"
    assert quick.keys("copy that").keys == ("cmd", "c") and quick.keys("copy link") is None
    at = datetime.datetime(2026, 12, 22, 20, 5)
    assert quick.answer("What time is it?", at)() == "It's 20:05"
    assert quick.answer("what's the date", at)() == "Tuesday 22 December 2026"
    for phrase in ("turn on wifi", "turn wi-fi off", "dark mode", "turn off dark mode", "unmute"):
        assert quick.answer(phrase), phrase
    assert quick.answer("turn off bluetooth") is None
    assert quick.TIMER.fullmatch("set a timer for 5 minutes") and quick.TIMER.fullmatch("start a 10 minute timer")


def test_covered_sign_in_page_is_brought_forward():
    class Covered(Fake):
        raised = False

        def front(self):
            return ("Firefox", "Sign in to your account") if self.raised else ("QuickTime Player", "Screen Recording")

        def title_of(self, owner):
            return "Sign in to your account"

        def activate(self, owner):
            self.raised = True

    mac, said = Covered([""]), []
    with pytest.raises(login.LoginStop):
        login.run(CFG, mac=mac, sleep=lambda s: None, password=lambda c: "pw", code=lambda c: "123456",
                  say=said.append)
    assert "Bringing Firefox in front of QuickTime Player" in said and ("click", 1, 2) in mac.log

    class Stuck(Covered):
        def activate(self, owner):
            pass

    with pytest.raises(login.LoginStop, match="stays in front"):
        login.run(CFG, mac=Stuck([""]), sleep=lambda s: None, say=lambda *a, **k: None,
                  password=lambda c: "pw", code=lambda c: "123456")


def test_closing_resolve_quits_it():
    from freefall.assistant import quick

    for phrase in ("close DaVinci Resolve", "Close da Vinci Resolve.", "quit davinci"):
        assert quick.answer(phrase), phrase
    assert quick.answer("close resolve settings") is None and quick.answer("close this window") is None


def test_full_screen_on_youtube_means_the_video():
    from freefall.assistant import quick

    said = quick.rewrite("Full screen.")
    assert said == "full screen this" == quick.rewrite("make it full screen")
    assert quick.video_fullscreen(said, "Waterloo - YouTube") == "full screen this video"
    assert quick.video_fullscreen(said, "Blackboard Learn") == said
    assert quick.rewrite("full screen this video") == "full screen this video"


def test_reels_on_the_second_monitor_starts_its_timer_there():
    import asyncio

    from freefall.assistant import place

    sent = []

    class Session:
        async def emit(self, kind, **data):
            sent.append((kind, data))

    second = {"x": 2056, "y": 97, "w": 1366, "h": 1024}
    asyncio.run(place.start_timer(Session(), ("url", "https://www.instagram.com/reels/"), second))
    asyncio.run(place.start_timer(Session(), ("url", "https://blackboard.durham.ac.uk/"), second))
    assert sent == [("assistant.social.timer", {"site": "Reels", "x": "2056", "y": "97"})]
