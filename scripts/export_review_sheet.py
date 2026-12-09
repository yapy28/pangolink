#!/usr/bin/env python3
"""
Build the review workbook (XLSX) that collaborators fill in via Google Sheets.

One row per duplicate group (a synset ID on P8814, an ILI on P5063), built from the same
data as the dashboard (keep_decisions.csv, source_crosscheck.csv, *_violations_final.csv).
Collaborators only touch the yellow columns: Decision, Keep QID, Note.
Every header has a hover note. Feed the filled sheet back with import_decisions.py.

Usage:
    python scripts/export_review_sheet.py [data/output/<date>]
Requires: pip install openpyxl
"""
import re
import sys
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_dashboard import CATEGORY_LABELS, build_rows, load_csv, load_fixes  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent

REASON = {
    "source": "Source repos name it", "decision": "Human decision: keep one", "decision_leave": "Human decision: keep all",
    "decision_remove": "Human decision: remove all", "decision_move": "Human decision: moved to another QID",
    "defer": "Human decision: decide later", "members_note": "Label is in synset members", "similarity_note": "Best similarity score",
    "label_in_members": "Label is in synset members", "label_in_definition": "Label appears in definition",
    "score": "Best label/definition score", "score_tie": "Tie - no clear winner", "fallback": "No evidence (first listed)",
}
ROLE = {"keep": "KEEP", "remove": "REMOVE", "valid": "VALID", "deferred": "DECIDE LATER", "unresolved": "UNRESOLVED"}

HEADER_NOTES = {
    "Property": "P8814 = the same WordNet synset ID is on several Wikidata items. P5063 = the same ILI (Interlingual Index) is on several items.",
    "Synset / ILI": "The duplicated value. Each group is one synset ID (P8814) or one ILI (P5063).",
    "WordNet definition": "What the WordNet synset means.",
    "WordNet members": "The words in the synset. WordNet groups synonyms, so a Wikidata item whose label is here is a good match.",
    "Category": "Automatic classification of the group, e.g. 'Different concepts' (neither item matches the synset) or 'Both in members' (polysemy).",
    "Wikidata items": "Every item that carries the value. KEEP = proposed to keep it, REMOVE = proposed to lose it, VALID = legitimate duplicate.",
    "Source repos say": "What english-wordnet / english-namenet map this value to. These are the original source of the mappings, the strongest evidence we have.",
    "Why this keep": "Why the proposal keeps this item. 'Tie' and 'No evidence' are weak: a human should look.",
    "Needs review?": "YES = the proposal rests on weak signals (no source QID and no clear winner). These rows are at the top: check them first.",
    "Decision": "keep one = only the item in 'Keep QID' keeps the value; it is removed from the others. keep all = valid duplicate, nothing is removed. remove all = the value belongs on none of these items; it is removed from all of them. decide later = not sure yet, nothing is removed. Empty = no decision, the proposal stands.",
    "Keep QID": "Only for 'keep one': the item that keeps the value (must be one of the items in the group). Prefilled with the current proposal; ignored for the other decisions.",
    "Note": "Why you decided this. Shown in the dashboard.",
}
GUIDE = [
    ("What this is", "Duplicate WordNet-to-Wikidata mappings (P8814 synset IDs, P5063 ILIs). Each row is one group of Wikidata items that share the same value."),
    ("What to do", "Go to 'Groups'. Rows with Needs review? = YES are at the top: start there. For each row pick a Decision, set Keep QID if you chose 'keep one', add a Note. Only the yellow columns are yours."),
    ("keep one", "Only one item is right. Put it in Keep QID; the value is removed from every other item in the group."),
    ("keep all", "All the items are right (a legitimate duplicate). Nothing is removed."),
    ("remove all", "None of the items is right. The value is removed from all of them and goes back on the backlog for a proper mapping later."),
    ("decide later", "Not sure yet. Nothing is removed; the row stays open."),
    ("Rule of thumb", "WordNet is a lumper, Wikidata is a splitter: synsets deliberately group synonyms, so a duplicate is often a legitimate synonym pair. When in doubt: keep all."),
    ("Redirects", "Keep redirects (e.g. Q272388 redirects to Q202526). Never remove the statement a redirect depends on."),
    ("Defunct / new items", "Wikidata has items for defunct names that WordNet picked up. New Wikidata IDs are taken with a grain of salt: prefer established items as the keep."),
    ("Different concepts", "If the items are genuinely different (cholestasis vs acholia), pick keep all and say so in the Note: we propose a WordNet-side synset split instead of removing anything."),
    ("Tabs", "Groups = every duplicate group, one row each, the only tab you edit. Decisions made so far are prefilled. Summary = counts."),
]


def lines(rows, group_value):
    out = []
    for r in sorted(rows, key=lambda x: x["q"]):
        label = f'{r["q"]} - {r["lab"]}' + (f' - {r["desc"]}' if r["desc"] else "")
        out.append(f'{label}  [{ROLE[r["role"]]}]')
    return "\n".join(out)


def build_groups(run_dir):
    p8814_raw = load_csv(run_dir / "p8814_violations_final.csv")
    p5063_raw = load_csv(run_dir / "p5063_violations_final.csv")
    seen, p5063 = set(), []
    for v in p5063_raw:  # the SPARQL join repeats each (QID, ILI) pair
        if (v["qid"], v["ili"]) not in seen:
            seen.add((v["qid"], v["ili"]))
            p5063.append(v)

    crosscheck = {(r["prop"], r["value"]): {"source_qids": [q for q in r["source_qids"].split("|") if q]}
                  for r in load_csv(run_dir / "source_crosscheck.csv")}
    kd = load_csv(run_dir / "keep_decisions.csv")
    reasons = {(r["prop"], r["value"]): r["reason"] for r in kd}
    dnotes = {(r["prop"], r["value"]): r.get("note", "") for r in kd}
    fixes8814 = load_fixes(run_dir / "quickstatements" / "p8814_fixes_quickstatements.txt")
    fixes5063 = load_fixes(run_dir / "quickstatements" / "p5063_fixes_quickstatements.txt")

    rows = {
        "P8814": build_rows(p8814_raw, fixes8814, "synset_id", "P8814", crosscheck, reasons, dnotes),
        "P5063": build_rows(p5063, fixes5063, "ili", "P5063", crosscheck, reasons, dnotes),
    }
    keys = {"P8814": [v["synset_id"] for v in p8814_raw], "P5063": [v["ili"] for v in p5063]}

    decisions = {}
    dpath = run_dir / "manual_review" / "decisions.csv"
    if dpath.exists():
        decisions = {(r["prop"], r["value"]): r for r in load_csv(dpath) if r.get("action")}

    groups = []
    for prop in ("P8814", "P5063"):
        by_value = defaultdict(list)
        for key, r in zip(keys[prop], rows[prop]):
            by_value[key].append(r)
        for value, rs in by_value.items():
            if not any(r["role"] in ("keep", "remove", "deferred", "unresolved") for r in rs) \
                    and (prop, value) not in decisions:
                continue  # all-valid groups need no decision
            keep = next((r["q"] for r in rs if r["role"] == "keep"), "") or \
                next((r["keep"] for r in rs if r["role"] == "remove"), "")
            first = rs[0]
            d = decisions.get((prop, value), {})
            groups.append({
                "prop": prop, "value": value, "sdef": first["sdef"], "mem": first["mem"],
                "cat": CATEGORY_LABELS.get(first["cat"], first["cat"]),
                "items": lines(rs, value),
                "source": ", ".join(first["src"]) if first["src"] else "(no QID in source repos)",
                "reason": REASON.get(first["reason"], first["reason"]) + (f' - {first["dnote"]}' if first["dnote"] else ""),
                "weak": "YES" if any(r["rev"] for r in rs) and d.get("action") not in
                    ("keep one", "keep all", "remove all", "move to another qid") else "",
                "action": d.get("action", ""), "keep_qid": d.get("keep_qid") or keep, "note": d.get("note", ""),
            })
    return groups


COLUMNS = [("Property", "prop", 10), ("Synset / ILI", "value", 16), ("WordNet definition", "sdef", 45),
           ("WordNet members", "mem", 30), ("Category", "cat", 28), ("Wikidata items", "items", 70),
           ("Source repos say", "source", 22), ("Why this keep", "reason", 28), ("Needs review?", "weak", 10),
           ("Decision", "action", 12), ("Keep QID", "keep_qid", 12), ("Note", "note", 40)]
INPUT_COLS = {"Decision", "Keep QID", "Note"}


def freeze_zip_dates(path):
    """xlsx is a zip; rewrite it with fixed entry dates so identical data gives an identical file."""
    with zipfile.ZipFile(path) as z:
        entries = [(i.filename, z.read(i.filename)) for i in z.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            if name == "docProps/core.xml":  # openpyxl stamps the save time here regardless of wb.properties
                data = re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*", rb"\g<1>2026-01-01T00:00:00Z", data)
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)


def add_note(cell, text):
    c = Comment(text, "Wordnet2Wikidata")
    c.width, c.height = 320, 140
    cell.comment = c


def write_groups(wb, title, groups):
    ws = wb.create_sheet(title)
    ws.append([c[0] for c in COLUMNS])
    for g in groups:
        ws.append([g[c[1]] for c in COLUMNS])
    grey, yellow = PatternFill("solid", fgColor="DDEBF7"), PatternFill("solid", fgColor="FFF2CC")
    for idx, (name, _, width) in enumerate(COLUMNS, start=1):
        head = ws.cell(row=1, column=idx)
        head.font = Font(bold=True)
        head.fill = yellow if name in INPUT_COLS else grey
        add_note(head, HEADER_NOTES[name])
        ws.column_dimensions[get_column_letter(idx)].width = width
        for row in range(2, ws.max_row + 1):
            cell = ws.cell(row=row, column=idx)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if name in INPUT_COLS:
                cell.fill = yellow
    dv = DataValidation(type="list", formula1='"keep one,keep all,remove all,decide later"', allow_blank=True,
                        showErrorMessage=True, errorTitle="Decision",
                        error="Pick keep one, keep all, remove all or decide later (or clear the cell).")
    ws.add_data_validation(dv)
    dv.add(f"J2:J{max(ws.max_row, 2)}")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def main(run_dir=None):
    if run_dir:
        run_dir = Path(run_dir)
    else:
        runs = sorted(p for p in (BASE_DIR / "data" / "output").glob("*")
                      if p.is_dir() and (p / "keep_decisions.csv").exists())
        if not runs:
            sys.exit("No data/output/*/ run with keep_decisions.csv found. Run the pipeline first.")
        run_dir = runs[-1]

    groups = build_groups(run_dir)
    weak = [g for g in groups if g["weak"]]

    wb = Workbook()
    guide = wb.active
    guide.title = "Read me"
    guide.column_dimensions["A"].width = 22
    guide.column_dimensions["B"].width = 110
    for k, v in GUIDE:
        guide.append([k, v])
    for row in guide.iter_rows():
        row[0].font = Font(bold=True)
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    write_groups(wb, "Groups", sorted(groups, key=lambda g: not g["weak"]))  # needs-review rows first

    summary = wb.create_sheet("Summary")
    summary.column_dimensions["A"].width = 38
    for k, v in [
        ("Groups needing a decision (all)", len(groups)),
        ("  of which need review", len(weak)),
        ("  P8814 groups", sum(g["prop"] == "P8814" for g in groups)),
        ("  P5063 groups", sum(g["prop"] == "P5063" for g in groups)),
        ("Already decided", sum(bool(g["action"]) for g in groups)),
        ("Run folder", run_dir.name),
    ]:
        summary.append([k, v])

    out = run_dir / "review_sheet.xlsx"
    fixed = datetime(2026, 1, 1)
    wb.properties.created = wb.properties.modified = fixed  # no clock in the file: it only changes with the data
    wb.save(out)
    freeze_zip_dates(out)
    print(f"Saved {out}: {len(groups)} groups, {len(weak)} need review")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
