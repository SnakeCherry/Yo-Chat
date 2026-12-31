"""Local keyword spotter and finite, voice-activated command window."""

import asyncio
import math
import logging
from ..audio.early import EarlyTranscriber, early_enabled
from ..audio.stt import make_stt
from collections import deque
import re
import sys
import time

from . import ROOT, current, ocr
from .services import SPEECH_URL
from ..audio.vad import EnergyVAD
from ..audio.utterance import clean_transcript, is_stop

WINDOW = 15
COMMAND = re.compile(
    r"(?:(?:can|could|would) you )?(?:please )?(?:open|launch|switch to|bring up|pull up|fire up|take me to|start up|pop open|go|show|click|press|type|transcribe|dictate|scroll|find|search|close|play|put on|listen to|download|save|pause|resume|thank you|thanks|toggle|turn|volume|mute|reload|refresh|undo|redo|hide|unhide|exit|leave|bring|fill|quit|minimi[sz]e|maximi[sz]e|snap|tile|full ?screen|skip|next|previous|page|clear|forget|highlight|same again|another|one more|do that again|reopen|restore|look up|google|new tab|next tab|previous tab|wait for|wait until|when I say|help|explain|work out|look at|select|copy|paste|zoom|move|research|repeat|again)\b",
    re.I,
)


def caption_text(text):
    if re.search(r"\b(type|dictate|password|passcode|token|secret|pin|key)\b|\d{4}|https?://", text, re.I):
        return "Voice command"
    return text[:100]


REPLIES = {
    **dict.fromkeys(("yes", "yeah", "yep", "sure", "go ahead"), "yes"),
    **dict.fromkeys(("no", "nah", "nope", "cancel"), "no"),
}


def reply_words(text):
    return " ".join((text or "").casefold().split()).strip(" .!?,")


def interpret(router, text, first, *, replying=False):
    """A wake hit alone never authorizes a planner task."""
    clean = router.strip(text)
    vocab = getattr(router, "vocab", None)
    spoken = reply_words(clean)
    if replying and spoken in (vocab.answers if vocab else REPLIES):
        return "ignore" if first and clean == text else "command"
    key = clean.casefold().strip(" .!?,")
    if re.fullmatch(r"(?:turn off|disable|stop) hands[ -]?free(?: mode)?", key):
        return "disable"
    if key in ("that's enough", "that’s enough", "that is enough", "go to sleep", "stop listening"):
        return "sleep"
    if vocab and key in vocab.exact:
        if vocab.exact[key] == "stop":
            return "stop"
        if vocab.exact[key] == "go to sleep":
            return "sleep"
    if vocab and not first and (key in vocab.exact or vocab.prefix.match(clean) or vocab.claude.fullmatch(clean)
                                or (vocab.lead.match(clean) and COMMAND.match(vocab.translate(clean, router)))
                                or re.match(r"^(?:volume|rewind|fast forward|download|escape|centre|center|actually)\b", key)):
        return "command"
    if is_stop(clean):
        return "stop"
    if not key and clean != text:
        return "awake"
    if first and clean == text:
        # The keyword detector already heard the wake phrase. If Whisper dropped or garbled
        # it and left only a short non-command, listen for the real command instead of
        # reporting a miss. Commands and longer speech without the prefix are still ignored.
        command = key in ("yes", "no") or key in router.phrases or COMMAND.match(clean) or router.bare_song(clean)
        return "ignore" if command or len(key.split()) > 3 else "awake"
    if key in ("yes", "no") or key in router.phrases or COMMAND.match(clean) or (clean != text and key) or router.bare_song(clean):
        return "command"
    return "ignore"


class SpeechDetector:
    """Feed Silero the configured step plus any context required by the model."""

    def __init__(self, np, sherpa):
        from .manage import SILERO, SILERO_HASH, verify

        if not SILERO.is_file():
            raise FileNotFoundError(SILERO)
        try:
            verify(SILERO, SILERO_HASH)
        except SystemExit as exc:
            raise ValueError("Silero checksum mismatch") from exc
        config = sherpa.VadModelConfig()
        config.silero_vad.model = str(SILERO)
        config.silero_vad.threshold = 0.38
        config.silero_vad.min_speech_duration = 0.032
        config.silero_vad.min_silence_duration = 0.032
        self.step = config.silero_vad.window_size
        self.model = sherpa.VadModel.create(config)
        # The bundled model expects 64 previous samples plus 512 new ones.
        # Sherpa exits the process if is_speech receives the wrong length.
        self.frame = self.model.window_size()
        if not 0 < self.step <= self.frame:
            raise ValueError("Invalid Silero frame size")
        self.np = np
        self.reset()

    def reset(self):
        self.model.reset()
        self.pending = self.np.zeros(self.frame - self.step, dtype=self.np.float32)

    def voiced(self, pcm):
        # 960 samples become 640 with a short low-pass filter before decimation.
        np = self.np
        x = np.frombuffer(pcm, dtype="<i2").astype(np.float32).reshape(-1, 3)
        y = np.empty(640, dtype=np.float32)
        y[::2] = (2 * x[:, 0] + x[:, 1]) / 98304
        y[1::2] = (x[:, 1] + 2 * x[:, 2]) / 98304
        self.pending = np.concatenate((self.pending, y))
        speech = False
        while len(self.pending) >= self.frame:
            speech = self.model.is_speech(self.pending[:self.frame]) or speech
            self.pending = self.pending[self.step:]
        return speech


class ReplyListener:
    """One bounded, local-only reply. Never send ambient audio to command routing."""

    def __init__(self, session):
        self.s = session
        self.key = self.vad = self.task = self.speech = None
        self.deadline = 0.0

    def close(self):
        self.key = self.vad = None
        if self.task and not self.task.done() and self.task is not asyncio.current_task():
            self.task.cancel()
        self.task = None

    def shown(self, key):
        self.close()
        self.key = key
        self.deadline = time.monotonic() + 10

    def active(self, key):
        return (key and self.key == key and time.monotonic() < self.deadline
                and self.s.pending_prompt() == key and self.s.handsfree.reply_allowed())

    def feed(self, payload):
        if len(payload) != 32 + 1920 or not self.active(self.key) or payload[:32] != self.key.encode():
            return
        if self.task and not self.task.done():
            return
        if self.vad is None:
            self.s.handsfree.discard_partial()
            if self.speech is None:
                self.speech = load_speech_detector()
            if self.speech:
                self.speech.reset()
            self.vad = EnergyVAD(rate=24000, hangover_ms=380, start_ms=60 if self.speech else 90,
                                 max_utterance_s=4)
        pcm = payload[32:]
        voiced = self.speech.voiced(pcm) if self.speech else None
        for event in self.vad.feed(pcm, emit_speech=False, speech=voiced):
            if event.kind == "end" and len(event.pcm) < 4 * 48000:
                self.task = asyncio.create_task(self.transcribe(self.key, event.pcm))

    async def transcribe(self, key, pcm):
        try:
            if not self.active(key):
                return
            async with asyncio.timeout(self.deadline - time.monotonic()):
                text = await make_stt(self.s.cfg.stt, self.s.cfg).transcribe(pcm, 24000)
            if not self.active(key) or self.s.voice_prompt() != key:
                return
            words = reply_words(text)
            router = current(self.s.cfg, self.s.platform)
            if not router:
                return
            words = reply_words(router.strip(words))
            if words in ("confirm yes", "confirm, yes", "confirm no", "confirm, no"):
                words = words.split()[-1]
            if answer := router.vocab.answers.get(words):
                await self.s.answer_prompt(key, answer, automatic=True)
            elif (self.s.choices.pending and self.s.choices.pending[:2] == (key, "MP3")
                  and (fmt := re.fullmatch(r"(?:actually[, ]+)?as (?:a )?(video|mp4|audio|mp3|song)", words))):
                await self.s.start("as " + fmt[1], user=True)
            elif is_stop(words) or router.vocab.exact.get(words) == "stop":
                await self.s.stop()
            elif words:
                await self.s.assistant_notice("Please say just yes or no")
        except TimeoutError:
            return
        except Exception as exc:
            logging.warning("Local confirmation unavailable: %s", type(exc).__name__)
            if self.active(key):
                await self.s.assistant_notice("Use the buttons to answer")


def load_speech_detector():
    try:
        path = str(ROOT / "modules/wake")
        if path not in sys.path:
            sys.path.append(path)
        import numpy
        import sherpa_onnx

        return SpeechDetector(numpy, sherpa_onnx)
    except Exception as exc:
        logging.warning("Silero unavailable, using energy detection: %s", exc)
        return None


BOOST_TARGET, BOOST_MAX = 0.4, 20.0


class Detector:
    def __init__(self, phrase="Yo Chat"):
        path = str(ROOT / "modules/wake")
        if path not in sys.path:
            sys.path.append(path)
        import numpy
        import sherpa_onnx

        self.np = numpy
        self.speech = load_speech_detector()
        self.keyword = "HEY_CHAT" if phrase == "Hey Chat" else "YO_CHAT"
        d = ROOT / "models/wake"
        self.model = sherpa_onnx.KeywordSpotter(
            tokens=str(d / "tokens.txt"),
            keywords_file=str(
                ROOT / "config/wake.txt"
                if phrase == "Yo Chat"
                else ROOT.parent / "scripts/assistant-defaults/hey-chat.txt"
            ),
            keywords_score=2.0,
            keywords_threshold=0.2,
            num_threads=1,
            **{part: str(next(d.glob(part + "*.int8.onnx"))) for part in ("encoder", "decoder", "joiner")},
        )

    def reset(self):
        self.stream = self.model.create_stream()
        self.boosted, self.peak = self.model.create_stream(), 0.0
        # Supply leading context even if speech begins in the very first chunk.
        self.hit(bytes(24000))

    def hit(self, pcm):
        """Listen twice: to the audio as it is, and turned up. The spotter misses quiet speech almost entirely,
        while turning everything up loses a few normal-volume hits, so either one waking counts."""
        np = self.np
        raw = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        self.peak = max(float(np.abs(raw).max(initial=0.0)), self.peak * 0.98)
        gain = min(BOOST_MAX, max(1.0, BOOST_TARGET / (self.peak + 1e-9)))
        loud = np.clip(raw * gain, -1, 1).astype(np.float32)
        k = self.model
        for stream, audio in ((self.stream, raw), (self.boosted, loud)):
            stream.accept_waveform(24000, audio)
            while k.is_ready(stream):
                k.decode_stream(stream)
                if k.get_result(stream) == self.keyword:
                    return True
        return False


class Window:
    def __init__(self, detector, seconds=WINDOW):
        self.seconds = seconds
        self.detector = detector
        self.pre = deque(maxlen=50)  # 2 seconds at 40 ms per chunk
        self.reset()

    def reset(self):
        self.detector.reset()
        self.speech = getattr(self.detector, "speech", None)
        if self.speech:
            self.speech.reset()
        self.pre.clear()
        self.until = 0
        self.first = False
        self.speaking = False
        self.vad = EnergyVAD(rate=24000, start_ms=40 if self.speech else 90)

    def extend(self, now):
        self.until = now + self.seconds

    def feed(self, pcm, now):
        if self.until and now >= self.until and not self.speaking:
            self.reset()
        if not self.until:
            self.pre.append(pcm)
            if not self.detector.hit(pcm):
                return None
            self.first = True
            self.extend(now)
            chunks = list(self.pre)
            self.pre.clear()
        else:
            chunks = [pcm]
        for i, chunk in enumerate(chunks):
            voiced = self.speech.voiced(chunk) if self.speech else None
            for event in self.vad.feed(chunk, emit_speech=False, speech=voiced):
                self.speaking = event.kind == "start"
                if event.kind == "end":
                    if i < len(chunks) - 1:
                        continue  # an earlier voice in the wake pre-roll
                    first = self.first
                    if len(event.pcm) >= 20 * 48000:
                        self.reset()
                        return None
                    return event.pcm, first
        return None


class HandsFree:
    def __init__(self, session):
        self.s = session
        self.window = None
        self.timer = None
        self.token = None
        self.processing = None
        self.early = None
        self.backlog = deque(maxlen=25)
        self.preview_sent = False

    def allowed(self):
        return self.s.live is None and self.reply_allowed()

    def reply_allowed(self):
        # The local live client lends its existing mic to a visible prompt.
        # Remote live providers must never supply approval audio.
        s = self.s
        local_live = getattr(getattr(s.live, "backend", None), "name", None) == "local-voice"
        return (
            s.owner
            and s.health
            and s.health.ready("speech")
            and (s.live is None or local_live)
            and s.cfg.stt == "whisper-local"
            and s.cfg.base_url_unchecked("whisper-local") == SPEECH_URL
            and not s.guard_tripped()
            and s.frames_held is None
        )

    async def enable(self, token, seconds="15", phrase="Yo Chat"):
        if seconds not in ("5", "15", "30") or phrase not in ("Yo Chat", "Hey Chat"):
            raise ValueError("Invalid wake settings")
        if self.token or not isinstance(token, str) or not 1 <= len(token) <= 64:
            raise ValueError
        if not self.allowed() or not current(self.s.cfg, self.s.platform):
            await self.s.emit("assistant.state", token=token, state="off", error="Mac speech unavailable")
            return
        self.token = token
        try:
            detector = await asyncio.to_thread(Detector, phrase)
            if self.token != token:
                return
            self.window = Window(detector, int(seconds))
            self.s.drop_audio()
            await self.report()
        except Exception:
            await self.disable("Check local wake model")

    async def disable(self, error=""):
        if not self.token:
            return
        token, self.token = self.token, None
        self.window = None
        self.backlog.clear()
        self.preview_sent = False
        if self.early:
            self.early.cancel()
            self.early = None
        if self.timer:
            self.timer.cancel()
        if self.processing and self.processing is not asyncio.current_task() and not self.processing.done():
            self.processing.cancel()
        await self.s.emit("assistant.state", token=token, state="off", error=error)

    async def report(self):
        if not self.window:
            return
        if self.timer:
            self.timer.cancel()
        remaining = self.window.until - time.monotonic()
        if self.window.until and remaining <= 0 and not self.window.speaking:
            self.window.reset()
        if self.window.until:
            self.timer = asyncio.get_running_loop().call_later(
                max(0.25, min(1, remaining)), lambda: asyncio.create_task(self.report())
            )
        await self.s.emit(
            "assistant.state",
            token=self.token,
            state="active" if self.window.until else "waiting",
            seconds=str(max(0, math.ceil(remaining))),
            speaking="yes" if self.window.speaking else "no",
        )

    def discard_partial(self):
        # The Mac is lending its wake stream to a prompt. Don't splice speech
        # from opposite sides of that gap into a new command.
        self.backlog.clear()
        self.preview_sent = False
        if self.early:
            self.early.cancel()
            self.early = None
        if self.window:
            until, first = self.window.until, self.window.first
            self.window.reset()
            self.window.until, self.window.first = until, first
            asyncio.create_task(self.report())

    def feed(self, pcm):
        if not self.window:
            return
        if len(pcm) != 1920 or not self.allowed():
            asyncio.create_task(self.disable("Hands-free paused"))
            return
        if self.s.transcription and not self.s.transcription.done():
            if self.s.transcription is self.processing:
                self.backlog.append((pcm, time.monotonic()))
            return
        while self.backlog:
            chunk, now = self.backlog.popleft()
            self._feed(chunk, now)
            if self.processing and not self.processing.done():
                self.backlog.append((pcm, time.monotonic()))
                return
        self._feed(pcm, time.monotonic())

    async def _preview(self, task):
        # A speculative result is display-only. Resumed speech, disabling the
        # microphone or reaching the endpoint invalidates the snapshot.
        if self.early and self.window and self.allowed() and (raw := self.early.preview(task)):
            text = clean_transcript(raw)
            router = current(self.s.cfg, self.s.platform)
            if router and interpret(router, text, self.window.first) == "command":
                self.preview_sent = True
                await self.s.emit("assistant.caption", heard=caption_text(text), preview="yes")

    def _feed(self, pcm, now):
        before = bool(self.window.until), self.window.speaking
        try:
            segment = self.window.feed(pcm, now)
            if self.window.speaking and early_enabled(self.s.cfg):
                if not self.early:
                    self.early = EarlyTranscriber(make_stt(self.s.cfg.stt, self.s.cfg), 24000, pause_ms=200)
                task = self.early.endpoint(self.window.vad.silence_ms, self.window.vad.utterance)
                if self.preview_sent and not self.window.vad.silence_ms:
                    self.preview_sent = False
                    asyncio.create_task(self.s.emit("assistant.caption", heard="", preview="yes"))
                if task:
                    task.add_done_callback(lambda done: asyncio.create_task(self._preview(done)))
            elif not segment and self.early:
                self.early.cancel()
                self.early = None
        except Exception:
            asyncio.create_task(self.disable("Wake detector unavailable"))
            return
        if before != (bool(self.window.until), self.window.speaking):
            asyncio.create_task(self.report())
        if segment:
            data, first = segment
            self.preview_sent = False
            early, self.early = self.early, None
            # Backlogged audio may predate the prompt even if transcription starts later.
            prompt = self.s.voice_prompt(now - len(data) / 48000)
            self.processing = self.s.transcription = asyncio.create_task(
                self.s.listen(data, early, handsfree=first, prompt=prompt)
            )

    async def accept(self, router, text, first, *, replying=False):
        if not self.window or not self.allowed() or not router:
            return False
        action = interpret(router, text, first, replying=replying)
        # A bare "1" answers the numbered badges; on its own it is not a command.
        picks = getattr(self.s, "picks", None)
        if action != "stop" and picks and picks.waiting and ocr.number(router.strip(text)) is not None:
            action = "command"
        if action == "stop":
            await self.s.stop()
            return False
        if action == "disable":
            await self.disable()
            await self.s.assistant_notice("Hands-free off")
            return False
        if action == "sleep":
            self.window.reset()
            await self.report()
            return False
        if action == "ignore":
            if first:
                self.window.reset()
                await self.report()
                if not self.s.turn_busy():
                    await self.s.assistant_notice("Missed that · repeat the wake phrase and command")
            return False
        self.window.first = False
        self.window.extend(time.monotonic())
        await self.report()
        if action == "awake":
            await self.s.assistant_notice(f"Listening for {self.window.seconds} seconds")
        return action == "command"

    def completed(self, job):
        window = self.window
        if (
            window
            and window.until
            and not window.first
            and not job.cancelled()
            and not job.exception()
            and job.result()
        ):
            window.extend(time.monotonic())
            asyncio.create_task(self.report())
