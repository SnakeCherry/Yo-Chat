"""Read-only replay. Run with ../freefall/.venv/bin/python -B shadow.py."""
import asyncio
from collections import Counter
import json
from pathlib import Path
import re
import sys
from engine import Engine, Result

ROOT = Path(__file__).resolve().parents[1] / "freefall"
sys.path.insert(0, str(ROOT / "src"))
from freefall import assistant


def pairs(events, history):
    voices = [e for e in events if "transcription_ms" in e]
    routes = [e for e in events if "routing_ms" in e]
    def unique(rows, key, start):
        candidates = [r for r in rows if 0 <= key(r)-start <= .05]
        return candidates[0] if len(candidates) == 1 else None
    rows = []
    for v in voices:
        r = unique(routes, lambda x: x["time"], v["time"])
        if r is None:
            continue
        task = unique(history, lambda x: x["started"]+978307200, r["time"])
        if task is not None:
            rows.append((v,r,task))
    return [row for row in rows if all(sum(other[i] is row[i] for other in rows)==1 for i in (1,2))]


def trial(engine, text):
    result = engine.resolve(text)
    if result.status != "pass":
        return result
    # Narrow experiment for merged ASR tokens. Never split lowercase product names.
    m = re.fullmatch(r"Open([A-Z][a-z]{2,30})[.!]?", text.strip())
    if m and text.strip().rstrip(".!").casefold() not in engine.names:
        if m[1] in engine.names.get(m[1].casefold(), ()):
            return engine.resolve("open " + m[1])
        return Result("clarify", "merged")
    return result


async def main():
    local = ROOT/"local"
    router = assistant.load(local)
    router.settings["timings"] = False
    engine = Engine.load(local/"config")
    if engine.phrases != router.phrases:
        raise ValueError("Check config consistency")
    events = [json.loads(s) for s in (local/"logs/timings.jsonl").read_text().splitlines()]
    history = json.loads((Path.home()/"Library/Application Support/Freefall/history.json").read_text())
    rows = pairs(events, history)
    print("voices",sum("transcription_ms" in e for e in events),"paired",len(rows))
    print("unique normalized titles",len({assistant.norm(t["title"]) for _,_,t in rows}))
    print("historical task states",dict(Counter((r["route"],t["state"]) for _,r,t in rows)))
    counts = [Counter() for _ in range(4)]
    async def baseline(text):
        intent, route, _ = await router.route(router.strip(text), platform="macos", app=None, local_ready=False)
        if intent and intent.kind == "open" and not router.target(intent):
            return "review"
        return route + ("/"+router.target(intent) if intent and router.target(intent) else "")
    print("delay_ms | recorded | current | lab+current | trial+current")
    for voice,r,task in rows:
        text = task["title"]
        current = await baseline(text)
        values = [r["route"],current]
        for result in (engine.resolve(text),trial(engine,text)):
            values.append(current if result.status=="pass" else "clarify" if result.status=="clarify"
                          else await baseline(result.command))
        for col,value in zip(counts,values):
            col[value.split("/")[0]] += 1
        print(round((task["started"]+978307200-voice["time"])*1000,2), *values,sep=" | ")
    for col in counts:
        print(dict(col))

if __name__ == "__main__":
    asyncio.run(main())
