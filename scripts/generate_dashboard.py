#!/usr/bin/env python3
"""
Generate the single static HTML dashboard for the P5063 / P8814 constraint-violation work.

Reads the CSV / QuickStatements outputs in data/output/<run>/ and embeds every row
(no sampling) into one self-contained HTML file with searchable, sortable, filterable
scroll-box tables, a dark mode and a sticky tab bar.

Replaces the former generate_dashboard.py (old layout) and generate_comprehensive_dashboard.py.

Usage:
    python scripts/generate_dashboard.py [data/output/<date>]

Without an argument the latest run under data/output/ that contains
p8814_violations_final.csv is rendered, so the dashboard stays current:
re-run the pipeline scripts, then re-run this one.
"""
import csv
import glob
import json
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_proposals_v2 import WEAK_REASONS  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "data" / "output" / "20261101"
IMPORT_DIR = BASE_DIR / "data" / "output" / "20260816"
DASHBOARD_PATH = BASE_DIR / "index.html"  # repo root = stable GitHub Pages URL

# Categories where neither QID matches the synset. If the source repos don't back the keep choice
# either, the decision rests on weak signals -> human review first.
REVIEW_CATEGORIES = {"DIFFERENT_CONCEPTS", "MULTIPLE_QIDS_WITH_MISMATCHES"}

CATEGORY_LABELS = {
    "ONE_IN_MEMBERS_DESC_MISMATCH": "One QID in synset members, definition mismatch",
    "DIFFERENT_CONCEPTS": "Different concepts (neither in members)",
    "MULTIPLE_QIDS_WITH_MISMATCHES": "Multiple QIDs with definition mismatches",
    "BOTH_IN_MEMBERS": "Both QIDs in synset members (polysemy)",
    "ONE_IN_MEMBERS_MEDIUM_SIM": "One QID in members, medium similarity",
    "MULTIPLE_QIDS_ALL_IN_MEMBERS": "Multiple QIDs, all in members",
    "MULTIPLE_QIDS_MIXED": "Multiple QIDs, mixed matches",
    "NEITHER_IN_MEMBERS_BUT_SIMILAR": "Neither in members but similar definitions",
    "DISSIMILAR_QIDS": "Dissimilar QIDs",
    "SIMILAR_QIDS": "Similar QIDs",
    "MEDIUM_SIMILAR_QIDS": "Medium-similar QIDs",
    "DUPLICATE_LABELS": "Duplicate labels",
    "MULTIPLE_ILIS_POS_DIFFERENCE": "Multiple ILIs, different POS",
    "MULTIPLE_ILIS_HIGH_SIM": "Multiple ILIs, high similarity",
}


def load_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def count_lines(path):
    with open(path, encoding="utf-8") as f:
        return sum(1 for _ in f)


def load_fixes(path):
    """Parse '-QID|Pxxx|value[|S248|keep]' lines -> list of dicts (no keep part for decision-remove groups)."""
    fixes = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("-Q"):
                continue
            parts = line.split("|")
            fixes.append({"remove": parts[0][1:], "prop": parts[1], "value": parts[2],
                          "keep": parts[4] if len(parts) > 4 else ""})
    return fixes


def load_mappings():
    """The full import-pipeline comparison table: every OEWN/OENN synset with a candidate QID."""
    runs = sorted((BASE_DIR / "data" / "output").glob("*/comparison_table.csv"))
    if not runs:
        return None
    path = runs[-1]
    rows, found, strong = [], 0, 0
    for r in load_csv(path):
        j, s, i = int(r["flag_qid_join_found"]), int(r["flag_match_ssid_exact"]), int(r["flag_match_ili_exact"])
        m = max(int(r["flag_label_in_members_exact"]), int(r["flag_label_in_members_norm"]))
        d = int(r["flag_def_desc_overlap_any"])
        rows.append({
            "sid": r["synset_id"], "def": r["definition"], "ili": r["ili"],
            "mem": r["members"].replace("|", ", "),
            "q": r["qid_candidate"] or r["qid"],
            "lab": r["entity_label"], "desc": r["entity_description"],
            "src": "+".join(name for name in ("OEWN", "OENN") if r[f"in_{name.lower()}"] == "TRUE"),
            "j": j, "s": s, "i": i, "m": m, "d": d, "n": int(r["def_desc_overlap_count"]),
        })
        found += j
        strong += (s or i or m)
    return {"rows": rows, "meta": {
        "path": str(path.relative_to(BASE_DIR)),
        "date": run_date(path.parent, datetime.fromtimestamp(path.stat().st_mtime)),
        "total": len(rows), "found": found, "strong": strong}}


def run_date(dir_path, fallback):
    """Run date from the data/output/<YYYYMMDD> folder name, with an mtime fallback."""
    try:
        return datetime.strptime(dir_path.name, "%Y%m%d").strftime("%Y-%m-%d")
    except ValueError:
        return fallback.strftime("%Y-%m-%d")


OEWN_ITEM = "Q142136596"  # Open English WordNet (OENN has no item; its data is moving into OEWN)
CILI_ITEM = "Q56317170"   # Collaborative InterLingual Index


def qs_line(qid, prop, value, remove=False, stated_in=None):
    """One QuickStatements V1 command; string values must be quoted. Adds cite their source
    as a "stated in" (S248) reference; removals take none."""
    return f'{"-" if remove else ""}{qid}|{prop}|"{value}"' + (f"|S248|{stated_in}" if stated_in else "")


def load_goals(run_dir, fixes):
    """Per-tab results from analyze_goals.py, with words/definitions and labels stored once
    (SY: synset -> [members, definition, ili, source], IT: qid -> [label, description]).
    Also writes the tab outputs and a bulk zip to goals/outputs/. None when the analysis has not run."""
    gdir = run_dir / "goals"
    if not (gdir / "summary.json").exists():
        return None
    SY, IT = {}, {}

    def syn(sid, members, definition, ili="", source=""):
        if sid and (sid not in SY or not SY[sid][0]):
            SY[sid] = [members, definition, ili, source]

    def item(q, label, desc):
        if q and (q not in IT or not IT[q][0]):
            IT[q] = [label, desc]

    out = {"summary": json.loads((gdir / "summary.json").read_text(encoding="utf-8"))}
    for tab, fname in (("s1", "s1_missing_on_wikidata.csv"), ("i1", "i1_missing_on_wikidata.csv")):
        rows = []
        for r in load_csv(gdir / fname):
            syn(r["synset_id"], r["members"], r["definition"], r["ili"], r["source"])
            item(r["qid"], r["label"], r["description"])
            rows.append({"st": r["status"], "sid": r["synset_id"], "q": r["qid"], "src": r["source"], "ili": r["ili"],
                         "wd": r["wd_ids"], "oth": r["other_items"], "rt": r["redirect_to"], "sup": r["superseded_by"]})
        out[tab] = rows
    for tab, fname in (("s2", "s2_missing_in_repos.csv"), ("i2", "i2_missing_in_repos.csv")):
        rows = []
        for r in load_csv(gdir / fname):
            syn(r["synset_id"], r["members"], r["definition"], r.get("ili", ""), r["source"])
            item(r["qid"], r["label"], r["description"])
            rows.append({"st": r["status"], "q": r["qid"], "sid": r["synset_id"], "ili": r.get("ili", ""),
                         "src": r["source"], "rq": r["repo_qids"], "sup": r.get("superseded_by", "")})
        out[tab] = rows
    s4 = {}
    for r in load_csv(gdir / "s4_one_item_many_synsets.csv"):
        syn(r["synset_id"], r["members"], r["definition"])
        item(r["qid"], r["label"], r["description"])
        s4.setdefault(r["qid"], {"st": r["status"], "q": r["qid"], "ids": []})["ids"].append(
            [r["synset_id"], r["name_match"], r["suggest"], r["stale"], r["also_in_s3"]])
    out["s4"] = list(s4.values())
    out["con"] = []
    for r in load_csv(gdir / "consistency.csv"):
        item(r["qid"], r["label"], r["description"])
        out["con"].append({"st": r["status"], "q": r["qid"], "s": r["p8814"], "i": r["p5063"],
                           "es": r["cili_ili_for_p8814"], "ei": r["cili_synset_for_p5063"], "m": r["multi"]})

    # outputs: one file per tab, plus a zip of all of them
    odir = gdir / "outputs"
    odir.mkdir(exist_ok=True)
    files = {
        "s1_add_p8814.txt": [qs_line(r["q"], "P8814", r["sid"], stated_in=OEWN_ITEM) for r in out["s1"] if r["st"] == "add"],
        "i1_add_p5063.txt": [qs_line(r["q"], "P5063", r["ili"], stated_in=OEWN_ITEM) for r in out["i1"] if r["st"] == "add"],
        "consistency_add.txt": [qs_line(r["q"], "P5063", r["es"], stated_in=CILI_ITEM) for r in out["con"] if r["st"] == "add_ili"]
                               + [qs_line(r["q"], "P8814", r["ei"], stated_in=CILI_ITEM) for r in out["con"] if r["st"] == "add_synset_id"],
        "s3_i3_removals.txt": [qs_line(f["remove"], f["prop"], f["value"], remove=True) for f in fixes],
    }
    outputs = []
    for name, lines in files.items():
        (odir / name).write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        outputs.append({"file": name, "n": len(lines), "kind": "QuickStatements"})
    for name, src in (("s2_review.csv", "s2_missing_in_repos.csv"), ("i2_review.csv", "i2_missing_in_repos.csv"),
                      ("s4_review.csv", "s4_one_item_many_synsets.csv"), ("consistency_review.csv", "consistency.csv")):
        # review lists are the goal tables themselves: linked, not copied
        outputs.append({"file": name, "n": len(load_csv(gdir / src)), "kind": "Review list", "src": src})
    # Every statement once, even when two tabs propose it (e.g. I1 and Consistency): the WordNet-sourced
    # line wins, since those files come first.
    bulk = {}
    for k in ("s1_add_p8814.txt", "i1_add_p5063.txt", "consistency_add.txt"):
        for line in files[k]:
            bulk.setdefault(line.split("|S248|")[0], line)
    bulk_adds = sorted(bulk.values())
    (odir / "all_adds.txt").write_text("\n".join(bulk_adds) + "\n", encoding="utf-8")
    outputs.append({"file": "all_adds.txt", "n": len(bulk_adds), "kind": "QuickStatements (deduplicated)"})
    with zipfile.ZipFile(odir / "pangolink_outputs.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for o in outputs:  # fixed timestamps: the zip only changes when its contents do
            info = zipfile.ZipInfo(o["file"], date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, ((gdir / o["src"]) if "src" in o else (odir / o["file"])).read_bytes())
    rel = odir.resolve().relative_to(BASE_DIR).as_posix()
    for o in outputs:
        o["path"] = f"{rel}/{o['file']}" if "src" not in o else f"{rel.rsplit('/', 1)[0]}/{o.pop('src')}"
    out["outputs"] = outputs
    out["zip"] = f"{rel}/pangolink_outputs.zip"
    out["SY"], out["IT"] = SY, IT
    return out


def load_resources(versions, goals):
    """assets/resources.json (add a resource there) plus the exact versions this run used."""
    items = json.loads((BASE_DIR / "assets" / "resources.json").read_text(encoding="utf-8"))
    commit = lambda repo, v: f"https://github.com/globalwordnet/{repo}/commit/{v.split()[0]}"
    used = [("english-wordnet", "Open English WordNet", versions.get("oewn", "")),
            ("english-namenet", "Open English Namenet", versions.get("oenn", "")),
            ("cili", "Collaborative Interlingual Index", (goals or {}).get("summary", {}).get("sources", {}).get("cili", ""))]
    for repo, name, v in used:
        if v:
            items.append({"kind": "Versions used for these numbers", "name": f"{name} at {v}", "url": commit(repo, v),
                          "use": "The exact state of the source data"})
    if versions.get("wikidata"):
        items.append({"kind": "Versions used for these numbers", "name": f"Wikidata, fetched {versions['wikidata']}",
                      "url": "https://query.wikidata.org/", "use": "The live Wikidata state the numbers compare against"})
    return items


def load_relations(run_dir):
    """The relations study (study_relations.py): per relation, how Wikidata already links the pairs,
    plus every pair with the statements found. None when the study has not run."""
    rdir = run_dir / "relations"
    if not (rdir / "summary.json").exists():
        return None
    summary = json.loads((rdir / "summary.json").read_text(encoding="utf-8"))
    found = defaultdict(list)
    for l in load_csv(rdir / "wikidata_links.csv"):
        found[(l["from_qid"], l["to_qid"])].append(l["property"] + (">" if l["direction"] == "from->to" else "<"))
    rels = list(summary["relations"])
    pairs = [[rels.index(r["relation"]), r["from_qid"], r["to_qid"], r["from_words"].split("|")[0],
              r["to_words"].split("|")[0], " ".join(sorted(set(found.get((r["from_qid"], r["to_qid"]), []))))]
             for r in load_csv(rdir / "pairs.csv")]
    return {"summary": summary, "rels": rels, "pairs": pairs}


def build_rows(violations, fixes, value_field, prop, crosscheck, reasons, dnotes=None):
    """Attach role (remove / keep / valid / deferred) and the QID to keep to every violation row."""
    dnotes = dnotes or {}
    remove_map = {(x["remove"], x["value"]): x["keep"] for x in fixes}
    keep_set = {(x["keep"], x["value"]) for x in fixes}
    rows = []
    for v in violations:
        real = v["is_real_violation"] == "TRUE"
        key = (v["qid"], v[value_field])
        value = v[value_field]
        reason = reasons.get((prop, value), "") if real else ""
        if not real or reason == "decision_leave":
            role, keep = "valid", ""
        elif reason == "defer":
            role, keep = "deferred", ""
        elif key in remove_map:
            role, keep = "remove", remove_map[key]
        elif key in keep_set:
            role, keep = "keep", v["qid"]
        else:
            role, keep = "unresolved", ""
        src_qids = crosscheck.get((prop, value), {}).get("source_qids", [])
        weak = role in ("remove", "keep") and (
            reason in WEAK_REASONS or (v["category"] in REVIEW_CATEGORIES and reason not in ("source", "decision", "decision_remove")))
        rows.append({
            "q": v["qid"],
            "lab": v["wikidata_label"],
            "desc": v["wikidata_description"],
            "sid": v["synset_id"],
            "ili": v["ili"] if value_field == "ili" else v["synset_ili"],
            "sdef": v["synset_definition"],
            "mem": v["synset_members"].replace("|", ", "),
            "src": v["synset_source"],
            "cat": v["category"],
            "role": role,
            "keep": keep,
            "conf": v["confidence"],
            "notes": v.get("categorization_notes", ""),
            "rev": 1 if role == "deferred" else int(weak),
            "src": src_qids,
            "se": "none" if not src_qids else ("yes" if v["qid"] in src_qids else "other"),
            "reason": reason,
            "dnote": dnotes.get((prop, value), ""),
        })
    return rows


def main(run_dir=None):
    global OUTPUT_DIR, DASHBOARD_PATH
    if run_dir:
        OUTPUT_DIR = Path(run_dir)
    else:
        runs = sorted(p for p in (BASE_DIR / "data" / "output").glob("*")
                      if p.is_dir() and (p / "p8814_violations_final.csv").exists())
        if not runs:
            sys.exit("No data/output/*/ run with p8814_violations_final.csv found.")
        OUTPUT_DIR = runs[-1]
    DASHBOARD_PATH = BASE_DIR / "index.html"  # repo root = stable GitHub Pages URL

    p8814_raw = load_csv(OUTPUT_DIR / "p8814_violations_final.csv")
    p5063_raw = load_csv(OUTPUT_DIR / "p5063_violations_final.csv")

    # The SPARQL join returns every (QID, ILI) pair several times (once per synset/constraint row).
    seen, p5063_unique = set(), []
    types = defaultdict(set)
    for v in p5063_raw:
        types[(v["qid"], v["ili"])].add(v["violation_type"])
        if (v["qid"], v["ili"]) not in seen:
            seen.add((v["qid"], v["ili"]))
            p5063_unique.append(v)

    fix8814 = load_fixes(OUTPUT_DIR / "quickstatements" / "p8814_fixes_quickstatements.txt")
    fix5063 = load_fixes(OUTPUT_DIR / "quickstatements" / "p5063_fixes_quickstatements.txt")

    crosscheck = {}
    cc_path = OUTPUT_DIR / "source_crosscheck.csv"
    if cc_path.exists():
        for r in load_csv(cc_path):
            crosscheck[(r["prop"], r["value"])] = {"source_qids": [q for q in r["source_qids"].split("|") if q],
                                                  "status": r["status"]}
    reasons = {}
    dnotes = {}
    kd_path = OUTPUT_DIR / "keep_decisions.csv"
    if kd_path.exists():
        for r in load_csv(kd_path):
            reasons[(r["prop"], r["value"])] = r["reason"]
            dnotes[(r["prop"], r["value"])] = r.get("note", "")
    if not crosscheck or not reasons:
        print("WARNING: run crosscheck_sources.py and generate_proposals_v2.py first for source evidence.")

    rows8814 = build_rows(p8814_raw, fix8814, "synset_id", "P8814", crosscheck, reasons, dnotes)
    rows5063 = build_rows(p5063_unique, fix5063, "ili", "P5063", crosscheck, reasons, dnotes)
    for r, v in zip(rows5063, p5063_unique):
        r["vt"] = "+".join(sorted(types[(v["qid"], v["ili"])]))

    # ---- Reconciliation -------------------------------------------------------------------
    def tally(rows):
        c = Counter(r["role"] for r in rows)
        return {"total": len(rows), "valid": c["valid"], "keep": c["keep"], "remove": c["remove"],
                "unresolved": c["unresolved"], "deferred": c["deferred"]}

    s8814, s5063 = tally(rows8814), tally(rows5063)
    assert s8814["remove"] == len(fix8814) and s5063["remove"] == len(fix5063), "QuickStatements / row mismatch"
    review_rows = sum(r["rev"] for r in rows8814 + rows5063)

    manual_file = OUTPUT_DIR / "manual_review" / "p8814_manual_review.csv"
    manual_extra = None  # queue rows that the older manual_review file does not list
    if manual_file.exists():
        manual_qids = {(r["qid"], r["synset_id"]) for r in load_csv(manual_file)}
        queue = {(r["q"], r["sid"]) for r in rows8814 if r["rev"]}
        manual_extra = len(queue - manual_qids)

    missing_path = OUTPUT_DIR / "missing_ilis_verified.csv"  # superseded by the I1 tab; older runs only
    missing = load_csv(missing_path) if missing_path.exists() else []
    missing_rows = [{
        "sid": m["wn_synset"], "sdef": m["wn_definition"], "ili": m["wn_ili"], "mem": m["wn_members"].replace("|", ", "),
        "q": m["wn_wd_qid"], "oewn": m["in_oewn"], "oenn": m["in_oenn"], "has": m["has_p5063"],
        "ex": m["existing_ilis"], "status": m["status"], "qs": m["qid_statuses"],
    } for m in missing]

    batches = Counter()
    for p in sorted(glob.glob(str(IMPORT_DIR / "batch-*-report.csv"))):
        name = Path(p).name.replace("-report.csv", "")
        for r in load_csv(p):
            batches[(name, r["status"])] += 1
    batch_rows = sorted({k[0] for k in batches})
    batch_table = [{"batch": b, "done": batches[(b, "Done")], "error": batches[(b, "Error")]} for b in batch_rows]

    mapping_data = load_mappings()

    # Files (relative to the dashboard) with row counts for the Files tab.
    file_specs = [
        ("p8814_violations_final.csv", "P8814 final categorisation (source of this dashboard)"),
        ("p5063_violations_final.csv", "P5063 final categorisation (784 raw rows = 377 unique QID/ILI pairs)"),
        ("p8814_violations_from_wd.csv", "P8814 raw SPARQL violations + synset data"),
        ("p5063_violations_from_wd.csv", "P5063 raw SPARQL violations + synset data"),
        ("quickstatements/p8814_fixes_quickstatements.txt", "P8814 removals (original format, see Fixes tab)"),
        ("quickstatements/p5063_fixes_quickstatements.txt", "P5063 removals (original format, see Fixes tab)"),
        ("source_crosscheck.csv", "What english-wordnet / english-namenet say for every duplicate group"),
        ("keep_decisions.csv", "Which QID is kept per group, and why (source / members / similarity / tie / fallback)"),
        ("manual_review/decisions.csv", "Human decisions per duplicate group (keep one / keep all / remove all / decide later); generate_proposals_v2.py consumes them"),
        ("manual_review/p8814_manual_review.csv", "P8814 review queue (weak keep-decision categories)"),
        ("manual_review/p5063_manual_review.csv", "P5063 review queue (empty)"),
        ("missing_ilis_verified.csv", "Synsets with a QID but no ILI, verified"),
        ("missing_ilis.csv", "Synsets with a QID but no ILI, first pass"),
        ("proposal_summary_v2.txt", "Proposal generation summary"),
    ]
    files = []
    for rel, desc in file_specs:
        p = OUTPUT_DIR / rel
        if p.exists():
            files.append({"path": rel, "desc": desc, "lines": count_lines(p), "kb": round(p.stat().st_size / 1024)})

    data_date = run_date(OUTPUT_DIR, datetime.fromtimestamp((OUTPUT_DIR / "p8814_violations_from_wd.csv").stat().st_mtime))

    reason_counts = Counter((k[0], v) for k, v in reasons.items())
    payload = {
        "reasons": [{"prop": k[0], "reason": k[1], "n": n} for k, n in sorted(reason_counts.items())],
        "p8814": rows8814, "p5063": rows5063,
        "fixes": [dict(f, cat="") for f in fix8814 + fix5063],
        "missing": missing_rows, "files": files, "batches": batch_table,
        "mappings": mapping_data["rows"] if mapping_data else [],
        "mstats": mapping_data["meta"] if mapping_data else {},
        "labels": CATEGORY_LABELS,
        "goals": load_goals(OUTPUT_DIR, fix8814 + fix5063),
        "icon": (BASE_DIR / "assets" / "pangolink.svg").read_text(encoding="utf-8"),
        "tab_icon": (BASE_DIR / "assets" / "pangolink-tab.svg").read_text(encoding="utf-8"),  # solid: readable at 16 px
        "versions": json.loads((OUTPUT_DIR / "sources.json").read_text()) if (OUTPUT_DIR / "sources.json").exists() else {},
        "decided": Counter(r["action"] for r in load_csv(OUTPUT_DIR / "manual_review" / "decisions.csv")
                           if r.get("action")) if (OUTPUT_DIR / "manual_review" / "decisions.csv").exists() else {},
        "stats": {"p8814": s8814, "p5063": s5063, "p5063_raw": len(p5063_raw), "review_rows": review_rows,
                  "manual_extra": manual_extra, "data_date": data_date,
                  "run_rel": OUTPUT_DIR.resolve().relative_to(BASE_DIR).as_posix(),
                  },  # no build time: the page only changes when the data does
    }
    # Fixes inherit the category / review flag from their row.
    lookup = {("P8814", r["q"], r["sid"]): r for r in rows8814}
    lookup.update({("P5063", r["q"], r["ili"]): r for r in rows5063})
    for f in payload["fixes"]:
        src = lookup.get((f["prop"], f["remove"], f["value"]))
        f["cat"] = src["cat"] if src else ""
        f["rev"] = src["rev"] if src else 0
        f["lab"] = src["lab"] if src else ""
        f["reason"] = src["reason"] if src else ""
        f["se"] = src["se"] if src else ""
        f["mem"] = src["mem"] if src else ""
        f["sdef"] = src["sdef"] if src else ""
        f["klab"] = (lookup.get((f["prop"], f["keep"], f["value"])) or {}).get("lab", "")

    payload["resources"] = load_resources(payload["versions"], payload["goals"])
    payload["relations"] = load_relations(OUTPUT_DIR)
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.replace("/*__DATA__*/null", blob)
    DASHBOARD_PATH.write_text(html, encoding="utf-8")

    print(f"P8814: {s8814}")
    print(f"P5063: {s5063}  (from {len(p5063_raw)} raw rows)")
    print(f"Review queue rows: {review_rows}; not in manual_review file: {manual_extra}")
    if mapping_data:
        m = mapping_data["meta"]
        print(f"Mappings tab: {m['total']} pairs from {m['path']} ({m['found']} linked, {m['strong']} strong)")
    print(f"Wrote {DASHBOARD_PATH} ({DASHBOARD_PATH.stat().st_size // 1024} KB)")


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>PangoLink</title>
<style>
:root {
  --bg:#f4f5f7; --card:#fff; --text:#1f2933; --muted:#667085; --border:#e1e4e8; --head:#eef1f5;
  --primary:#344054; --primary-soft:#eef1f5; --remove:#c62828; --remove-soft:#fdecec;
  --keep:#344054; --keep-soft:#eef1f5; --valid:#2e7d32; --valid-soft:#e8f5e9;
  --warn:#b45309; --warn-soft:#fff4e0; --shadow:0 1px 3px rgba(0,0,0,.08);
  /* source colours, validated for colour-blind readers: blue = Wikidata, pink-magenta = WordNet */
  --wd:#2a78d6; --wn:#e87ba4; --wd-soft:#f0f5fc; --wn-soft:#fcf2f6;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg:#12161b; --card:#1b2027; --text:#e6e9ee; --muted:#98a2b3; --border:#2d343d; --head:#232a33;
  --primary:#d0d5dd; --primary-soft:#232a33; --remove:#f0716f; --remove-soft:#3a1d1f;
  --keep:#d0d5dd; --keep-soft:#232a33; --valid:#6fcf76; --valid-soft:#18301b;
  --warn:#f0a95a; --warn-soft:#38290f; --shadow:none;
  --wd:#3987e5; --wn:#e87ba4; --wd-soft:#16212d; --wn-soft:#251c2a; } }
:root[data-theme="dark"] {
  --bg:#12161b; --card:#1b2027; --text:#e6e9ee; --muted:#98a2b3; --border:#2d343d; --head:#232a33;
  --primary:#d0d5dd; --primary-soft:#232a33; --remove:#f0716f; --remove-soft:#3a1d1f;
  --keep:#d0d5dd; --keep-soft:#232a33; --valid:#6fcf76; --valid-soft:#18301b;
  --warn:#f0a95a; --warn-soft:#38290f; --shadow:none;
  --wd:#3987e5; --wn:#e87ba4; --wd-soft:#16212d; --wn-soft:#251c2a; }
* { box-sizing:border-box; margin:0; padding:0; }
body { font:14px/1.5 -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; background:var(--bg); color:var(--text); }
/* links stay in text colour: blue is reserved for Wikidata */
a { color:inherit; text-decoration:underline; text-decoration-color:color-mix(in srgb, currentColor 35%, transparent); text-underline-offset:2px; }
a:hover { text-decoration-color:currentColor; }
.dot { display:inline-block; width:9px; height:9px; border-radius:50%; flex:none; vertical-align:0; } .dot.wd { background:var(--wd); } .dot.wn { background:var(--wn); }
code { font:12px ui-monospace,Menlo,Consolas,monospace; background:var(--head); padding:1px 5px; border-radius:4px; }
.layout { display:grid; grid-template-columns:300px minmax(0,1fr); min-height:100vh; }
.side { position:sticky; top:0; height:100vh; overflow-y:auto; background:var(--card); border-right:1px solid var(--border);
  padding:calc(14px + env(safe-area-inset-top, 0px)) 12px 14px; display:flex; flex-direction:column; gap:4px; }
.brand { display:flex; align-items:center; gap:10px; padding:2px 6px 10px; } .brand b { font-size:18px; }
.brand .tagline { font-size:11.5px; color:var(--muted); line-height:1.3; }
.menu { display:none; margin-left:auto; } 
.ng { font-size:10.5px; letter-spacing:.9px; text-transform:uppercase; color:var(--muted); margin:14px 8px 4px; font-weight:650; }
.tab { display:flex; align-items:baseline; gap:10px; width:100%; text-align:left; padding:6px 10px;
  border:0; background:none; color:var(--text); border-radius:6px; cursor:pointer; font:inherit; font-size:13px; line-height:1.35; }
.tab:hover { background:var(--head); }
.tab.active { background:var(--head); font-weight:650; box-shadow:inset 3px 0 0 var(--text); }
.tab { align-items:center; } .tab .lbl { flex:1; }
.tab .ic { position:relative; width:18px; height:18px; flex:none; color:var(--muted); } .tab.active .ic, .tab:hover .ic { color:var(--text); }
.tab .ic svg { width:18px; height:18px; display:block; }
.tab .ic .dot { position:absolute; right:-3px; bottom:-2px; width:8px; height:8px; box-shadow:0 0 0 2px var(--card); }
.tab.active .ic .dot { box-shadow:0 0 0 2px var(--head); }
.pin { display:flex; gap:6px; align-items:center; margin-bottom:8px; cursor:pointer; }
/* desktop: the sidebar retracts to a rail of dots and opens over the content on hover, unless pinned */
@media (min-width:901px) {
  body:not(.pinned) .layout { grid-template-columns:60px minmax(0,1fr); }
  body:not(.pinned) .side { width:60px; overflow:hidden; z-index:60; transition:width .16s ease, box-shadow .16s ease; }
  body:not(.pinned) .side:hover, body:not(.pinned) .side:focus-within { width:300px; overflow-y:auto; box-shadow:6px 0 28px rgba(0,0,0,.28); }
  body:not(.pinned) .side:not(:hover):not(:focus-within) :is(.lbl, .n, .tagline, .brand b, .side-foot) { display:none; }
  body:not(.pinned) .side:not(:hover):not(:focus-within) .ng { font-size:0; height:1px; background:var(--border); margin:8px 4px; }
  body:not(.pinned) .side:not(:hover):not(:focus-within) .brand { padding:2px 0 8px; } 
  body:not(.pinned) .side:not(:hover):not(:focus-within) .logo svg { width:36px; height:18px; }
}
.tab .n { opacity:.75; font-size:11.5px; font-variant-numeric:tabular-nums; white-space:nowrap; }
.side-foot { margin-top:auto; padding:14px 8px 0; font-size:11.5px; color:var(--muted); line-height:1.6; }
.side-foot .btn { margin-bottom:8px; }
main { padding:16px 20px 32px; min-width:0; }
.panel { display:none; } .panel.active { display:block; }
@media (max-width:900px) {
  .layout { display:block; } .side { position:sticky; height:auto; max-height:100vh; z-index:50; border-right:0; border-bottom:1px solid var(--border); }
  .menu { display:inline-block; } .side:not(.open) nav, .side:not(.open) .side-foot { display:none; } .brand { padding-bottom:4px; }
  main { padding:12px 16px 24px; } .card { overflow-x:auto; }
}
.card { background:var(--card); border:1px solid var(--border); border-radius:8px; padding:14px 16px; margin-bottom:12px; box-shadow:var(--shadow); }
.card h2 { font-size:14px; font-weight:650; margin-bottom:8px; }
.card h3 { font-size:13px; font-weight:650; margin:12px 0 4px; }
.card p, .card li { margin-bottom:6px; } .card ul, .card ol { padding-left:20px; }
.muted { color:var(--muted); }
.grid { display:grid; gap:8px; grid-template-columns:repeat(auto-fit,minmax(130px,1fr)); }
.stat { border:1px solid var(--border); border-left:3px solid var(--primary); border-radius:6px; padding:8px 10px; background:var(--card); }
.stat .v { font-size:22px; font-weight:700; line-height:1.2; font-variant-numeric:tabular-nums; }
.stat .l { font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:.4px; }
.stat.remove { border-left-color:var(--remove); } .stat.remove .v { color:var(--remove); }
.stat.keep { border-left-color:var(--keep); } .stat.keep .v { color:var(--keep); }
.stat.valid { border-left-color:var(--valid); } .stat.valid .v { color:var(--valid); }
.alert { border-left:3px solid var(--primary); background:var(--primary-soft); padding:8px 12px; border-radius:4px; margin:8px 0; font-size:13px; }
.alert.warn { border-color:var(--warn); background:var(--warn-soft); }
.alert.remove { border-color:var(--remove); background:var(--remove-soft); }
.tip { position:relative; display:inline-block; border-bottom:1px dotted var(--primary); color:var(--primary); cursor:help; font-weight:600; }
.tip .box { display:none; position:absolute; left:0; top:calc(100% + 6px); z-index:60; background:var(--card); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:10px 12px; width:min(360px,90vw); text-align:left; font-size:12.5px; font-weight:400; line-height:1.55; box-shadow:var(--shadow); }
.tip:hover .box, .tip:focus .box, .tip:focus-within .box { display:block; }
.tip.end .box { left:auto; right:0; }
.bar { display:flex; height:22px; border-radius:5px; overflow:hidden; margin:8px 0 4px; }
.bar div { display:flex; align-items:center; justify-content:center; font-size:11px; color:#fff; min-width:2px; }
.legend { display:flex; gap:14px; flex-wrap:wrap; font-size:12px; color:var(--muted); }
.legend i { display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:4px; vertical-align:-1px; }
.cats { width:100%; border-collapse:collapse; }
.cats td { padding:3px 8px 3px 0; font-size:13px; vertical-align:middle; }
.cats tr.click { cursor:pointer; } .cats tr.click:hover td { background:var(--head); }
.cats .track { width:38%; } .cats .fill { height:10px; border-radius:3px; }
.cats .num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; width:1%; }
.toolbar { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-bottom:8px; }
.toolbar input, .toolbar select { padding:5px 8px; border:1px solid var(--border); border-radius:5px; background:var(--card); color:var(--text); font:inherit; font-size:13px; }
.toolbar input { min-width:220px; }
.toolbar .count { margin-left:auto; color:var(--muted); font-size:12px; }
.btn { padding:5px 10px; border:1px solid var(--border); border-radius:5px; background:var(--card); color:var(--text); cursor:pointer; font:inherit; font-size:13px; }
.btn:hover { border-color:var(--primary); } .btn.primary { background:var(--text); border-color:var(--text); color:var(--card); }
.scroll { overflow:auto; max-height:68vh; border:1px solid var(--border); border-radius:6px; background:var(--card); }
table.data { border-collapse:separate; border-spacing:0; width:100%; font-size:12.5px; }
table.data th { position:sticky; top:0; background:var(--head); text-align:left; padding:6px 10px; border-bottom:1px solid var(--border);
  white-space:nowrap; cursor:pointer; user-select:none; z-index:2; font-weight:600; }
table.data tr.grp th { top:0; z-index:3; text-align:center; font-size:11px; letter-spacing:.8px; padding:4px 10px; cursor:default; color:var(--text); border-bottom:0; }
table.data.has-grp tr.hdr th { top:25px; }
table.data th.g-wd, table.data th.g-wn, table.data th.g-an { background:var(--head); color:var(--text); }
table.data tr.grp th.g-wd { box-shadow:inset 0 3px 0 var(--wd); } table.data tr.grp th.g-wn { box-shadow:inset 0 3px 0 var(--wn); }
table.data tr.grp th.g-an { color:var(--muted); } table.data tr.grp th.g-'' { background:var(--head); }
table.data td.g-wd { background:var(--wd-soft); } table.data td.g-wn { background:var(--wn-soft); }
table.data th.sorted::after { content:' ▲'; font-size:9px; } table.data th.sorted.desc::after { content:' ▼'; }
table.data td { padding:5px 10px; border-bottom:1px solid var(--border); vertical-align:top; }
table.data tr:hover td { background:var(--head); }
td .id { color:var(--muted); font:11px ui-monospace,Menlo,Consolas,monospace; } .sib { margin-bottom:3px; } .pill.s { font-size:10.5px; padding:0 6px; }
td.nw { white-space:nowrap; } td.cat { min-width:170px; } td.wide { min-width:240px; max-width:380px; } td .sub { color:var(--muted); font-size:11.5px; }
.pill { display:inline-block; padding:1px 8px; border-radius:10px; font-size:11.5px; font-weight:600; white-space:nowrap; }
.pill.remove { background:var(--remove-soft); color:var(--remove); } .pill.keep { background:var(--keep-soft); color:var(--keep); }
.pill.valid { background:var(--valid-soft); color:var(--valid); } .pill.unresolved { background:var(--warn-soft); color:var(--warn); }
.pill.deferred { background:var(--warn-soft); color:var(--warn); }
.pill.rev { background:var(--warn-soft); color:var(--warn); }
pre.box { max-height:60vh; overflow:auto; background:var(--head); border:1px solid var(--border); border-radius:6px; padding:10px; font:12px/1.5 ui-monospace,Menlo,Consolas,monospace; white-space:pre; }
table.plain { border-collapse:collapse; width:100%; } table.plain th, table.plain td { text-align:left; padding:5px 10px; border-bottom:1px solid var(--border); font-size:13px; }
table.plain th { background:var(--head); }
@media (max-width:700px) { .toolbar input { min-width:0; width:100%; } }
.logo svg { width:52px; height:26px; color:var(--text); display:block; } .logo svg, .hero > svg { --pl-bg:var(--card); }
.q { color:var(--muted); margin-bottom:8px; } .note { font-size:12px; color:var(--muted); border-left:3px solid var(--border); padding:2px 8px; margin:6px 0; }
.gb { border:1px solid var(--border); border-radius:6px; padding:6px 10px; margin:8px 0; font-size:13px; background:var(--head); }
.gb summary { cursor:pointer; font-weight:600; } .gb > div { margin:6px 0 2px; } .gb ol { margin:4px 0 2px; padding-left:20px; } .gb li { margin:3px 0; }
.ex { color:var(--muted); font-size:12px; } .ex::before { content:'e.g. '; }
.chips { display:flex; flex-wrap:wrap; gap:6px; margin:8px 0; } .chip { border:0; cursor:pointer; font:inherit; font-size:12px; padding:3px 10px; }
.chip:hover { outline:1px solid currentColor; }
.hero { display:flex; gap:16px; align-items:center; } .hero > svg { width:170px; height:85px; flex:none; color:var(--text); }
.hero h2 { font-size:20px; margin:0; } .links { font-size:13px; }
td.num, th.num { text-align:right; font-variant-numeric:tabular-nums; } table.goals td { vertical-align:middle; }
@media (max-width:600px) { .hero { flex-direction:column; align-items:flex-start; } }
</style>
</head>
<body>
<div class="layout">
<aside class="side" id="side">
  <div class="brand"><span class="logo" id="logo"></span><div><b>PangoLink</b><div class="tagline">WordNet ↔ Wikidata, checked both ways</div></div>
    <button class="btn menu" id="menu" aria-label="Menu">☰</button></div>
  <nav id="tabbar"></nav>
  <div class="side-foot"><label class="pin"><input type="checkbox" id="pin"> Keep the menu open</label><button class="btn" id="theme">◐ Light / dark</button><div id="stamp"></div></div>
</aside>
<main id="panels"></main>
</div>

<script>
const D = /*__DATA__*/null;
const S = D.stats;
const $ = (s, el=document) => el.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fmt = n => n.toLocaleString('en-US');
const pct = (a,b) => b ? (100*a/b).toFixed(1)+'%' : '–';
const qlink = q => q ? `<a href="https://www.wikidata.org/wiki/${esc(q)}" target="_blank" rel="noopener">${esc(q)}</a>` : '';
const ilink = i => i ? `<a href="https://globalwordnet.github.io/cili/${esc(i)}" target="_blank" rel="noopener" title="CILI entry">${esc(i)}</a>` : '';
const slink = s => s ? `<a href="https://en-word.net/id/oewn-${esc(s)}" target="_blank" rel="noopener" title="Open English WordNet entry">${esc(s)}</a>` : '';
const wdl = (q, text) => `<a href="https://www.wikidata.org/wiki/${esc(q)}" target="_blank" rel="noopener">${text}</a>`;
const PROP = {P8814:{n:'WordNet synset ID',u:'https://www.wikidata.org/wiki/Property:P8814'},
  P5063:{n:'Interlingual Index',u:'https://www.wikidata.org/wiki/Property:P5063'}};
const propLink = p => `<a href="${PROP[p].u}" target="_blank" rel="noopener" title="${esc(PROP[p].n)}">${p}</a>`;
const propCell = p => `${propLink(p)} <span class="sub">${esc(PROP[p].n)}</span>`;
D.p8814.forEach(r => r.prop = 'P8814'); D.p5063.forEach(r => r.prop = 'P5063');
const LAB = {}; [...D.p8814, ...D.p5063].forEach(r => { if (r.lab) LAB[r.q] = r.lab; });
const named = q => LAB[q] ? `${esc(LAB[q])} <span class="id">${esc(q)}</span>` : esc(q);
const namedLink = q => wdl(q, LAB[q] ? `<b>${esc(LAB[q])}</b>` : esc(q)) + (LAB[q] ? ` <span class="id">${esc(q)}</span>` : '');
const GROUPS = {}; [...D.p8814, ...D.p5063].forEach(r => (GROUPS[r.prop === 'P5063' ? '5:'+r.ili : '8:'+r.sid] ||= []).push(r));
const sibs = r => (GROUPS[r.prop === 'P5063' ? '5:'+r.ili : '8:'+r.sid] || []).filter(x => x.q !== r.q);
const nameNotes = t => esc(t).replace(/\bQ\d+\b/g, q => LAB[q] ? `${LAB[q]} (${q})` : q);
const catLabel = c => D.labels[c] || c;
const ROLE = {remove:'Remove', keep:'Keep', valid:'Valid', unresolved:'Unresolved', deferred:'Decide later'};
const rolePill = r => `<span class="pill ${r.role}">${ROLE[r.role]}</span>`;
const revPill = r => r.rev ? '<span class="pill rev" title="Weak keep-decision: check before removing">review</span>' : '';

/* ---------- reusable table: search + filters + sort over ALL rows, scroll box ---------- */
const GRP = {wd:'WIKIDATA', wn:'WORDNET', an:'ANALYSIS'};
function grpRow(cols) {
  if (!cols.some(c => c.grp)) return '';
  const g = []; cols.forEach(c => { const l = g[g.length-1], k = c.grp || ''; if (l && l.k === k) l.n++; else g.push({k, n:1}); });
  return `<tr class="grp">${g.map(x => `<th colspan="${x.n}" class="g-${x.k}">${x.k === 'wd' || x.k === 'wn' ? `<span class="dot ${x.k}"></span> ` : ''}${GRP[x.k] || ''}</th>`).join('')}</tr>`;
}
function makeTable(host, cfg) {
  const st = {q:'', f:{}, sort:cfg.sort || null, dir:1};
  cfg.rows.forEach(r => r._s = cfg.cols.map(c => c.text ? c.text(r) : r[c.k]).join(' ').toLowerCase());
  host.innerHTML = `<div class="toolbar">
      <input type="search" placeholder="Search all columns…" data-q>
      ${(cfg.filters||[]).map(f => `<select data-f="${f.k}"><option value="">${esc(f.label)}</option>${f.opts().map(o => `<option value="${esc(o[0])}">${esc(o[1])}</option>`).join('')}</select>`).join('')}
      <button class="btn" data-reset>Reset</button>
      ${cfg.extra || ''}
      <span class="count"></span></div>
    <div class="scroll"><table class="data${cfg.cols.some(c => c.grp) ? ' has-grp' : ''}"><thead>${grpRow(cfg.cols)}<tr class="hdr">${cfg.cols.map((c,i) => `<th data-i="${i}" class="${c.grp ? 'g-'+c.grp : ''}">${esc(c.label)}</th>`).join('')}</tr></thead><tbody></tbody></table></div>`;
  const tb = $('tbody', host), count = $('.count', host);
  function view() {
    const q = st.q.toLowerCase().trim();
    let rows = cfg.rows.filter(r => (!q || r._s.includes(q)) && Object.entries(st.f).every(([k,v]) => !v || String(cfg.filters.find(f => f.k===k).get(r)) === v));
    if (st.sort !== null) {
      const c = cfg.cols[st.sort], key = c.sortKey || (r => (c.text ? c.text(r) : r[c.k]));
      rows = rows.slice().sort((a,b) => { const x=key(a), y=key(b); return (x>y?1:x<y?-1:0)*st.dir; });
    }
    const shown = cfg.limit && rows.length > cfg.limit ? rows.slice(0, cfg.limit) : rows;
    count.textContent = shown.length < rows.length
      ? `Showing first ${fmt(shown.length)} of ${fmt(rows.length)} matching rows — search or filter to narrow`
      : `${fmt(rows.length)} of ${fmt(cfg.rows.length)} rows`;
    tb.innerHTML = shown.map(r => `<tr>${cfg.cols.map(c => { const k = [c.cls, c.grp ? 'g-'+c.grp : ''].filter(Boolean).join(' '); return `<td${k ? ` class="${k}"` : ''}>${c.render ? c.render(r) : esc(r[c.k])}</td>`; }).join('')}</tr>`).join('');
    host.querySelectorAll('tr.hdr th').forEach((th,i) => { th.classList.toggle('sorted', i===st.sort); th.classList.toggle('desc', i===st.sort && st.dir<0); });
  }
  host.addEventListener('input', e => { if (e.target.matches('[data-q]')) { st.q = e.target.value; view(); } });
  host.addEventListener('change', e => { if (e.target.matches('[data-f]')) { st.f[e.target.dataset.f] = e.target.value; view(); } });
  host.addEventListener('click', e => {
    const th = e.target.closest('th'); if (th && th.dataset.i !== undefined) { const i = +th.dataset.i; st.dir = st.sort===i ? -st.dir : 1; st.sort = i; view(); }
    if (e.target.matches('[data-reset]')) { st.q=''; st.f={}; st.sort=cfg.sort||null; st.dir=1; $('[data-q]',host).value=''; host.querySelectorAll('[data-f]').forEach(s => s.value=''); view(); }
  });
  view();
  return { setFilter(k, v) { st.f[k]=v; const s = host.querySelector(`[data-f="${k}"]`); if (s) s.value=v; view(); } };
}

const catOpts = rows => () => [...new Set(rows.map(r => r.cat))].sort().map(c => [c, catLabel(c)]);
const srcFilters = [{k:'se',label:'Source: any',opts:() => Object.entries(SE),get:r=>r.se},
  {k:'reason',label:'Reason: any',opts:() => Object.entries(REASON),get:r=>r.reason}];
const roleOpts = () => [['remove','Remove'],['keep','Keep (canonical)'],['valid','Valid (no fix)']];
const REASON = {source:'WordNet names it', decision:'Human decision: keep one', decision_leave:'Human decision: keep all',
  decision_remove:'Human decision: remove all', defer:'Human decision: decide later', members_note:'Label is in synset members', similarity_note:'Best similarity score',
  label_in_members:'Label is in synset members', label_in_definition:'Label appears in definition', score:'Best label/definition score',
  score_tie:'Tie — no clear winner', fallback:'No evidence (first listed)'};
const WEAK = new Set(['score_tie','fallback']);
const SE = {yes:'WordNet names this QID', other:'WordNet names another QID', none:'WordNet has no QID'};
const srcCell = r => r.se === 'none' ? '<span class="muted">WordNet has no QID for this</span>'
  : `<span class="pill s ${r.se==='yes'?'valid':'unresolved'}">${r.se==='yes' ? '✓ WordNet names it' : '✗ WordNet names another'}</span>`
    + (r.se==='other' ? `<div class="sub">${r.src.map(named).join(', ')}</div>` : '')
    + (r.role==='remove' && r.se==='yes' ? ' <span class="pill s remove" title="WordNet names the item we propose to remove">conflict</span>' : '');
const reasonCell = r => r.reason ? `<span class="${WEAK.has(r.reason) ? 'pill s unresolved' : ''}">${esc(REASON[r.reason] || r.reason)}</span>${r.dnote ? `<div class="sub">${esc(r.dnote)}</div>` : ''}` : '';
const wnCell = r => `<b>${esc(r.mem)}</b><div>${esc(r.sdef)}</div><div class="sub">${slink(r.sid)}${r.ili ? ' · ' + ilink(r.ili) : ''}</div>`;
const sibCell = r => sibs(r).map(x => `<div class="sib">${wdl(x.q, `<b>${esc(x.lab)}</b>`)} <span class="id">${esc(x.q)}</span> <span class="pill s ${x.role}">${ROLE[x.role]}</span></div>`).join('');
const decisionCell = r => {
  if (r.role === 'remove') return `Proposed fix: delete this statement (the value stays on ${namedLink(r.keep)})`;
  if (r.role === 'keep') { const rm = sibs(r).filter(x => x.role === 'remove'); return rm.length ? `Proposed fix: keep this statement (delete the duplicate from ${rm.map(x => namedLink(x.q)).join(', ')})` : ''; }
  return '';
};
const violationCols = (extra = []) => [
  {grp:'wd', k:'lab', label:'Item (label · description)', cls:'wide', render:r => `${wdl(r.q, `<b>${esc(r.lab)}</b>`)} <span class="id">${esc(r.q)}</span><div class="sub">${esc(r.desc)}</div>`, text:r => r.lab+' '+r.desc+' '+r.q},
  {grp:'wd', k:'sib', label:'Other items with the same value', cls:'wide', render:sibCell, text:r => sibs(r).map(x => x.lab+' '+x.q).join(' '), sortKey:r => sibs(r).length},
  {grp:'wn', k:'sdef', label:'Synset (lemmas · definition)', cls:'wide', render:wnCell, text:r => r.mem+' '+r.sdef+' '+r.sid+' '+r.ili, sortKey:r => r.sid+r.ili},
  {grp:'wn', k:'se', label:'WordNet says', cls:'wide', render:srcCell, text:r => SE[r.se]+' '+r.src.map(q => (LAB[q]||'')+' '+q).join(' ')},
  {grp:'an', k:'cat', label:'Category', cls:'cat', render:r => esc(catLabel(r.cat)), text:r => catLabel(r.cat)},
  {grp:'an', k:'role', label:'Verdict', render:rolePill, text:r => ROLE[r.role]},
  {grp:'an', k:'rev', label:'Needs review?', render:revPill, text:r => r.rev ? 'review' : '', sortKey:r => -r.rev},
  {grp:'an', k:'reason', label:'Why this keep', cls:'wide', render:reasonCell, text:r => REASON[r.reason] || ''},
  {grp:'an', k:'keep', label:'Proposed fix', cls:'wide', render:decisionCell, text:r => decisionCell(r).replace(/<[^>]+>/g, ''), sortKey:r => r.keep},
  {grp:'an', k:'conf', label:'Conf.', sortKey:r => +r.conf},
  {grp:'an', k:'notes', label:'Notes', cls:'wide', render:r => nameNotes(r.notes)},
  ...extra,
];
const reviewRows = [...D.p8814, ...D.p5063].filter(r => r.rev);


/* ---------- all-mappings table (import-pipeline comparison) ---------- */
const chk = v => v ? '<span class="pill valid">✓</span>' : '<span class="muted">–</span>';
const mapCols = () => [
  {grp:'wn', k:'sid', label:'Synset (lemmas · definition)', cls:'wide',
   render:r => `<b>${esc(r.mem)}</b><div>${esc(r.def)}</div><div class="sub">${slink(r.sid)}${r.ili ? ' · ' + ilink(r.ili) : ''}</div>`,
   text:r => r.mem+' '+r.def+' '+r.sid+' '+r.ili, sortKey:r => r.sid},
  {grp:'wd', k:'q', label:'Candidate QID (label · description)', cls:'wide',
   render:r => r.j ? `${qlink(r.q)} <span class="id">${esc(r.q)}</span><div class="sub"><b>${esc(r.lab)}</b>${r.desc ? ' — '+esc(r.desc) : ''}</div>`
     : `${qlink(r.q)} <span class="id">${esc(r.q)}</span><div class="sub">item carries neither ID</div>`,
   text:r => r.q+' '+r.lab+' '+r.desc},
  {grp:'an', k:'j', label:'On Wikidata', render:r => r.j ? '<span class="pill valid">carries an ID</span>' : '<span class="pill remove">carries neither</span>', sortKey:r => -r.j},
  {grp:'an', k:'src', label:'Source', render:r => esc(r.src)},
  {grp:'an', k:'s', label:'Synset ID exact', render:r => chk(r.s), sortKey:r => -r.s},
  {grp:'an', k:'i', label:'ILI exact', render:r => chk(r.i), sortKey:r => -r.i},
  {grp:'an', k:'m', label:'Label in members', render:r => chk(r.m), sortKey:r => -r.m},
  {grp:'an', k:'d', label:'Def. overlap', render:r => r.n ? `${fmt(r.n)} <span class="muted">tokens</span>` : '<span class="muted">–</span>', sortKey:r => -r.n},
];

/* ---------- PangoLink goal tabs ---------- */
const G = D.goals, GS = G ? G.summary : null, V = D.versions || {};
const SY = G ? G.SY : {}, IT = G ? G.IT : {};
const sum = o => Object.values(o || {}).reduce((a, b) => a + b, 0);
const itemCell = q => { const [l, d] = IT[q] || [LAB[q] || '', '']; return `${wdl(q, `<b>${esc(l || q)}</b>`)} <span class="id">${esc(q)}</span>${d ? `<div class="sub">${esc(d)}</div>` : ''}`; };
const itemText = q => (IT[q] || [LAB[q] || ''])[0] + ' ' + q;
const synCell = (sid, ili) => { if (!sid) return '<span class="muted">–</span>'; const s = SY[sid];
  return s ? `<b>${esc(s[0])}</b><div>${esc(s[1])}</div><div class="sub">${slink(sid)}${(ili || s[2]) ? ' · ' + ilink(ili || s[2]) : ''}${s[3] ? ' · ' + esc(SRC[s[3]] || s[3]) : ''}</div>`
           : `<span class="id">${esc(sid)}</span> <span class="muted">not in OEWN/OENN</span>`; };
const synText = sid => { const s = SY[sid] || ['', '']; return sid + ' ' + s[0] + ' ' + s[1]; };
const qList = v => (v || '').split('|').filter(Boolean).map(q => wdl(q, esc((IT[q] || [LAB[q] || q])[0] || q)) + ` <span class="id">${esc(q)}</span>`).join('<br>');
const short = (q, sid) => `${esc((IT[q] || [''])[0] || q)} (${esc(q)})${sid ? ' → ' + esc(((SY[sid] || [''])[0] || sid).split(', ').slice(0, 3).join(', ')) : ''}`;

/* status: [label, marker, what to do]; marker: fine = OK as it is, needs = a person decides, wrong = a fix is needed */
const ST = {
  s1: {add:['Item lacks the synset ID','wrong','Add it (ready to send)'],
       item_has_other_id:['Item has another synset ID','needs','Adding would give it two: decide which is right'],
       id_on_other_item:['Synset ID already on another item','needs','Adding would put it on two items: decide which'],
       no_ids:['No WordNet 3.1 ID and no ILI','needs','Nothing Wikidata can hold yet: propose a new ILI to CILI'],
       no_wn31_id:['No WordNet 3.1 ID','fine','Only the ILI can be added (see ILI tabs)'],
       item_redirect:['QID in WordNet is a redirect','wrong','Fix the QID in WordNet to the target item'],
       item_deleted:['QID in WordNet is deleted','wrong','Fix or drop the QID in WordNet'],
       item_invalid:['Not a QID','wrong','WordNet holds something that is not a QID: fix it'],
       item_unknown:['Item not checked','needs','Could not be checked: run again']},
  i1: {add:['Item lacks the ILI','wrong','Add it (ready to send)'],
       item_has_other_id:['Item has another ILI','needs','Adding would give it two: decide which is right'],
       id_on_other_item:['ILI already on another item','needs','Adding would put it on two items: decide which'],
       ili_not_in_cili:['ILI not in CILI','wrong','Fix the ILI in WordNet'],
       ili_deprecated:['ILI deprecated in CILI','wrong','Use the ILI that replaces it'],
       item_redirect:['QID in WordNet is a redirect','wrong','Fix the QID in WordNet to the target item'],
       item_deleted:['QID in WordNet is deleted','wrong','Fix or drop the QID in WordNet'],
       item_invalid:['Not a QID','wrong','WordNet holds something that is not a QID: fix it'],
       item_unknown:['Item not checked','needs','Could not be checked: run again']},
  s2: {propose:['WordNet has no QID for this synset','needs','Check it, then propose the link to WordNet'],
       conflict:['WordNet links the synset to another QID','needs','Wikidata and WordNet disagree: decide which is right'],
       stale_id:['Synset ID not in WordNet','wrong','Old or mistyped ID: fix it on Wikidata']},
  i2: {propose:['WordNet has no QID for this ILI\'s synset','needs','Check it, then propose the link to WordNet'],
       conflict:['WordNet links the synset to another QID','needs','Wikidata and WordNet disagree: decide which is right'],
       no_synset:['No WordNet synset has this ILI','needs','Valid in CILI, unused by WordNet: check the concept'],
       ili_not_in_cili:['ILI not in CILI','wrong','Not a real ILI: fix it on Wikidata'],
       ili_deprecated:['ILI deprecated in CILI','wrong','Replace it with the ILI that supersedes it']},
  s4: {name_matches_none:['Item name in none of its synsets','wrong','Probably all wrong: check first'],
       name_matches_one:['Item name in one of its synsets','needs','Likely keep that one, remove the others'],
       name_matches_several:['Item name in several of its synsets','needs','Real polysemy: decide which one fits the item'],
       stale_id:['A synset ID is not in WordNet','wrong','Old or mistyped ID: remove it on Wikidata']},
  con:{disagree:['Synset ID and ILI are different concepts','wrong','One of the two is wrong: decide which'],
       several_ids:['Several IDs, the other one missing','needs','Decide on the duplicates tab first, then add'],
       id_not_in_cili:['ID not in CILI\'s WordNet 3.1 table','needs','CILI cannot confirm the pair: check by hand'],
       add_ili:['Has a synset ID, ILI missing','wrong','Add the ILI from CILI\'s table (ready to send)'],
       add_synset_id:['Has an ILI, synset ID missing','wrong','Add the synset ID from CILI\'s table (ready to send)']},
};
const MARK = {good:['✓ Good','valid'], fine:['✓ Fine as it is','valid'], needs:['⚠ Needs a decision','unresolved'], wrong:['✗ Wrong','remove']};
const stPill = (tab, st) => { const s = ST[tab][st] || [st, 'needs']; return `<span class="pill ${MARK[s[1]][1]}">${esc(s[0])}</span>`; };
const stFilter = tab => ({k:'st', label:'Status: any', opts:() => Object.entries(ST[tab]).filter(([k]) => G[tab].some(r => r.st === k)).map(([k, v]) => [k, v[0]]), get:r => r.st});
const srcFilter = {k:'src', label:'From: any', opts:() => Object.entries(SRC), get:r => r.src};
const MERGE_NOTE = '<div class="note">Open English WordNet and Open English Namenet are shown separately until Namenet moves into WordNet (<a href="https://github.com/globalwordnet/english-wordnet/issues/1403" target="_blank" rel="noopener">english-wordnet #1403</a>).</div>';
const SRC = {OEWN:'Open English WordNet', OENN:'Open English Namenet'};
const OUT = f => G && G.outputs.find(o => o.file === f);
const dl = (f, label) => OUT(f) ? `<a class="btn" href="${esc(OUT(f).path)}" download>${label} <span class="muted">${fmt(OUT(f).n)}</span></a>` : '';

/* good / fine / needs / wrong box: one line per status, each with a real example from the data */
const GOOD = GS && GS.good_example;
const goodLine = what => `<div class="gbrow"><span class="pill valid">${MARK.good[0]}</span> <span>${what}${GOOD ? ` <span class="ex">${esc(GOOD.label)} (${esc(GOOD.q)}) ↔ ${esc(GOOD.members.split(', ').slice(0, 2).join(', '))} · ${esc(GOOD.synset_id)} · ${esc(GOOD.ili)}</span>` : ''}</span></div>`;
const boxRow = (mark, label, action, example) => `<div class="gbrow"><span class="pill ${MARK[mark][1]}">${MARK[mark][0]}</span> <span><b>${esc(label)}</b> → ${esc(action)}${example ? ` <span class="ex">${example}</span>` : ''}</span></div>`;
function goodBad(tab, good, rows, exFn) {
  const counts = {}; rows.forEach(r => counts[r.st] = (counts[r.st] || 0) + 1);
  const ex = st => { const r = rows.find(x => x.st === st); return r ? exFn(r) : ''; };
  const order = ['fine', 'needs', 'wrong'];
  const present = Object.entries(ST[tab]).filter(([k]) => counts[k]).sort((a, b) => order.indexOf(a[1][1]) - order.indexOf(b[1][1]));
  return `<details class="gb" open><summary>What good and bad entries look like</summary>${goodLine(good)}
    ${present.map(([k, v]) => boxRow(v[1], v[0], v[2], ex(k))).join('')}</details>`;
}
function chips(tab, rows) {
  const c = {}; rows.forEach(r => c[r.st] = (c[r.st] || 0) + 1);
  return `<div class="chips">${Object.entries(ST[tab]).filter(([k]) => c[k]).map(([k, v]) => `<button class="chip pill ${MARK[v[1]][1]}" data-st="${k}">${esc(v[0])} <b>${fmt(c[k])}</b></button>`).join('')}</div>`;
}
/* the duplicate tabs (one ID on several items, several IDs on one item) use the S3/I3 verdicts */
function dupBox(rows, kind) {
  const val = r => kind === 'ili' ? r.ili : r.sid;
  const groupText = r => { const g = rows.filter(x => val(x) === val(r)); return g.map(x => `${esc(x.lab || x.q)} (${esc(x.q)})`).join(' + ') + ` · ${esc(val(r))}`; };
  const itemText = r => { const g = rows.filter(x => x.q === r.q); return `${esc(r.lab || r.q)} (${esc(r.q)}) · ` + g.map(x => esc(x.ili || x.sid)).join(' + '); };
  const ex = pred => { const r = rows.find(pred); return r ? (kind === 'item' ? itemText(r) : groupText(r)) : '<i>none in today\'s data</i>'; };
  const what = {sid:'one synset ID on one item', ili:'one ILI on one item', item:'one item with one ILI'}[kind];
  return `<details class="gb" open><summary>What good and bad entries look like</summary>${goodLine(what)}
    ${boxRow('fine', kind === 'item' ? 'The item really covers both concepts' : 'Same concept, split by Wikidata', 'keep all (WordNet lumps synonyms, Wikidata splits them)', ex(r => r.role === 'valid'))}
    ${kind === 'item' ? '' : boxRow('fine', 'One of the items is a redirect', 'keep it: never remove the statement a redirect depends on', kind === 'sid' ? 'Q272388 → Q202526 (Portuguese man-of-war)' : '<i>none in today\'s data</i>')}
    ${boxRow('needs', 'One right, the others wrong', 'keep one: the value is removed from the rest', ex(r => r.role === 'remove' || r.role === 'keep'))}
    ${boxRow('needs', 'Not sure yet', 'decide later: nothing is removed', ex(r => r.role === 'deferred'))}
    ${boxRow('wrong', kind === 'item' ? 'None of the ILIs is the item\'s concept' : 'None of the items is the concept', 'remove all', ex(r => r.reason === 'decision_remove'))}</details>`;
}
function goalTab(el, tab, cfg) {
  el.innerHTML = `<div class="card"><h2>${esc(tabTitle(tab))}</h2><p class="q">${cfg.question}</p>${cfg.note || ''}
    ${goodBad(tab, cfg.good, G[tab], cfg.ex)}${chips(tab, G[tab])}<div class="toolbar">${cfg.downloads || ''}</div><div id="t-${tab}"></div></div>`;
  const order = Object.keys(ST[tab]);  // statuses in the order they are listed in ST
  const t = makeTable($('#t-' + tab, el), {rows:G[tab], cols:[{k:'st', label:'Status', render:r => stPill(tab, r.st), text:r => (ST[tab][r.st] || [r.st])[0],
      sortKey:r => order.indexOf(r.st)}, ...cfg.cols],
    filters:[stFilter(tab), ...(cfg.filters || [])], limit:500, sort:0});
  el.addEventListener('click', e => { const b = e.target.closest('[data-st]'); if (b) t.setFilter('st', b.dataset.st); });
}

const TABS_S = ['s1','s2','s3','s4'], TABS_I = ['i1','i2','i3','i4'];
const groupsOf = (rows, key) => new Set(rows.map(key)).size;
const s3rows = D.p8814, i3rows = D.p5063.filter(r => (r.vt || '').includes('unique_value')), i4rows = D.p5063.filter(r => (r.vt || '').includes('single_value'));
const tabs = [
  {id:'overview', label:'Overview'},
  ...(G ? [
  {id:'s1', label:'WordNet synset links missing on Wikidata', n:G.s1.length, grp:'WordNet synset IDs · P8814'},
  {id:'s2', label:'Wikidata synset links missing in WordNet', n:G.s2.length},
  {id:'s3', label:'WordNet synsets on several Wikidata QIDs', n:groupsOf(s3rows, r => r.sid)},
  {id:'s4', label:'Wikidata QIDs with several WordNet synsets', n:G.s4.length},
  {id:'con', label:'Wikidata QIDs whose synset ID and ILI don\'t match', n:G.con.length, grp:'Synset ID + ILI together'},
  {id:'i1', label:'WordNet ILIs missing on Wikidata', n:G.i1.length, grp:'Interlingual Index IDs (ILIs) · P5063'},
  {id:'i2', label:'Wikidata ILIs missing in WordNet or CILI', n:G.i2.length},
  {id:'i3', label:'ILIs on several Wikidata QIDs', n:groupsOf(i3rows, r => r.ili)},
  {id:'i4', label:'Wikidata QIDs with several ILIs', n:groupsOf(i4rows, r => r.q)},
  {id:'rel', label:'WordNet relations as Wikidata statements (study)', n:D.relations ? D.relations.pairs.length : undefined, grp:'More'},
  {id:'out', label:'Downloads', n:G.outputs.length}] : []),
  {id:'res', label:'Resources'},
  {id:'tech', label:'Technical details'},
];
$('#stamp').innerHTML = `Data as of<br>Wikidata ${esc(V.wikidata || S.data_date)}<br>Open English WordNet ${esc(V.oewn || '?')}<br>Open English Namenet ${esc(V.oenn || '?')}${GS ? '<br>CILI ' + esc(GS.sources.cili) : ''}`;
const SIDE = {s1:'wn', s2:'wd', s3:'wn', s4:'wd', con:'wd', i1:'wn', i2:'wd', i3:'wn', i4:'wd', rel:'wn'};  // the side each tab's name starts from
/* rail icons: one per kind of check (same icon for the synset and ILI version), line-drawn so they follow the theme */
const ICON_PATHS = {
  home:'<path d="M3 11.5 12 4l9 7.5"/><path d="M5.5 10v10h5v-6h3v6h5V10"/>',
  link:'<path d="M9 7.5 10.8 5.7a4 4 0 0 1 5.7 5.7L14.7 13.2"/><path d="M15 16.5l-1.8 1.8a4 4 0 0 1-5.7-5.7l1.8-1.8"/><path d="M4 4l2.5 2.5M17.5 17.5 20 20"/>',
  split:'<circle cx="4.5" cy="12" r="1.8"/><path d="M6.3 12H10l7-6M10 12h7M10 12l7 6"/><circle cx="19" cy="6" r="1.6"/><circle cx="19" cy="12" r="1.6"/><circle cx="19" cy="18" r="1.6"/>',
  merge:'<circle cx="19.5" cy="12" r="1.8"/><path d="M17.7 12H14L7 6M14 12H7M14 12l-7 6"/><circle cx="5" cy="6" r="1.6"/><circle cx="5" cy="12" r="1.6"/><circle cx="5" cy="18" r="1.6"/>',
  neq:'<path d="M5 9.5h14M5 14.5h14M16 5 8 19"/>',
  tree:'<circle cx="12" cy="5" r="2"/><path d="M12 7v4M6 15v-4h12v4"/><circle cx="6" cy="17" r="2"/><circle cx="18" cy="17" r="2"/>',
  download:'<path d="M12 4v11M7 10.5l5 5 5-5M5 20h14"/>',
  book:'<path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5z"/><path d="M5 19.5A1.5 1.5 0 0 0 6.5 21H19M9 7h6"/>',
  gear:'<path d="M18.69 9.93L21.36 10.39L21.36 13.61L18.69 14.07L18.19 15.27L19.76 17.48L17.48 19.76L15.27 18.19L14.07 18.69L13.61 21.36L10.39 21.36L9.93 18.69L8.73 18.19L6.52 19.76L4.24 17.48L5.81 15.27L5.31 14.07L2.64 13.61L2.64 10.39L5.31 9.93L5.81 8.73L4.24 6.52L6.52 4.24L8.73 5.81L9.93 5.31L10.39 2.64L13.61 2.64L14.07 5.31L15.27 5.81L17.48 4.24L19.76 6.52L18.19 8.73Z"/><circle cx="12" cy="12" r="3"/>',
};
const TAB_ICON = {overview:'home', s1:'link', s2:'link', i1:'link', i2:'link', s3:'split', i3:'split', s4:'merge', i4:'merge',
  con:'neq', rel:'tree', out:'download', res:'book', tech:'gear'};
const icon = id => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[TAB_ICON[id]] || ''}</svg>`;
$('#tabbar').innerHTML = tabs.map(t => (t.grp !== undefined ? `<div class="ng">${esc(t.grp)}</div>` : '') + `<button class="tab" data-tab="${t.id}" title="${esc(t.label)}"><span class="ic">${icon(t.id)}${SIDE[t.id] ? `<span class="dot ${SIDE[t.id]}"></span>` : ''}</span><span class="lbl">${esc(t.label)}</span>${t.n !== undefined ? `<span class="n">${fmt(t.n)}</span>` : ''}</button>`).join('');
$('#panels').innerHTML = tabs.map(t => `<section class="panel" id="p-${t.id}"></section>`).join('');

const T = {};
const built = {};
const sCols = [{grp:'wn', k:'sid', label:'Synset (words · definition)', cls:'wide', render:r => synCell(r.sid, r.ili), text:r => synText(r.sid)},
  {grp:'wd', k:'q', label:'Item', cls:'wide', render:r => itemCell(r.q) + (r.rt ? `<div class="sub">→ redirects to ${qList(r.rt)}</div>` : ''), text:r => itemText(r.q)}];
function build(id) {
  if (built[id]) return; built[id] = true;
  const el = $('#p-' + id);
  if (id === 'overview') return overview(el);
  if (id === 's1') return goalTab(el, 's1', {title:'WordNet synsets not on Wikidata', question:'WordNet links a synset to a QID. Does that item carry the synset ID (P8814)?', note:MERGE_NOTE,
    good:`the item carries the synset ID WordNet links it to`, ex:r => short(r.q, r.sid) + ' · ' + esc(r.sid) + (r.wd ? ' · item has ' + esc(r.wd) : '') + (r.oth ? ' · already on ' + esc(r.oth) : '') + (r.rt ? ' · redirects to ' + esc(r.rt) : ''), downloads:dl('s1_add_p8814.txt', 'QuickStatements: add P8814'),
    cols:[...sCols, {grp:'an', k:'src', label:'From', render:r => esc(SRC[r.src] || r.src)}, {grp:'an', k:'wd', label:'Item already has', render:r => esc(r.wd)}, {grp:'an', k:'oth', label:'ID already on', cls:'wide', render:r => qList(r.oth)}], filters:[srcFilter]});
  if (id === 'i1') return goalTab(el, 'i1', {title:'WordNet ILIs not on Wikidata', question:'WordNet links a synset to a QID. Does that item carry the synset\'s ILI (P5063)?',
    good:`the item carries the ILI of the synset WordNet links it to`, ex:r => short(r.q, r.sid) + ' · ' + esc(r.ili) + (r.wd ? ' · item has ' + esc(r.wd) : '') + (r.oth ? ' · already on ' + esc(r.oth) : ''), downloads:dl('i1_add_p5063.txt', 'QuickStatements: add P5063'),
    cols:[...sCols, {grp:'an', k:'src', label:'From', render:r => esc(SRC[r.src] || r.src)}, {grp:'an', k:'wd', label:'Item already has', render:r => esc(r.wd)}, {grp:'an', k:'oth', label:'ILI already on', cls:'wide', render:r => qList(r.oth)}], filters:[srcFilter]});
  if (id === 's2') return goalTab(el, 's2', {title:'Wikidata QIDs not in WordNet', question:'A Wikidata item carries a synset ID. Does WordNet link that synset to this QID?', note:MERGE_NOTE,
    good:`WordNet links the synset to the same QID`, ex:r => short(r.q, r.sid) + ' · ' + esc(r.sid) + (r.rq ? ' · WordNet says ' + esc(r.rq) : ''), downloads:dl('s2_review.csv', 'Review list'),
    cols:[{grp:'wd', k:'q', label:'Item', cls:'wide', render:r => itemCell(r.q), text:r => itemText(r.q)}, {grp:'wn', k:'sid', label:'Synset on the item', cls:'wide', render:r => synCell(r.sid), text:r => synText(r.sid)},
          {grp:'an', k:'rq', label:'WordNet links it to', cls:'wide', render:r => qList(r.rq)}], filters:[srcFilter]});
  if (id === 'i2') return goalTab(el, 'i2', {title:'Wikidata ILIs not in WordNet or CILI', question:'A Wikidata item carries an ILI. Is it valid in CILI, and does WordNet link its synset to this QID?',
    good:`the ILI is active in CILI and WordNet links its synset to the same QID`, ex:r => short(r.q) + ' · ' + esc(r.ili) + (r.rq ? ' · WordNet says ' + esc(r.rq) : ''), downloads:dl('i2_review.csv', 'Review list'),
    cols:[{grp:'wd', k:'q', label:'Item', cls:'wide', render:r => itemCell(r.q), text:r => itemText(r.q)}, {grp:'wn', k:'ili', label:'ILI on the item', render:r => ilink(r.ili) + (r.sup ? `<div class="sub">superseded by ${ilink(r.sup)}</div>` : '')},
          {grp:'wn', k:'sid', label:'Synset with this ILI', cls:'wide', render:r => synCell(r.sid, r.ili), text:r => synText(r.sid)}, {grp:'an', k:'rq', label:'WordNet links it to', cls:'wide', render:r => qList(r.rq)}]});
  if (id === 's4') return goalTab(el, 's4', {title:'QIDs with several synset IDs', question:'A Wikidata item carries more than one synset ID. Which one, if any, is right?', note:MERGE_NOTE,
    good:'one item carries one synset ID', ex:r => short(r.q) + ' → ' + r.ids.map(x => esc(((SY[x[0]] || [''])[0] || x[0]).split(', ')[0])).join(' / '), downloads:dl('s4_review.csv', 'Review list'),
    cols:[{grp:'wd', k:'q', label:'Item', cls:'wide', render:r => itemCell(r.q), text:r => itemText(r.q)},
          {grp:'wn', k:'ids', label:'Its synset IDs', cls:'wide', render:r => r.ids.map(x => `<div class="sib">${synCell(x[0])}${x[2] ? ` <span class="pill s ${x[2] === 'keep' ? 'valid' : 'remove'}">suggest ${x[2]}</span>` : ''}${x[3] ? ' <span class="pill s remove">stale</span>' : ''}${x[4] ? ' <span class="pill s unresolved">also on another QID</span>' : ''}</div>`).join(''), text:r => r.ids.map(x => synText(x[0])).join(' '), sortKey:r => -r.ids.length}]});
  if (id === 'con') return goalTab(el, 'con', {title:'QIDs where synset ID and ILI don\'t match', question:'CILI publishes which ILI belongs to which WordNet 3.1 synset ID. Do the two IDs on each item match that table, and are both there?',
    good:'the item carries both IDs, and CILI pairs them', ex:r => `${short(r.q)} has ${esc(r.s || 'no synset ID')} and ${esc(r.i || 'no ILI')}` + (r.st === 'add_ili' ? ` → add ${esc(r.es)}` : r.st === 'add_synset_id' ? ` → add ${esc(r.ei)}` : r.st === 'disagree' ? ` · CILI pairs ${esc(r.s)} with ${esc(r.es)}` : ''), downloads:dl('consistency_add.txt', 'QuickStatements: add missing ID') + dl('consistency_review.csv', 'Review list'),
    cols:[{grp:'wd', k:'q', label:'Item', cls:'wide', render:r => itemCell(r.q) + (r.m ? ' <span class="pill s unresolved">several IDs: see the duplicates tabs</span>' : ''), text:r => itemText(r.q)},
          {grp:'wd', k:'s', label:'P8814 on item', render:r => r.s.split('|').filter(Boolean).map(slink).join('<br>') || '–'}, {grp:'wd', k:'i', label:'P5063 on item', render:r => r.i.split('|').filter(Boolean).map(ilink).join('<br>') || '–'},
          {grp:'an', k:'es', label:'CILI: ILI for that P8814', render:r => r.es.split('|').filter(Boolean).map(ilink).join('<br>') || '–'}, {grp:'an', k:'ei', label:'CILI: synset for that P5063', render:r => r.ei.split('|').filter(Boolean).map(slink).join('<br>') || '–'}]});
  if (id === 's3' || id === 'i3' || id === 'i4') {
    const rows = id === 's3' ? s3rows : id === 'i3' ? i3rows : i4rows;
    const title = tabTitle(id);
    const q = {s3:'One synset ID sits on more than one Wikidata item. Keep one, keep all, or remove all?', i3:'One ILI sits on more than one Wikidata item. Keep one, keep all, or remove all?', i4:'A Wikidata item carries more than one ILI. Which one is right?'}[id];
    el.innerHTML = `<div class="card"><h2>${title}</h2><p class="q">${q}</p>${id === 's3' ? MERGE_NOTE : ''}${dupBox(rows, {s3:'sid', i3:'ili', i4:'item'}[id])}<div class="toolbar">${id !== 'i4' ? dl('s3_i3_removals.txt', 'QuickStatements: removals') : ''}</div><div id="t-${id}"></div></div>`;
    T[id] = makeTable($('#t-' + id, el), {rows, cols:violationCols(), limit:500, filters:[{k:'cat', label:'All categories', opts:catOpts(rows), get:r => r.cat}, {k:'role', label:'All verdicts', opts:roleOpts, get:r => r.role}, ...srcFilters]});
    return;
  }
  if (id === 'rel') return relations(el);
  if (id === 'out') { el.innerHTML = `<div class="card"><h2>Downloads</h2><p class="q">Everything the tabs produce, in one place. Nothing here has been run on Wikidata.</p>
    <div class="toolbar"><a class="btn primary" href="${esc(G.zip)}" download>Download all (zip)</a></div>
    <table class="plain"><tr><th>File</th><th>Kind</th><th>Lines</th></tr>${G.outputs.map(o => `<tr><td><a href="${esc(o.path)}" download>${esc(o.path.split('/').pop())}</a></td><td>${esc(o.kind)}</td><td>${fmt(o.n)}</td></tr>`).join('')}</table>
    <div class="note">Every add cites its source: “stated in” Open English WordNet (Q142136596) or the Collaborative InterLingual Index (Q56317170).</div></div>`; return; }
  if (id === 'res') { const kinds = [...new Set(D.resources.map(r => r.kind))];
    el.innerHTML = `<div class="card"><h2>Resources</h2><p class="q">Everything PangoLink reads, cites or links to.</p>
      ${kinds.map(k => `<h3>${esc(k)}</h3><table class="plain">${D.resources.filter(r => r.kind === k).map(r => `<tr><td style="width:38%"><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.name)}</a></td><td class="muted">${esc(r.use)}</td></tr>`).join('')}</table>`).join('')}</div>`; return; }
  if (id === 'tech') return technical(el);
}
const tabTitle = id => (tabs.find(t => t.id === id) || {label:id}).label;
const propLink2 = p => `<a href="https://www.wikidata.org/wiki/Property:${p}" target="_blank" rel="noopener">${p}</a>`;

function overview(el) {
  if (!G) { el.innerHTML = '<div class="card">Run scripts/analyze_goals.py for this run to see the goals.</div>'; return; }
  const A = GS.agreed, L = GS.links, agreed = sum(A), links = sum(L);
  const n = (tab, keys) => keys ? keys.reduce((a, k) => a + ((GS[tab] || {})[k] || 0), 0) : sum(GS[tab]);
  const dec = sum(D.decided), fixesN = D.fixes.length;
  const needs = tab => G[tab].filter(r => (ST[tab][r.st] || [, 'needs'])[1] === 'needs').length;
  const unit = (id, v, what) => `<td class="num"><a href="#${id}" data-show="${id}">${fmt(v)}</a> <span class="muted">${what}</span></td>`;
  const dash = '<td class="num muted">–</td>', num = v => `<td class="num">${fmt(v)}</td>`;
  const rows = [
    [`Links WordNet has that Wikidata is missing`, unit('s1', G.s1.length, 'links'), unit('i1', G.i1.length, 'links'), num(needs('s1') + needs('i1')), dash, num(n('s1', ['add']) + n('i1', ['add']))],
    [`Links Wikidata has that WordNet is missing`, unit('s2', G.s2.length, 'links'), unit('i2', G.i2.length, 'links'), num(needs('s2') + needs('i2')), dash, dash],
    [`One WordNet ID on several Wikidata items`, unit('s3', groupsOf(s3rows, r => r.sid), 'synsets'), unit('i3', groupsOf(i3rows, r => r.ili), 'ILIs'), num(new Set(reviewRows.map(r => r.prop + (r.prop === 'P5063' ? r.ili : r.sid))).size), num(dec), num(fixesN)],
    [`Several WordNet IDs on one Wikidata item`, unit('s4', G.s4.length, 'items'), unit('i4', groupsOf(i4rows, r => r.q), 'items'), num(needs('s4') + groupsOf(i4rows, r => r.q)), dash, dash],
    [`Wikidata items whose synset ID and ILI don't match`, `<td class="num" colspan="2"><a href="#con" data-show="con">${fmt(G.con.length)}</a> <span class="muted">items, out of ${fmt(GS.sources.wikidata_items)} that carry either ID</span></td>`, num(needs('con')), dash, num(n('consistency', ['add_ili','add_synset_id']))],
    [`WordNet relations as Wikidata statements`, D.relations ? `<td class="num" colspan="2"><a href="#rel" data-show="rel">${fmt(D.relations.pairs.length)}</a> <span class="muted">pairs studied, ${fmt(D.relations.pairs.filter(p => !p[5]).length)} not linked yet</span></td><td colspan="3" class="muted">study only</td>` : `<td colspan="5" class="muted"><a href="#rel" data-show="rel">study not started</a></td>`],
  ];
  el.innerHTML = `
  <div class="card hero">${D.icon}<div><h2>PangoLink</h2><p class="q">Every WordNet ↔ Wikidata link, checked both ways: what is missing on each side, what is duplicated, what disagrees.</p>
    <div class="links"><a href="https://github.com/yapy28/pangolink" target="_blank" rel="noopener">GitHub</a> · <a href="https://www.wikidata.org/wiki/Wikidata:WikiProject_WordNet" target="_blank" rel="noopener">WikiProject WordNet</a> · <span class="muted">Review sheet (new one coming)</span> · <span class="muted">Review app (not live yet)</span></div></div></div>
  <div class="card"><h2>Fully agreed</h2><p class="q">WordNet links a synset to a QID, the item carries that synset ID and its ILI, and CILI confirms the pair.</p>
    <div class="bar"><div style="width:${100 * agreed / links}%;background:var(--valid)">${pct(agreed, links)}</div><div style="width:${100 - 100 * agreed / links}%;background:var(--head)"></div></div>
    <div class="scroll"><table class="plain"><tr><th></th><th>Links in WordNet</th><th>Fully agreed</th></tr>
    ${Object.keys(L).map(s => `<tr><td>${esc({OEWN:'Open English WordNet', OENN:'Open English Namenet'}[s] || s)}</td><td class="num">${fmt(L[s])}</td><td class="num">${fmt(A[s] || 0)} <span class="muted">${pct(A[s] || 0, L[s])}</span></td></tr>`).join('')}
    <tr><th>Total</th><th class="num">${fmt(links)}</th><th class="num">${fmt(agreed)} <span class="muted">${pct(agreed, links)}</span></th></tr></table></div></div>
  <div class="card"><h2>What PangoLink checks</h2>
    <div class="scroll"><table class="plain goals"><tr><th>Check</th><th class="num">WordNet synset IDs<br><span class="muted">P8814</span></th><th class="num">Interlingual Index IDs<br><span class="muted">P5063</span></th>
      <th class="num">Waiting for a reviewer</th><th class="num">Decided by a reviewer</th><th class="num">Prepared for QuickStatements<br><span class="muted">not sent yet</span></th></tr>
    ${rows.map(r => `<tr><td>${r[0]}</td>${r.slice(1).join('')}</tr>`).join('')}</table></div>
    <div class="note">Click a number to open its list. One item can appear in more than one row. Nothing has been sent to Wikidata.</div></div>`;
  el.addEventListener('click', e => { const lk = e.target.closest('[data-show]'); if (lk) { e.preventDefault(); show(lk.dataset.show); } });
}

/* WordNet relations: what Wikidata already says for each pair. A and B are the two synsets, named per relation. */
const RELS = {
  instance_hypernym:{name:'is an instance of', a:'instance', b:'class', ex:'Kumasi is a city'},
  hypernym:{name:'is a kind of', a:'narrower', b:'broader', ex:'a manor is a kind of mansion'},
  mero_part:{name:'has as a part', a:'whole', b:'part', ex:'Iowa has Des Moines as a part'},
  mero_member:{name:'has as a member', a:'group', b:'member', ex:'the family Apocynaceae has the genus Acocanthera'},
  mero_substance:{name:'is made of', a:'thing', b:'substance', ex:'ilmenite contains titanium'},
};
function relations(el) {
  const R = D.relations;
  if (!R) { el.innerHTML = `<div class="card"><h2>${esc(tabTitle('rel'))}</h2><p class="q">Study not run yet.</p></div>`; return; }
  const L = R.summary.labels, plab = p => `${esc(L[p] || p)} <span class="id">${esc(p)}</span>`;
  const how = (rel, k) => { const [p, dir] = k.split(' '); const r = RELS[rel]; const fwd = dir === 'from->to';
    return `${r[fwd ? 'a' : 'b']} → ${r[fwd ? 'b' : 'a']}: ${plab(p)}`; };
  const goodPair = R.pairs.find(p => R.rels[p[0]] === 'mero_member' && p[5].split(' ').includes('P171<'));
  const rows = R.rels.map(rel => { const x = R.summary.relations[rel], r = RELS[rel];
    return `<tr><td><b>${esc(r.name)}</b><div class="sub">e.g. ${esc(r.ex)}</div></td><td class="num">${fmt(x.pairs)}</td>
      <td class="num">${fmt(x.connected)} <span class="muted">${pct(x.connected, x.pairs)}</span></td>
      <td>${x.top.slice(0, 3).map(([k, n]) => `<div>${how(rel, k)} <span class="muted">${fmt(n)}</span></div>`).join('')}</td>
      <td class="num">${fmt(x.pairs - x.connected)}</td></tr>`; }).join('');
  el.innerHTML = `<div class="card"><h2>${esc(tabTitle('rel'))}</h2>
    <p class="q">WordNet links its synsets with relations (a city is an instance of “city”, a state has cities as parts). Where both synsets have a Wikidata item, could the relation become a Wikidata statement? First: how does Wikidata already link these pairs?</p>
    <div class="note">Study only: nothing is proposed or sent. Pairs where each synset has exactly one QID.</div>
    <div class="scroll"><table class="plain"><tr><th>WordNet relation</th><th class="num">Pairs with a QID on both sides</th><th class="num">Already linked on Wikidata</th><th>How Wikidata links them (most common)</th><th class="num">Not linked yet</th></tr>${rows}</table></div>
    <details class="gb" open><summary>What we learned</summary>
      <div class="gbrow"><span class="pill valid">${MARK.good[0]}</span> <span>the pair is linked with the property that fits the kind of thing ${goodPair ? `<span class="ex">${esc(goodPair[4])} (${esc(goodPair[2])}) → parent taxon → ${esc(goodPair[3])} (${esc(goodPair[1])})</span>` : ''}</span></div>
      <ul><li><b>The right property depends on the kind of thing:</b> people take occupation (P106), not instance of · places take country (P17) or located in (P131), not part of · species take parent taxon (P171), not member of.</li>
      <li><b>Pairs not linked yet are the candidates:</b> each would get the property Wikidata uses for the same kind of pair, then go to review.</li></ul></details>
    <div id="t-rel"></div></div>`;
  const pr = R.pairs.map(p => ({rel:R.rels[p[0]], a:p[1], b:p[2], aw:p[3], bw:p[4], links:p[5]}));
  makeTable($('#t-rel', el), {rows:pr, limit:500, cols:[
    {k:'rel', label:'WordNet relation', render:r => esc(RELS[r.rel].name), text:r => RELS[r.rel].name},
    {grp:'wd', k:'a', label:'A', cls:'wide', render:r => `${wdl(r.a, `<b>${esc(r.aw)}</b>`)} <span class="id">${esc(r.a)}</span><div class="sub">${esc(RELS[r.rel].a)}</div>`, text:r => r.aw + ' ' + r.a},
    {grp:'wd', k:'b', label:'B', cls:'wide', render:r => `${wdl(r.b, `<b>${esc(r.bw)}</b>`)} <span class="id">${esc(r.b)}</span><div class="sub">${esc(RELS[r.rel].b)}</div>`, text:r => r.bw + ' ' + r.b},
    {grp:'an', k:'links', label:'Already on Wikidata', cls:'wide', render:r => r.links ? r.links.split(' ').map(x => `<div>${how(r.rel, x.slice(0, -1) + (x.endsWith('>') ? ' from->to' : ' to->from'))}</div>`).join('') : '<span class="pill unresolved">not linked yet</span>',
     text:r => r.links.split(' ').map(x => L[x.slice(0, -1)] || '').join(' ') + (r.links ? '' : ' not linked')}],
    filters:[{k:'rel', label:'Relation: any', opts:() => R.rels.map(k => [k, RELS[k].name]), get:r => r.rel},
             {k:'linked', label:'Linked: any', opts:() => [['1', 'Already linked'], ['0', 'Not linked yet']], get:r => r.links ? '1' : '0'}]});
}

function technical(el) {
  el.innerHTML = `<div class="card"><h2>Technical details</h2><p class="q">Our own working view: flags, categories, keep reasons, full tables, pipeline, files.</p>
    <div class="toolbar">${['map:All mappings','all:All violations','why:Keep reasons','method:Pipeline','files:Files','fixes:Removal commands'].map(s => `<button class="btn" data-sub="${s.split(':')[0]}">${s.split(':')[1]}</button>`).join('')}</div></div><div id="tech-body"></div>`;
  const body = $('#tech-body', el);
  const sub = id => {
    el.querySelectorAll('[data-sub]').forEach(b => b.classList.toggle('primary', b.dataset.sub === id));
    if (id === 'map') { body.innerHTML = `<div class="card"><div id="t-map"></div></div>`;
      makeTable($('#t-map', body), {rows:D.mappings, cols:mapCols(), sort:0, limit:500, filters:[
        {k:'j', label:'On Wikidata: any', opts:() => [['1','Item carries an ID'],['0','Item carries neither ID']], get:r => r.j},
        {k:'src', label:'Source: any', opts:() => [['OEWN','OEWN'],['OENN','OENN']], get:r => r.src}]}); }
    if (id === 'all') { const rows = [...D.p8814, ...D.p5063]; body.innerHTML = `<div class="card"><div id="t-all"></div></div>`;
      makeTable($('#t-all', body), {rows, limit:500, cols:[{k:'prop', label:'Property', render:r => propCell(r.prop), text:r => r.prop}, ...violationCols()],
        filters:[{k:'prop', label:'Both properties', opts:() => [['P8814','P8814'],['P5063','P5063']], get:r => r.prop}, {k:'cat', label:'All categories', opts:catOpts(rows), get:r => r.cat}, {k:'role', label:'All verdicts', opts:roleOpts, get:r => r.role}, ...srcFilters]}); }
    if (id === 'why') body.innerHTML = `<div class="card"><table class="plain"><tr><th>Keep reason (S3/I3)</th><th>P8814</th><th>P5063</th></tr>
      ${Object.keys(REASON).map(k => { const g = p => (D.reasons.find(x => x.prop === p && x.reason === k) || {n:0}).n; return (g('P8814') || g('P5063')) ? `<tr><td>${WEAK.has(k) ? '<span class="pill s unresolved">weak</span> ' : ''}${esc(REASON[k])}</td><td>${fmt(g('P8814'))}</td><td>${fmt(g('P5063'))}</td></tr>` : ''; }).join('')}</table></div>`;
    if (id === 'method') method(body);
    if (id === 'files') files(body);
    if (id === 'fixes') fixes(body);
  };
  el.addEventListener('click', e => { const b = e.target.closest('[data-sub]'); if (b) sub(b.dataset.sub); });
  sub('map');
}

function qsText(list) { return list.map(f => `-${f.remove}|${f.prop}|"${f.value}"`).join('\n'); }
function fixes(el) {
  const n8 = D.fixes.filter(f=>f.prop==='P8814').length, n5 = D.fixes.length - n8;
  el.innerHTML = `<div class="card"><h2>${fmt(D.fixes.length)} removals (${fmt(n8)} ${propLink('P8814')} · ${fmt(n5)} ${propLink('P5063')})</h2>
    <div class="alert warn"><b>Use the commands below, not the files in <code>quickstatements/</code>.</b> Those files use an older format that QuickStatements rejects.</div>
    <div class="toolbar"><button class="btn primary" id="copy">Copy V1 commands</button><button class="btn" id="dl">Download .txt</button><span class="muted" id="qsnote"></span></div>
    <pre class="box" id="qsbox"></pre></div>
  <div class="card"><h2>Removal table</h2><div id="t-fixes"></div></div>`;
  const box = $('#qsbox', el), sel = () => D.fixes;
  box.textContent = qsText(sel());
  $('#copy', el).onclick = async () => { try { await navigator.clipboard.writeText(box.textContent); $('#qsnote', el).textContent = 'Copied.'; } catch { $('#qsnote', el).textContent = 'Copy blocked by browser — select the text manually.'; } };
  $('#dl', el).onclick = () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([box.textContent+'\n'], {type:'text/plain'})); a.download = 'violation_removals_quickstatements_v1.txt'; a.click(); };
  makeTable($('#t-fixes', el), {rows:D.fixes, cols:[
    {k:'prop', label:'Property', render:r => propCell(r.prop), text:r => r.prop+' '+PROP[r.prop].n},
    {grp:'wd', k:'lab', label:'Remove from', cls:'wide', render:r => namedLink(r.remove), text:r => (r.lab||'')+' '+r.remove},
    {grp:'wd', k:'klab', label:'Keep on', cls:'wide', render:r => namedLink(r.keep), text:r => (r.klab||'')+' '+r.keep},
    {grp:'wn', k:'sdef', label:'Synset (lemmas · definition)', cls:'wide', render:r => `<b>${esc(r.mem)}</b><div>${esc(r.sdef)}</div><div class="sub">${r.prop==='P8814' ? slink(r.value) : ilink(r.value)}</div>`, text:r => r.mem+' '+r.sdef+' '+r.value},
    {grp:'an', k:'cat', label:'Category', render:r=>esc(catLabel(r.cat)), text:r=>catLabel(r.cat)},
    {grp:'an', k:'reason', label:'Why this keep', render:reasonCell, text:r=>REASON[r.reason]||''},
    {grp:'an', k:'rev', label:'Needs review?', render:revPill, text:r=>r.rev?'review':'', sortKey:r=>-r.rev}],
    filters:[{k:'prop',label:'Both properties',opts:()=>[['P8814','P8814'],['P5063','P5063']],get:r=>r.prop},
             {k:'rev',label:'Review: any',opts:()=>[['1','Review first only']],get:r=>r.rev},
             {k:'reason',label:'Reason: any',opts:()=>Object.entries(REASON),get:r=>r.reason}]});
}

function method(el) {
  el.innerHTML = `
  <div class="card"><h2>What this repository does</h2>
    <p>Two connected jobs around Open English WordNet (OEWN) / Open English Namenet (OENN) and Wikidata:</p>
    <ol>
      <li><b>Import pipeline (Jul–Aug 2026):</b> extract OEWN/OENN synsets that carry a Wikidata QID, compare them with what Wikidata already links via P8814 (WordNet synset ID) / P5063 (Interlingual Index), turn the missing ones (the “backlog”) into QuickStatements, import and verify. The <i>All mappings</i> tab shows this comparison table.</li>
      <li><b>Violation clean-up (Sep 2026 →):</b> the imported and pre-existing statements produce duplicate-value constraint violations on Wikidata. We fetch them, classify each as a real error or a legitimate duplicate (polysemy, synonyms), and propose removals. This dashboard covers this part.</li>
    </ol></div>
  <div class="card"><h2>Import pipeline</h2>
    <p><code>extract_yaml.py</code> → <code>fetch_wikidata.py</code> → <code>build_comparison_table.py</code> → backlog (manual work in Google Sheets) → import via QuickStatements (scripts now in <code>archive/</code>) → <code>verify_import.py</code></p>
    <p class="muted">Snapshots in README: 2026-07-01 — 22,670 candidate pairs, 70.95% already in Wikidata; 2026-08-16 — 22,691 pairs, 96.01% in Wikidata, 906 left in the backlog.</p>
    <table class="plain"><tr><th>QuickStatements batch (Aug 2026)</th><th>Done</th><th>Error</th></tr>
    ${D.batches.map(b => `<tr><td>${esc(b.batch)}</td><td>${fmt(b.done)}</td><td>${fmt(b.error)}</td></tr>`).join('')}</table></div>
  <div class="card"><h2>Violation pipeline</h2>
    <table class="plain"><tr><th>Step</th><th>Script</th><th>Output</th></tr>
      <tr><td>1 Fetch</td><td><code>fetch_violations.py</code></td><td><code>p*_violations_from_wd.csv</code></td></tr>
      <tr><td>2 Classify</td><td><code>categorize_all_final.py</code></td><td><code>p*_violations_final.csv</code></td></tr>
      <tr><td>3 Source cross-check</td><td><code>crosscheck_sources.py</code></td><td><code>source_crosscheck.csv</code></td></tr>
      <tr><td>4 Proposals</td><td><code>generate_proposals_v2.py</code></td><td><code>keep_decisions.csv</code>, <code>quickstatements/*.txt</code></td></tr>
      <tr><td>5 Dashboard</td><td><code>generate_dashboard.py</code></td><td><code>index.html</code> (repo root)</td></tr>
      <tr><td>6 Review sheet</td><td><code>export_review_sheet.py</code> / <code>import_decisions.py</code></td><td><code>review_sheet.xlsx</code> / <code>manual_review/decisions.csv</code></td></tr>
      <tr><td colspan="3" class="muted">All of it: <code>python scripts/run_pipeline.py</code>. Superseded scripts live in <code>archive/</code>.</td></tr></table></div>
  <div class="card"><h2>Classification and keep-decision</h2>
    <ul><li><b>P8814:</b> if one QID's label is among the synset members it is kept; if both are, the pair is a valid polysemy. Otherwise fall back to similarity between the QID description and the synset definition (best score is kept).</li>
    <li><b>P5063:</b> label/description similarity to the synset definition; <i>Dissimilar QIDs</i> are the real violations, the keep QID is the best-scoring one.</li>
    <li>Groups where neither QID clearly fits (<i>Different concepts</i>, <i>Multiple QIDs with mismatches</i>) form the <b>Review queue</b>.</li></ul></div>`;
}

function files(el) {
  el.innerHTML = `<div class="card"><h2>Output files</h2>
    <table class="plain"><tr><th>File</th><th>Description</th><th>Lines</th><th>Size</th></tr>
    ${D.files.map(f => `<tr><td><a href="${esc(S.run_rel + '/' + f.path)}">${esc(f.path)}</a></td><td>${esc(f.desc)}</td><td>${fmt(f.lines)}</td><td>${fmt(f.kb)} KB</td></tr>`).join('')}</table></div>`;
}

function show(id, push=true) {
  if (!tabs.some(t => t.id === id)) id = 'overview';
  build(id);
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === 'p-'+id));
  document.querySelectorAll('.tab[data-tab]').forEach(t => t.classList.toggle('active', t.dataset.tab === id));
  if (push) { try { history.replaceState(null, '', '#'+id); } catch {} }
  window.scrollTo({top:0});
}
$('#logo').innerHTML = D.icon;
document.head.insertAdjacentHTML('beforeend', `<link rel="icon" href="data:image/svg+xml,${encodeURIComponent(D.tab_icon.replace('currentColor', '#2b2f36'))}">`);
$('#tabbar').addEventListener('click', e => { const t = e.target.closest('[data-tab]'); if (t) { show(t.dataset.tab); $('#side').classList.remove('open'); t.blur(); } });
$('#menu').onclick = () => $('#side').classList.toggle('open');
try { if (localStorage.getItem('pinned') === '1') { document.body.classList.add('pinned'); $('#pin').checked = true; } } catch {}
$('#pin').onchange = e => { document.body.classList.toggle('pinned', e.target.checked); try { localStorage.setItem('pinned', e.target.checked ? '1' : '0'); } catch {} };
$('#theme').onclick = () => {
  const cur = document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  const next = cur === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('theme', next); } catch {}
};
try { const t = localStorage.getItem('theme'); if (t) document.documentElement.dataset.theme = t; } catch {}
show(location.hash.slice(1) || 'overview', false);
</script>
</body>
</html>
"""

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Generate the violations dashboard HTML.")
    parser.add_argument("run_dir", nargs="?", default=None,
                        help="output run dir (default: latest data/output/*/ with p8814_violations_final.csv)")
    main(parser.parse_args().run_dir)
