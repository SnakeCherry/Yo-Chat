"""Build a bounded, in-memory title index from regular audio files only."""
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

AUDIO = {".mp3", ".m4a", ".wav", ".flac", ".aac", ".aiff", ".ogg"}
PLAY = re.compile(
    r"(?:(?:can|could|would) you )?(?:please )?(?:play|put on|listen to)"
    r"[\s,:-]+(.+?)(?:,? please)?[.!?,]*", re.I
)
VERSION = re.compile(r"\b(instrumental|piano|acoustic|remix|slowed|karaoke|cover|live|sped up|8bit|hardstyle)\b")
TRAILER = re.compile(
    r"\s+(?:(?:official |with )?(?:lyrics?(?: video)?|music video|video|audio|visuali[sz]er)|full|hd)$"
)


def key(title):
    folded = unicodedata.normalize("NFKD", title.casefold().replace("’", "'"))
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", folded.replace("'", "").replace("&", " and ")))


def caption(path):
    name = re.sub(r"\s*\[[\w-]{11}\]$", "", Path(path).stem)
    return re.sub(r"\s*[\[(](?:official )?(?:lyrics?|audio|music video|lyric video)[\])]", "", name, flags=re.I)


def aliases(stem):
    """Higher ranks prefer the named version, then a standard recording over a remix."""
    stem = re.sub(r"\s*\[[\w-]{11}\]$", "", stem).replace("_", " ")
    artist, *titles = re.split(r"\s+[-–—|｜]\s+", stem, maxsplit=1)
    raw = titles[0] if titles else artist
    artist = key(artist) if titles else ""
    full = key(raw)
    base = re.split(r"\s*[\[(｜|]|\s+lyrics?\s+", raw, maxsplit=1, flags=re.I)[0]
    base = TRAILER.sub("", key(base))
    variant = VERSION.search(full)
    if variant and variant.start() == 0:
        variant = None
    if variant and full.endswith(variant[0]):
        base = base.removesuffix(" " + variant[0])
    names = [(full, 3), (base, 1 if variant else 2 if full.endswith(" full") else 3)]
    if full.endswith(" lyrics"):
        names.append((full.removesuffix(" lyrics"), 3))
    if variant:
        names.append((base + " " + variant[0], 3))
    for part in re.findall(r"\(([^()]+)\)", raw):
        subtitle = key(part)
        if (len(subtitle.split()) >= 3 and not VERSION.search(subtitle)
                and not re.search(r"\b(official|lyrics?|audio|video|soundtrack|version|from|feat|edit)\b", subtitle)):
            names.append((subtitle, 1))
    for title, rank in names:
        if title:
            yield title, rank
            if artist:
                yield artist + " " + title, rank
                yield title + " by " + artist, rank


@lru_cache(maxsize=4)
def index(folder, modified):
    tracks = {}
    artists = {}
    for file in folder.iterdir():
        if (file.name.startswith(".") or file.suffix.lower() not in AUDIO or file.is_symlink()
                or not file.is_file() or not file.name.isprintable() or len(str(file)) > 200):
            continue
        parts = re.split(r"\s+[-–—|｜]\s+", file.stem.replace("_", " "), maxsplit=1)
        if len(parts) == 2:
            artists.setdefault(key(parts[0]), []).append(str(file))
        for alias, rank in aliases(file.stem):
            best, paths = tracks.get(alias, (0, set()))
            if rank > best:
                tracks[alias] = (rank, {str(file)})
            elif rank == best:
                paths.add(str(file))
    titles = {name: tuple(sorted(paths)) for name, (_, paths) in tracks.items()}
    return titles, {name: tuple(sorted(paths, key=lambda p: (bool(VERSION.search(key(Path(p).stem))), p)))
                    for name, paths in artists.items()}


def matches(folder, title, *, artist=False):
    if not title.isprintable() or "/" in title or "\\" in title or len(title) > 200:
        return ()
    try:
        root = Path(folder).expanduser()
        return index(root, root.stat().st_mtime_ns)[1 if artist else 0].get(key(title), ())
    except OSError:
        return ()


def lookup(folder, title):
    paths = matches(folder, title)
    return paths[0] if len(paths) == 1 else None


def neighbour(router, current, previous):
    if not router.match_music_files:
        return None
    try:
        root = Path(router.folders["music"]).expanduser()
        titles, _ = index(root, root.stat().st_mtime_ns)
        files = sorted({path for paths in titles.values() for path in paths}, key=str.casefold)
        if len(files) < 2 or str(current) not in files:
            return None
        offset = -1 if previous else 1
        return Path(files[(files.index(str(current)) + offset) % len(files)])
    except OSError:
        return None


def library(router):
    if not router.match_music_files:
        return []
    try:
        root = Path(router.folders["music"]).expanduser()
        titles, _ = index(root, root.stat().st_mtime_ns)
        return sorted({name for paths in titles.values() for name in paths}, key=str.casefold)
    except OSError:
        return []


def transport(text):
    if text == "restart track":
        return ["seek", 0, "absolute"]
    if m := re.fullmatch(r"(rewind|skip|fast forward|go back|go forward)(?: by)? (\d{1,3}) (?:seconds?|secs?)", text):
        if 1 <= int(m[2]) <= 600:
            return ["seek", (-1 if m[1] in ("go back", "rewind") else 1) * int(m[2]), "relative"]


async def player_events(session, channel, playlist):
    """Private inherited socket, no listening port or IPC file on disk."""
    import asyncio
    import json
    import random

    reader, writer = await asyncio.open_connection(sock=channel)
    try:
        if playlist:
            random.shuffle(playlist)
            for path in playlist:
                if session.music_channel is not channel:
                    return
                if Path(path).is_file() and not Path(path).is_symlink():
                    writer.write((json.dumps({"command": ["loadfile", path, "append"]}) + "\n").encode())
                    await writer.drain()
            writer.write(b'{"command":["observe_property",1,"path"]}\n')
            await writer.drain()
        writer.write(b'{"command":["observe_property",2,"time-pos"]}\n')
        await writer.drain()
        previous = None
        while line := await reader.readline():
            event = json.loads(line)
            if session.music_channel is not channel:
                return
            if event.get("event") == "property-change" and event.get("name") == "time-pos":
                position = event.get("data")
                if type(position) in (int, float) and previous is not None and position > previous:
                    session.music_progress.set()
                previous = position if type(position) in (int, float) else None
            if (session.music_channel is channel and event.get("event") == "property-change"
                    and event.get("name") == "path" and event.get("data") in playlist):
                session.music_file = Path(event["data"])
                previous = None
                session.music_progress.clear()
    except (OSError, ValueError):
        pass
    finally:
        writer.close()
