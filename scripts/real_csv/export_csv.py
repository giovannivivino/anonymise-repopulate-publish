"""Export every published source of a workbook to an anonymised CSV (same records). See references/real-data-csv.md.

Usage: export_csv.py config.json [OUT_DIR]

Hyper extracts are read directly; Excel/Drive sources come from VDS dumps. PII columns are replaced through
bijective value maps (same original -> same fake in every file), so blends and joins on those values keep
working. Columns not listed in the config are exported untouched.

config.json:
  {"root": "/tmp/work",                          # working folder, see below
   "sources": {
     "<dbname>": {"caption": "Orders",           # CSV file name
                  "pii": {"customer_name": "ORG", "contact_email": "EMAIL"},   # column -> category
                  "round2": ["latitude"]},       # numeric columns coarsened to 2 decimals
     "<dbname>": {"caption": "Targets", "vds": true, "pii": {}}},              # read from a VDS dump
   "exclude": {"STAFF": "v = 'N/A'"},            # SQL condition: placeholder values kept as they are
   "range_filters": {"[none:customer_name:nk]": "ORG"},                        # used by rewrite_twb.py
   "text_map": {"Real Brand": "Demo"}}           # used by rewrite_twb.py: sheet names, titles, texts, file names
Categories: ORG SLUG STAFF PERSON EMAIL IBAN PHONE ADDRESS WEBSITE TAXID CODE.

Inputs under root: api/dl/hyper_info.json {"<dbname>": {"file": "x.hyper", "cols": [["\\"col\\"", "TEXT"], ...]}},
the .hyper files next to it, and api/vds_<dbname>.json {"meta": [...], "keys": [...], "rows": [...]} (rows carry "__n").
"""
import json, os, re, sys, time, datetime as dt
from tableauhyperapi import (HyperProcess, Telemetry, Connection, CreateMode, TableDefinition, SqlType,
                             TableName, Inserter, escape_name, escape_string_literal)

if len(sys.argv) < 2:
    sys.exit(__doc__)
CFG = json.load(open(sys.argv[1], encoding='utf-8'))
ROOT = CFG['root']
OUT = sys.argv[2] if len(sys.argv) > 2 else f'{ROOT}/out/Data'
os.makedirs(OUT, exist_ok=True)
os.makedirs(f'{ROOT}/work', exist_ok=True)
SOURCES = CFG['sources']
XL = [db for db, d in SOURCES.items() if d.get('vds')]
ASSIGN = {db: d.get('pii', {}) for db, d in SOURCES.items()}
ROUND2 = {db: set(d.get('round2', ())) for db, d in SOURCES.items()}
EXCLUDE = CFG.get('exclude', {})
HI_PATH = f'{ROOT}/api/dl/hyper_info.json'
hi = {db: d for db, d in json.load(open(HI_PATH)).items() if db in SOURCES} if os.path.exists(HI_PATH) else {}


def fmt(cat, w):
    n = 'CAST(n AS text)'
    p = lambda k: f"lpad({n}, {k}, '0')"
    return {
        'ORG': f"'Organisation ' || {p(w)}",
        'SLUG': f"'org-slug-' || {p(w)}",
        'STAFF': f"'Manager ' || {p(w)}",
        'PERSON': f"'Person ' || {p(w)}",
        'EMAIL': f"'user' || {p(w)} || '@example.com'",
        'IBAN': f"'XX00X0000000000' || {p(12)}",
        'PHONE': f"'000' || {p(max(8, w))}",
        'ADDRESS': f"'Example Street ' || {n}",
        'WEBSITE': f"'https://www.site' || {p(w)} || '.example.com'",
        'TAXID': f"'ID' || {p(max(9, w))}",
        'CODE': f"'C' || {p(max(8, w))}",
    }[cat]


def csv_name(db):
    return re.sub(r'[\[\]:*?/\\]', '', SOURCES[db]['caption']).strip() + '.csv'


t0 = time.time()
log = lambda *a: print(f'[{time.time() - t0:7.1f}s]', *a, flush=True)
params = {'log_config': '', 'default_database_version': '2'}
with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters=params) as hp:
    work = f'{ROOT}/work/work.hyper'
    with Connection(hp.endpoint, work, CreateMode.CREATE_AND_REPLACE) as c:
        c.catalog.create_schema('w')
        # ---- Excel/Drive sources from VDS dumps
        TY = {'STRING': SqlType.text(), 'REAL': SqlType.double(), 'DATE': SqlType.date(), 'INTEGER': SqlType.big_int(),
              'BOOLEAN': SqlType.bool(), 'DATETIME': SqlType.timestamp()}
        xlcols = {}
        for db in XL:
            d = json.load(open(f'{ROOT}/api/vds_{db}.json'))
            meta = {m['fieldName']: m for m in d['meta']}
            cols = [(k, meta[k]['dataType'], meta[k]['fieldCaption']) for k in d['keys']]
            xlcols[db] = cols
            td = TableDefinition(TableName('w', 'xl_' + db), [TableDefinition.Column(k, TY[t]) for k, t, _ in cols])
            c.catalog.create_table(td)
            rows = []
            for _ in range(1):
                for r in d['rows']:
                    out = []
                    for k, t, capn in cols:
                        v = r.get(capn)
                        if v is not None and t == 'DATE':
                            v = dt.date.fromisoformat(v[:10])
                        elif v is not None and t == 'DATETIME':
                            v = dt.datetime.fromisoformat(v)
                        out.append(v)
                    for _ in range(int(r['__n'])):
                        rows.append(out)
            with Inserter(c, td) as ins:
                ins.add_rows(rows)
                ins.execute()
            log('loaded', db, len(rows))

    # attach every extract
    att = {work: 'work'}
    for db, d in hi.items():
        att[f"{ROOT}/api/dl/{d['file']}"] = 's_' + db
    with Connection(hp.endpoint, work, CreateMode.NONE) as c:
        for path, alias in att.items():
            if alias != 'work':
                c.catalog.attach_database(path, alias=alias)

        def src(db):
            return f'"work"."w".{escape_name("xl_" + db)}' if db in XL else f'"s_{db}"."Extract"."Extract"'

        # ---- distinct values per category and bijective maps in random order
        cats = {}
        for db, m in ASSIGN.items():
            for col, cat in m.items():
                cols = [k for k, *_ in xlcols[db]] if db in XL else [x.strip('"') for x, _ in hi[db]['cols']]
                if col in cols:
                    cats.setdefault(cat, []).append((db, col))
                else:
                    raise SystemExit(f'missing column {db}.{col}')
        stats = {}
        for cat, pairs in cats.items():
            union = ' UNION ALL '.join(f'SELECT CAST({escape_name(col)} AS text) COLLATE "binary" AS v FROM {src(db)}' for db, col in pairs)
            excl = EXCLUDE.get(cat, 'FALSE')
            c.execute_command(f"CREATE TABLE \"work\".\"w\".d_{cat} AS SELECT DISTINCT v FROM ({union}) u "
                              f"WHERE v IS NOT NULL AND regexp_like(v, '[A-Za-z0-9]') AND NOT ({excl})")
            n = c.execute_scalar_query(f'SELECT COUNT(*) FROM "work"."w".d_{cat}')
            w = max(4 if cat in ('ORG', 'SLUG') else 2 if cat == 'STAFF' else 6, len(str(n)))
            c.execute_command(f'CREATE TABLE "work"."w".m_{cat} AS SELECT v, {fmt(cat, w)} AS a FROM '
                              f'(SELECT v, row_number() OVER (ORDER BY random()) AS n FROM "work"."w".d_{cat}) z')
            dup = c.execute_scalar_query(f'SELECT COUNT(*) - COUNT(DISTINCT a) FROM "work"."w".m_{cat}')
            assert dup == 0, (cat, dup)
            stats[cat] = n
            log('map', cat, n, 'from', len(pairs), 'columns')

        # ---- export
        report = {}
        for db in list(hi) + XL:
            cols = [(k, {'STRING': 'TEXT', 'REAL': 'DOUBLE', 'DATE': 'DATE', 'INTEGER': 'BIG_INT'}[t]) for k, t, _ in xlcols[db]] if db in XL \
                else [(x.strip('"'), t) for x, t in hi[db]['cols']]
            sel, joins = [], []
            for i, (col, typ) in enumerate(cols):
                e = f's.{escape_name(col)}'
                cat = ASSIGN.get(db, {}).get(col)
                if cat:
                    joins.append(f'LEFT JOIN "work"."w".m_{cat} j{i} ON j{i}.v = (CAST({e} AS text) COLLATE "binary")')
                    e = f'COALESCE(j{i}.a, CAST({e} AS text) COLLATE "binary")'
                elif typ.startswith('TIMESTAMP'):
                    # uniform whole seconds (fractions parse fine too; kept for stable output)
                    e = f"CAST(date_trunc('second', {e}) AS text)"
                elif typ.startswith('BOOL'):
                    e = f"CASE WHEN {e} THEN 'true' WHEN NOT {e} THEN 'false' END"
                elif col in ROUND2.get(db, ()):
                    e = f'round({e}, 2)'
                sel.append(f'{e} AS {escape_name(col)}')
            q = f"SELECT {', '.join(sel)} FROM {src(db)} s {' '.join(joins)}"
            path = os.path.join(OUT, csv_name(db))
            n = c.execute_command(f"COPY ({q}) TO {escape_string_literal(path)} WITH (FORMAT csv, HEADER true)")
            report[db] = dict(file=os.path.basename(path), rows=n, cols=len(cols), size=os.path.getsize(path))
            log('csv', db, n, f'{os.path.getsize(path) / 1e9:.2f} GB')
        json.dump(dict(stats=stats, files=report, xlcols={k: [(a, b) for a, b, _ in v] for k, v in xlcols.items()}),
                  open(f'{ROOT}/work/export_report.json', 'w'), indent=1, ensure_ascii=False)
log('done')
