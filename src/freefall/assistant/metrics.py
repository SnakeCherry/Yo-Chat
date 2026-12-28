"""Aggregate numeric timings only. Outcomes measure dispatch, not intent accuracy."""
from collections import Counter, defaultdict, deque
from contextvars import ContextVar
from dataclasses import dataclass
import time
import json
from math import ceil, isfinite
from statistics import median


voice = ContextVar("voice_latency", default=None)


@dataclass
class VoiceTiming:
    router: object
    started: float
    transcript: float
    handsfree: bool
    sent: bool = False

    def first_send(self):
        if self.sent:
            return None
        self.sent = True
        return time.monotonic()

    def finish(self, sent, ok):
        if sent is None:
            return
        now = time.monotonic()
        self.router.record("Voice", mode="handsfree" if self.handsfree else "ptt",
                           to_send_ms=(sent-self.started)*1000, text_to_send_ms=(sent-self.transcript)*1000,
                           first_ack_ms=(now-self.started)*1000 if ok else None, acknowledged=ok)


def report(path):
    samples = defaultdict(list)
    outcomes = Counter()
    sends = Counter()
    requests = {}
    if not path.is_file():
        return "No timings recorded yet."
    with path.open(errors="replace") as source:
        rows = deque(source, maxlen=10000)
    for line in rows:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        route = row.get("route")
        if route not in ("Voice", "Native", "Local", "Spark"):
            continue
        request = row.get("request")
        if isinstance(request, str) and request:
            if route == "Voice" and "transcription_ms" in row:
                requests.setdefault(request, "unclassified")
            elif route != "Voice" and request in requests and (
                "routing_ms" in row or "action" in row or "outcome" in row
            ):
                # A native OCR fallback can supersede a provisional Spark route.
                requests[request] = route
        if row.get("outcome") in ("done", "stopped", "error", "timeout", "clarify"):
            outcomes[route, row["outcome"]] += 1
        if route == "Voice" and row.get("mode") in ("handsfree", "ptt"):
            route = row["mode"]
            if type(row.get("acknowledged")) is bool:
                sends[route, row["acknowledged"]] += 1
        for stage in ("to_send_ms", "text_to_send_ms", "first_ack_ms", "ax_ms", "ocr_ms",
                      "transcription_ms", "routing_ms", "inference_ms", "dispatch_ms", "ack_ms", "response_ms"):
            value = row.get(stage)
            if type(value) in (float, int) and 0 <= value < 1e9 and isfinite(value):
                samples[route, stage].append(value)
    lines = ["Component timings in ms, last 10,000 records", "Route    Stage                n    median       p95"]
    for (route, stage), values in sorted(samples.items()):
        values.sort()
        p95 = values[ceil(.95 * len(values)) - 1]
        lines.append(f"{route:8} {stage[:-3]:16} {len(values):5} {median(values):9.2f} {p95:9.2f}")
    for route in ("Native", "Local", "Spark"):
        count = sum(n for (r, _), n in outcomes.items() if r == route)
        if count:
            lines.append(f"{route} completed {outcomes[route, 'done']}/{count} recorded tasks")
    if requests:
        counts = Counter(requests.values())
        lines.append(f"Voice routes ({len(requests)} transcribed requests) " + ", ".join(
            f"{route} {counts[route]}" for route in ("Native", "Local", "Spark", "unclassified")
        ))
    for mode in ("handsfree", "ptt"):
        ok, failed = sends[mode, True], sends[mode, False]
        if ok + failed:
            lines.append(f"{mode} acknowledged {ok}/{ok+failed} first commands")
    return "\n".join(lines)
