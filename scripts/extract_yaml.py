"""
Extracts synset entries that have a wikidata mapping from the OEWN tree
(data_sources/english-wordnet/src/yaml) - one corpus since the Namenet fold (#1456):
the name files' -e keys are normalised to the historical -n IDs (source_layout.py).

Writes:
    output/oewn_mapped.csv       — every mapped entry
    output/merged_mapped.csv     — all entries (mapped or not), one row per synset
    output/merged_mapped.csv     — all entries, with in_oewn / in_oenn columns

Columns kept per entry: synset_id, definition, ili, members, wikidata_qid,
multi_qid, qid_count, review_status
Only entries that have a wikidata field are included.
"""
import csv
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

try:
    import yaml
except ImportError:
    print("Installing pyyaml...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "pyyaml"], 
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    import yaml

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))
from source_layout import normalize_synset_id  # noqa: E402

OEWN_ROOT = BASE_DIR / "data_sources" / "english-wordnet" / "src" / "yaml"
OUT_DIR = BASE_DIR / "output"

FIELDNAMES = [
    "synset_id",
    "definition",
    "ili",
    "members",
    "wikidata_qid",
    "multi_qid",
    "qid_count",
    "review_status",
]


def normalize_qids(wikidata_value) -> List[str]:
    if isinstance(wikidata_value, list):
        return [str(q).strip() for q in wikidata_value if str(q).strip()]

    text = str(wikidata_value).strip() if wikidata_value is not None else ""
    if not text:
        return []
    if "|" in text:
        return [q.strip() for q in text.split("|") if q.strip()]
    return [text]


def parse_yaml_file(path: Path) -> List[Dict[str, str]]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"  SKIP (parse error): {path} — {exc}")
        return []

    if not isinstance(data, dict):
        return []

    rows = []
    for synset_id, payload in data.items():
        if not isinstance(synset_id, str) or not isinstance(payload, dict):
            continue
        synset_id = normalize_synset_id(synset_id)

        wikidata = payload.get("wikidata")  # None: no mapping (kept for all_synsets.csv only)

        definition_raw = payload.get("definition", "")
        if isinstance(definition_raw, list):
            definition = " ".join(str(d).strip() for d in definition_raw)
        else:
            definition = str(definition_raw).strip() if definition_raw else ""

        members_raw = payload.get("members", [])
        if isinstance(members_raw, list):
            members = "|".join(str(m).strip() for m in members_raw)
        else:
            members = str(members_raw).strip() if members_raw else ""

        ili_raw = payload.get("ili")
        ili = str(ili_raw).strip() if ili_raw is not None else ""

        qids = normalize_qids(wikidata) if wikidata is not None else []
        wikidata_qid = "|".join(qids)
        qid_count = len(qids)
        multi_qid = "TRUE" if qid_count > 1 else "FALSE"
        review_status = "REVIEW_REQUIRED" if qid_count > 1 else "OK"

        rows.append({
            "synset_id": synset_id,
            "definition": definition,
            "ili": ili,
            "members": members,
            "wikidata_qid": wikidata_qid,
            "multi_qid": multi_qid,
            "qid_count": str(qid_count),
            "review_status": review_status,
            "_mapped": wikidata is not None,
        })

    return rows


def extract_from_repo(root: Path, label: str) -> List[Dict[str, str]]:
    if not root.exists():
        raise SystemExit(f"Missing directory: {root}")

    all_rows = []
    yaml_files = list(root.rglob("*.yaml")) + list(root.rglob("*.yml"))
    print(f"{label}: scanning {len(yaml_files)} YAML files in {root}")
    for fp in sorted(yaml_files):
        rows = parse_yaml_file(fp)
        all_rows.extend(rows)
    print(f"{label}: {len(all_rows)} synsets, {sum(r['_mapped'] for r in all_rows)} with wikidata mapping")
    return all_rows


def write_csv(path: Path, rows: List[Dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote: {path}")


def write_all_synsets(path: Path, all_rows: List[Dict[str, str]]) -> None:
    """Every synset with its ILI, mapped or not: the analysis needs to know which synsets exist."""
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["synset_id", "ili", "members", "definition", "wikidata_qid"],
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"Wrote: {path}")


def main() -> None:
    all_rows = extract_from_repo(OEWN_ROOT, "OEWN")
    write_all_synsets(OUT_DIR / "all_synsets.csv", all_rows)
    mapped = [r for r in all_rows if r["_mapped"]]
    write_csv(OUT_DIR / "merged_mapped.csv", mapped)

    print(f"\nSummary:")
    print(f"  Synsets:        {len(all_rows)}")
    print(f"  With a QID:     {len(mapped)}")


if __name__ == "__main__":
    main()
