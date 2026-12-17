"""Isolated, synchronous voice policy. No executor, microphone or network."""
from dataclasses import dataclass
from itertools import count
import re
from threading import Lock, Event
from time import monotonic
from engine import Result, norm, EXTRA

# Reviewed forms only. Never split arbitrary names such as OpenAI or OpenOffice.
MERGED = {"openclaude": "Claude", "openblackboard": "blackboard",
          "opensafari": "Safari", "openfirefox": "Firefox"}
ASK = {"opencord": "Claude", "open cord": "Claude", "open cloud": "Claude"}
POLITE = re.compile(r"^(?:(?:can|could|would) you |would you mind |please )?(?:please )?")
VERB = re.compile(r"^(?:start up|start|show me|bring me to|take me into|pop open|fire up|"
                  r"jump to|switch over to|head to|go into|open up|launch|open|pull up|"
                  r"bring up|switch to|take me to|go to|load up|boot up|get up) (.+)$")
MODIFIER = re.compile(r"\b(on|in|at|with|from|into|using|monitor|display|screen|fullscreen|window|also|plus|instead|to|and|or|then)\b")


class Policy:
    def __init__(self, engine):
        self.engine = engine
        self.reviewed = {key: target for key, target in MERGED.items()
                         if engine.names.get(norm(target)) == {target}}
        self.ask = {key: target for key, target in ASK.items()
                    if engine.names.get(norm(target)) == {target}}
        self.variations = {}
        for key, target in engine.phrases.items():
            if key.startswith("open ") and target.startswith("open "):
                name = key[5:]
                if name not in engine.names and norm(target[5:]) in engine.names:
                    self.variations[name] = target

    def clean(self, text):
        if not text or len(text) > 300 or not text.isprintable():
            return ""
        s = norm(text)
        for prefix in self.engine.prefixes:
            if s.startswith(prefix) and s[len(prefix):len(prefix)+1] in (" ", ".", ",", "-", ":", "!"):
                return s[len(prefix):].lstrip(" ,:.!-")
        return s

    def resolve(self, text):
        s = self.clean(text)
        if not s or s.startswith("type "):
            return Result("pass", "protected")
        if s in self.engine.phrases:
            return Result("match", "phrase", self.engine.phrases[s])
        if s.endswith("?") and s.startswith(("can you ", "would you ", "could you ")):
            s = s[:-1].rstrip()
        s = POLITE.sub("", s, count=1).removesuffix(" please").rstrip(",")
        if s in self.reviewed and s not in self.engine.names:
            return Result("match", "reviewed", "open " + self.reviewed[s])
        if s in self.ask and s not in self.engine.names and s[5:] not in self.engine.names:
            return Result("clarify", "heard", suggestions=(self.ask[s],))
        m = VERB.fullmatch(s)
        if not m:
            return Result("pass", "unsupported")
        key = m[1]
        if key not in self.engine.names:
            key = re.sub(r"^(?:my|the) ", "", key)
        if EXTRA.search(key) or (key not in self.engine.names and MODIFIER.search(key)):
            return Result("pass", "complex")
        if key in self.variations:
            return Result("match", "variation", self.variations[key])
        if key in self.engine.names:
            return Result("match", "name", "open " + next(iter(self.engine.names[key])))
        if key.startswith(("my ", "the ")):
            return Result("pass", "unsupported")
        return self.engine.resolve("open " + key)


@dataclass(frozen=True)
class Reply:
    id: int
    result: Result
    feedback: str
    cancelled: Event


class Session:
    """One pending choice, one cancellable ticket. Consumers must check before dispatch."""
    def __init__(self, policy, clock=monotonic, ttl=8):
        self.policy, self.clock, self.ttl = policy, clock, ttl
        self.lock = Lock()
        self.ids = count(1)
        self.pending = self.active = None
        self.context = None

    def _clear(self):
        if self.active:
            self.active.cancelled.set()
        self.active = self.pending = None

    def interrupt(self):
        with self.lock:
            self._clear()

    def claim(self, reply, context):
        with self.lock:
            if reply is not self.active:
                return False
            if context != self.context or self.clock() >= self.deadline:
                self._clear()
                return False
            if self.claimed or reply.cancelled.is_set():
                return False
            self.claimed = True
            return True

    def hear(self, text, context):
        s = self.policy.clean(text)
        with self.lock:
            now = self.clock()
            def answer(result, feedback):
                return Reply(next(self.ids), result, feedback, Event())
            if context != self.context or (self.active and now >= self.deadline):
                self._clear()
            self.context = context
            if s in {"stop", "cancel", "never mind", "nevermind", "that's enough", "that’s enough"}:
                self._clear()
                return answer(Result("stop", "interrupt"), "Stopped")
            pending = self.pending
            self.pending = None
            if pending and now < pending[0]:
                choices = pending[1]
                if s in ("no", "no thanks"):
                    return answer(Result("stop", "declined"), "Cancelled")
                if s in ("yes", "yes please") and len(choices) == 1:
                    s = norm(choices[0])
                index = {"first":0, "second":1, "third":2}.get(s)
                if index is not None and index < len(choices):
                    s = norm(choices[index])
                key = s.removeprefix("no, ").removeprefix("i meant ")
                names = self.policy.engine.names.get(key)
                if names:
                    result = Result("match", "confirmed", "open " + next(iter(names)))
                else:
                    result = self.policy.resolve(text)
            elif s in ("yes", "no", "yes please", "first", "second", "third"):
                return answer(Result("ignore", "expired"), "No pending choice")
            else:
                result = self.policy.resolve(text)
            if result.status == "clarify":
                self._clear()
                options = result.suggestions
                self.pending = (now+self.ttl, options)
                prompt = "Which destination?"
                if len(options)==1:
                    prompt = f"Did you mean {options[0]}?"
                elif options:
                    prompt = "Which one, " + " or ".join(options) + "?"
                return answer(result, prompt)
            if result.status == "match":
                self._clear()
                self.claimed = False
                self.deadline = now + self.ttl
                self.active = answer(result, "Ready to " + result.command)
                return self.active
            return answer(result, "Unhandled")
