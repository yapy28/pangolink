#!/usr/bin/env python3
"""
PangoLink goal analysis: one result table per dashboard tab, both directions.

Reads the run folder (all_synsets.csv, comparison_table.csv, wikidata_wordnet_links.csv,
p8814_single_value_from_wd.csv) and CILI (ili.ttl + ili-map-pwn31.tab), writes data/output/<run>/goals/:

  s1_missing_on_wikidata.csv   repo synset -> item, item lacks that P8814
  i1_missing_on_wikidata.csv   repo synset's ILI -> item, item lacks that P5063
  s2_missing_in_repos.csv      P8814 on an item that the repos do not link
  i2_missing_in_repos.csv      P5063 on an item that the repos do not link
  s4_one_item_many_synsets.csv items with several P8814, sorted by whether the item's name is in the synsets
  consistency.csv              items whose P8814 and P5063 disagree according to CILI (or miss one)
  cili.csv                     CILI as used: ili, status, superseded_by, wn31 synset
  summary.json                 every count the overview shows, plus the source versions

Items the repos link but Wikidata knows no ID for are checked once (exists / redirect / deleted) via the
API, one call at a time, cached in goals/item_status.csv.

Usage:
    python scripts/analyze_goals.py [data/output/<run>] [--cili DIR]
"""
import argparse
import csv
import json
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_wikidata import API_ENDPOINT, USER_AGENT, RetryLater  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CILI = BASE_DIR / "scripts" / "data_sources" / "upstream" / "cili"
QID_RE = re.compile(r"^Q[1-9][0-9]*$")
csv.field_size_limit(10_000_000)


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write(path, fieldnames, data):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(data)


def norm(text):
    return re.sub(r"[\s_]+", " ", (text or "").strip().lower())


# ---- CILI --------------------------------------------------------------------------------------

def load_cili(cili_dir):
    """ili -> {status, superseded_by, wn31}; wn31 synset -> ili."""
    cili, subject = {}, None
    for line in open(cili_dir / "ili.ttl", encoding="utf-8"):
        m = re.match(r"<(i\d+)>", line)
        if m:
            subject = m.group(1)
            cili[subject] = {"status": "active", "superseded_by": ""}
        elif subject:
            s = re.search(r"ili:status\s+ili:(\w+)", line)
            if s:
                cili[subject]["status"] = s.group(1)
            s = re.search(r"ili:supersededBy\s+<(i\d+)>", line)
            if s:
                cili[subject]["superseded_by"] = s.group(1)
    wn31 = {}
    for line in open(cili_dir / "ili-map-pwn31.tab", encoding="utf-8"):
        ili, synset = line.split()[:2]
        wn31[synset] = ili
        if ili in cili:
            cili[ili]["wn31"] = synset
    return cili, wn31


# ---- item status (exists / redirect / deleted) ------------------------------------------------

def item_status(qids, cache_path):
    cache = {r["qid"]: r for r in rows(cache_path)} if cache_path.exists() else {}
    todo = sorted(set(qids) - set(cache))
    for i in range(0, len(todo), 50):
        batch, data = todo[i:i + 50], None
        for attempt in range(8):
            try:
                r = requests.get(API_ENDPOINT, params={
                    "action": "wbgetentities", "format": "json", "ids": "|".join(batch),
                    "props": "info|labels|descriptions", "languages": "en", "maxlag": 5},
                    headers={"User-Agent": USER_AGENT}, timeout=60)
                if r.status_code == 429 or r.headers.get("X-Database-Lag"):
                    raise RetryLater(float(r.headers.get("Retry-After", 5)))
                r.raise_for_status()
                data = r.json()
                if "error" in data:
                    sys.exit(f"Wikidata API error for {batch}: {data['error']}")
                break
            except RetryLater as wait:
                if attempt == 7:
                    raise
                time.sleep(wait.seconds)
            except (requests.RequestException, ValueError):
                if attempt == 7:
                    raise
                time.sleep(2.0 * (attempt + 1))
        for key, ent in data.get("entities", {}).items():
            if "missing" in ent:
                cache[key] = {"qid": key, "status": "deleted", "target": "", "label": "", "description": ""}
            else:
                target = ent.get("id", key)
                cache.setdefault(key, {"qid": key})
                cache[key].update(status="redirect" if target != key else "ok", target=target if target != key else "",
                                  label=ent.get("labels", {}).get("en", {}).get("value", ""),
                                  description=ent.get("descriptions", {}).get("en", {}).get("value", ""))
        for red in data.get("redirects", []) if isinstance(data.get("redirects"), list) else []:
            cache.setdefault(red["from"], {"qid": red["from"]}).update(status="redirect", target=red["to"])
        print(f"  item status: {min(i + 50, len(todo))}/{len(todo)}")
    write(cache_path, ["qid", "status", "target", "label", "description"], cache.values())
    return cache


# ---- analysis -----------------------------------------------------------------------------------

def analyze(run_dir, cili_dir):
    out = run_dir / "goals"
    out.mkdir(exist_ok=True)
    cili, wn31 = load_cili(cili_dir)
    write(out / "cili.csv", ["ili", "status", "superseded_by", "wn31"],
          ({"ili": k, **v} for k, v in cili.items()))

    # repo side: every synset, and every (synset -> item) link
    synsets, by_ili = {}, defaultdict(list)
    for r in rows(run_dir / "all_synsets.csv"):
        r["qids"] = [q for q in r["wikidata_qid"].split("|") if q]
        synsets[r["synset_id"]] = r
        if r["ili"]:
            by_ili[r["ili"]].append(r)

    # Wikidata side: every item with P8814 / P5063
    wd = defaultdict(lambda: {"ssid": set(), "ili": set(), "label": "", "desc": ""})
    on_ssid, on_ili = defaultdict(set), defaultdict(set)
    for r in rows(run_dir / "wikidata_wordnet_links.csv"):
        q = r["qid"]
        if not q.startswith("Q"):
            continue
        wd[q]["label"], wd[q]["desc"] = r["entity_label"], r["entity_description"]
        if r["ssid"]:
            wd[q]["ssid"].add(r["ssid"])
            on_ssid[r["ssid"]].add(q)
        if r["ili"]:
            wd[q]["ili"].add(r["ili"])
            on_ili[r["ili"]].add(q)

    links = [(s, q) for s in synsets.values() for q in s["qids"]]
    status = item_status([q for _, q in links if q not in wd and QID_RE.match(q)], out / "item_status.csv")

    def item(q):
        if q in wd:
            return wd[q]["label"], wd[q]["desc"], "ok", ""
        if not QID_RE.match(q):
            return "", "", "invalid", ""  # e.g. 'n.a' in the source YAML
        st = status.get(q, {})
        return st.get("label", ""), st.get("description", ""), st.get("status", "unknown"), st.get("target", "")

    def base(s, q):
        label, desc, st, target = item(q)
        return {"synset_id": s["synset_id"], "source": s["source"], "members": s["members"].replace("|", ", "),
                "definition": s["definition"], "ili": s["ili"], "qid": q, "label": label, "description": desc,
                "item_status": st, "redirect_to": target}

    summary = {"sources": {}, "s1": Counter(), "i1": Counter(), "s2": Counter(), "i2": Counter(),
               "s4": Counter(), "consistency": Counter(), "agreed": Counter(), "links": Counter()}

    # S1 / I1 / fully agreed -------------------------------------------------------------------
    s1, i1 = [], []
    for s, q in links:
        sid, ili = s["synset_id"], s["ili"]
        summary["links"][s["source"]] += 1
        on = wd.get(q) if q in wd else None
        ssid_ok = bool(on) and sid in on["ssid"]
        ili_ok = bool(on) and bool(ili) and ili in on["ili"]
        if ssid_ok and ili_ok and wn31.get(sid) == ili:
            summary["agreed"][s["source"]] += 1
            if "good_example" not in summary and len(on["ssid"]) == 1 and len(on["ili"]) == 1:
                summary["good_example"] = {"q": q, "label": on["label"], "synset_id": sid, "ili": ili,
                                           "members": s["members"].replace("|", ", ")}
        label, desc, st, target = item(q)
        if not ssid_ok:
            if st != "ok":
                why = "item_" + st
            elif sid not in wn31:
                why = "no_ids" if not ili else "no_wn31_id"  # no ID Wikidata can hold: needs a new ILI
            elif on and on["ssid"]:
                why = "item_has_other_id"
            elif on_ssid.get(sid):
                why = "id_on_other_item"
            else:
                why = "add"
            s1.append({**base(s, q), "status": why, "wd_ids": "|".join(sorted(on["ssid"])) if on else "",
                       "other_items": "|".join(sorted(on_ssid.get(sid, set()) - {q}))})
            summary["s1"][why] += 1
        if ili and not ili_ok:
            c = cili.get(ili)
            if st != "ok":
                why = "item_" + st
            elif c is None:
                why = "ili_not_in_cili"
            elif c["status"] == "deprecated":
                why = "ili_deprecated"
            elif on and on["ili"]:
                why = "item_has_other_id"
            elif on_ili.get(ili):
                why = "id_on_other_item"
            else:
                why = "add"
            i1.append({**base(s, q), "status": why, "wd_ids": "|".join(sorted(on["ili"])) if on else "",
                       "other_items": "|".join(sorted(on_ili.get(ili, set()) - {q})),
                       "superseded_by": (c or {}).get("superseded_by", "")})
            summary["i1"][why] += 1
    cols = ["status", "synset_id", "source", "ili", "members", "definition", "qid", "label", "description",
            "item_status", "redirect_to", "wd_ids", "other_items", "superseded_by"]
    write(out / "s1_missing_on_wikidata.csv", cols, s1)
    write(out / "i1_missing_on_wikidata.csv", cols, i1)

    # S2 / I2 ----------------------------------------------------------------------------------
    s2, i2 = [], []
    for q, d in wd.items():
        for sid in sorted(d["ssid"]):
            s = synsets.get(sid)
            if s and q in s["qids"]:
                continue
            why = "stale_id" if s is None else ("conflict" if s["qids"] else "propose")
            s2.append({"status": why, "qid": q, "label": d["label"], "description": d["desc"], "synset_id": sid,
                       "source": s["source"] if s else "", "members": s["members"].replace("|", ", ") if s else "",
                       "definition": s["definition"] if s else "", "repo_qids": "|".join(s["qids"]) if s else ""})
            summary["s2"][why] += 1
        for ili in sorted(d["ili"]):
            owners = by_ili.get(ili, [])
            if any(q in s["qids"] for s in owners):
                continue
            c = cili.get(ili)
            if c is None:
                why = "ili_not_in_cili"
            elif c["status"] == "deprecated":
                why = "ili_deprecated"
            elif not owners:
                why = "no_synset"
            elif any(s["qids"] for s in owners):
                why = "conflict"
            else:
                why = "propose"
            s = owners[0] if owners else None
            i2.append({"status": why, "qid": q, "label": d["label"], "description": d["desc"], "ili": ili,
                       "synset_id": s["synset_id"] if s else "", "source": s["source"] if s else "",
                       "members": s["members"].replace("|", ", ") if s else "",
                       "definition": s["definition"] if s else "",
                       "repo_qids": "|".join(q2 for s in owners for q2 in s["qids"]),
                       "superseded_by": (c or {}).get("superseded_by", "")})
            summary["i2"][why] += 1
    cols = ["status", "qid", "label", "description", "synset_id", "ili", "source", "members", "definition",
            "repo_qids", "superseded_by"]
    write(out / "s2_missing_in_repos.csv", cols, s2)
    write(out / "i2_missing_in_repos.csv", cols, i2)

    # S4: one item, many synset IDs, sorted by the item's name only (no WordNet hierarchy) ------
    in_s3 = {r["synset_id"] for r in rows(run_dir / "p8814_violations_from_wd.csv")}
    s4_by_item = defaultdict(list)
    for r in rows(run_dir / "p8814_single_value_from_wd.csv"):
        s4_by_item[r["qid"]].append(r)
    s4 = []
    for q, rs in s4_by_item.items():
        label = rs[0]["wikidata_label"]
        hits = [r["synset_id"] for r in rs if norm(label) in {norm(m) for m in r["synset_members"].split("|")}]
        if any(r["synset_in_sources"] == "0" for r in rs):
            why = "stale_id"
        else:
            why = {0: "name_matches_none", 1: "name_matches_one"}.get(len(hits), "name_matches_several")
        summary["s4"][why] += 1
        for r in sorted(rs, key=lambda r: r["synset_id"]):
            s4.append({"status": why, "qid": q, "label": label, "description": rs[0]["wikidata_description"],
                       "n_ids": len(rs), "synset_id": r["synset_id"], "members": r["synset_members"].replace("|", ", "),
                       "definition": r["synset_definition"], "name_match": "1" if r["synset_id"] in hits else "",
                       "suggest": ("keep" if r["synset_id"] in hits else "drop") if why == "name_matches_one" else "",
                       "stale": "1" if r["synset_in_sources"] == "0" else "",
                       "also_in_s3": "1" if r["synset_id"] in in_s3 else ""})
    write(out / "s4_one_item_many_synsets.csv", ["status", "qid", "label", "description", "n_ids", "synset_id",
          "members", "definition", "name_match", "suggest", "stale", "also_in_s3"], s4)

    # Consistency: P8814 and P5063 on the same item, judged by CILI's WordNet 3.1 map ---------
    ili_to_wn31 = {v: k for k, v in wn31.items()}
    con = []
    for q, d in wd.items():
        ss, ii = d["ssid"], d["ili"]
        expected = {wn31[s] for s in ss if s in wn31}
        if (len(ss) > 1 and not ii) or (len(ii) > 1 and not ss):
            why = "several_ids"  # S4 / I4 must pick the right ID before the other one can be added
        elif ss and ii:
            if any(s not in wn31 for s in ss):
                why = "id_not_in_cili"
            elif expected == ii:
                why = "agree"
            else:
                why = "disagree"
        elif ss:
            why = "add_ili" if expected else "id_not_in_cili"
        else:
            why = "add_synset_id" if all(i in ili_to_wn31 for i in ii) else "id_not_in_cili"
        summary["consistency"][why] += 1
        if why == "agree":
            continue
        con.append({"status": why, "qid": q, "label": d["label"], "description": d["desc"],
                    "p8814": "|".join(sorted(ss)), "p5063": "|".join(sorted(ii)),
                    "cili_ili_for_p8814": "|".join(sorted(expected)),
                    "cili_synset_for_p5063": "|".join(sorted(ili_to_wn31.get(i, "") for i in ii)),
                    "multi": "1" if len(ss) > 1 or len(ii) > 1 else ""})
    write(out / "consistency.csv", ["status", "qid", "label", "description", "p8814", "p5063",
          "cili_ili_for_p8814", "cili_synset_for_p5063", "multi"], con)

    def head(path):
        try:
            return subprocess.run(["git", "-C", str(path), "log", "-1", "--format=%h %cs"],
                                  capture_output=True, text=True, check=True).stdout.strip()
        except (subprocess.CalledProcessError, FileNotFoundError):
            return ""
    summary["sources"] = {"cili": head(cili_dir), "cili_concepts": len(cili),
                          "wikidata_items": len(wd), "synsets": Counter(s["source"] for s in synsets.values())}
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=dict), encoding="utf-8")
    for k in ("links", "agreed", "s1", "i1", "s2", "i2", "s4", "consistency"):
        print(f"{k:12} {dict(summary[k])}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir", nargs="?", type=Path)
    ap.add_argument("--cili", type=Path, default=DEFAULT_CILI)
    args = ap.parse_args()
    run_dir = args.run_dir or sorted(p for p in (BASE_DIR / "data" / "output").glob("*")
                                     if (p / "all_synsets.csv").exists())[-1]
    analyze(run_dir, args.cili)


if __name__ == "__main__":
    main()
