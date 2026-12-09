import tempfile
import unittest
from pathlib import Path

from tests import _paths  # noqa: F401
import generate_proposals_v2 as gp

HEAD = "entity_uri,qid,entity_label,entity_description,ili,ssid\n"


class MoveTargetConflictsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name)

    def dump(self, rows):
        (self.run / "wikidata_wordnet_links.csv").write_text(HEAD + "".join(rows))

    def test_target_carrying_another_synset_is_reported(self):
        self.dump(["x,Q240126,bullying,,,00426281-n\n"])
        self.assertEqual(gp.move_target_conflicts([("Q240126", "P8814", "01224966-n")], self.run),
                         {("Q240126", "P8814"): "00426281-n"})

    def test_target_carrying_only_the_moved_value_is_fine(self):
        self.dump(["x,Q2252077,shooting,,,00123481-n\n"])
        self.assertEqual(gp.move_target_conflicts([("Q2252077", "P8814", "00123481-n")], self.run), {})

    def test_a_different_property_does_not_trigger(self):
        self.dump(["x,Q1024025,Halogeton,,,11854046-n\n"])  # carries P8814, no P5063
        self.assertEqual(gp.move_target_conflicts([("Q1024025", "P5063", "i99470")], self.run), {})

    def test_missing_dump_skips_the_check(self):
        self.assertEqual(gp.move_target_conflicts([("Q240126", "P8814", "01224966-n")], self.run), {})


if __name__ == "__main__":
    unittest.main()
