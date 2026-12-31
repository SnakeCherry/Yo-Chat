"""Optional Mac shortcuts. Only the owner can configure or invoke this router."""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from urllib.parse import quote_plus
from . import context as desktop, music, controls, lexicon, locate
from contextvars import ContextVar
from collections import OrderedDict
import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .. import instant
from ..commands import element_name
from ..platforms import resolve_platform

terminal = ContextVar("assistant_terminal", default=None)
request_id = ContextVar("assistant_request", default=None)


def begin_request():
    request_id.set(uuid.uuid4().hex)
    terminal.set(set())


SOURCE = Path(__file__).resolve().parents[2]
# Signed app: local/YoChat.app/Contents/Resources/brain/freefall/assistant.
ROOT = SOURCE.parents[3] if SOURCE.name == "brain" and SOURCE.parent.name == "Resources" else SOURCE.parent / "local"
PORT = 18179
FILES = ("settings", "applications", "aliases")
COMPLEX = re.compile(
    r"\b(and|then|after|before|if|or|not|never|don't|without|except|unless|research|explain|why|screen|page|find|search|click|type|send|delete|write)\b|[,;:\n]",
    re.I,
)
VISUAL = re.compile(r"(?:click|press|focus|scroll|find|locate|point to|show me) (?:the )?[\w ’'\-]{1,72}[.!]?", re.I)
COMPLEX_VISUAL = re.compile(
    r"\b(and|or|then|why|if|unless|after|before|research|explain|compare|check|verify|delete|remove|submit|send|pay|confirm|buy|retry|again|troubleshoot|diagnose|wrong|issue|problem|error|broken|not|never|don['’]t)\b",
    re.I,
)
BUTTON = re.compile(r"(?:please )?(?:click|press|tap)(?: on)? (?:the )?([\w ’'\-]{1,64}?)(?: button)?[.!]?", re.I)


TRANSCRIBE = re.compile(
    r"(?:please )?(?:transcribe(?: (?:this|that|me|what i say|my voice|everything))?"
    r"|(?:start|begin|turn on) (?:transcri(?:bing|ption)|dictation|dictating)|dictate)[.!?]*",
    re.I,
)
OPENWHISPR_ENV = Path.home() / "Library/Application Support/open-whispr/.env"


DICTATION_HINT = "Say “type” followed by the words you want to dictate."


def dictation_keys():
    """OpenWhispr's own dictation hotkey, so this follows it if you change it there."""
    try:
        for line in OPENWHISPR_ENV.read_text().splitlines():
            if line.startswith("DICTATION_KEY="):
                keys = instant.parse_combo(line.partition("=")[2].strip())
                if keys:
                    return tuple(keys)
    except (OSError, ValueError):
        pass
    return None


def norm(s):
    if not isinstance(s, str) or not s.strip() or not s.isprintable():
        raise ValueError("Expected a non-empty printable phrase")
    return " ".join(s.casefold().split()).rstrip(".!?")


@dataclass
class Router:
    settings: dict
    prefixes: list
    names: dict
    phrases: dict
    folders: dict
    websites: dict
    songs: dict = field(default_factory=dict)
    match_music_files: bool = False
    vocab: lexicon.Lexicon = field(default_factory=lambda: lexicon.Lexicon(ROOT), repr=False)
    # Only successful mappings to registered apps or scoped browser keys. No audio, raw text, coordinates or planner results.
    cache: OrderedDict = field(default_factory=OrderedDict, repr=False)

    def target(self, intent):
        if intent.kind == "press" and intent.operation:
            return intent.operation.replace("_", " ")
        if intent.kind == "browser_find":
            return "Find on page"
        if intent.kind in ("named_window", "player"):
            return intent.operation.replace("unfull", "exit full screen")
        if intent.operation == "activate":
            return intent.text
        if intent.kind == "song":
            return next(
                (key.title() for key, path in self.songs.items() if path == intent.text), music.caption(intent.text)
            )
        if intent.kind == "find_text":
            return "page text"
        if intent.kind == "window":
            return next(name.replace("_", " ") for name, (_, keys) in desktop.WINDOWS.items() if keys == intent.keys)
        if intent.kind == "media":
            return {"space": "play", "right": "next track", "left": "previous track"}[intent.keys[-1]]
        if intent.kind == "edit":
            return next(name.replace("_", " ") for name, keys in desktop.EDIT_KEYS.items() if keys == intent.keys)
        if intent.kind == "browser":
            return next(name.replace("_", " ") for name, keys in desktop.KEYS.items() if keys == intent.keys)
        if intent.kind == "search":
            return "Firefox search"
        if intent.kind == "youtube":
            return "YouTube video" if "/watch?" in intent.text else "YouTube search"
        if intent.kind == "press" and intent.keys in (("volumedown",), ("volumeup",)):
            return "volume " + intent.keys[0][6:]
        if intent.kind == "sequence":
            return " + ".join(self.target(step) or step.kind for step in intent.steps)
        if intent.kind == "close_window":
            return {"kitty": "Kitty window", "front": "current window"}[intent.text]
        if intent.kind == "pause_media":
            return "media"
        if intent.kind == "close_claude":
            return "Claude window"
        if intent.kind != "open":
            return None
        for name, url in self.websites.items():
            if intent.text == url:
                return "YouTube" if name == "youtube" else name.title()
        for name, path in self.folders.items():
            if intent.text == path:
                return name.title() + " folder"
        if intent.text in self.names.values():
            return intent.text
        return None

    def strip(self, text):
        for prefix in self.prefixes:
            if m := re.match(re.escape(prefix) + r"(?:[\s,:!.-]+|$)", text.strip(), re.I):
                return text.strip()[m.end() :]
        return text

    def expand(self, text):
        if not text.isprintable() or not text.strip() or re.match(r"type\s", text, re.I):
            return text
        request = self.vocab.translate(text, self)
        if not request.strip():
            return text
        if re.fullmatch(r"(?:please )?(?:toggle )?mute(?: (?:the )?(?:sound|volume|audio))?[.!?]*", request, re.I):
            return "press mute"
        # Whisper sometimes spells out the dash or joins the verb to the site.
        if "blackboard" in self.websites and re.fullmatch(
            r"(?:please )?open(?:\s+dash\s+|\s*[-–—]\s*|\s+)(?:the )?black[\s-]*board[.!?]*", request, re.I
        ):
            return "open blackboard"
        if m := re.fullmatch(
            r"(?:please )?(?:turn (?:the )?volume (up|down)|turn (up|down) (?:the )?volume|volume (up|down))[.!?]*",
            request,
            re.I,
        ):
            return "press volume" + next(g for g in m.groups() if g).lower()
        if m := re.fullmatch(
            r"(?:(?:can|could|would) you |please )?(?:please )?(?:open(?: up)?|launch|switch to|pull up|bring up|go to|go on|take me to|fire up|start up|show me|pop open) (?:the |my )?([\w '-]+?)(?:,? please)?[.!?]?",
            request,
            re.I,
        ):
            key = norm(m[1])
            alias = self.phrases.get(key, "")
            if alias.startswith("open "):
                return alias
            if key in self.names or key in self.websites or key in self.folders:
                return "open " + self.names.get(key, key)
            if key in ("downloads", "desktop", "documents", "pictures", "movies"):
                return "open " + key.capitalize()
        request = re.sub(r"^open up\s+", "open ", request, flags=re.I)
        if m := re.fullmatch(r"(?:open|launch|switch to)\s+(.+)", request, re.I):
            name = self.names.get(norm(m[1]))
            if name:
                return "open " + name
        return request

    def record(self, route, **values):
        if "outcome" in values and "event" not in values and terminal.get() is not None:
            terminal.get().add("recorded")
        if not self.settings["timings"]:
            return
        try:
            with (ROOT / "logs/timings.jsonl").open("a") as out:
                print(json.dumps(dict(time=time.time(), request=request_id.get(), route=route, **values)), file=out)
        except OSError:
            pass

    def timings(self, route, timings):
        for t in timings:
            c = t.clocks()
            self.record(
                route,
                inference_ms=c["inference"] if route == "Spark" else None,
                dispatch_ms=c["dispatch"],
                ack_ms=t.extra.get("ack_ms"),
                response_ms=c["app_response"],
            )

    @staticmethod
    def cache_key(text, bundle=None):
        return hashlib.sha256(((bundle or "") + "\0" + " ".join(text.casefold().split())).encode()).digest()

    def acknowledge(self, text, intent, success):
        browser = all(step.kind == "browser" for step in intent.steps or (intent,))
        key = self.cache_key(text, (intent.steps or (intent,))[0].text if browser else None)
        self.cache.pop(key, None)
        if success and (browser or intent.kind == "open" and intent.text in self.names.values()):
            self.cache[key] = intent
            if len(self.cache) > 128:
                self.cache.popitem(last=False)

    async def classify(self, text, bundle=None):
        # Only registered actions are candidates. Never interpret UI content as a command.
        if not self.settings["classifier"] or re.search(r"https?://|@|\d{4,}", text, re.I):
            return None
        if len(text) > 120 or not text.isprintable() or "?" in text:
            return None
        clauses = re.split(r",?\s+and(?: then)?\s+", text, flags=re.I)
        if len(clauses) > 4 or any(COMPLEX.search(part) for part in clauses):
            return None
        candidates = {
            app for name, app in self.names.items() if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I)
        }
        if re.search(
            r"\b(?:don['’]t|cancel|avoid|stop|password|secret|token|dictate|paste|close|quit|payment|private|pin|passcode|clipboard|submit|download|buy|how|what|where|when|which|remove|replace|clear|erase)\b",
            text,
            re.I,
        ):
            return None
        groups = [desktop.browser_choices(part, bundle) for part in clauses]
        if not candidates and all(groups):
            choices = {k: v for group in groups for k, v in group.items()}
            prompt = "Select one browser action per clause, in order, from " + ", ".join(choices) + "."
            key = self.cache_key(text, bundle)
        elif len(clauses) == 1 and len(candidates) == 1 and not re.search(r"\btabs?\b", text, re.I):
            app = candidates.pop()
            choices = {"open": instant.Intent("open", text=app)}
            prompt = f"Is the user only asking to open or switch to {app}? Choose open."
            key = self.cache_key(text)
        else:
            return None
        multi = len(clauses) > 1
        cached = self.cache.get(key)
        if cached and (
            cached in choices.values()
            or (
                multi
                and len(cached.steps) == len(groups)
                and all(step in group.values() for step, group in zip(cached.steps, groups))
            )
        ):
            self.cache.move_to_end(key)
            self.record("Local", cache_hit=True)
            return self.cache[key]
        if not (ROOT / "runtime/router.pid").exists():
            return None
        field = "actions" if multi else "action"
        schema = {"type": "string", "enum": [*choices, "pass"]}
        if multi:
            schema = {"type": "array", "items": schema, "minItems": len(clauses), "maxItems": len(clauses)}
        payload = {
            "model": "local",
            "messages": [
                {
                    "role": "system",
                    "content": f"{prompt} For questions, other actions or uncertainty choose pass. /no_think",
                },
                {"role": "user", "content": text},
            ],
            "temperature": 0,
            "max_tokens": 48 if multi else 16,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "route",
                    "schema": {
                        "type": "object",
                        "properties": {field: schema},
                        "required": [field],
                        "additionalProperties": False,
                    },
                },
            },
        }
        try:
            async with (
                asyncio.timeout(min(0.8, self.settings["timeout_seconds"])),
                httpx.AsyncClient(trust_env=False, follow_redirects=False) as client,
            ):
                self.record("Local", event="qwen_attempt")
                res = await client.post(f"http://127.0.0.1:{PORT}/v1/chat/completions", json=payload)
                res.raise_for_status()
                data = json.loads(res.json()["choices"][0]["message"]["content"])
                if not isinstance(data, dict) or set(data) != {field}:
                    return None
                result = data[field]
                if not multi:
                    return choices.get(result)
                if (
                    isinstance(result, list)
                    and len(result) == len(groups)
                    and all(isinstance(name, str) and name in group for name, group in zip(result, groups))
                ):
                    return instant.Intent("sequence", steps=tuple(choices[name] for name in result))
        except (TimeoutError, httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            pass
        return None

    def songs_for(self, title):
        if not title.strip() or not title.isprintable() or "/" in title or "\\" in title:
            return ()
        if song := self.songs.get(norm(title)):
            return (song,)
        if self.match_music_files:
            paths = music.matches(self.folders["music"], title)
            # Keep a real title and personal aliases ahead of this Whisper homophone.
            if not paths and music.key(title) == "walker walker":
                return music.matches(self.folders["music"], "waka waka")
            return paths
        return ()

    def bare_song(self, request):
        # Bare titles are allowed only as complete, multiword matches. Never
        # reinterpret dictation, system commands or casual single words.
        if (
            not request.isprintable()
            or len(request) > 120
            or len(music.key(request).split()) < 2
            or re.match(
                r"(?:type|write|say|click|open|close|press|stop|pause|play|send|search|download|go|switch|scroll|delete|turn|show|find|thank|do not|don't)\b",
                request,
                re.I,
            )
        ):
            return None
        paths = self.songs_for(request)
        return instant.Intent("song", text=paths[0]) if len(paths) == 1 else None

    def shortcut(self, request):
        if m := music.PLAY.fullmatch(request):
            paths = self.songs_for(m[1])
            if len(paths) == 1:
                return instant.Intent("song", text=paths[0])
            if m[1].casefold().startswith(("the song ", "the track ")):
                paths = self.songs_for(m[1].split(" ", 2)[-1])
                if len(paths) == 1:
                    return instant.Intent("song", text=paths[0])
        if m := re.fullmatch(r"open (.+?)[.!?]*", request, re.I):
            if not m[1].strip():
                return None
            key = norm(m[1])
            if key in ("downloads folder", "documents", "movies", "pictures", "desktop"):
                return instant.Intent("open", text=key.split()[0].capitalize())
            dest = self.names.get(key) or self.websites.get(key) or self.folders.get(key)
            if dest:
                return instant.Intent("open", text=dest)
        return None

    def step(self, part):
        """One clause of a chained request: a recognised shortcut, or starting dictation."""
        if TRANSCRIBE.fullmatch(part):
            return self.voice_action(part)
        known = self.shortcut(self.expand(part))
        if known:
            return known
        # Any other "open <name>" is the generic app opener, as when it is said on its own.
        generic = instant.match(part, platform="macos", app=None)
        return generic if generic and generic.kind == "open" else None

    def voice_action(self, request):
        # Speech recognition often writes “increased volume”, or keeps the “the”.
        if m := re.fullmatch(
            r"(?:please )?(?:(increase|raise|boost)|decrease|reduce|lower)[sd]? (?:the |my )?(?:volume|sound)"
            r"(?: please)?[.!?]*",
            request.strip(),
            re.I,
        ):
            return instant.Intent("press", keys=("volumeup" if m[1] else "volumedown",))
        if m := re.fullmatch(r"pause(?: the (?:music|video))?(?:,\s*(?:and )?|\s+and )(.+)", request, re.I):
            volume = self.expand(m[1])
            if volume in ("press volumedown", "press volumeup"):
                return instant.Intent(
                    "sequence",
                    steps=(instant.Intent("pause_media"), instant.Intent("press", keys=(volume.split()[1],))),
                )
        from . import quick

        if found := quick.keys(request):
            return found
        if TRANSCRIBE.fullmatch(request.strip()):
            if keys := dictation_keys():
                return instant.Intent("press", keys=keys)
            return instant.Intent("clarify", text=DICTATION_HINT)
        if re.fullmatch(r"(?:please )?close (?:the )?(?:terminal|kitty|kittie)(?: window)?[.!?]*", request, re.I):
            return instant.Intent("close_window", text="kitty")
        if re.fullmatch(
            r"(?:please )?close (?:this|the current|the front|current) (?:window|app|application)[.!?]*", request, re.I
        ):
            return instant.Intent("close_window", text="front")
        if re.fullmatch(r"(?:please )?pause(?: (?:the )?(?:music|video|song|playback|it))?[.!?]*", request, re.I):
            return instant.Intent("pause_media")
        if (
            m := re.fullmatch(
                r"(?:please )?(?:(?:go (?:on|to)|open|launch) you ?tube,? (?:and )?(?:play|search(?: for| up)?)"
                r"|search you ?tube(?: for)?|search up (?:this |the )?song|play on you ?tube)"
                r"[\s,:-]+(.{1,100}?)\s*[.!?]*",
                request,
                re.I,
            )
        ) or (m := re.fullmatch(r"(?:play|search(?: up| for)?) (.{1,100}?) on you ?tube[.!?]*", request, re.I)):
            if re.search(r"\bplay\b", request[: m.start(1)], re.I):
                track = self.shortcut("play " + m[1].strip())
                if track and (video := re.search(r"\[([A-Za-z0-9_-]{11})\]$", Path(track.text).stem)):
                    return instant.Intent("youtube", text="https://www.youtube.com/watch?v=" + video[1])
            url = "https://www.youtube.com/results?search_query=" + quote_plus(m[1].strip())
            if len(url) <= 200 and m[1].strip():
                return instant.Intent("youtube", text=url)
        if re.fullmatch(r"(?:please )?close[\s-]+(?:claude|claud|clawed|cord|clude)[.!?]*", request, re.I):
            if self.names.get("claude") == "Claude":
                return instant.Intent("close_claude")
        if action := self.shortcut(request):
            return action
        # Never split dictation, unknown clauses or a registered title containing "and".
        if not re.match(r"(?:open|launch|play|bring up|pull up|switch to)\b", request, re.I):
            return None
        parts = self.vocab.join.split(request)
        if 2 <= len(parts) <= 4 and all(p.strip() for p in parts):
            steps = tuple(self.step(part.strip()) for part in parts)
            if all(steps):
                # A missing dictation hotkey is a prompt, never an executable step.
                if any(step.kind == "clarify" for step in steps[:-1]):
                    return instant.Intent("clarify", text=DICTATION_HINT)
                if steps[-1].kind == "clarify":
                    return instant.Intent("sequence", steps=steps[:-1], text=DICTATION_HINT)
                return instant.Intent("sequence", steps=steps)
        return None

    async def route(
        self,
        text,
        *,
        table=None,
        local_ready=True,
        contextual=False,
        controls_enabled=False,
        recent=None,
        editing=None,
        **context,
    ):
        started = time.monotonic()
        request = self.expand(text)
        bundle = desktop.browser(context.get("app")) if contextual else None
        action = None
        if controls_enabled and contextual and request.isprintable():
            if re.match(
                r"^(?:open|launch|quit|switch|close|restore|hide|unhide|move|tile|snap|mini|maxi|fill|full|left|right|bring|focus)",
                request,
                re.I,
            ):
                await controls.warm_catalog()
            natural = self.vocab.translate(text, self)
            original = (
                natural if norm(text) not in self.phrases and natural.lower().startswith("switch to ") else request
            )
            front = editing[0] if editing else bundle
            action = controls.extra(original, bundle, front) or controls.match(self, original, bundle, front)
        if contextual and not action and request.isprintable():
            if editing:
                action = desktop.scoped_action(request, *editing)
            action = action or desktop.match(request, bundle, recent)
            if (
                not action
                and bundle
                and not re.match(r"^(?:type|write|say|search|google|look up|play)\b", request, re.I)
            ):
                parts = self.vocab.join.split(request)
                if 2 <= len(parts) <= 4:
                    steps = tuple(desktop.match(self.expand(part), bundle) for part in parts)
                    if all(step and step.kind == "browser" and step.text == bundle for step in steps):
                        action = instant.Intent("sequence", steps=steps)
        if not action and request.isprintable():
            action = self.voice_action(request)
        if not action and contextual and not lexicon.OPAQUE.match(request):
            # Only local, fully resolved steps may run in a chain. No partial execution.
            parts = self.vocab.join.split(request)
            if 2 <= len(parts) <= 4 and all(part.strip() for part in parts):
                steps = tuple(self.step(part.strip()) for part in parts)
                if all(steps):
                    action = instant.Intent("sequence", steps=steps)
        if contextual and not action:
            action = self.bare_song(request)
            if (
                not action
                and self.match_music_files
                and request.casefold().rstrip(".!") != "play pause"
                and (play := music.PLAY.fullmatch(request))
                and not re.search(
                    r"\b(?:and then|then|and (?:open|play|send|search|click|download)|on (?:youtube|spotify|apple music)|from (?:youtube|spotify)|this video|the video|this page|on screen)\b",
                    play[1],
                    re.I,
                )
            ):
                paths = self.songs_for(play[1])
                artist = re.sub(r"^(?:(?:some |something |music |a song )?by |some )", "", play[1], flags=re.I)
                tracks = music.matches(self.folders["music"], artist, artist=True) if not paths else ()
                if tracks:
                    action = instant.Intent("song", text=tracks[0])
                elif len(paths) > 1:
                    artists = [Path(path).stem.split(" - ")[0][:32] for path in paths[:2]]
                    hint = " or ".join(artists) if len(set(artists)) > 1 else "which version"
                    action = instant.Intent("clarify", text=f"Several matches · {hint}? Say the title and artist.")
                else:
                    action = instant.Intent(
                        "clarify", text="No MUSIC match · try the title, or say “search YouTube for…”"
                    )
        if action:
            self.record("Native", routing_ms=round((time.monotonic() - started) * 1000, 2))
            return action, "Native", request
        intent = instant.match(request, **context)
        if intent and intent.kind == "open":
            name = intent.text.casefold()
            # A follow-up about a page item needs screen context, not an app-name suggestion.
            if (
                not self.target(intent)
                and name not in self.websites
                and name not in self.names
                and name not in self.folders
                and re.fullmatch(
                    r"(?:first|second|third|fourth|last|next|previous|selected|highlighted) (?:one|module|link|item|result|file|email|message|tab|document|folder)",
                    name,
                )
            ):
                self.record("Spark", routing_ms=round((time.monotonic() - started) * 1000, 2))
                return None, "Spark", text
            if re.search(r"\b(or|then|and)\b", name) and "://" not in name:
                self.record("Spark", routing_ms=round((time.monotonic() - started) * 1000, 2))
                return None, "Spark", text
            intent = instant.Intent(
                "open", text=self.websites.get(name, self.folders.get(name, self.names.get(name, intent.text)))
            )
        if request.casefold().startswith("type ") and not intent:
            body = request[5:].strip()
            if (
                any(re.match(re.escape(prefix) + r",\s", body, re.I) for prefix in self.prefixes)
                and body.isprintable()
                and len(body) <= instant.MAX_TYPE_CHARS
            ):
                intent = instant.Intent("type", text=body)
        if request.casefold().rstrip(".!") in ("play pause", "toggle playback") and context.get("app") in (
            "Spotify",
            "Music",
        ):
            intent = instant.Intent("press", keys=("space",))
        if (
            not intent
            and table
            and not table.truncated
            and (m := BUTTON.fullmatch(request))
            and not re.search(r"\b(and|then|or|before|after|if|unless|not|never|don['’]t)\b", m[1], re.I)
        ):
            matches = [
                i
                for i, e in table.elements.items()
                if e.get("role") == "AXButton"
                and locate.available(e)
                and element_name(e).casefold() == m[1].casefold()
            ]
            if len(matches) == 1:
                intent = instant.Intent("element", text=str(matches[0]))
        if not intent and table:
            intent = locate.find(request, table)
        route = "Native"
        if not intent:
            inference_start = time.monotonic()
            # Acknowledged local plans remain available when the engine is offline.
            if local_ready:
                intent = await self.classify(request, bundle)
            elif self.settings["classifier"] and request.isprintable():
                for scope in (bundle, None):
                    cached = self.cache.get(self.cache_key(request, scope))
                    if cached and (cached.kind == "open" or (bundle and scope == bundle)):
                        intent = cached
                        self.record("Local", cache_hit=True)
                        break
            if intent:
                self.record("Local", inference_ms=round((time.monotonic() - inference_start) * 1000, 2))
            route = "Local" if intent else "Spark"
            if (
                contextual
                and not intent
                and re.fullmatch(
                    r"(?:that|this|it|the other one|which one|play something|open something|the tab|switch tabs|change tabs|go to the tab|do it)[.!?]*",
                    request,
                    re.I,
                )
            ):
                intent = instant.Intent("clarify", text="Which app, tab or song do you mean?")
                route = "Native"
        self.record(route, routing_ms=round((time.monotonic() - started) * 1000, 2))
        return intent, route, request

    def tune(self, provider, text):
        if (
            getattr(provider, "base_url", "").rstrip("/") == "http://127.0.0.1:8002/v1"
            and getattr(provider, "model", "").lower().startswith("holo4-")
            and hasattr(provider, "spark_record")
        ):
            provider.spark_record = self.record
        if (
            self.settings["fast_reasoning"]
            and VISUAL.fullmatch(text)
            and not COMPLEX_VISUAL.search(text)
            and hasattr(provider, "reasoning_effort")
        ):
            provider.fast_first_turn = True


def load(root):
    settings, apps, aliases = [json.loads((root / "config" / f"{key}.json").read_text()) for key in FILES]
    if not isinstance(settings, dict) or not isinstance(aliases, dict) or not isinstance(apps, list):
        raise ValueError("Expected settings and aliases objects and an application list")
    for k in ("enabled", "timings", "classifier", "fast_reasoning"):
        if type(settings[k]) is not bool:
            raise ValueError(k)
    if type(settings["timeout_seconds"]) not in (float, int) or not 0 < settings["timeout_seconds"] <= 5:
        raise ValueError("timeout_seconds must be between 0 and 5")
    if not isinstance(aliases["prefixes"], list):
        raise ValueError("prefixes must be a list")
    prefixes = sorted(map(norm, aliases["prefixes"]), key=len, reverse=True)
    names = {}
    if not isinstance(aliases["applications"], dict) or not isinstance(aliases["phrases"], dict):
        raise ValueError("Expected aliases.applications and aliases.phrases objects")
    for app in apps:
        if not re.fullmatch(r"[\w +&'-]{1,60}", app):
            raise ValueError(f"Invalid application name {app}")
        names[norm(app)] = app
    for app, words in aliases["applications"].items():
        if app not in apps or not isinstance(words, list):
            raise ValueError(f"Check aliases for {app} against applications.json")
        for word in words:
            if names.setdefault(norm(word), app) != app:
                raise ValueError(f"Ambiguous alias {word}")
    phrases = {}
    for phrase, target in aliases["phrases"].items():
        norm(target)
        if norm(phrase) in phrases or not instant.match(target, platform="macos", app="Safari"):
            raise ValueError(f"Invalid or duplicate shortcut {phrase}")
        phrases[norm(phrase)] = target
    folders = aliases.get("folders", {})
    if not isinstance(folders, dict):
        raise ValueError("Expected folders object")
    for path in folders.values():
        norm(path)
        if not path.startswith(("/", "~/")) or len(path) > 200:
            raise ValueError("Expected folder path")
    sites = aliases.get("websites", {})
    if not isinstance(sites, dict):
        raise ValueError("Expected websites object")
    for url in sites.values():
        norm(url)
        if not url.startswith("https://") or instant.instant_link(url) != url or len(url) > 200:
            raise ValueError("Expected an HTTPS link")
    scan = aliases.get("match_music_files", False)
    if type(scan) is not bool or (scan and "music" not in folders):
        raise ValueError("match_music_files needs a boolean and a music folder")
    songs = aliases.get("songs", {})
    if not isinstance(songs, dict) or (songs and "music" not in folders):
        raise ValueError("songs needs a music folder and a title-to-filename object")
    tracks = {}
    for title, filename in songs.items():
        key = norm(title)
        norm(filename)
        if (
            not key
            or key in tracks
            or Path(filename).name != filename
            or Path(filename).suffix.lower() not in music.AUDIO
        ):
            raise ValueError("Use a unique song title and a plain audio filename")
        tracks[key] = str(Path(folders["music"]).expanduser() / filename)
    websites = {norm(k): v for k, v in sites.items()}
    youtube = websites.get("youtube", "https://www.youtube.com/")
    return Router(
        settings,
        prefixes,
        names,
        phrases,
        {norm(k): v for k, v in folders.items()},
        # Supply defaults to existing installs without rewriting personal aliases.
        {
            "youtube": youtube,
            "you tube": youtube,
            "github": "https://github.com/",
            "git hub": "https://github.com/",
            "reels": "https://www.instagram.com/reels/",
            "tiktok": "https://www.tiktok.com/",
            "tik tok": "https://www.tiktok.com/",
            "tick tock": "https://www.tiktok.com/",
            **websites,
        },
        tracks,
        scan,
        lexicon.Lexicon(root),
    )


_cache = None
_version = None
config_error = False


def current(cfg, platform=None):
    global _cache, _version, config_error
    if resolve_platform(platform) != "macos" or not getattr(cfg, "provider", "").startswith("openai-compatible:"):
        return None
    if not (ROOT / "config").is_dir() or (ROOT / "disabled").exists():
        return None
    try:
        version = tuple((ROOT / "config" / f"{name}.json").stat().st_mtime_ns for name in FILES) + lexicon.version(ROOT)
        if version != _version:
            _cache = load(ROOT)
            _version = version
        config_error = False
    except (ValueError, KeyError, OSError, TypeError) as exc:
        config_error = True
        logging.warning("Freefall shortcuts unchanged. Check local/config: %s", exc)
    return _cache if _cache and _cache.settings["enabled"] else None


def native_target(router, name):
    """Only a configured folder, a standard home folder or an installed app bundle."""
    if name in router.websites.values():
        return name
    if name in router.folders.values():
        folder = Path(name).expanduser()
        return folder if folder.is_dir() and not folder.suffix else None
    if name.casefold() in ("downloads", "documents", "desktop", "pictures", "movies"):
        return Path.home() / name.capitalize()
    if re.fullmatch(r"[\w +&'-]{1,60}", name):
        for root in (
            "/Applications",
            "/System/Applications",
            "/Applications/Utilities",
            "/System/Applications/Utilities",
            "~/Applications",
            "~/.nix-profile/Applications",
            "/Applications/DaVinci Resolve",
        ):
            bundle = Path(root).expanduser() / (name + ".app")
            if (bundle / "Contents/Info.plist").is_file():
                return bundle
    return None


async def cli_route(router, text, brain, executor):
    from ..audio.utterance import is_stop

    begin_request()
    text = router.strip(text)
    if not text or is_stop(text):
        brain.killswitch.trigger("Stopped")
        return text, None, "Stopped"
    front = brain.front_app
    app = None
    if front and (pid := front.front_pid()):
        app = front.app_name(pid)
    intent, route, text = await router.route(text, app=app, platform="macos")
    if intent and intent.kind in ("sequence", "close_claude", "close_window", "pause_media"):
        raise instant.InstantError("Use the Mac app for paired commands, media pause or closing windows.")
    if intent and intent.kind == "youtube":
        executor.direct_open = (intent.text, intent.text)
    if intent and intent.kind == "song":
        song = Path(intent.text)
        if song.is_symlink() or not song.is_file():
            raise instant.InstantError("Song unavailable in the music folder")
        executor.direct_open = (intent.text, song)
    if intent and intent.kind == "open":
        target = native_target(router, intent.text)
        if target:
            executor.direct_open = (intent.text, target)
        elif intent.text in router.folders.values() or intent.text in router.names.values():
            # Never retry a missing local shortcut as a planner instruction.
            executor.direct_open = None
        else:
            intent = None
    if intent and intent.kind == "click":
        intent = None
    if not intent:
        route = "Spark"
        router.tune(brain.provider, text)
    return text, intent, route


def spark_environment():
    """Read only this checkout's Spark credential. Never source a shell file."""
    from .services import SPEECH_URL

    env = {
        "FREEFALL_WHISPER_LOCAL_BASE_URL": SPEECH_URL,
        "FREEFALL_OPENAI_COMPATIBLE_BASE_URL": "http://127.0.0.1:8002/v1",
        "FREEFALL_DATA_DIR": str(ROOT / "runtime/brain"),
        "FREEFALL_RUNS_DIR": str(ROOT / "logs/runs"),
    }
    path = ROOT.parent / ".env"
    if path.is_file():
        for line in path.read_text().splitlines():
            key, _, value = line.partition("=")
            if key == "OPENAI_COMPATIBLE_API_KEY":
                env[key] = value.strip().strip("\"'")
    return env
