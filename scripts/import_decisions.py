#!/usr/bin/env python3
"""
Turn the filled review sheet into manual_review/decisions.csv.

Download the Google Sheet as .xlsx (File -> Download) and pass it in - or let CI do it: the
update-dashboard workflow pulls the live review sheet every 6 hours. Group decisions go to
manual_review/decisions.csv, read from the review workbook's "Synsets on several QIDs" /
"ILIs on several QIDs" tabs (and, from older sheets, the 'Groups' tab). Every other review tab
lands in its own manual_review/<tab>_decisions.csv (schema and effects: scripts/tab_decisions.py).
Rows with an empty Decision are ignored; the old words keep / leave / remove / defer are accepted
and rewritten to the new ones. Validates every row against the real duplicate groups and tab rows.

Usage:
    python scripts/import_decisions.py review_sheet.xlsx [data/output/<date>]
Requires: pip install openpyxl
"""
import csv
import json
import sys
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tab_decisions  # noqa: E402
from export_review_sheet import BASE_DIR, build_groups  # noqa: E402
from generate_proposals_v2 import DECISION_ACTIONS, normalize_action  # noqa: E402

TABS = ("Groups", "Review queue", "All groups")  # the last two: sheets exported before the single tab
GROUP_TABS = {"Synsets on several QIDs": ("P8814", "Synset ID"),  # the live PangoLink Review
              "ILIs on several QIDs": ("P5063", "ILI")}          # Workbook: property + value column
REVIEW_TABS = {  # every other review tab -> (tab, workbook columns that make up the row key)
    "WordNet synsets not on Wikidata": ("s1", ("From", "Synset ID")),
    "WordNet ILIs not on Wikidata": ("i1", ("From", "Synset ID")),
    "Wikidata synsets not in WordNet": ("s2", ("QID", "Synset ID")),
    "Wikidata ILIs not in WordNet": ("i2", ("QID", "ILI on the item")),
    "QIDs with several synsets": ("s4", ("QID",)),
    "QIDs with several ILIs": ("i4", ("QID",)),
    "Synset ID and ILI don't match": ("con", ("QID",)),
    "Relations not on Wikidata": ("rel", ("A", "WordNet relation", "B")),
}
SRC_R = {"Open English WordNet": "OEWN", "Open English Namenet": "OENN"}  # the workbook spells sources out
REL_R = {"is an instance of": "instance_hypernym", "is a kind of": "hypernym", "has as a part": "mero_part",
         "has as a member": "mero_member", "is made of": "mero_substance"}


def _norm(title):
    """Sheet tab titles can lose punctuation in Google Sheets (the apostrophe in "don't"): compare without it."""
    return "".join(c for c in title.lower() if c.isalnum())


def read_decisions(xlsx, known):
    """(prop, value) -> (action, keep_qid, note) from the sheet; exits on any invalid row."""
    decided = {}
    wb = load_workbook(xlsx, read_only=True, data_only=True)
    tabs = TABS + tuple(GROUP_TABS)
    present = {_norm(t): t for t in wb.sheetnames}
    if not any(_norm(t) in present for t in tabs):  # never write an empty decisions.csv over the real one
        sys.exit(f"No decision tab in the sheet (expected the review workbook tabs or 'Groups'); found {wb.sheetnames}")
    for title in tabs:
        sheet_title = present.get(_norm(title))
        if not sheet_title:
            continue
        rows = wb[sheet_title].iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(rows)]
        if title in GROUP_TABS:  # the review workbook: the property is the tab's, Target replaces Keep QID
            tab_prop, value_col, keep_col = GROUP_TABS[title][0], GROUP_TABS[title][1], "Target"
            idx = {h: head.index(h) for h in (value_col, "Decision", keep_col, "Note")}
        else:
            tab_prop, value_col, keep_col = None, "Synset / ILI", "Keep QID"
            idx = {h: head.index(h) for h in ("Property", value_col, "Decision", keep_col, "Note")}
        for r in rows:
            r = list(r) + [None] * len(head)  # exports trim empty trailing cells
            action = normalize_action(str(r[idx["Decision"]] or ""))
            if not action:
                continue
            prop = tab_prop or str(r[idx["Property"]]).strip()
            value = str(r[idx[value_col]]).strip()
            keep, note = str(r[idx[keep_col]] or "").strip(), str(r[idx["Note"]] or "").strip()
            if action not in DECISION_ACTIONS:
                sys.exit(f"{title}: {prop} {value}: unknown decision '{action}'")
            group = known.get((prop, value))
            if group is None:
                sys.exit(f"{title}: {prop} {value} is not a known duplicate group")
            if action == "keep one" and keep not in group["items"]:
                sys.exit(f"{title}: {prop} {value}: Keep QID '{keep}' is not one of the group's items")
            if action == "move to another qid":
                if not (keep.startswith("Q") and keep[1:].isdigit()):
                    sys.exit(f"{title}: {prop} {value}: 'move to another QID' needs the target QID in Target")
                if keep in group["items"]:
                    sys.exit(f"{title}: {prop} {value}: target {keep} is one of the group's items - pick 'keep one'")
            if action not in ("keep one", "move to another qid"):
                keep = ""
            if (prop, value) in decided and decided[(prop, value)] != (action, keep, note):
                sys.exit(f"{prop} {value} appears twice with different decisions; fix the sheet")
            decided[(prop, value)] = (action, keep, note)
    return decided


def read_tabs(xlsx, known, allowed):
    """{tab: {key: [action, target, note]}} from the review workbook's other tabs; exits on any invalid row.

    Tabs missing from the sheet are missing from the result; a tab present in the sheet is always
    included, with an empty dict when nobody decided anything (that clears its decision file).
    known: {tab: set of row keys}; allowed: {tab: set of decisions, from assets/review.json}.
    """
    wb = load_workbook(xlsx, read_only=True, data_only=True)
    out = {}
    present = {_norm(t): t for t in wb.sheetnames}
    for title, (tab, key_cols) in REVIEW_TABS.items():
        sheet_title = present.get(_norm(title))
        if not sheet_title:
            continue
        rows = wb[sheet_title].iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(rows)]
        idx = {h: head.index(h) for h in (*key_cols, "Decision", "Target", "Note")}
        decided = {}
        for r in rows:
            r = list(r) + [None] * len(head)  # exports trim empty trailing cells
            action = normalize_action(str(r[idx["Decision"]] or ""))
            if not action:
                continue
            key = []
            for col in key_cols:  # "From" and "WordNet relation" show names, the files hold codes
                v = str(r[idx[col]] or "").strip()
                key.append(SRC_R.get(v, v) if col == "From" else REL_R.get(v, v) if col == "WordNet relation" else v)
            key = tuple(key)
            entry = [action, str(r[idx["Target"]] or "").strip(), str(r[idx["Note"]] or "").strip()]
            if key not in known.get(tab, set()):
                sys.exit(f"{title}: {key} is not a known row of this tab")
            if action not in allowed.get(tab, set()):
                sys.exit(f"{title}: {key}: unknown decision '{action}'")
            if key in decided and decided[key] != entry:
                sys.exit(f"{title}: {key} appears twice with different decisions; fix the sheet")
            decided[key] = entry
        out[tab] = decided
    return out


def main(xlsx, run_dir=None):
    if run_dir:
        run_dir = Path(run_dir)
    else:
        runs = sorted(p for p in (BASE_DIR / "data" / "output").glob("*") if (p / "keep_decisions.csv").exists())
        run_dir = runs[-1]
    decided = read_decisions(xlsx, {(g["prop"], g["value"]): g for g in build_groups(run_dir)})

    out = run_dir / "manual_review" / "decisions.csv"
    out.parent.mkdir(exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["prop", "value", "action", "keep_qid", "note"])
        for (prop, value), (action, keep, note) in sorted(decided.items()):
            w.writerow([prop, value, action, keep, note])
    print(f"Wrote {out}: {len(decided)} decisions")

    allowed = {t: {d.lower() for d in v["decisions"]}
               for t, v in json.loads((BASE_DIR / "assets" / "review.json").read_text(encoding="utf-8"))["tabs"].items()}
    for tab, decisions in read_tabs(xlsx, tab_decisions.known_keys(run_dir), allowed).items():
        path = run_dir / "manual_review" / f"{tab}_decisions.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([*tab_decisions.TABS[tab], "action", "target", "note"])
            for key in sorted(decisions):
                w.writerow([*key, *decisions[key]])
        print(f"Wrote {path}: {len(decisions)} decisions")
    print("Now re-run: python scripts/run_pipeline.py --from proposals")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
