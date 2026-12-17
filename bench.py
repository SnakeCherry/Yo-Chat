"""Offline benchmark. Excludes disk reads from the routing timer."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import platform
import random
import statistics
import sys
from time import perf_counter_ns
from engine import Engine

root = Path(sys.argv[1])
apps, cfg = [json.loads((root / (name + ".json")).read_text()) for name in ("applications", "aliases")]
start = perf_counter_ns()
engine = Engine(apps, cfg)
print(platform.machine(), platform.python_version(), "index build ms", round((perf_counter_ns()-start)/1e6, 3))
cases = {}
def case(group, text, expected):
    if text in cases and cases[text][1] != expected:
        raise ValueError("Conflicting test expectations")
    cases.setdefault(text, (group, expected))

for phrase, command in cfg["phrases"].items():
    case("phrases", phrase, command)
names = {app: app for app in apps}
for app, words in cfg["applications"].items():
    names.update(dict.fromkeys(words, app))
for group in ("websites", "folders"):
    names.update({name: name for name in cfg.get(group, {})})
for name, target in names.items():
    for verb in ("open", "open up", "launch", "switch to", "pull up", "bring up",
                 "take me to", "go to", "load up", "boot up", "get up"):
        for template in ("{}", "Yo Chat, {}!", "Chat, could you please {}?",
                         "Your chair, {} please."):
            case("grammar", template.format(verb + " " + name), "open " + target)
    for template in ("don't open {}", "type open {}", "open {} and quit", "why open {}?",
                     "open {} then close it", "open {} on my second monitor",
                     "open {} or Safari", "close {}", "open {}; exit", "open {}\n"):
        case("negative", template.format(name), None)
for word in ("blackbord", "blakbord", "firefx", "safrai", "calender", "findre",
             "claudez", "gmaill", "blackbored", "blackboardd", "mystery app"):
    case("uncertain", "open " + word, None)
for text, command in [
    ("Your chair, open Blackboard", "open blackboard"),
    ("Your chat, open DaVinci", "open DaVinci Resolve"),
    ("Your chat opened a venti", "open DaVinci Resolve"),
    ("Open-clawed", "open Claude"),
]:
    case("reported", text, command)
errors = Counter()
counts = Counter()
for text, (group, expected) in cases.items():
    result = engine.resolve(text)
    counts[group] += 1
    if result.command != expected or (group == "uncertain" and result.status != "clarify"):
        errors[group] += 1
items = list(cases)
rng = random.Random(42)
samples = defaultdict(list)
for i in range(21):
    rng.shuffle(items)
    for text in items:
        t = perf_counter_ns()
        engine.resolve(text)
        elapsed = perf_counter_ns()-t
        if i:
            samples[cases[text][0]].append(elapsed/1000)
print("group cases errors median_us p95_us p99_us")
for group, times in samples.items():
    q = statistics.quantiles(times, n=100)
    print(group, counts[group], errors[group], *(round(q[k], 2) for k in (49,94,98)))
print(len(cases), "unique cases,", sum(map(len, samples.values())), "timed calls")
sys.exit(int(bool(+errors)))
