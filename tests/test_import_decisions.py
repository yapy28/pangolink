import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from tests import _paths  # noqa: F401
import import_decisions as imp

HEAD = ["Property", "Synset / ILI", "Decision", "Keep QID", "Note"]
WB_HEAD = {"Synsets on several QIDs": ["Marker", "Status", "What to do", "Synset ID", "Words", "Definition",
                                       "Wikidata items", "WordNet says", "Decision", "Target", "Note"],
           "ILIs on several QIDs": ["Marker", "Status", "What to do", "ILI", "Words", "Definition",
                                    "Wikidata items", "WordNet says", "Decision", "Target", "Note"],
           "WordNet ILIs not on Wikidata": ["Marker", "Status", "What to do", "Synset ID", "ILI", "Words", "Definition",
                                             "QID", "Label", "Description", "Item already has", "Already on",
                                             "Decision", "Target", "Note"],
           "QIDs with several synsets": ["Marker", "Status", "What to do", "QID", "Label", "Description", "IDs",
                                         "Its synset IDs", "Decision", "Target", "Note"],
           "Relations not on Wikidata": ["Marker", "Status", "What to do", "WordNet relation", "A", "A is", "B", "B is",
                                          "Wikidata usually links such pairs with", "Decision", "Target", "Note"],
           "Synset ID and ILI dont match": ["Marker", "Status", "What to do", "QID", "Label", "Description",
                                            "Synset ID on item", "ILI on item", "CILI: ILI for that synset ID",
                                            "CILI: synset ID for that ILI", "Decision", "Target", "Note"]}
KNOWN = {("P8814", "0000-n"): {"items": "Q1 - a  [KEEP]\nQ2 - b  [REMOVE]"},
         ("P5063", "i1"): {"items": "Q3 - c  [VALID]\nQ4 - d  [VALID]"}}
KNOWN_TABS = {"i1": {("0000-n", "Q7"), ("0001-n", "Q8"), ("0001-n", "Q9")}, "s4": {("Q123",)}, "rel": {("Q1", "hypernym", "Q2")},
              "con": {("Q321",)}}
ALLOWED_TABS = {"i1": {"add it", "don't add", "decide later"},
                "s4": {"keep one", "keep all", "remove all", "move to another qid", "decide later"},
                "rel": {"add the statement", "use a different property", "don't add", "decide later"},
                "con": {"synset id is wrong", "ili is wrong", "both fine", "add the missing id", "decide later"}}


class ReadDecisionsTests(unittest.TestCase):
    def write(self, tabs):
        wb = Workbook()
        wb.remove(wb.active)
        for title, rows in tabs.items():
            ws = wb.create_sheet(title)
            ws.append(WB_HEAD.get(title, HEAD))
            for r in rows:
                ws.append(r)
        tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        wb.save(tmp.name)
        return tmp.name

    def test_groups_tab(self):
        p = self.write({"Groups": [["P8814", "0000-n", "keep one", "Q2", "n"], ["P5063", "i1", "keep all", "Q3", ""]]})
        self.assertEqual(imp.read_decisions(p, KNOWN), {("P8814", "0000-n"): ("keep one", "Q2", "n"),
                                                        ("P5063", "i1"): ("keep all", "", "")})

    def test_old_words_are_rewritten(self):
        p = self.write({"Groups": [["P8814", "0000-n", "Keep", "Q1", ""], ["P5063", "i1", "leave", "", ""]]})
        self.assertEqual(imp.read_decisions(p, KNOWN), {("P8814", "0000-n"): ("keep one", "Q1", ""),
                                                        ("P5063", "i1"): ("keep all", "", "")})

    def test_old_two_tab_sheet_still_reads_and_catches_conflicts(self):
        ok = self.write({"Review queue": [["P8814", "0000-n", "defer", "", ""]],
                         "All groups": [["P8814", "0000-n", "decide later", "", ""]]})
        self.assertEqual(imp.read_decisions(ok, KNOWN), {("P8814", "0000-n"): ("decide later", "", "")})
        clash = self.write({"Review queue": [["P8814", "0000-n", "defer", "", ""]],
                            "All groups": [["P8814", "0000-n", "keep", "Q1", ""]]})
        with self.assertRaises(SystemExit):
            imp.read_decisions(clash, KNOWN)

    def test_sheet_without_a_decision_tab_exits(self):
        with self.assertRaises(SystemExit):
            imp.read_decisions(self.write({"Sheet1": [["P8814", "0000-n", "keep one", "Q1", ""]]}), KNOWN)

    def test_unknown_decision_and_keep_outside_group_exit(self):
        for row in (["P8814", "0000-n", "delete", "", ""], ["P8814", "0000-n", "keep one", "Q9", ""]):
            with self.assertRaises(SystemExit):
                imp.read_decisions(self.write({"Groups": [row]}), KNOWN)

    def test_workbook_tabs(self):
        s3 = [["", "", "", "0000-n", "", "", "", "", "keep one", "Q2", "n"],   # Target replaces Keep QID
              ["", "", "", "0001-n", "", "", "", "", "", "", ""]]              # empty Decision is skipped
        i3 = [["", "", "", "i1", "", "", "", "", "keep all", "Q3", ""]]        # keep all drops the Target
        p = self.write({"Synsets on several QIDs": s3, "ILIs on several QIDs": i3})
        self.assertEqual(imp.read_decisions(p, KNOWN), {("P8814", "0000-n"): ("keep one", "Q2", "n"),
                                                        ("P5063", "i1"): ("keep all", "", "")})

    def test_workbook_move_to_another_qid(self):
        ok = [["", "", "", "0000-n", "", "", "", "", "move to another QID", "Q9", "belongs on Q9"]]
        self.assertEqual(imp.read_decisions(self.write({"Synsets on several QIDs": ok}), KNOWN),
                         {("P8814", "0000-n"): ("move to another qid", "Q9", "belongs on Q9")})

    def test_workbook_move_without_target_or_with_target_inside_group_exits(self):
        for row in (["", "", "", "0000-n", "", "", "", "", "move to another QID", "", ""],
                   ["", "", "", "0000-n", "", "", "", "", "move to another QID", "Q1", ""]):
            with self.assertRaises(SystemExit):
                imp.read_decisions(self.write({"Synsets on several QIDs": [row]}), KNOWN)

    def test_workbook_unknown_target_exits(self):
        row = [["", "", "", "0000-n", "", "", "", "", "keep one", "Q9", ""]]
        with self.assertRaises(SystemExit):
            imp.read_decisions(self.write({"Synsets on several QIDs": row}), KNOWN)

    def test_review_tabs(self):
        i1 = [["", "", "", "0000-n", "i9", "", "", "Q7", "", "", "", "", "add it", "", "go"],
              ["", "", "", "0001-n", "i8", "", "", "Q8", "", "", "", "", "", "", ""]]
        s4 = [["", "", "", "Q123", "", "", "2", "", "keep one", "Q555", ""]]
        rel = [["", "", "", "is a kind of", "Q1", "", "Q2", "", "", "add the statement", "", ""]]
        p = self.write({"WordNet ILIs not on Wikidata": i1, "QIDs with several synsets": s4,
                        "Relations not on Wikidata": rel})
        self.assertEqual(imp.read_tabs(p, KNOWN_TABS, ALLOWED_TABS), {
            "i1": {("0000-n", "Q7"): ["add it", "", "go"]},
            "s4": {("Q123",): ["keep one", "Q555", ""]},
            "rel": {("Q1", "hypernym", "Q2"): ["add the statement", "", ""]},  # relation name maps to its code
        })

    def test_one_synset_on_two_items_takes_a_decision_per_item(self):
        i1 = [["", "", "", "0001-n", "i8", "", "", "Q8", "", "", "", "", "decide later", "", ""],
              ["", "", "", "0001-n", "i8", "", "", "Q9", "", "", "", "", "add it", "", ""]]
        self.assertEqual(imp.read_tabs(self.write({"WordNet ILIs not on Wikidata": i1}), KNOWN_TABS, ALLOWED_TABS),
                         {"i1": {("0001-n", "Q8"): ["decide later", "", ""], ("0001-n", "Q9"): ["add it", "", ""]}})

    def test_review_tabs_absent_when_sheet_has_none(self):
        p = self.write({"Groups": [["P8814", "0000-n", "keep one", "Q2", ""]]})
        self.assertEqual(imp.read_tabs(p, KNOWN_TABS, ALLOWED_TABS), {})

    def test_review_tabs_unknown_row_and_decision_exit(self):
        bad_key = {"QIDs with several synsets": [["", "", "", "Q999", "", "", "1", "", "keep one", "", ""]]}
        with self.assertRaises(SystemExit):
            imp.read_tabs(self.write(bad_key), KNOWN_TABS, ALLOWED_TABS)
        bad_action = {"WordNet ILIs not on Wikidata":
                      [["", "", "", "0000-n", "i9", "", "", "Q7", "", "", "", "", "delete it", "", ""]]}
        with self.assertRaises(SystemExit):
            imp.read_tabs(self.write(bad_action), KNOWN_TABS, ALLOWED_TABS)

    def test_review_tab_title_without_apostrophe(self):
        # the live sheet lost the apostrophe in "don't"; tab-title matching ignores punctuation
        row = [["", "", "", "Q321", "", "", "", "", "", "", "both fine", "", "ok"]]
        self.assertEqual(imp.read_tabs(self.write({"Synset ID and ILI dont match": row}), KNOWN_TABS, ALLOWED_TABS),
                         {"con": {("Q321",): ["both fine", "", "ok"]}})


if __name__ == "__main__":
    unittest.main()
