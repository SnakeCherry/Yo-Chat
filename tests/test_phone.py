import asyncio

import pytest

from freefall.assistant import phone, wake


@pytest.mark.parametrize("text", [
    "send to phone", "Send this to my phone.", "send that file to the phone", "can you send this photo to my phone",
    "please beam it over to my phone", "share the selected files to my mobile please",
])
def test_requests(text):
    assert phone.REQUEST.fullmatch(text)


@pytest.mark.parametrize("text", [
    "send", "send this email to Sam", "send to phone and delete it", "don't send this to my phone",
    "send my password to the phone", "call my phone",
])
def test_not_requests(text):
    assert not phone.REQUEST.fullmatch(text)


def test_follow_up_without_wake_phrase():
    assert wake.COMMAND.match("send this to my phone")
    assert not wake.COMMAND.match("send him my regards")


def test_files(tmp_path):
    doc = tmp_path / "my report.pdf"
    doc.write_text("x")
    assert phone.files(f"com.apple.Preview\n{doc.as_uri()}\n") == [doc]
    # A folder counts only as a Finder selection (a terminal reports its folder as its document).
    assert phone.files(f"net.kovidgoyal.kitty\n{tmp_path.as_uri()}") == []
    assert phone.files(f"com.apple.finder\n{tmp_path.as_uri()}\n{doc.as_uri()}") == [tmp_path, doc]
    for none in ("com.apple.finder", "org.mozilla.firefox\nhttps://example.com/a.pdf",
                 "x\nmissing value", "x\nfile:///no/such/file"):
        assert phone.files(none) == []


class Session:
    def __init__(self):
        self.said = []

    async def assistant_notice(self, text):
        self.said.append(text)


def run(monkeypatch, tmp_path, *results, name="My Phone"):
    calls = []

    async def fake(*args, timeout):
        calls.append(args)
        return results[len(calls) - 1]

    monkeypatch.setattr(phone, "run", fake)
    monkeypatch.setattr(phone, "program", lambda: "/bin/localsend-cli")
    if name:
        (tmp_path / "config").mkdir()
        (tmp_path / "config/phone.txt").write_text(name + "\n")
    s = Session()
    asyncio.run(phone.job(s, tmp_path))
    return s.said, calls


def test_sends_the_front_file(monkeypatch, tmp_path):
    doc = tmp_path / "-a.txt"
    doc.write_text("x")
    said, calls = run(monkeypatch, tmp_path, (0, f"com.apple.Preview\n{doc.as_uri()}", ""), (0, "", ""))
    assert calls[1] == ("/bin/localsend-cli", "send", "--to", "My Phone", "--", str(doc))
    assert said[-1] == "Sent -a.txt to your phone"


def test_reports_failure(monkeypatch, tmp_path):
    doc = tmp_path / "a.txt"
    doc.write_text("x")
    said, _ = run(monkeypatch, tmp_path, (0, f"a\n{doc.as_uri()}", ""), (1, "", "Error: was not discovered\n"))
    assert said[-1] == "Not sent: was not discovered"


def test_nothing_to_send(monkeypatch, tmp_path):
    said, calls = run(monkeypatch, tmp_path, (0, "com.apple.finder", ""))
    assert said == [phone.NO_FILE] and len(calls) == 1


def test_no_phone_configured(monkeypatch, tmp_path):
    said, calls = run(monkeypatch, tmp_path, name="")
    assert "phone.txt" in said[0] and not calls
