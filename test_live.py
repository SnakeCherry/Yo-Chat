import json
import tempfile
import unittest
import time
from pathlib import Path
from live import report
from freefall import assistant
from freefall.assistant import shadow100


class Live(unittest.TestCase):
    def test_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"config").symlink_to(assistant.ROOT/"config")
            folder=root/"logs/shadow100"
            folder.mkdir(parents=True)
            (folder/"armed").touch()
            pcm = b"\x00\x40"*480 + bytes(48000//2)
            for i in range(102):
                assistant.begin_request()
                shadow100.observe("OpenClaude!", pcm, time.monotonic(), True, root)
                self.assertEqual(bool(shadow100.label_fields()),i<100)
            data=(folder/"events.jsonl").read_text()
            self.assertNotIn("Claude",data)
            self.assertEqual(len(data.splitlines()),100)
            self.assertTrue((folder/"complete").exists())
            row=json.loads(data.splitlines()[0])
            self.assertAlmostEqual(row["closed"]-row["speech"],.5,places=4)
            self.assertEqual(row["status"],"match")
            first=dict(request=row["id"],route="Spark")
            (folder/(row["id"]+".draw")).write_text(str(row["closed"]+.125))
            rows=[dict(first,routing_ms=1),dict(first,event="model_turn",outcome="complete"),
                  dict(first,event="model_turn",outcome="failed"),dict(first,outcome="done",time=row["closed"]+1),
                  dict(first,request="not-in-sample",event="model_turn",outcome="complete")]
            (root/"logs/timings.jsonl").write_text("\n".join(map(json.dumps,rows)))
            summary=report(root/"logs")
            for token in ("100/100","Spark model attempts = 2","commands with Spark responses = 1","625.000 ms","1500.000 ms"):
                self.assertIn(token,summary)
