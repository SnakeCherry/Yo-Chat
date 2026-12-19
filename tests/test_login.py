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
