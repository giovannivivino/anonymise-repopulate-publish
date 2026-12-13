# Real published data → anonymised CSVs (same record count)

Use when the user wants the workbook to keep **real** rows (performance tests, external sharing) but with
names/tax codes/e-mails anonymised and blend keys untouched. Synthetic data instead:
[synthetic-data.md](synthetic-data.md). Scripts: [scripts/real_csv/](../scripts/real_csv/)
(`export_csv.py config.json OUT_DIR`, then `rewrite_twb.py SRC.twbx OUT.twbx OUT_DIR config.json`; the config
format is in the `export_csv.py` docstring). The config and the maps it produces identify the real data: keep
them private.

## Get the data
- `scripts/real_csv/tab_rest.py` signs in to REST (macOS only: the token is read from the Keychain items
  `tableau-pat-name` and `tableau-pat-secret`, the site from `TABLEAU_SERVER` and `TABLEAU_SITE`). The user stores
  the token; never ask for it in chat. VDS below is Tableau's VizQL Data Service.
- REST `datasources?filter=contentUrl:eq:<dbname>` → `…/content?includeExtract=True` (.tdsx; can be many GB:
  stream to disk, not to memory). Hyper columns = the workbook's CDATA
  `<cols><map key>` list and `<column datatype>` matched 100 %. Published tds had no calcs/filters: check
  (`grep -c '<calculation\|<filter'`) before assuming rows = extract rows.
- Excel/Google-Drive sources without extract (download has no data, or only a snapshot): VDS
  `query-datasource` with **every field** + `{"fieldCaption":"__n","calculation":"SUM(1)"}`, then repeat each row
  `__n` times. Values come exactly as Tableau reads them (mojibake, `\t-` placeholders, `3.3e+09`). Use
  `fieldCaption` from `read-metadata` (it is case-sensitive: the wrong case gives HTTP 400).
- Truth for record counts: VDS `SUM(1)` per source. An extract can refresh during the session:
  re-download and re-count right before export; state the snapshot time.

## Anonymise and export inside Hyper (minutes, not hours)
- Per category (ORG, PERSON, STAFF, EMAIL, TAXID, IBAN, PHONE, ADDRESS, WEBSITE, CODE, SLUG):
  `DISTINCT` over all assigned columns → `row_number() OVER (ORDER BY random())` → fake text. Same original
  → same fake in every file, so blends/joins on those values still work. Assert `COUNT(a)=COUNT(DISTINCT a)`.
- `COPY (SELECT … LEFT JOIN map …) TO 'x.csv' WITH (FORMAT csv, HEADER true)`: tens of GB in minutes.
  NULL → empty, `''` → `""`. BOOL prints `t/f`: emit `'true'/'false'`. Desktop 2026.3 CSV probe (rendered): `true/false`, `True`, `TRUE` → boolean, `1/0` → **Null**;
  datetimes with or without 1-4 fraction digits and ISO dates parse fine.
- Error `collation mismatch between implicit collations "binary" and "en_US_CI"` (Excel-born extracts are CI):
  `CAST(col AS text) COLLATE "binary"` in the UNION, the join key and the COALESCE.
- Exclude placeholders from maps (`regexp_like(v,'[A-Za-z0-9]')`, role labels, `N/A`; config `exclude`).
  Fake formats must not collide with real ones and `lpad` truncates: size widths from the distinct count.
- Verify by reading back with `external('f.csv', FORMAT=>'csv', HEADER=>true, COLUMNS=>DESCRIPTOR(...))`:
  row count = VDS count, and 0 rows whose mapped column value is still in the originals table.

## Workbook
- Connection template (corpus had 0 `textscan`): Desktop's own
  `Tableau Desktop*.app/Contents/install/Performance/PerformanceRecordingv101.twbx`. Packaged CSV:
  `directory='Data'`, relation `name='<stem>#csv' table='[<stem>#csv]'`, `<columns … locale='en_US'
  separator=','>` (en_US so `.` is the decimal mark under an it_IT workbook), remote-types 129/20/5/133/135/11.
- Remap literals with the same maps (formula strings, members, aliases, groups, buckets). Plausibility filter:
  short literals such as `"0"` or `"2020"` can match a phone or a name. Literal e-mails absent from
  every source still need a fake. Rewrite an attribute only if its value changed.
- **Long member filters are saved as `function='range'` groupfilters in binary order**.
  Renamed members sort differently, so expand each range on the real domain (`a <= v <= b`, Python str order =
  binary; casefold order picks wrong members) into members.
- Strip `WorkbookFingerprinting`, `xml:base`, `repository-location`, extension `dashboardUrl`; rename stale
  `sqlproxy.<id>` refs in window field lists. Leak gate: tokenise the twb and join against the originals.
- **Debug an empty sheet without opening Tableau:** `Logs/log.txt` `end-protocol.query` holds the exact SQL and
  `rows`; `MaterialiseCacheTableImpl` + `Metadata` rows show per-CSV import counts and column types. Re-run the
  SQL in Hyper on `external(csv)` (strip `TABLEAU.NORMALIZE_DATETIME`, `OR NULL)`→`)`), nulling one type at a
  time, to find the column Tableau mis-parsed. 2026.2 `Error writing extracted file` on open = disk full.
- **Very large CSVs (tens of GB) imported every row but filtered sheets stayed empty** in Desktop 2026.3 (the
  same SQL on the CSV in Hyper returned rows); cause not found. The same twb on a 5 % entity-level sample (keys
  kept, all small sources whole) rendered every sheet. Deliver samples; prove it with `check_all_sheets.py`.
- Every open of a CSV `.twbx` unpacks
  it whole into `$TMPDIR/tableau-temp/<id>/` and crashed sessions leave it there, which can fill
  the disk. Orphans = folders older than the running Tableau's `ps -o lstart`; check `lsof +D` before removing.
  Prefer sharing `.twb` + `Data/` for big data. Edit one entry without recompressing: `zip -q book.twbx x.twb`.
- Removing a dashboard extension: replace each `type-v2='dashboard-object'` zone (main + device layouts, same id)
  with `type-v2='empty'` at the same geometry, drop `<referenced-extensions>` and the `<Extensions />` flag.
