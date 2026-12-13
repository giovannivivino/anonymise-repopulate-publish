# Synthetic data and Hyper extracts

## Data that makes dashboards look alive

- Keep the schema, codes and literals the calcs depend on, such as KPI codes in `IN (...)` lists and
  section names in `CASE`. Otherwise, update those calcs consistently.
- **Fill every combination the views can show**, for example every KPI × every section. Source extracts
  are often partial, which leaves empty trellis panels.
- **Reproduce the semantics of pre-aggregated fields:**
  - Period-to-date values (WTD/MTD/QTD) reset at ISO-week, month and quarter boundaries.
  - Reach metrics saturate: `R += r·(1 − R/Rmax)`.
  - Ratios are weighted period averages.
  - Derived rates come from their counts (churn rate = churned / base).
- Give each segment its own story (trend, weekday profile, one or two events) so the lines differ. Add one
  or two business narratives, such as a launch, a promo or an incident.
- Generate targets too (previous period × ambition ± noise), so "progress vs target" visuals have something
  to show.
- Match units to the number formats (in a two-section format such as `#,##0,K;#,##0.0"%"`, a calc
  multiplied by ±1 picks the section, so rates must be in percent units and small counts show as `0K`). Update parameter defaults to the new
  latest period. These defaults are cached in every sheet.

## Filters and empty sheets

- **Random synthetic data leaves sheets empty**: sheets stack filters such as `is_cancelled=0`,
  `status="active"`, row date ≥ activation date and table-calc alerts. Make each
  single-member filter value dominant, derive the domains from the filters, bins and calc literals, and run
  [verify_excel_filters.py](../scripts/verify_excel_filters.py) `book.twb data.xlsx` (filters on the primary
  source, survivors per sheet). Final external remap of the user's *saved* copy (Desktop
  moved the xlsx to `Data/Data/`): [remap_demo_workbook.py](../scripts/remap_demo_workbook.py) `SRC OUT OUT.xlsx config.json` maps codes
  bijectively in twb literals and every xlsx cell (also codes inside e-mail addresses), plus the brand values,
  field names and extension URLs/ids listed in the config. Keep that config private: it lists the real values.
  Regex gotcha: `\[?(\w[\w ]*)\]? in (` swallows `IF source`; match `[x]` or `\bword`.

## Hyper extracts (tableauhyperapi)

- The schema is usually `"Extract"`. Table names carry a GUID suffix (`view_x_2F3E…`) and appear in the
  twb as `[Extract].[name]` in relations, metadata-records and object-ids. To rename one, rename the
  table and replace the name everywhere in the twb.
- **Rebuild extracts into new files.** Pages that were dropped or updated in the original can survive
  inside an edited file. Use `CreateMode.CREATE_AND_REPLACE`, then
  `catalog.attach_database(src, alias='src')`, then `CREATE TABLE … AS SELECT … FROM "src"."Extract"."t"`.
- After you attach a second database, the session has no default database. Create the schema **before**
  attaching, and fully qualify targets as `"<file stem>"."Extract"."table"`.
- Quoted identifiers are case-sensitive: `"OrderIndex"`, not `OrderIndex`.
- **Changing a column type** (for example an integer target to double) needs two changes. Change the
  Hyper type. In the twb, also change every copy of `<column datatype=…>` and the `<metadata-record>`
  `<local-type>` and `<remote-type>` (20 = integer, 5 = double).
- Write synthetic data with `TableDefinition` and `Inserter(conn, table).add_rows(rows)`.
- Keep helper tables such as `N = 1..10`, which are used for densification and MAKEPOINT polygons.
