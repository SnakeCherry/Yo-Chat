"""Local read-only report for Freefall's bounded passive sample."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import statistics

LOG = Path(__file__).resolve().parents[1]/"freefall/local/logs"


def read(path):
    if path.exists():
        with path.open() as stream:
            for line in stream:
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def report(log=LOG):
    folder = log/"shadow100"
    rows = {r["id"]:r for r in read(folder/"events.jsonl")}
    counts = Counter()
    latency = defaultdict(list)
    grouped = defaultdict(list)
    for ev in read(log/"timings.jsonl"):
        if ev.get("request") in rows:
            grouped[ev["request"]].append(ev)
    for key,row in rows.items():
        events = grouped[key]
        counts["shadow "+row["status"]]+=1
        counts[row["mode"]]+=1
        latency["shadow route"].append(row["routing_ms"])
        latency["observer work"].append(row["observer_ms"])
        routes = [e["route"] for e in events if "routing_ms" in e]
        counts["first route "+(routes[0] if routes else "missing")]+=1
        turns = [e for e in events if e.get("event")=="model_turn" and e["route"]=="Spark"]
        responses = [e for e in turns if e.get("headers_ms") is not None or e.get("first_text_ms") is not None or e["outcome"]=="complete"]
        counts["Spark model attempts"]+=len(turns)
        counts["commands with Spark attempts"]+=bool(turns)
        counts["commands with Spark responses"]+=bool(responses)
        counts["Spark response turns"]+=len(responses)
        counts["Spark route without model evidence"]+=("Spark" in routes and not turns)
        counts["responded commands with shadow match"]+=bool(responses and row["status"]=="match")
        ends = [e for e in events if "outcome" in e and "event" not in e]
        if not ends:
            counts["no terminal outcome"]+=1
        else:
            final = ends[-1]
            counts["terminal "+final["outcome"]]+=1
            latency["recording close to terminal"].append(1000*(final["time"]-row["closed"]))
        if row["speech"] is None:
            counts["speech end unavailable"]+=1
            continue
        def elapsed(t):
            return (t-row["speech"])*1000
        latency["trailing silence"].append(elapsed(row["closed"]))
        try:
            draw = float((folder/(key+".draw")).read_text())
        except (OSError,ValueError):
            counts["no observed progress draw"]+=1
        else:
            latency["speech to progress draw"].append(elapsed(draw))
            latency[row["mode"]+" speech to progress draw"].append(elapsed(draw))
        if ends:
            latency["speech to terminal "+final["outcome"]].append(elapsed(final["time"]))
    state = "complete" if len(rows)>=100 else "armed" if (folder/"armed").exists() else "paused"
    lines = [f"{len(rows)}/100 commands ({state})"]
    lines.extend(f"{k} = {v}" for k,v in sorted(counts.items()))
    for k,v in sorted(latency.items()):
        lines.append(f"{k} (n={len(v)}) median {statistics.median(v):.3f} ms, p95 {sorted(v)[(len(v)*95-1)//100]:.3f} ms")
    return "\n".join(lines)


if __name__=="__main__":
    print(report())
