import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from tests import _paths  # noqa: F401
import generate_proposals_v2 as gp
import import_decisions as imp
import tab_decisions as td

KEEP_HEAD = "prop,value,keep_qid,reason,remove_qids,note\n"
REM_HEAD = "prop,value,remove_qid,action,target,note\n"
REM_COLS = ["Marker", "Status", "What to do", "Property", "Value", "Remove from", "Remove from label",
            "Keep", "Keep label", "Reason", "Heuristic note", "Decision", "Target", "Note"]


class RemVetoesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name)
        (self.run / "manual_review").mkdir()
        g = self.run / "goals"
        g.mkdir()
        for name, head in (("s1_missing_on_wikidata.csv", "synset_id\n"), ("i1_missing_on_wikidata.csv", "synset_id\n"),
                           ("s2_missing_in_repos.csv", "qid,synset_id\n"), ("i2_missing_in_repos.csv", "qid,ili\n"),
                           ("s4_one_item_many_synsets.csv", "qid\n"), ("consistency.csv", "qid\n")):
            (g / name).write_text(head)
        (self.run / "keep_decisions.csv").write_text(KEEP_HEAD +
            "P8814,01939312-n,Q134912,similarity_note,Q21155,\n"
            "P8814,00123481-n,Q2252077,decision_move,Q2992372|Q206989,\n")

    def vetoes(self, rows):
        (self.run / "manual_review" / "rem_decisions.csv").write_text(REM_HEAD + "".join(rows))
        return gp.load_rem_vetoes(self.run)

    def test_keep_it_and_decide_later_veto_the_line(self):
        v = self.vetoes(["P8814,01939312-n,Q21155,keep it,,\n",
                         "P5063,i92706,Q315796,decide later,,\n",
                         "P8814,00058822-n,Q18351973,remove it,,\n",
                         "P8814,00426281-n,Q240126,,,\n"])
        self.assertEqual(v, {("P8814", "01939312-n", "Q21155"), ("P5063", "i92706", "Q315796")})

    def test_missing_file_vetoes_nothing(self):
        self.assertEqual(gp.load_rem_vetoes(self.run), set())

    def test_only_the_vetoed_line_is_dropped(self):
        lines = ['-Q21155|P8814|"01939312-n"',
                 '-Q135413|P8814|"01938036-n" /* keep Q30092 */',
                 'Q2252077|P8814|"00123481-n"|S248|Q142136596']
        out = gp.drop_vetoed_removals(lines, {("P8814", "01939312-n", "Q21155")})
        self.assertEqual(out, lines[1:])

    def test_known_keys_cover_only_heuristic_lines(self):
        self.assertEqual(td.known_keys(self.run)["rem"], {("P8814", "01939312-n", "Q21155")})

    def test_a_keep_it_typed_in_the_sheet_drops_the_line(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "Removals to confirm"
        ws.append(REM_COLS)
        ws.append(["", "", "", "P8814", "01939312-n", "Q21155", "", "Q134912", "",
                   "similarity_note", "", "keep it", "", ""])
        path = self.run / "workbook.xlsx"
        wb.save(path)
        tabs = imp.read_tabs(path, td.known_keys(self.run),
                             {"rem": {"remove it", "keep it", "decide later"}})
        self.assertEqual(tabs["rem"], {("P8814", "01939312-n", "Q21155"): ["keep it", "", ""]})
        self.assertEqual(gp.drop_vetoed_removals(['-Q21155|P8814|"01939312-n"'], set(tabs["rem"])), [])


if __name__ == "__main__":
    unittest.main()
