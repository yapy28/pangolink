#!/usr/bin/env python3
"""
QuickStatements from the per-tab reviewer decisions.

The duplicate-group decisions (decisions.csv: s3, i3, s4, i4) are already turned into
QuickStatements by generate_proposals_v2.py. The per-tab lists answer different
questions, and until now nothing acted on their answers:

    s1  "add it"                    -> add P8814 <synset_id> to the row's item
    i1  "add it"                    -> add P5063 <ili> to the row's item
    s2  "wrong on wikidata: remove" -> remove the P8814 statement carrying <synset_id>
    i2  "wrong on wikidata: remove" -> remove the P5063 statement carrying <ili>

"propose to wordnet" is a WordNet-side change (the synset's wikidata: line in OEWN),
not a Wikidata edit; "don't add", "both fine" and "decide later" change nothing here.

Writes quickstatements/tab_decisions_quickstatements.txt with removals first, then
additions, so a swap (wrong pair off, right pair on) runs correctly in one batch.
Lines already prepared by generate_proposals_v2.py or moves.txt are left out.
Nothing in the file has been sent anywhere.

Usage: python scripts/export_tab_quickstatements.py <run_dir>
"""
import csv
import re
import sys
from pathlib import Path

import tab_decisions as td

BASE_DIR = Path(__file__).resolve().parent.parent
OEWN_ITEM = "Q142136596"  # Open English WordNet: the source every prepared statement cites

ADD_ACTIONS = {"add it"}
REMOVE_ACTIONS = {"wrong on wikidata: remove"}


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def existing_statements(qs_dir):
    """(op, qid, prop, value) already prepared in any other QuickStatements file."""
    seen = set()
    for path in Path(qs_dir).glob("*.txt"):
        if path.name == "tab_decisions_quickstatements.txt":
            continue
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = re.sub(r"/\*.*?\*/", "", line).strip().strip('"')
                if not line or line.startswith("#"):
                    continue
                op = "-" if line.startswith("-") else "+"
                parts = line.lstrip("-").split("|")
                if len(parts) < 3:
                    continue
                seen.add((op, parts[0], parts[1], parts[2].strip('"')))
    return seen


def main(run_dir):
    run_dir = Path(run_dir)
    decided = td.load(run_dir)
    goals = run_dir / "goals"
    s1_rows = {(r["synset_id"], r["qid"]): r for r in rows(goals / "s1_missing_on_wikidata.csv")} if (goals / "s1_missing_on_wikidata.csv").exists() else {}
    i1_rows = {(r["synset_id"], r["qid"]): r for r in rows(goals / "i1_missing_on_wikidata.csv")} if (goals / "i1_missing_on_wikidata.csv").exists() else {}

    removals, additions = [], []
    for (synset_id, qid), (action, _target, _note) in decided["s1"].items():
        if action.strip().lower() in ADD_ACTIONS and (synset_id, qid) in s1_rows:
            additions.append((qid, "P8814", synset_id))
    for (synset_id, qid), (action, _target, _note) in decided["i1"].items():
        if action.strip().lower() in ADD_ACTIONS and (synset_id, qid) in i1_rows:
            additions.append((qid, "P5063", i1_rows[(synset_id, qid)]["ili"]))
    for (qid, synset_id), (action, _target, _note) in decided["s2"].items():
        if action.strip().lower() in REMOVE_ACTIONS:
            removals.append((qid, "P8814", synset_id))
    for (qid, ili), (action, _target, _note) in decided["i2"].items():
        if action.strip().lower() in REMOVE_ACTIONS:
            removals.append((qid, "P5063", ili))

    already = existing_statements(run_dir / "quickstatements")
    removals = sorted({r for r in removals if ("-",) + r not in already})
    additions = sorted({a for a in additions if ("+",) + a not in already})

    out = run_dir / "quickstatements" / "tab_decisions_quickstatements.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("# QuickStatements from the per-tab reviewer decisions\n")
        f.write('# Format: -QID|PROP|"value"  remove that statement;\n')
        f.write(f'#         QID|PROP|"value"|S248|{OEWN_ITEM}  add it, stated in Open English WordNet\n')
        f.write("# Removals come first so a swap runs in one batch. 'propose to wordnet' is a\n")
        f.write("# WordNet-side change (the wikidata: line), not a Wikidata edit, and is not here.\n")
        f.write(f"# Nothing here has been sent.\n\n")
        for qid, prop, value in removals:
            f.write(f'-{qid}|{prop}|"{value}"\n')
        if removals and additions:
            f.write("\n")
        for qid, prop, value in additions:
            f.write(f'{qid}|{prop}|"{value}"|S248|{OEWN_ITEM}\n')

    print(f"Wrote {out}: {len(removals)} removals, {len(additions)} additions")
    return removals, additions


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1])
