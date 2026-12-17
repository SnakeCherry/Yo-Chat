"""Offline phase comparison with no live model, UI, or executor."""
import asyncio
from collections import Counter, defaultdict
from pathlib import Path
import json
import random
from time import perf_counter_ns
from engine import Engine
from realtime import Session, Policy
from metrics import Timing
from shadow import assistant, ROOT, pairs


def p95(values):
    return sorted(values)[(95*len(values)-1)//100]


def synthetic(engine):
    # Fixed, independent expected labels for the personal config.
    targets = {"Claude":"Claude","clawed":"Claude","vs code":"Visual Studio Code",
               "browser":"Firefox","Safari":"Safari","blackboard":"blackboard",
               "gmail":"gmail","DaVinci":"DaVinci Resolve","kitty":"kitty",
               "fire fox":"Firefox","Notes":"Notes","music":"music"}
    cases = {}
    for label,target in targets.items():
        for verb in ("open","launch","pull up","bring up","switch to","take me to",
                     "load up","boot up","fire up","jump to","head to","start","pop open"):
            for fmt in ("{} {}", "Yo Chat, {} my {}!", "Could you please {} {}?"):
                cases[fmt.format(verb,label)] = ("routine","open "+target)
        for fmt in ("don't open {}", "open {} then quit", "open {} on monitor two",
                    "type open {}", "open {} or Mail", "open {} fullscreen",
                    "open {} and restart", "should I open {}?", "open {}; exit",
                    "open {} in a new tab", "close {}", "never launch {}"):
            cases[fmt.format(label)] = ("protected",None)
    for text,target in [("OpenClaude","Claude"),("OpenBlackboard","blackboard"),
                        ("OpenSafari","Safari"),("OpenFirefox","Firefox"),
                        ("open-clawed","Claude"),("opened a venti","DaVinci Resolve"),
                        ("open black board","Blackboard"),("open g mail","Gmail")]:
        for prefix in ("", "Chat, ", "Yo Chat, "):
            cases[prefix+text] = ("speech","open "+target)
    for text in ("open maill","open blakbord","open safrai","open claudez","open mystery app",
                 "OpenCord","open cloud","open cord","open blackbord","open findre"):
        cases[text] = ("uncertain",None)
    for text in ("OpenOffice","OpenAI","OpenClaude?","type OpenClaude","openclaude then quit"):
        cases[text] = ("protected",None)
    session = Session(Policy(engine))
    timing = Timing()
    def full(text):
        return timing.route(session,text,"mac").result
    results = []
    for resolver in (engine.resolve,full):
        tally = defaultdict(Counter)
        for text,(group,expected) in cases.items():
            result = resolver(text)
            if result.command is None:
                outcome = result.status
            else:
                outcome = "correct" if expected and result.command.casefold()==expected.casefold() else "wrong"
            tally[group][outcome]+=1
            if outcome=="wrong":
                print("wrong synthetic target",text)
        print(resolver.__name__,dict(tally))
        results.append(tally)
    assert all(not c["wrong"] for c in results[-1].values())
    assert results[-1]["protected"]["pass"]==149
    assert results[-1]["uncertain"]["clarify"]==10
    times = defaultdict(list)
    order = list(cases)
    rng = random.Random(42)
    for _ in range(40):
        rng.shuffle(order)
        for text in order:
            t = perf_counter_ns()
            engine.resolve(text)
            middle = perf_counter_ns()
            full(text)
            end = perf_counter_ns()
            times["original"].append(middle-t)
            times["session"].append(end-middle)
            times[cases[text][0]].append(end-middle)
        for _ in range(25):
            session.hear("open claude","mac")
            t = perf_counter_ns()
            session.hear("chat, stop","mac")
            times["stop"].append(perf_counter_ns()-t)
    for name,values in times.items():
        print(name,len(values),"p95 microseconds",round(p95(values)/1000,3))
    assert p95(times["session"])<10_000_000


async def replay(engine):
    router = assistant.load(ROOT/"local")
    router.settings["timings"] = False
    session = Session(Policy(engine))
    timing = Timing()
    events = [json.loads(x) for x in (ROOT/"local/logs/timings.jsonl").read_text().splitlines()]
    history = json.loads((Path.home()/"Library/Application Support/Freefall/history.json").read_text())
    rows = pairs(events,history)
    async def baseline(text):
        intent,route,_ = await router.route(router.strip(text),platform="macos",app=None,local_ready=False)
        if intent and intent.kind=="open" and not router.target(intent):
            return "review",None
        return route,router.target(intent) if intent else None
    totals = [Counter() for _ in range(3)]
    deltas = []
    for voice,route,task in rows:
        text = task["title"]
        old,target = await baseline(text)
        start = perf_counter_ns()
        reply = timing.route(session,text,"mac")
        if reply.result.status=="clarify":
            new,dest = "clarify",None
        elif reply.result.command:
            new,dest = await baseline(reply.result.command)
        else:
            new,dest = old,target
        deltas.append((perf_counter_ns()-start)/1e6)
        if target and dest!=target:
            raise AssertionError("changed existing native target")
        for col,value in zip(totals,(route["route"],old,new)):
            col[value]+=1
    print("paired",len(rows),"historical/current/phase",*totals)
    if rows:
        print("replay decision p95 ms",round(p95(deltas),4))
        print("logged transcription stage p95 ms",p95([v["transcription_ms"] for v,_,_ in rows]))


if __name__=="__main__":
    engine = Engine.load(ROOT/"local/config")
    synthetic(engine)
    asyncio.run(replay(engine))
