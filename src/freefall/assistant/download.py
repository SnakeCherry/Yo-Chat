"""A single owner-requested YouTube media download, independent of the planner."""
import asyncio
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
from urllib.parse import parse_qs, urlsplit
import uuid

from . import ROOT, voice_result

VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")
REQUEST = re.compile(
    r"(?:please )?(?:download|save) "
    r"(?:(?:(?:this|the|current) )?(?:youtube |instagram )?(?P<kind>song|track|video|audio|reel)"
    r"(?: (?P<link>https?://\S+))?|(?P<url>https?://\S+)|this(?= as ))"
    r"(?: as (?:an? )?(?P<format>mp ?[34]))?(?: to (?:my )?music(?: folder)?)?[.!?]*", re.I
)


def requested_format(match):
    if match["format"]:
        return match["format"].lower().replace(" ", "")
    return "mp4" if (match["kind"] or "").lower() in ("video", "reel") else "mp3"


def video_id(address):
    try:
        url = urlsplit(address)
        if url.scheme != "https" or not address.isprintable():
            return None
        if url.netloc.lower() == "youtu.be":
            value = url.path.removeprefix("/")
        elif url.netloc.lower() in {"www.youtube.com", "youtube.com", "m.youtube.com", "music.youtube.com"} and url.path == "/watch":
            ids = parse_qs(url.query, keep_blank_values=True, max_num_fields=64).get("v", [])
            value = ids[0] if len(ids) == 1 else ""
        else:
            return None
        return value if VIDEO.fullmatch(value) else None
    except ValueError:
        return None


CODE = re.compile(r"[A-Za-z0-9_-]{5,20}")
BROWSERS = ("firefox", "chrome", "safari", "brave", "edge")


def instagram_code(address):
    """The shortcode of an instagram.com reel, post or tv link, or None."""
    try:
        url = urlsplit(address)
        if (url.scheme != "https" or url.netloc.lower() not in {"www.instagram.com", "instagram.com"}
                or not address.isprintable()):
            return None
        parts = [p for p in url.path.split("/") if p]
        for i, part in enumerate(parts[:-1]):
            if part in ("reel", "reels", "p", "tv") and CODE.fullmatch(parts[i + 1]):
                return parts[i + 1]
    except ValueError:
        pass
    return None


def source(text):
    """("youtube", id) / ("instagram", code) for a typed link or for the client's reply token, else None."""
    if text.startswith("ig:") and CODE.fullmatch(text[3:]):
        return ("instagram", text[3:])
    if VIDEO.fullmatch(text):
        return ("youtube", text)
    if code := instagram_code(text):
        return ("instagram", code)
    if vid := video_id(text):
        return ("youtube", vid)
    return None


def arguments(binary, video, fmt="mp3", site="youtube", cookies=None):
    if fmt not in ("mp3", "mp4"):
        raise ValueError("Unsupported media format")
    if site == "instagram":
        if not CODE.fullmatch(video):
            raise ValueError("Invalid Instagram link")
        address = "https://www.instagram.com/p/" + video + "/"
    else:
        if not VIDEO.fullmatch(video):
            raise ValueError("Invalid YouTube video ID")
        address = "https://www.youtube.com/watch?v=" + video
    extra = ["--cookies-from-browser", cookies] if site == "instagram" and cookies in BROWSERS else []
    return [
        str(binary), "--ignore-config", "--no-plugin-dirs", "--no-cache-dir", "--no-playlist",
        "--no-overwrites", "--no-progress", "--socket-timeout", "15", *extra,
        "-t", fmt, "-o", "%(title).110B [%(id)s].%(ext)s",
        "--", address,
    ]


def cookie_browser():
    """Opt-in only: "instagram_cookies_from_browser": "firefox" in settings.json lets yt-dlp use your login."""
    try:
        value = json.loads((ROOT / "config/settings.json").read_text()).get("instagram_cookies_from_browser")
    except (OSError, ValueError):
        return None
    return value if value in BROWSERS else None


def notify_mac(message):
    subprocess.run(
        ["/usr/bin/osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Yo Chat"',
         "-e", "end run", message[:200]],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=False,
    )


async def announce(message):
    """A macOS notification as well as the menu notice, because the menu notice disappears in seconds."""
    try:
        await asyncio.to_thread(notify_mac, message)
    except Exception:
        pass


def allowed(s):
    return (s.owner and not s.local and not s.target_app and not s.private_capture
            and s.mode in ("drive", "background") and (s.mode != "drive" or s.consent)
            and not s.stopping and not s.guard_tripped() and not s.frames_held)


def verified_file(before, destination):
    try:
        after = destination.lstat()
    except OSError:
        return False
    return os.path.samestat(before, after) and after.st_size == before.st_size and after.st_size > 0


async def run(s, router, address, fmt="mp3"):
    if fmt not in ("mp3", "mp4"):
        raise ValueError("Unsupported media format")
    label = fmt.upper()
    notice = s.assistant_notice
    try:
        if not allowed(s):
            return await notice("Download needs Drive or Background with screen sharing")
        if address:
            found = source(address)
        elif "assistant.youtube" in s.capabilities:
            token = "video-" + uuid.uuid4().hex
            reply = await s.request(token, "assistant.video.request", 2, id=token)
            found = source(reply) if isinstance(reply, str) else None
        else:
            found = None
        if not found:
            return await notice("Open one YouTube video or Instagram reel in Firefox, or type download and its URL")
        site, video = found
        if not allowed(s):
            return
        key = "videos" if fmt == "mp4" and "videos" in router.folders else "music"
        if key not in router.folders:
            return await notice(f"Set folders.{key} in aliases.json first")
        folder = Path(router.folders[key]).expanduser()
        if not folder.is_dir():
            return await notice(f"{key.title()} folder unavailable")
        suffix = f"[{video}].{fmt}"
        if await asyncio.to_thread(lambda: any(p.name.endswith(suffix) and p.is_file() for p in folder.iterdir())):
            return await notice(f"{label} already in {key.title()}")
        paths = [Path.home() / ".local/bin", Path.home() / ".nix-profile/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
        # A GUI launch lacks the interactive shell's PATH. Prefer a complete
        # ffmpeg/ffprobe pair over a standalone ffmpeg binary on Nix Macs.
        if not any((p / "ffprobe").is_file() for p in paths):
            pair = next((p.parent for p in Path("/nix/store").glob("*-ffmpeg*-bin/bin/ffprobe")
                         if p.is_file() and (p.parent / "ffmpeg").is_file()), None)
            if pair:
                paths.insert(0, pair)
        binary = next((p / "yt-dlp" for p in paths if os.access(p / "yt-dlp", os.X_OK)), None)
        if not binary:
            return await notice("yt-dlp unavailable")
        await notice(f"Downloading one {label} to {key.title()}…")
        # Stage on the destination volume, even when Videos is on an external drive.
        cache = ROOT / "cache/tmp"
        cache.mkdir(parents=True, exist_ok=True)
        with (
            tempfile.TemporaryDirectory(dir=cache) as runtime,
            tempfile.TemporaryDirectory(dir=folder, prefix=".yochat-") as temp,
        ):
            env = dict(os.environ, TMPDIR=runtime, DENO_DIR=runtime, XDG_CACHE_HOME=runtime,
                       PATH=os.pathsep.join(map(str, paths)) + ":/usr/bin:/bin")
            if not allowed(s):
                return
            proc = await asyncio.create_subprocess_exec(
                *arguments(binary, video, fmt, site, cookie_browser()), env=env, cwd=temp, start_new_session=True,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                async with asyncio.timeout(300):
                    code = await proc.wait()
            finally:
                if proc.returncode is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await proc.wait()
            outputs = list(Path(temp).glob(f"*.{fmt}"))
            if (code != 0 or len(outputs) != 1 or outputs[0].is_symlink() or not outputs[0].is_file()
                    or not outputs[0].name.endswith(suffix) or not outputs[0].stat().st_size):
                hint = ("Instagram may need you signed in · set instagram_cookies_from_browser" if site == "instagram"
                        else "check yt-dlp, ffmpeg and video availability")
                return await notice(f"{label} download failed · {hint}")
            if not allowed(s):
                return
            media = outputs[0]
            before = media.stat()
            destination = folder / media.name
            os.link(media, destination)
        if not verified_file(before, destination):
            return await notice("I couldn't verify the saved file.")
        if feedback := voice_result.current.get():
            feedback.report = f"I verified the saved {label} file."
            feedback.changed.set()
        done = f"Saved {label} to {key.title()} · " + re.sub(r" \[[^\]]+\]$", "", media.stem)[:60]
        await notice(done)
        await announce(done)
    except FileExistsError:
        await notice(f"{label} already exists")
    except TimeoutError:
        await notice(f"{label} download timed out")
    except OSError:
        await notice(f"Cannot save {label} · check the destination and tools")
