"""The merged Open English WordNet tree (since #1456) and its one ID quirk.

english-wordnet PR #1456 (merged 2026-12-08) folded Open English Namenet into the OEWN
repository: the name synsets live in src/yaml/name.*.yaml (+ entries-*-name.yaml) with
partOfSpeech "e" and keys ending in "-e". Everywhere else - CILI's ili-map-wn31,
Wikidata's P8814, and pangolink's own outputs and decisions - the same synsets are
known by their historical "-n" IDs, so "-e" keys are normalised to "-n" on read.
There is one corpus and one source label: OEWN. english-namenet itself is legacy;
nothing reads it anymore.
"""
import re

_E_KEY = re.compile(r"^\d{8}-e$")


def normalize_synset_id(sid) -> str:
    """Name files key their synsets "...-e"; the rest of the world uses "...-n" for the same synset."""
    sid = str(sid)
    return sid[:-2] + "-n" if _E_KEY.match(sid) else sid
