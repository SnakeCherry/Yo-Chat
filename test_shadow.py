import unittest
from engine import Engine
from shadow import pairs, trial


class ReplayTests(unittest.TestCase):
    def test_join(self):
        voice = {"time": 978307201, "transcription_ms": 100}
        route = {"time": 978307201.002, "routing_ms": .1}
        task = {"started": 1.004}
        self.assertEqual(pairs([voice,route],[task]), [(voice,route,task)])
        self.assertFalse(pairs([voice,route],[{"started": 1.2}]))
        self.assertFalse(pairs([voice,route],[task,dict(task)]))
        self.assertFalse(pairs([voice,dict(voice),route],[task]))
        self.assertFalse(pairs([voice,route,dict(route)],[task]))
        self.assertFalse(pairs([voice,route],[{"started": .95}]))

    def test_trial(self):
        engine = Engine(["Claude","Office","OpenOffice"],dict(prefixes=["chat"],
                        applications={"Claude":["code"]},phrases={"opencode":"open Claude"}))
        self.assertEqual(trial(engine,"OpenClaude!").command, "open Claude")
        self.assertEqual(trial(engine,"OpenCode.").reason, "phrase")
        self.assertEqual(trial(engine,"OpenCord.").status, "clarify")
        for text in ("OpenOffice", "openclaude", "OpenClaude and quit", "type OpenClaude",
                     "OpenClaude?", "Don't OpenClaude", "OpenClaude on monitor two"):
            self.assertIsNone(trial(engine,text).command, text)
