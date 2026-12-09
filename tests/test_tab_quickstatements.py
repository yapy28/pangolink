import csv
import tempfile
import unittest
from pathlib import Path

from tests import _paths  # noqa: F401
import export_tab_quickstatements as etq
import tab_decisions as td

GOAL_HEAD = ["status", "synset_id", "ili", "members", "definition", "qid", "label", "description",
             "item_status", "redirect_to", "wd_ids", "other_items", "superseded_by"]


def write_csv(path, head, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)


class ExportTabQuickStatementsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name)
        (self.run / "manual_review").mkdir()
        (self.run / "quickstatements").mkdir()
        write_csv(self.run / "goals" / "s1_missing_on_wikidata.csv", GOAL_HEAD, [
            ["item_has_other_id", "11854046-n", "i99470", "", "", "Q1024025", "Halogeton", "",
             "ok", "", "11854218-n", "", ""],
        ])
        write_csv(self.run / "goals" / "i1_missing_on_wikidata.csv", GOAL_HEAD, [
            ["item_has_other_ili", "11854046-n", "i99470", "", "", "Q1024025", "Halogeton", "",
             "ok", "", "i99471", "", ""],
        ])

    def decide(self, tab, rows):
        write_csv(self.run / "manual_review" / f"{tab}_decisions.csv",
                  [*td.TABS[tab], "action", "target", "note"], rows)

    def lines(self):
        text = (self.run / "quickstatements" / "tab_decisions_quickstatements.txt").read_text()
        return [l for l in text.splitlines() if l.strip() and not l.startswith("#")]

    def test_add_it_quotes_the_value_and_cites_oewn(self):
        self.decide("s1", [["11854046-n", "add it", "Q1024025", ""]])
        self.decide("i1", [["11854046-n", "add it", "i99470", ""]])
        etq.main(self.run)
        self.assertEqual(self.lines(), [
            'Q1024025|P5063|"i99470"|S248|Q142136596',
            'Q1024025|P8814|"11854046-n"|S248|Q142136596',
        ])

    def test_removals_come_before_additions_so_a_swap_runs_in_one_batch(self):
        self.decide("s2", [["Q1024025", "11854218-n", "wrong on wikidata: remove", "", ""]])
        self.decide("i2", [["Q1024025", "i99471", "wrong on wikidata: remove", "", ""]])
        self.decide("s1", [["11854046-n", "add it", "Q1024025", ""]])
        etq.main(self.run)
        self.assertEqual(self.lines(), [
            '-Q1024025|P5063|"i99471"',
            '-Q1024025|P8814|"11854218-n"',
            'Q1024025|P8814|"11854046-n"|S248|Q142136596',
        ])

    def test_wordnet_proposals_and_deferrals_are_not_wikidata_edits(self):
        self.decide("s2", [["Q102295679", "02711395-v", "propose to wordnet", "", ""]])
        self.decide("i2", [["Q104776902", "i30840", "decide later", "", ""],
                           ["Q104787277", "i32094", "propose to wordnet", "", ""]])
        self.decide("s1", [["11854046-n", "decide later", "", ""]])
        etq.main(self.run)
        self.assertEqual(self.lines(), [])

    def test_lines_already_prepared_elsewhere_are_left_out(self):
        (self.run / "quickstatements" / "p5063_fixes_quickstatements.txt").write_text(
            '# header\n-Q1024025|P5063|"i99471" /* keep Q15709475 */\n')
        self.decide("i2", [["Q1024025", "i99471", "wrong on wikidata: remove", "", ""]])
        self.decide("s2", [["Q1024025", "11854218-n", "wrong on wikidata: remove", "", ""]])
        etq.main(self.run)
        self.assertEqual(self.lines(), ['-Q1024025|P8814|"11854218-n"'])

    def test_dont_add_changes_nothing(self):
        self.decide("s1", [["11854046-n", "don't add", "", ""]])
        etq.main(self.run)
        self.assertEqual(self.lines(), [])


if __name__ == "__main__":
    unittest.main()
