import unittest
from test_engine import fixture
from realtime import Session, Policy
from engine import Engine

class Realtime(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.session = Session(Policy(Engine(["Obsidian","Claude","Mail","Main"],fixture())),lambda:self.now)

    def hear(self, s, ctx="mac"):
        return self.session.hear(s,ctx)

    def test_reviewed(self):
        for s in ("YO CHAT, OPENCLAUDE!", "openclaude", "Chat, can you openClaude?",
                  "fire up Claude", "please jump to my clawed"):
            self.assertEqual(self.hear(s).result.command,"open Claude",s)

    def test_preserve(self):
        for s in ("OpenAI","OpenOffice","openClaude?", "type openclaude","openClaude then quit",
                  "do not open Claude","open Claude on display 2","open Claude fullscreen",
                  "open Claude and Mail","open Claude in a new window","OpenClaude\n",
                  "open Claude; quit","why open Claude","open Claude or Mail"):
            self.assertEqual(self.hear(s).result.status,"pass",s)

    def test_confirm(self):
        self.assertEqual(self.hear("OpenCord.").feedback,"Did you mean Claude?")
        self.assertEqual(self.hear("chat, yes").result.command,"open Claude")
        self.assertIsNone(self.hear("yes").result.command)
        self.hear("open cloud")
        self.assertEqual(self.hear("no, Mail").result.command,"open Mail")
        self.hear("open maim")
        self.assertEqual(self.hear("second").result.command,"open Main")

    def test_cancel(self):
        for stop in ("Chat, stop!", "cancel", "no", "never mind"):
            self.hear("opencord")
            self.hear(stop)
            self.assertIsNone(self.hear("yes").result.command)
        self.hear("opencord")
        self.now += 8
        self.assertIsNone(self.hear("yes").result.command)
        self.hear("opencord")
        self.assertIsNone(self.hear("yes","other").result.command)

    def test_ticket(self):
        first = self.hear("open Mail")
        self.assertTrue(self.session.claim(first,"mac"))
        self.assertFalse(self.session.claim(first,"mac"))
        second = self.hear("open Claude")
        self.assertTrue(first.cancelled.is_set())
        self.hear("Chat, stop")
        self.assertTrue(second.cancelled.is_set())
        self.assertFalse(self.session.claim(second,"mac"))
        self.assertFalse(self.session.claim(self.hear("open Mail"),"other"))
        stale = self.hear("open Mail")
        self.now += 10
        self.assertFalse(self.session.claim(stale,"mac"))

    def test_collision(self):
        cfg = fixture()
        cfg["phrases"]["openclaude"] = "open Mail"
        p = Policy(Engine(["Obsidian","Claude","Mail"],cfg))
        self.assertEqual(p.resolve("OpenClaude").command,"open Mail")

    def test_timing(self):
        from metrics import Timing
        timing = Timing(lambda:self.now)
        reply = timing.route(self.session,"open Mail","mac",-.1)
        self.assertNotIn("visible",timing.summary())
        self.now = .1
        self.assertTrue(timing.mark(reply.id,"visible"))
        self.assertFalse(timing.mark(reply.id,"visible"))
        self.assertEqual(timing.summary()["visible"],(1,200))
        self.session.interrupt()
        self.assertFalse(timing.mark(reply.id,"verified"))
