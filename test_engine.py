import unittest
from engine import Engine


def fixture():
    return dict(prefixes=["chat", "yo chat", "your chair"],
                applications={"Obsidian": ["uni notes", "university notes"], "Claude": ["clawed"]},
                websites={"blackboard": "https://example.org"}, folders={"music": "~/Music"},
                object_aliases={"blackboard": ["black board"]},
                phrases={"volume up": "press volumeup", "study": "open Obsidian"})


class Tests(unittest.TestCase):
    def setUp(self):
        self.resolve = Engine(["Obsidian", "Claude", "Mail", "Main"], fixture()).resolve

    def test_variants(self):
        for text, target in [
            ("Yo Chat, could you please pull up my Uni Notes?", "open Obsidian"),
            ("Your chair, launch black board!", "open blackboard"),
            ("chat: switch to CLAWED.", "open Claude"),
            ("open my study", "open Obsidian"),
            ("volume up!", "press volumeup"),
            ("open the music", "open music"),
        ]:
            self.assertEqual(self.resolve(text).command, target, text)

    def test_suggestions_only(self):
        for word, target in [("obsidien", "Obsidian"), ("obisdian", "Obsidian"),
                             ("uniNotes", "Obsidian"), ("blakbord", "blackboard")]:
            result = self.resolve("open " + word)
            self.assertIn(target, result.suggestions, word)
            self.assertIsNone(result.command)
        self.assertEqual(set(self.resolve("open maim").suggestions), {"Mail", "Main"})

    def test_no_execution(self):
        for text in ["", "chat", "open Claude then Mail", "never launch Claude",
                     "type open Claude", "open Claude\n", "open Claude?", "open Claude; quit",
                     "open Claude on monitor two", "open maim", "open my unknown",
                     "should I open Claude", "open Claude and Mail", "open " + "x"*5000]:
            self.assertIsNone(self.resolve(text).command, text)

    def test_collision(self):
        config = fixture()
        config["applications"]["Claude"].append("Uni Notes")
        with self.assertRaises(ValueError):
            Engine(["Obsidian", "Claude"], config)
