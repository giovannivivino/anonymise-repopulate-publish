# Anonymise a workbook

## Checklist

Search case-insensitively in the twb **and** in every file of the package, including hyper files and
images. Search UTF-16 as well.

- **Connections:** `server`, `dbname`, `username` (often an e-mail), `server-userid`, `named-connection
  caption`, BigQuery `CATALOG`/`EXECCATALOG`/`project`/`schema`, and Excel/CSV `filename`. Local paths
  reveal user names and company OneDrive folders. Also check the hyper `dbname` path
  (`Data/<OldName>.twb Files/...`).
- `<repository-location>` holds the server URL, site and original workbook names. Remove it.
- `<thumbnails>` holds base64 PNGs of dashboards, including logos. Remove it; Tableau regenerates thumbnails.
- **Names:** table and column names, datasource captions, calc captions, parameter values and aliases,
  filter members, shape folder names, image file names, mapped-image captions, and `update-time`.
- **Data values:**
  - Client, store and device IDs: remap them consistently, and check that no filter uses a literal ID.
  - Free-text names: replace them.
  - Dates: shift by a multiple of 7 days so weekdays stay the same.
  - Measures: perturb them with a deterministic factor per entity plus small noise.
  - Track and user IDs: use a random one-to-one map, kept private. A fixed formula such as
    `(id*a+b) % prime` can be reversed by anyone who knows or guesses the constants.
- **Leftovers:** remove parameters and sheets from other projects.
- **Images:** redraw baked text and logos inside background images.

Final gate: [check_leaks.py](../scripts/check_leaks.py) `FILE... --terms terms.txt` fails on any listed name in any
packaged file. It cannot read images, and it finds only the terms listed.

## Replace published data sources with Excel

- **Single sheet on published sources (`class='sqlproxy'`) → Excel:** copy the raw `<worksheet>`/`<window>`, rename
  each `sqlproxy.*` id to `federated.*`, rebuild each datasource as `federated` + `excel-direct` (template: corpus
  `excel-direct`, one sheet per source). Keep only fields the sheet uses **plus blend-link fields** (same captions, e.g. `customer_id`). Drop sqlproxy metadata-records (they embed the server datasource XML), root
  `WorkbookFingerprinting` attrs, `xml:base`, `repository-location`, and calcs with hard-coded real IDs.
  `validate` passed on one real workbook; not rendered, so treat Desktop loading as unconfirmed.
- **Whole workbook, every sqlproxy source → one anonymised xlsx:** [sqlproxy_to_excel.py](../scripts/sqlproxy_to_excel.py)
  `SRC.twbx OUT.twbx OUT.xlsx [config.json]` (keeps all sheets/calcs; the config lists key columns, row counts and
  literals to replace).
  Raw columns = the CDATA published-DS `<cols><map key>` list (unescape `\%`), not the outer `<column>`s. That CDATA
  contains literal `</connection>`/`</datasource>`: mask CDATA before finding block ends (cost two failed runs).
  Literal members also hide in `groupfilter from=/to=` (range filters: expand them, see [real-data-csv](real-data-csv.md)). Re-escape only changed attributes, with
  `\n`→`&#10;`, and write CRLF (`validate` errors on mixed endings). List blend/join keys in `key_columns`, so every source draws them from one pool and blends still match. Extension `dashboardUrl` settings still hold the site URL.
- **One dashboard only (subset before converting):** drop other dashboards/worksheets/windows/datasources (CDATA-masked,
  balanced-tag cuts), then prune each kept source to the worksheets' `datasource-dependencies` fields + calc closure
  (bare identifiers count: `IF source in (`) + primary blend-link fields (same caption, e.g. `customer_id`); otherwise
  calcs referencing dropped sources dangle. Leaks the converter missed: DS-level `<style>`
  colour-map `<bucket>`s hold real member names (e.g. people) → remove them; window `<field>` lists keep stale
  fields; background PNGs carry the logo; extension zones/`referenced-extensions` carry app URLs and author e-mails.
  Also drop `lock-updates='true'` (paused auto-updates; `validate` warns): Desktop ran 0 viz queries, all sheets empty.
  Hyper-extract variant (validate+XSD pass, not rendered): a source also holds a
  `<datasource-dependencies datasource='Parameters'>` copy (prune it too, or dropped params survive); colour-map
  buckets escape `%` as `\%` (unescape before checking the field exists); keep dynamic-zone-visibility (datagraph) nodes by
  `dashboard-identifier` = kept dashboard `simple-id` + their edges/field nodes/pairs; `pack` backs up an existing
  target, so delete that backup of your own intermediate build before sharing.
  Hypothesis: keep each Excel sheet ≤ 10 000 rows; Desktop 2026.3 re-read a 20 000-row sheet as `A1:P10001` (log.txt).

## Before sharing

- **Sanitise after the user's last Desktop save:** saving re-adds `WorkbookFingerprinting` author/machine ids,
  `<thumbnails>` and an absolute `/var/folders/.../tableau-temp` Excel `filename`. Hyper column comments keep
  the source sheet name (`"family-name" : "<sheet>"`): rebuild with CTAS + `COMMENT ON COLUMN`. Grep binaries too.
