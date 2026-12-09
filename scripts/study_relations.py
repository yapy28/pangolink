#!/usr/bin/env python3
"""
WordNet relations as Wikidata statements: the study (read-only, nothing is proposed).

Stage 1 (this script): every WordNet relation whose two synsets both have a QID, from the
OEWN tree as materialised by refresh_mappings.py (the name files are the former OENN
corpus; their -e IDs are normalised to -n, see source_layout.py), with the Wikidata property
it could become. Writes data/output/<run>/relations/pairs.csv and prints counts with examples.

  WordNet relation     Wikidata candidate
  instance_hypernym    P31  instance of
  hypernym             P279 subclass of
  mero_part            P527 has part(s)       (inverse: P361 part of)
  mero_member          P527 has part(s) / P463 member of / P171 parent taxon, depending on the type
  mero_substance       P186 made from material

Stage 2 (--wikidata): ask Wikidata which pairs are already connected by a direct statement, by which
property and in which direction (from -> to, or to -> from). Read-only, one query at a time.
Writes relations/wikidata_links.csv and relations/summary.json (what the Relations tab shows).

Usage:
    python scripts/study_relations.py [data/output/<run>] [--wikidata]
"""
import csv
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

import json
import time

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_wikidata import run_wdqs  # noqa: E402
from source_layout import normalize_synset_id  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent
SOURCE_ROOT = BASE_DIR / "scripts" / "data_sources" / "english-wordnet" / "src" / "yaml"
RELATIONS = {"instance_hypernym": "P31", "hypernym": "P279", "mero_part": "P527", "mero_member": "P527/P463/P171",
             "mero_substance": "P186"}
csv.field_size_limit(10_000_000)


def load_relations():
    """(source, relation, from synset, to synset) for every relation in RELATIONS.

    One OEWN tree since #1456; the name files' -e keys and relation targets are
    normalised to the historical -n IDs (source_layout.py).
    """
    out = []
    for path in sorted(SOURCE_ROOT.rglob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        for sid, syn in data.items():
            if not isinstance(syn, dict):
                continue
            for rel in RELATIONS:
                for target in syn.get(rel) or []:
                    out.append(("OEWN", rel, normalize_synset_id(sid),
                                normalize_synset_id(str(target))))
    print(f"{len(out)} relations read from {SOURCE_ROOT}")
    return out


def main(run_dir=None):
    run_dir = Path(run_dir) if run_dir else sorted(p for p in (BASE_DIR / "data" / "output").glob("*")
                                                   if (p / "all_synsets.csv").exists())[-1]
    with open(run_dir / "all_synsets.csv", newline="", encoding="utf-8") as f:
        syn = {r["synset_id"]: r for r in csv.DictReader(f)}
    qids = {s: [q for q in r["wikidata_qid"].split("|") if q.startswith("Q")] for s, r in syn.items()}

    rels = load_relations()
    totals, both = Counter(), Counter()
    pairs = []
    for source, rel, a, b in rels:
        totals[rel] += 1
        qa, qb = qids.get(a, []), qids.get(b, [])
        if len(qa) == 1 and len(qb) == 1:  # one QID each: an unambiguous candidate statement
            both[rel] += 1
            pairs.append({"relation": rel, "candidate": RELATIONS[rel], "source": source,
                          "from_synset": a, "from_qid": qa[0], "from_words": syn[a]["members"],
                          "to_synset": b, "to_qid": qb[0], "to_words": syn.get(b, {}).get("members", "")})
    out = run_dir / "relations"
    out.mkdir(exist_ok=True)
    with open(out / "pairs.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(pairs[0]))
        w.writeheader()
        w.writerows(pairs)

    random.seed(1)
    by_rel = defaultdict(list)
    for p in pairs:
        by_rel[p["relation"]].append(p)
    for rel in RELATIONS:
        print(f"\n{rel:18} {totals[rel]:>7,} in WordNet · {both[rel]:>6,} with a QID on both sides → {RELATIONS[rel]}")
        for p in random.sample(by_rel[rel], min(4, len(by_rel[rel]))):
            print(f"    {p['from_words'].split('|')[0]} ({p['from_qid']}) → {p['to_words'].split('|')[0]} ({p['to_qid']})")
    print(f"\nWrote {out / 'pairs.csv'} ({len(pairs):,} pairs)")


def check_wikidata(run_dir, batch=250):
    """Direct statements between the two items of each pair, both directions."""
    out = run_dir / "relations"
    with open(out / "pairs.csv", newline="", encoding="utf-8") as f:
        pairs = list(csv.DictReader(f))
    todo = sorted({(p["from_qid"], p["to_qid"]) for p in pairs})
    links = []
    for i in range(0, len(todo), batch):
        values = " ".join(f"(wd:{a} wd:{b})" for a, b in todo[i:i + batch])
        query = f"""SELECT ?a ?b ?p ?dir WHERE {{
  VALUES (?a ?b) {{ {values} }}
  {{ ?a ?p ?b . BIND("from->to" AS ?dir) }} UNION {{ ?b ?p ?a . BIND("to->from" AS ?dir) }}
  FILTER(STRSTARTS(STR(?p), "http://www.wikidata.org/prop/direct/"))
}}"""
        for r in run_wdqs(query):
            links.append({"from_qid": r["a"].rsplit("/", 1)[-1], "to_qid": r["b"].rsplit("/", 1)[-1],
                          "property": r["p"].rsplit("/", 1)[-1], "direction": r["dir"]})
        print(f"  checked {min(i + batch, len(todo)):,}/{len(todo):,} pairs, {len(links):,} links so far")
        time.sleep(1)  # one query at a time, with a pause: the query service is shared
    with open(out / "wikidata_links.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["from_qid", "to_qid", "property", "direction"])
        w.writeheader()
        w.writerows(links)

    props = sorted({l["property"] for l in links})
    labels = {}
    for i in range(0, len(props), 200):
        q = "SELECT ?p ?pLabel WHERE { VALUES ?p { %s } SERVICE wikibase:label { bd:serviceParam wikibase:language \"en\". } }" % \
            " ".join(f"wd:{p}" for p in props[i:i + 200])
        labels.update({r["p"].rsplit("/", 1)[-1]: r["pLabel"] for r in run_wdqs(q)})

    found = defaultdict(list)
    for l in links:
        found[(l["from_qid"], l["to_qid"])].append(f'{l["property"]} {l["direction"]}')
    summary = {"labels": labels, "relations": {}}
    for rel in RELATIONS:
        rp = [p for p in pairs if p["relation"] == rel]
        used = Counter(x for p in rp for x in set(found.get((p["from_qid"], p["to_qid"]), [])))
        connected = sum(1 for p in rp if (p["from_qid"], p["to_qid"]) in found)
        summary["relations"][rel] = {"pairs": len(rp), "connected": connected, "candidate": RELATIONS[rel],
                                     "top": used.most_common(6)}
        print(f"{rel:18} {connected:>6,} of {len(rp):>6,} already connected · " +
              ", ".join(f"{k} ({labels.get(k.split()[0], '?')}) {n}" for k, n in used.most_common(3)))
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    run = Path(args[0]) if args else None
    if "--wikidata" in sys.argv:
        check_wikidata(run or sorted(p for p in (BASE_DIR / "data" / "output").glob("*")
                                     if (p / "relations" / "pairs.csv").exists())[-1])
    else:
        main(run)
