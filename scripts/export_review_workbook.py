#!/usr/bin/env python3
"""
PangoLink review workbook: every review list of the dashboard in one .xlsx, one sheet tab per list.
Live as the Google Sheet "PangoLink Review Workbook"
(https://docs.google.com/spreadsheets/d/10SdnHpZoFOwB46yjKAvMDLzP0uh0bOXwKVpy07zQ-ag/edit), linked
from the dashboard header; after regenerating, refresh it with File -> Import -> Upload -> Replace
spreadsheet.

Tab names, statuses and the draft decisions come from assets/review.json, the same file the
dashboard (and later the review app) reads. Rows needing a decision come first. Only the yellow
columns (Decision, Target, Note) are for reviewers. Decisions already imported (manual_review/) are
prefilled in every tab's yellow columns, so a re-uploaded workbook never loses them.

Every tab's Decision / Target / Note columns are imported by import_decisions.py (CI pulls the live
sheet every 6 hours): the two duplicate-group tabs into manual_review/decisions.csv, the others into
their own manual_review/<tab>_decisions.csv (scripts/tab_decisions.py; today only "don't add" and
"both fine" change anything beyond the dashboard's decided counts).

Usage:
    python scripts/export_review_workbook.py [data/output/<run>]
Writes data/output/<run>/pangolink_review.xlsx
"""
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_review_sheet import build_groups, freeze_zip_dates  # noqa: E402
import tab_decisions  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent
REVIEW = json.loads((BASE_DIR / "assets" / "review.json").read_text(encoding="utf-8"))["tabs"]
MARK = {"needs": "⚠ Needs a decision", "wrong": "✗ Wrong", "fine": "✓ Fine as it is", "decided": "✓ Decided by a reviewer"}
ORDER = {"needs": 0, "wrong": 1, "fine": 2, "decided": 3}
YELLOW, HEAD = PatternFill("solid", fgColor="FFF2CC"), PatternFill("solid", fgColor="DDEBF7")
csv.field_size_limit(10_000_000)


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def qid(q):
    """A clickable QID (several QIDs separated by | stay plain text)."""
    if q and q.startswith("Q") and q[1:].isdigit():
        return f'=HYPERLINK("https://www.wikidata.org/wiki/{q}","{q}")'
    return q.replace("|", ", ") if q else ""


def ilink(i):
    """A clickable ILI (its CILI entry); joined values stay plain text."""
    return f'=HYPERLINK("https://globalwordnet.github.io/cili/{i}","{i}")' if re.fullmatch(r"i\d+", i or "") else (i or "")


def slink(s):
    """A clickable synset ID (its Open English WordNet entry); joined values stay plain text."""
    return f'=HYPERLINK("https://en-word.net/id/oewn-{s}","{s}")' if re.fullmatch(r"\d{8}-\w+", s or "") else (s or "")


def status(tab, st):
    label, marker, action = REVIEW[tab]["statuses"].get(st, [st, "needs", ""])
    return marker, label, action


def sheet(wb, tab, columns, data):
    """columns: [(header, width, note)]; data: [(marker, [values...], prefill)] sorted needs -> wrong -> fine."""
    t = REVIEW[tab]
    ws = wb.create_sheet(t["sheet"])
    head = ["Marker", "Status", "What to do"] + [c[0] for c in columns] + ["Decision", "Target", "Note"]
    widths = [20, 34, 40] + [c[1] for c in columns] + [24, 14, 40]
    ws.append(head)
    for marker, values, prefill in sorted(data, key=lambda d: ORDER[d[0]]):
        ws.append([MARK[marker]] + values + list(prefill or ("", "", "")))
    notes = {"Decision": "Pick one: " + " · ".join(t["decisions"]),
             "Target": "For keep one: which QID or ID stays. For move to another QID: the QID it moves to.",
             "Note": "Why you decided this."}
    notes.update({c[0]: c[2] for c in columns if c[2]})
    for i, name in enumerate(head, start=1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True)
        cell.fill = YELLOW if name in ("Decision", "Target", "Note") else HEAD
        if name in notes:
            cell.comment = Comment(notes[name], "PangoLink")
        ws.column_dimensions[get_column_letter(i)].width = widths[i - 1]
    for col in range(len(head) - 2, len(head) + 1):
        for r in range(2, ws.max_row + 1):
            ws.cell(row=r, column=col).fill = YELLOW
    dv = DataValidation(type="list", formula1='"' + ",".join(t["decisions"]) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"{get_column_letter(len(head) - 2)}2:{get_column_letter(len(head) - 2)}{max(ws.max_row, 2)}")
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = ws.dimensions
    return len(data), sum(1 for d in data if d[0] == "needs")


def build(run_dir):
    g = run_dir / "goals"
    tdec = tab_decisions.load(run_dir)  # decisions already imported, prefilled below
    wb = Workbook()
    readme = wb.active
    readme.title = "Read me"
    counts = {}

    def links(tab, fname, ili):
        data = []
        for r in rows(g / fname):
            m, label, action = status(tab, r["status"])
            data.append((m, [label, action, slink(r["synset_id"])] + ([ilink(r["ili"])] if ili else []) +
                         [r["members"], r["definition"], qid(r["qid"]), r["label"],
                          r["description"], r["wd_ids"].replace("|", ", "), r["other_items"].replace("|", ", ")],
                         tdec[tab].get((r["synset_id"], r["qid"]))))
        cols = [("Synset ID", 13, ""), *([("ILI", 10, "")] if ili else []), ("Words", 28, ""), ("Definition", 45, ""),
                ("QID", 12, "The item WordNet links the synset to"), ("Label", 22, ""),
                ("Description", 30, ""), ("Item already has", 16, ""), ("Already on", 18, "Other items carrying the ID")]
        counts[tab] = sheet(wb, tab, cols, data)

    def missing_in_wordnet(tab, fname, ili):
        exact_first, rest = [], []
        for r in rows(g / fname):
            m, label, action = status(tab, r["status"])
            words = [w.strip().lower() for w in r["members"].split(",") if w.strip()]
            exact = r["label"].strip().lower() in words
            row = (m, [label, action, qid(r["qid"]), r["label"], r["description"]] + ([ilink(r["ili"])] if ili else []) +
                   [slink(r["synset_id"]), r["members"], "yes" if exact else "", r["definition"], qid(r["repo_qids"])],
                   tdec[tab].get((r["qid"], r["synset_id"] if tab == "s2" else r["ili"])))
            (exact_first if exact else rest).append(row)
        cols = [("QID", 12, ""), ("Label", 22, ""), ("Description", 30, ""), *([("ILI on the item", 12, "")] if ili else []),
                ("Synset ID", 13, ""), ("Words", 28, ""),
                ("Label in words", 10, "The item's label is one of the synset's words: the strongest signal, exact matches first"),
                ("Definition", 45, ""), ("WordNet links it to", 14, "")]
        counts[tab] = sheet(wb, tab, cols, exact_first + rest)  # stable sort keeps this order within a marker

    def duplicates(tab, prop):
        data = []
        for x in build_groups(run_dir):
            if x["prop"] != prop:
                continue
            decided = x["action"] in ("keep one", "keep all", "remove all", "move to another qid")
            m = "needs" if x["weak"] or x["action"] == "decide later" else ("decided" if decided else "wrong")
            # decided rows: Status carries the decision itself, What to do its note (Marker already says
            # "Decided by a reviewer"); proposals keep who made the call and the evidence behind it
            label = {"move to another qid": "move to another QID"}.get(x["action"], x["action"]) if decided \
                else ("Weak proposal" if x["weak"] else "Proposal")
            what = x["note"] if decided else x["reason"]
            data.append((m, [label, what, slink(x["value"]) if prop == "P8814" else ilink(x["value"]), x["mem"], x["sdef"], x["items"], x["source"]],
                         (x["action"], x["keep_qid"] if x["action"] in ("keep one", "move to another qid") else "", x["note"])))
        cols = [("Synset ID" if prop == "P8814" else "ILI", 13, ""), ("Words", 28, ""), ("Definition", 45, ""),
                ("Wikidata items", 60, "Every item carrying the ID; KEEP / REMOVE is the current proposal"),
                ("WordNet says", 20, "The QID WordNet itself links")]
        counts[tab] = sheet(wb, tab, cols, data)

    def several_synsets():
        by = defaultdict(list)
        for r in rows(g / "s4_one_item_many_synsets.csv"):
            by[r["qid"]].append(r)
        data = []
        for q, rs in by.items():
            m, label, action = status("s4", rs[0]["status"])
            ids = "\n".join(f'{r["synset_id"]}  {r["members"]}{"  [suggest " + r["suggest"] + "]" if r["suggest"] else ""}'
                            f'{"  [also on another QID]" if r["also_in_s3"] else ""}' for r in rs)
            data.append((m, [label, action, qid(q), rs[0]["label"], rs[0]["description"], len(rs), ids],
                         tdec["s4"].get((q,))))
        counts["s4"] = sheet(wb, "s4", [("QID", 12, ""), ("Label", 22, ""), ("Description", 30, ""),
                                        ("IDs", 6, ""), ("Its synset IDs", 70, "")], data)

    def several_ilis():
        by = defaultdict(dict)
        for r in rows(run_dir / "p5063_violations_final.csv"):
            if r["violation_type"] == "single_value":
                by[r["qid"]][r["ili"]] = r
        data = [("needs", ["Item has several ILIs", "Decide which ILI fits the item", qid(q), next(iter(v.values()))["wikidata_label"],
                           next(iter(v.values()))["wikidata_description"], len(v),
                           "\n".join(f'{i}  {r["synset_members"]}' for i, r in v.items())], tdec["i4"].get((q,)))
                for q, v in by.items()]
        counts["i4"] = sheet(wb, "i4", [("QID", 12, ""), ("Label", 22, ""), ("Description", 30, ""), ("ILIs", 6, ""),
                                        ("Its ILIs", 70, "")], data)

    def consistency():
        data = []
        for r in rows(g / "consistency.csv"):
            m, label, action = status("con", r["status"])
            data.append((m, [label, action, qid(r["qid"]), r["label"], r["description"], r["p8814"].replace("|", ", "),
                             r["p5063"].replace("|", ", "), r["cili_ili_for_p8814"].replace("|", ", "),
                             r["cili_synset_for_p5063"].replace("|", ", ")], tdec["con"].get((r["qid"],))))
        counts["con"] = sheet(wb, "con", [("QID", 12, ""), ("Label", 22, ""), ("Description", 30, ""),
                                          ("Synset ID on item", 14, ""), ("ILI on item", 12, ""),
                                          ("CILI: ILI for that synset ID", 16, ""), ("CILI: synset ID for that ILI", 16, "")], data)

    def relations():
        rdir = run_dir / "relations"
        if not (rdir / "summary.json").exists():
            return
        summary = json.loads((rdir / "summary.json").read_text(encoding="utf-8"))
        linked = {(l["from_qid"], l["to_qid"]) for l in rows(rdir / "wikidata_links.csv")}
        names = {"instance_hypernym": "is an instance of", "hypernym": "is a kind of", "mero_part": "has as a part",
                 "mero_member": "has as a member", "mero_substance": "is made of"}
        top = {rel: ", ".join(f'{summary["labels"].get(k.split()[0], k)} ({k.split()[0]})' for k, _ in x["top"][:2])
               for rel, x in summary["relations"].items()}
        data = [("needs", ["Not linked on Wikidata", "Decide whether Wikidata should state it", names[p["relation"]],
                           qid(p["from_qid"]), p["from_words"].split("|")[0], qid(p["to_qid"]), p["to_words"].split("|")[0],
                           top[p["relation"]]], tdec["rel"].get((p["from_qid"], p["relation"], p["to_qid"])))
                for p in rows(rdir / "pairs.csv") if (p["from_qid"], p["to_qid"]) not in linked]
        counts["rel"] = sheet(wb, "rel", [("WordNet relation", 18, ""), ("A", 12, ""), ("A is", 24, ""), ("B", 12, ""),
                                          ("B is", 24, ""), ("Wikidata usually links such pairs with", 40,
                                                            "The most common properties for already-linked pairs of this relation")], data)

    def removals():
        """Every removal line the rules prepared, one row each, weakest rule first.

        Unlike the other tabs these rows are proposals, not questions: blank lets the line run
        with the batch, "keep it" drops it, "decide later" parks it (both are vetoes, see
        tab_decisions.VETOES). Words/definition/labels come from the run, so the pair can be
        judged without leaving the sheet.
        """
        syn, labels, notes = {}, {}, {}
        for fname, prop in (("p8814_violations_final.csv", "P8814"), ("p5063_violations_final.csv", "P5063")):
            for r in rows(run_dir / fname):
                if r.get("synset_id"):
                    syn.setdefault(r["synset_id"], (r.get("synset_members", ""), r.get("synset_definition", "")))
                    if r.get("categorization_notes"):
                        notes.setdefault((prop, r["synset_id"]), r["categorization_notes"])
                if r.get("qid") and r.get("wikidata_label"):
                    labels.setdefault(r["qid"], r["wikidata_label"])
        dump = run_dir / "wikidata_wordnet_links.csv"
        if dump.exists():  # only a local refresh writes it; CI runs without
            for r in rows(dump):
                if r.get("entity_label"):
                    labels.setdefault(r["qid"], r["entity_label"])
        weak = {"similarity_note", "score", "score_tie", "fallback"}
        prio = {"similarity_note": 0, "defer": 1, "score_tie": 2, "score": 3, "fallback": 4,
                "members_note": 5, "source": 6}
        data = []
        for r in sorted((x for x in rows(run_dir / "keep_decisions.csv") if not x["reason"].startswith("decision")),
                        key=lambda x: (prio.get(x["reason"], 9), x["prop"], x["value"])):
            _, label, action = status("rem", "weak" if r["reason"] in weak else "heuristic")
            words, definition = syn.get(r["value"], ("", ""))
            for q in filter(None, r["remove_qids"].split("|")):
                data.append(("needs", [label, action, r["prop"],
                                       slink(r["value"]) if r["prop"] == "P8814" else ilink(r["value"]),
                                       words, definition, qid(q), labels.get(q, ""),
                                       qid(r["keep_qid"]), labels.get(r["keep_qid"], ""), r["reason"],
                                       r["note"] or notes.get((r["prop"], r["value"]), "")],
                             tdec["rem"].get((r["prop"], r["value"], q))))
        counts["rem"] = sheet(wb, "rem", [
            ("Property", 9, ""), ("Value", 14, ""), ("Words", 28, ""), ("Definition", 45, ""),
            ("Remove from", 12, "The item this line removes the statement from"),
            ("Remove from label", 26, ""), ("Keep", 12, "The item that keeps the ID"),
            ("Keep label", 26, ""),
            ("Reason", 18, "How the keep was chosen: source = WordNet's own link; members = the label is one of the synset's words; similarity / score = weak"),
            ("Heuristic note", 40, "What the rule saw")], data)

    links("s1", "s1_missing_on_wikidata.csv", ili=False)
    missing_in_wordnet("s2", "s2_missing_in_repos.csv", ili=False)
    duplicates("s3", "P8814")
    several_synsets()
    consistency()
    links("i1", "i1_missing_on_wikidata.csv", ili=True)
    missing_in_wordnet("i2", "i2_missing_in_repos.csv", ili=True)
    duplicates("i3", "P5063")
    several_ilis()
    relations()
    removals()

    readme.append(["PangoLink review workbook", "Every review list of the dashboard (https://yapy28.github.io/pangolink/), one tab each."])
    readme.append(["How to use", "Only the yellow columns are for you: Decision (dropdown), Target, Note. Rows needing a decision come first. "
                   "Decisions are imported on the next 6-hourly run; nothing reaches Wikidata until you run the QuickStatements batch."])
    readme.append([])
    readme.append(["Tab", "What it asks", "Decisions", "Rows", "Need a decision"])
    for tab, (n, needs) in counts.items():
        t = REVIEW[tab]
        readme.append([t["sheet"], t["question"], " · ".join(t["decisions"]), n, needs])
    readme.column_dimensions["A"].width = 32
    readme.column_dimensions["B"].width = 80
    readme.column_dimensions["C"].width = 60
    for row in readme.iter_rows():
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for c in readme[1] + readme[4]:
        c.font = Font(bold=True)

    out = run_dir / "pangolink_review.xlsx"
    wb.save(out)
    freeze_zip_dates(out)
    print(f"Saved {out}")
    for tab, (n, needs) in counts.items():
        print(f"  {REVIEW[tab]['sheet']:32} {n:>7,} rows, {needs:>6,} need a decision")


if __name__ == "__main__":
    run = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted(
        p for p in (BASE_DIR / "data" / "output").glob("*") if (p / "goals").exists())[-1]
    build(run)
