# DONE

Finished work, newest first: `- YYYY-MM-DD: what (link/commit)`.

- 2026-12-09: Review sheet live, connected to the dashboard and CI
  - The review workbook (`export_review_workbook.py`) is live as the Google Sheet "PangoLink Review Workbook" (docs.google.com/spreadsheets/d/10SdnHpZoFOwB46yjKAvMDLzP0uh0bOXwKVpy07zQ-ag/edit), linked from the dashboard header; sharing: anyone with the link can edit
  - `import_decisions.py` reads every review tab: the two duplicate-group tabs into manual_review/decisions.csv, the others into their own manual_review/<tab>_decisions.csv (new scripts/tab_decisions.py); verified end to end against the live sheet (18/18 group decisions, all 10 tabs, tab titles matched without punctuation)
  - The dashboard marks decided rows (per-row counts on the overview card, decision pills in the tab tables) and "don't add" / "both fine" pull the row's prepared QuickStatements add (verified: the i1 add file dropped 7369 -> 7368); the review workbook prefills imported decisions in every tab
  - Docs point at the live sheet everywhere: WORKFLOW.md (CI section, review route), README.md, TODO.md, docs/INTERACTIVE_PLAN.md
- 2026-11-26: Folded `docs/WORKFLOW.md` into the live docs; session notes taken out of the repo (gitignored, kept local)
  - Lineage table and the "adding new mappings" plan now live in `README.md`; open items moved to `TODO.md`
  - Round-one state, preserved here: 2,354 statements = 1,351 valid + 488 keep + 515 remove; source cross-check confirmed 192 of 416 P8814 groups, flipped 52 removal lines that contradicted the source, and flagged 44 of 72 P5063 keeps as weak (tie / no evidence); 84% of flagged statements pre-date the import, 158 involve statements our import asserted
- 2026-11-01: Comprehensive dashboard with comparison table and hyperlinks - commit [a03fce8](https://github.com/yapy28/pangolink/commit/a03fce8)
  - Added hyperlinks to QIDs (Wikidata), ILIs, and synset IDs in comparison table
  - Fixed dashboard layout to prevent overlay issues
  - Added padding and better spacing to tab content

- 2026-11-01: Natural category names - commit [a03fce8](https://github.com/yapy28/pangolink/commit/a03fce8)
  - Mapped technical category names (ONE_IN_MEMBERS_DESC_MISMATCH, etc.) to human-readable labels
  - Updated comparison table with both category and category_raw columns
  - All 2,354 rows now display natural category names

- 2026-11-01: README documentation update - commit [2cdd09a](https://github.com/yapy28/pangolink/commit/2cdd09a)
  - Added new scripts to repository structure
  - Added constraint violation analysis statistics and workflow
  - Updated documentation references

- 2026-11-01: Comprehensive dashboard and comparison table - commit [37084d0](https://github.com/yapy28/pangolink/commit/37084d0)
  - Generated comprehensive_dashboard.html with 6 tabs (Overview, P8814, P5063, Proposals, Files, Comparison)
  - Built full_comparison_table.csv with 2,354 rows tracking all violations + proposed fixes
  - Added generate_comprehensive_dashboard.py script
  - Added build_full_comparison.py script
  - Added generate_proposals_v2.py script (fixed QuickStatements parsing)
  - Added SYSTEM_ARCHITECTURE.md documentation

- 2026-09-29: English-wordnet PR for QID updates - commit [8d4ee2a](https://github.com/yapy28/pangolink/commit/8d4ee2a)
  - Updated 7 Wikidata QIDs that redirect to new IDs in english-wordnet repo
  - Removed duplicate Q40658797 from noun.animal.yaml
  - PR pushed to fork, ready for upstream merge

## History

### Constraint Violation Analysis Pipeline (2026-09-29)

- **Violation fetching**: `fetch_violations.py` - Queries Wikidata SPARQL for live P5063/P8814 violations
- **Categorization**: `categorize_violations.py` - Initial categorization of violations as real errors vs valid duplicates
- **Enhanced analysis**: `categorize_violations_enhanced.py` - Added similarity matching and confidence scores
- **Final categorization**: `categorize_all_final.py` - Achieved 100% coverage with 0% REVIEW
- **Dashboard generation**: `generate_dashboard.py` - Static HTML dashboard with interactive tables

### Statistics Achieved

- **P8814**: 1,977 total violations, 856 real, 1,121 valid
- **P5063**: 784 total violations, 312 real, 472 valid
- **QuickStatements**: 515 proposed fixes (440 P8814 + 75 P5063)
- **Comparison table**: 2,354 rows with complete tracking

### Key Decisions

- All fixes are Wikidata-side (not source repos)
- Maintain violation data + QuickStatements + comparison table in one ecosystem
- Use tab-based navigation for dashboard (replaces broken scroll-based ToC)
- System architecture documented in archive/docs/SYSTEM_ARCHITECTURE.md

## Links

- Repository: https://github.com/yapy28/pangolink
- Comprehensive dashboard: `data/output/20261101/comprehensive_dashboard.html`
- Comparison table: `data/output/20261101/full_comparison_table.csv`
- QuickStatements: `data/output/20261101/quickstatements/`
