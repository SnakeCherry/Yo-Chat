"""In-memory, text-free timing hooks for an eventual UI adapter."""
from collections import defaultdict, deque
from threading import Lock
from time import monotonic


class Timing:
    def __init__(self, clock=monotonic, capacity=1024):
        self.clock = clock
        self.pending = {}
        self.capacity = capacity
        self.samples = defaultdict(lambda: deque(maxlen=capacity))
        self.lock = Lock()

    def route(self, session, text, context, speech_end=None):
        start = self.clock()
        if speech_end is not None and speech_end > start:
            raise ValueError("Use the same monotonic clock for speech end")
        reply = session.hear(text, context)
        ready = self.clock()
        with self.lock:
            self.samples["routing"].append(1000*(ready-start))
            if speech_end is not None:
                self.samples["ready"].append(1000*(ready-speech_end))
                self.pending[reply.id] = (speech_end,reply.cancelled,set())
                if len(self.pending)>self.capacity:
                    del self.pending[next(iter(self.pending))]
        return reply

    def mark(self, request_id, stage):
        """UI signals visible after paint. Adapter signals verified after OS checks."""
        if stage not in ("visible","verified"):
            raise ValueError(stage)
        with self.lock:
            item = self.pending.get(request_id)
            if not item:
                return False
            start, cancelled, seen = item
            if cancelled.is_set() or stage in seen:
                return False
            seen.add(stage)
            self.samples[stage].append(1000*(self.clock()-start))
            if len(seen)==2:
                del self.pending[request_id]
            return True

    def summary(self):
        with self.lock:
            return {k:(len(v),sorted(v)[(95*len(v)-1)//100]) for k,v in self.samples.items() if v}
