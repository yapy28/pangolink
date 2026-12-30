#!/usr/bin/env python3
"""
Reviewer decisions for every review tab except the duplicate groups (those live in
manual_review/decisions.csv). import_decisions.py writes these files from the review
workbook; generate_dashboard.py reads them to mark decided rows, count them on the
overview card and drop vetoed rows from the prepared QuickStatements; export_review_workbook.py
prefills the workbook's yellow columns from them.

One CSV per tab in <run>/manual_review/, keyed like the tab's rows:
    s1, i1: synset_id,qid,action,target,note              one row per WordNet link (a synset can link to several items)
    s2:     qid,synset_id,action,target,note            one row per Wikidata statement
    i2:     qid,ili,action,target,note
    s4, i4, con: qid,action,target,note                one row per item
    rel:    from_qid,relation,to_qid,action,target,note one row per WordNet relation
    rem:    prop,value,remove_qid,action,target,note    one row per prepared removal line
A tab whose file is absent has no decisions; a present-but-empty file clears them
(a wiped Decision cell in the sheet un-decides the row on the next import).

What the decisions do today: every decision marks its row "Decided by a reviewer" on the
dashboard; "don't add" (s1/i1) and "both fine" (con) additionally remove the row's prepared
QuickStatements add; "add it" (s1/i1) and "wrong on wikidata: remove" (s2/i2) become
QuickStatements in export_tab_quickstatements.py. WordNet proposals (the synset's
wikidata: line) and relation statements are still future work.
"""
import csv
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

TABS = {  # tab -> key columns of its decision file
    "s1": ("synset_id", "qid"),
    "i1": ("synset_id", "qid"),
    "s2": ("qid", "synset_id"),
    "i2": ("qid", "ili"),
    "s4": ("qid",),
    "i4": ("qid",),
    "con": ("qid",),
    "rel": ("from_qid", "relation", "to_qid"),
    "rem": ("prop", "value", "remove_qid"),
}

# decisions that remove a row's prepared QuickStatements add (per tab)
VETOES = {"s1": {"don't add"}, "i1": {"don't add"}, "con": {"both fine"}, "rem": {"keep it", "decide later"}}


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load(run_dir):
    """{tab: {key: [action, target, note]}} from manual_review/<tab>_decisions.csv."""
    out = {}
    for tab, keys in TABS.items():
        path = Path(run_dir) / "manual_review" / f"{tab}_decisions.csv"
        decisions = {}
        if path.exists():
            for r in rows(path):
                if r.get("action"):
                    decisions[tuple(r[k] for k in keys)] = [r["action"], r.get("target", ""), r.get("note", "")]
        out[tab] = decisions
    return out


def known_keys(run_dir):
    """{tab: set of row keys} from the run's goal tables, for import validation."""
    run_dir, g = Path(run_dir), Path(run_dir) / "goals"
    keys = {tab: set() for tab in TABS}
    for tab, fname in (("s1", "s1_missing_on_wikidata.csv"), ("i1", "i1_missing_on_wikidata.csv")):
        keys[tab] = {(r["synset_id"], r["qid"]) for r in rows(g / fname)}
    keys["s2"] = {(r["qid"], r["synset_id"]) for r in rows(g / "s2_missing_in_repos.csv")}
    keys["i2"] = {(r["qid"], r["ili"]) for r in rows(g / "i2_missing_in_repos.csv")}
    keys["s4"] = {(r["qid"],) for r in rows(g / "s4_one_item_many_synsets.csv")}
    keys["con"] = {(r["qid"],) for r in rows(g / "consistency.csv")}
    rel = run_dir / "relations" / "pairs.csv"
    if rel.exists():
        keys["rel"] = {(r["from_qid"], r["relation"], r["to_qid"]) for r in rows(rel)}
    p = run_dir / "p5063_violations_final.csv"
    if p.exists():  # i4: one decision per item with several ILIs
        keys["i4"] = {(r["qid"],) for r in rows(p) if r["violation_type"] == "single_value"}
    keep = run_dir / "keep_decisions.csv"
    if keep.exists():  # rem: one decision per prepared removal line, heuristics only
        keys["rem"] = {(r["prop"], r["value"], q) for r in rows(keep) if not r["reason"].startswith("decision")
                       for q in filter(None, r["remove_qids"].split("|"))}
    return keys
