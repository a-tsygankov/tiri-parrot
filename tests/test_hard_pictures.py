"""scripts/hard_pictures.py: what the review page says about a setting must be what the rules did."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from tiri_parrot.recognition import REGISTRY

spec = importlib.util.spec_from_file_location("hard_pictures", Path(__file__).resolve().parents[1] / "scripts" / "hard_pictures.py")
hard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hard)
PLACE = [0.4, 0.4, 0.2, 0.2]


def rows(*confidences, others=()):
    return [{"light": 0.5, "cats": [["cat", c, PLACE]] if c else [], "others": list(others)} for c in confidences]


class HardPictures(unittest.TestCase):
    def last(self, name, *confidences, **more):
        return hard.play(rows(*confidences, **more), REGISTRY.presets[name])[-1]

    def test_fixed_limit(self):
        got = self.last("Fixed 60 %", 0.3)
        self.assertEqual((got["says"], got["have"], got["need"], got["why"], got["box"]), ("no", 0.3, 0.6, "fixed", None))
        self.assertEqual(self.last("Fixed 60 %", 0.8)["says"], "sure")

    def test_finds_the_robot_never_gets_are_not_judged(self):
        self.assertEqual(self.last("Fixed 60 %", 0.15)["have"], 0)

    def test_lowered_and_raised_limits(self):
        got = self.last("Flexible", 0.9, None, None, None, None, None, 0.3)
        self.assertEqual((got["says"], got["need"], got["why"]), ("likely", 0.25, "just_seen"))
        got = self.last("Flexible", 0.3, others=[["dog", 0.7, PLACE]])
        self.assertEqual((got["says"], got["need"], got["why"]), ("no", 0.6, "other_thing"))

    def test_average_is_shown_when_it_is_reached_and_when_not(self):
        got = self.last("Averaged, sensitive (YOLOX)", 0.3, 0.3)
        self.assertEqual((got["says"], got["have"], got["need"], got["why"]), ("likely", 0.3, 0.2, "on_average"))
        got = self.last("Averaged, sensitive (YOLOX)", None, None, 0.3)
        self.assertEqual((got["says"], got["have"], got["need"], got["why"]), ("no", 0.1, 0.2, "on_average"))

    def test_a_built_batch_keeps_its_pictures_when_a_model_is_added(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "finds").mkdir()
            film = {"id": "1", "look": "clean", "pictures": 21, "truth": [[PLACE]] * 21, "credit": "c", "licence": "l", "licence_url": "u"}
            (folder / "films.json").write_text(json.dumps([film]), "utf-8")
            weak_at = lambda k: {"1": rows(*(0.1 if n == k else 0.9 for n in range(21)))}
            (folder / "finds" / "yolox-nano.json").write_text(json.dumps(weak_at(20)), "utf-8")
            first = hard.build(folder)[0]["n"]
            (folder / "finds" / "new-model.json").write_text(json.dumps({"1": rows(*[None] * 14, *[0.9] * 7)}), "utf-8")
            (folder / "models.json").write_text(json.dumps({"new-model": {"name": "New", "limit": 0.27}}), "utf-8")
            again = hard.build(folder)[0]
            self.assertEqual(again["n"], first)
            self.assertEqual(list(again["models"]), ["yolox-nano", "new-model"])
            self.assertEqual(json.loads((folder / "data.json").read_text("utf-8"))["models"],
                             [{"id": "yolox-nano", "name": "YOLOX-Nano"}, {"id": "new-model", "name": "New", "limit": 0.27}])


if __name__ == "__main__":
    unittest.main()
