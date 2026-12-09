# TODO

## Now
Updated 2026-11-28. Current priorities for WordNet2Wikidata constraint violation analysis and mapping management.

| Priority | Work | Status | Next Step |
|---|---|---|---|
| P1 | Prepare for OENN moving into OEWN | Waiting on english-wordnet #1403 / PR #1456 | When it merges: read OENN from OEWN's `name.*` files (POS `e`), drop the separate OENN source (now tracked at `12d0947`), check no synset is counted twice |
| P2 | Propose new ILIs for WordNet synsets with no ILI and no WordNet 3.1 ID | 140 synsets, see "WordNet synsets not on Wikidata" | Via CILI's process (PROPOSING_ILIS.md): OEWN marks them `ili="in"`, then a PR against `ili.ttl` |
| P3 | Research a Wikidata property for OEWN's own synset IDs | None found by search (only P8814 = WN 3.1, P5063 = ILI) | Check property proposals; if none, consider proposing one |
| P1 | Review and apply QuickStatements fixes | Ready | Manually review proposed fixes in comprehensive dashboard, then apply via QuickStatements |
| P1 | Verify fixes on Wikidata | Pending | After applying fixes, re-run fetch_violations.py to confirm violations resolved |
| P2 | Set up drift detection baseline | Pending | Run full scan and save baseline state for future comparison |
| P2 | Schedule periodic re-scans | Pending | Automate weekly/monthly violation scans |
| P3 | Manual review of edge cases | Pending | Review MULTIPLE_ILIS_POS_DIFFERENCE and MULTIPLE_QIDS_WITH_MISMATCHES categories |
| P3 | Propose new ILIs for missing mappings | Pending | Review missingILIs.csv and prepare proposals for GWA |

## Backlog

- **Act on the review decisions**: every tab imports today (decided counts on the dashboard; "don't add" / "both fine" gate the prepared adds); still to build: s4/i4 and "move to another QID" removals, con fixes, rel statements, s2/i2 WordNet proposals
- **Enhanced similarity matching**: Improve confidence scoring with better semantic similarity metrics
- **Automated fix application**: Build script to automatically apply QuickStatements fixes (with manual approval gate)
- **Cross-repo synchronization**: Sync fixes across english-wordnet, english-namenet, and wikidata
- **Dashboard improvements**: Add filters, search, and better visualization to comprehensive dashboard
- **Missing ILIs**: Review and propose new ILIs from missingILIs.csv (80+ entries identified)

## Detail

### Current State (2026-11-01)

**Constraint Violation Analysis:**
- P8814 violations: 1,977 total, 856 real violations identified
- P5063 violations: 784 total, 312 real violations identified
- QuickStatements generated: 515 total (440 P8814 + 75 P5063)
- Comparison table: 2,354 rows with fix tracking
- Comprehensive dashboard: 6 tabs with all data

**Files Generated:**
- `data/output/20261101/p8814_violations_final.csv` - Final P8814 violations with categorization
- `data/output/20261101/p5063_violations_final.csv` - Final P5063 violations with categorization
- `data/output/20261101/full_comparison_table.csv` - Complete comparison with 2,354 rows
- `data/output/20261101/comprehensive_dashboard.html` - Interactive HTML dashboard
- `data/output/20261101/quickstatements/p8814_fixes_quickstatements.txt` - 440 QuickStatements
- `data/output/20261101/quickstatements/p5063_fixes_quickstatements.txt` - 75 QuickStatements

**Category Breakdown:**
- ONE_IN_MEMBERS_DESC_MISMATCH: QID in members but definition doesn't match → **One QID in members, definition mismatch**
- BOTH_IN_MEMBERS: Both QIDs found in synset members → **Both QIDs in synset members**
- DIFFERENT_CONCEPTS: QIDs represent different concepts → **Different concepts**
- MULTIPLE_ILIS_POS_DIFFERENCE: Same ILI on multiple QIDs with different POS → **Multiple ILIs, different POS**
- DISSIMILAR_QIDS: QIDs with low similarity → **Dissimilar QIDs**

### Next Actions

1. **Review proposed fixes** (P1): Open `comprehensive_dashboard.html`, go to Comparison tab, review rows with "FIX_PROPOSED" status
2. **Apply fixes** (P1): Use QuickStatements files to apply fixes to Wikidata
3. **Verify** (P1): Re-run `fetch_violations.py` to confirm fixes worked
4. **Baseline for drift** (P2): Save current state as baseline for future drift detection
5. **Schedule scans** (P2): Set up cron or GitHub Actions for periodic re-scans

### Open Questions

- **Dashboard layout mistakes**: some layout problems were reported but not specified. Need a screenshot or a list of tabs/elements that look wrong.
- **Where to host the dashboard**: GitHub Pages today. Could also be served from minitechnicus.eu (static Astro site on Cloudflare, no backend). Not decided; the Pages URL changed to `.../data/output/20261101/...` after the run-folder rename.
- **Interactive review**: decisions go through the live review workbook for now (the dashboard is read-only). A truly interactive version needs a backend; see the on-Wikidata plan once it is written.
- **Review sheet checks**: confirm in the live workbook that the Decision dropdowns and hover notes survived the import; to refresh the live sheet, upload pangolink_review.xlsx with File -> Import -> Upload -> Replace spreadsheet

- Should we automatically apply fixes or always require manual review?
- How often should we re-scan for new violations? (Weekly? Monthly?)
- Should we track which fixes have been applied vs just proposed?
- Do we need to sync with english-wordnet and english-namenet repos, or are all fixes Wikidata-side?

## WordNet Community Decisions

From 2026-11-02 WordNet presentation (see FINDINGS.md for details):
- **Caracara**: Keep both QIDs (deliberate synonym pair)
- **Man-of-war**: Keep both (redirect item)
- **Cholestasis/Acholia**: Keep both, propose WordNet-side synset split

These are recorded in `data/output/20261101/manual_review/decisions.csv` and override automatic proposals.

### References

- System architecture (superseded): See `archive/docs/SYSTEM_ARCHITECTURE.md`
- Previous work: See `DONE.md`
- Detailed findings: See `FINDINGS.md`

### Before any removal runs on Wikidata (folded in from docs/WORKFLOW.md, 2026-11-01)

1. **Weak decisions** (review queue tab): P8814 groups with no source QID and no label in members (80), P5063 ties (44).
2. **57 P5063 ILIs**: the source repos map the ILI to *both* QIDs. Decide per case: valid duplicate, or source-side fix by PR.
3. **7 P8814 synsets** where the source names a QID that is not one of the duplicated items: that QID may be missing the statement.
4. **QuickStatements format for keep-groups**: the generator still writes the old `-QID|prop|value|S248|keep` form; the dashboard's Fixes tab shows the correct quoted form (remove-groups already use it).
5. **Test batch**: run 5-10 removals where the source repos are silent and both statements pre-date the import, then re-check the constraint report.

### Later (folded in)

- **Closing loop**: re-fetch violations after fixes run and record what was applied (`fix_applied` is `FALSE` everywhere today).
- **(confirm)** Which PRs went to english-wordnet / english-namenet / CILI and their merge state; whether the 2026-09-29 QID-sync fork commits should be PR'd.
- **127 synsets with a QID but no ILI** (`missing_ilis_verified.csv`): needs CILI work.
- **Adding new mappings**: see the "Adding new mappings" section of `README.md`.
