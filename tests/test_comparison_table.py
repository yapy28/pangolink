import unittest

from tests import _paths  # noqa: F401
import build_comparison_table as bct


def wd(qid, ili="", ssid=""):
    return {"entity_uri": "", "qid": qid, "entity_label": "x", "entity_description": "", "ili": ili, "ssid": ssid}


class WikidataIndexTests(unittest.TestCase):
    def test_item_with_both_properties_keeps_both(self):
        idx = bct.build_wikidata_index([wd("Q1", ili="i1"), wd("Q1", ssid="00001-n")])
        self.assertEqual((idx["Q1"]["wd_ili"], idx["Q1"]["wd_ssid"]), ("i1", "00001-n"))

    def test_several_values_are_joined(self):
        idx = bct.build_wikidata_index([wd("Q1", ssid="00002-n"), wd("Q1", ssid="00001-n")])
        self.assertEqual(idx["Q1"]["wd_ssid"], "00001-n|00002-n")

    def test_flags_match_any_value(self):
        row = {"synset_id": "00002-n", "ili": "i1", "wd_ssid": "00001-n|00002-n", "wd_ili": "i1", "qid": "Q1"}
        flags = bct.compute_flags(row)
        self.assertEqual((flags["flag_match_ssid_exact"], flags["flag_match_ili_exact"]), ("1", "1"))


if __name__ == "__main__":
    unittest.main()
