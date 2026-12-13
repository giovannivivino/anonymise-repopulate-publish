"""Replace every published (sqlproxy) datasource of a workbook with one Excel file of synthetic data.

Usage: sqlproxy_to_excel.py SRC.twbx OUT.twbx OUT.xlsx [config.json]
Keeps all sheets and calcs. Values are generated from the column type and name, and from the literals the
workbook filters, bins and calcs compare with, so most filtered sheets keep some rows. Check the result with
verify_excel_filters.py. See references/anonymise.md.
Also writes OUT.xlsx.analysis.json (columns and literals found): a debug file, don't share it.

config.json (every key optional; keep it private, it lists the real values). text_map runs first, so the other keys
must use the names that result from it. It is case-sensitive: list each spelling.
  {"key_columns": ["customer_id", "customer_name"],   # one shared pool each, in every source: blends still match
   "entities": 300,                                   # size of those pools
   "member_labels": {"customer_name": "Customer"},    # filter members of this column -> "Customer 001", ...
   "code_prefixes": "AB", "code_digits": 4,           # codes such as A0123 in literals get a random one-to-one code
   "text_map": {"Real Brand": "Demo"},                # replaced everywhere: sheet names, titles, texts, fields, files
   "literal_map": {"active": "on"},                   # replaced only in literals: formulas, filters, aliases, captions
   "rows": {"Orders": 20000}, "default_rows": 5000,   # rows per datasource caption
   "start": "2024-01-01", "end": "2026-01-31"}        # date span; end defaults to today
"""
import html, json, math, os, random, re, secrets, sys, uuid, zipfile, datetime as dt, hashlib, collections
import xml.etree.ElementTree as ET
from openpyxl import Workbook

if len(sys.argv) < 4:
    sys.exit(__doc__)
SRC = sys.argv[1]
OUT_TWBX = sys.argv[2]
OUT_XLSX = sys.argv[3]
CFG = json.load(open(sys.argv[4], encoding='utf-8')) if len(sys.argv) > 4 else {}
XLSX_IN_PKG = 'Data/demo data.xlsx'
TODAY = dt.date.fromisoformat(CFG['end']) if CFG.get('end') else dt.date.today()
START = dt.date.fromisoformat(CFG['start']) if CFG.get('start') else TODAY - dt.timedelta(days=3 * 365)
KEYS = {k.lower() for k in CFG.get('key_columns', [])}

if not CFG:
    print('WARNING: no config, so real names in filters, formulas, sheet names and texts are kept')

def apply_text_map(t):
    """Replace every text_map entry anywhere in a text or file name, plain or XML-escaped, longest first."""
    for a, b in sorted(CFG.get('text_map', {}).items(), key=lambda kv: -len(kv[0])):
        t = t.replace(html.escape(a, quote=True).replace('&#x27;', '&apos;'), html.escape(b, quote=True).replace('&#x27;', '&apos;'))
        t = t.replace(a, b)
    return t

z = zipfile.ZipFile(SRC)
twb_name = [n for n in z.namelist() if n.endswith('.twb')][0]
s = apply_text_map(z.read(twb_name).decode('utf-8'))

# ---------------------------------------------------------------- 1. anonymise literals
log = collections.Counter()

PREFIXES, DIGITS = CFG.get('code_prefixes', ''), CFG.get('code_digits', 4)

code_map, code_used = {}, set()
def new_code(num):
    """Random one-to-one code map, new on every run: a fixed formula could be reversed by anyone reading this file."""
    if num not in code_map:
        n = secrets.randbelow(10 ** DIGITS)
        while n in code_used:
            n = secrets.randbelow(10 ** DIGITS)
        code_used.add(n)
        code_map[num] = f"{n:0{DIGITS}d}"
    return code_map[num]

def map_code(m):
    log['code'] += 1
    return m.group(1) + new_code(m.group(2))

CODE_RE = re.compile(r"(?<![A-Za-z0-9_.\-])([%s])(\d{%d})(?![A-Za-z0-9_\-])" % (re.escape(PREFIXES), DIGITS)) if PREFIXES else None

email_map = {}
def map_email(m):
    e = m.group(0).lower()
    if e.endswith('@example.com'):
        return m.group(0)
    if e not in email_map:
        email_map[e] = f"user{len(email_map) + 1:03d}@example.com"
    log['email'] += 1
    return email_map[e]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

def anon_attr_text(t):
    t = EMAIL_RE.sub(map_email, t)
    if CODE_RE:
        t = CODE_RE.sub(map_code, t)
    for a, b in CFG.get('literal_map', {}).items():
        t = t.replace(a, b)
    return t

# formulas, groupfilter members, buckets, values, aliases: rewrite attribute values / element text
def reesc(v):
    return html.escape(v, quote=True).replace('&#x27;', '&apos;').replace('\n', '&#10;').replace('\r', '&#13;').replace('\t', '&#9;')

def rewrite(raw, fn):
    v = html.unescape(raw)
    nv = fn(v)
    return raw if nv == v else reesc(nv)

def sub_attr(name, text):
    pat = re.compile(r"(\s%s=')([^']*)(')" % re.escape(name))
    return pat.sub(lambda m: m.group(1) + rewrite(m.group(2), anon_attr_text) + m.group(3), text)

# names used as filter members on the columns listed in member_labels
member_map = {}
for col, label in CFG.get('member_labels', {}).items():
    found = set()
    for m in re.finditer(r"<filter [^>]*column='[^']*\[none:%s:nk\]'[^>]*>(.*?)</filter>" % re.escape(html.escape(col)), s, re.S):
        for mm in re.finditer(r"\s(?:member|from|to)='([^']*)'", m.group(1)):
            v = html.unescape(mm.group(1))
            if v.startswith('"'):
                found.add(v)
    for i, v in enumerate(sorted(found), 1):  # sorted: ranges (from/to) keep their order
        member_map.setdefault(v, f'"{label} {i:03d}"')

def map_member_text(v):
    if v in member_map:
        log['member'] += 1
        return member_map[v]
    return anon_attr_text(v)

def map_member(m):
    return m.group(1) + rewrite(m.group(2), map_member_text) + m.group(3)

s = re.sub(r"(\s(?:member|from|to)=')([^']*)(')", map_member, s)
for attr in ('formula', 'value', 'key', 'caption', 'alias'):
    s = sub_attr(attr, s)
s = re.sub(r"(<bucket>)([^<]*)(</bucket>)", lambda m: m.group(1) + rewrite(m.group(2), anon_attr_text) + m.group(3), s)
s = re.sub(r"(<run\b[^>]*>)([^<]*)(</run>)", lambda m: m.group(1) + rewrite(m.group(2), anon_attr_text) + m.group(3), s)
s = EMAIL_RE.sub(map_email, s)  # anywhere else: descriptions, comments, settings

# workbook-level identifying metadata
s = re.sub(r"\s_\.fcp\.WorkbookFingerprinting\.true\.\.\.[\w-]+='[^']*'", '', s)
s = re.sub(r"\sxml:base='[^']*'", '', s)
s = re.sub(r"\s*<repository-location [^>]*/>", '', s)
s = re.sub(r"\s*<thumbnails>.*?</thumbnails>", '', s, flags=re.S)

# ---------------------------------------------------------------- 2. analyse datasources
root = ET.fromstring(s.encode('utf-8'))
DS = collections.OrderedDict()
for ds in root.find('datasources'):
    name = ds.get('name')
    if not name.startswith('sqlproxy.'):
        continue
    cap = ds.find(".//metadata-record[@class='capability']/attributes/attribute[@name='datasource']")
    txt = re.sub(r'^"?<!\[CDATA\[|\]\]>"?$', '', cap.text.strip()) if cap is not None else ''
    keys = [html.unescape(k).replace('\\', '') for k in re.findall(r"<map key='([^']*)' value='\[sqlproxy\]", txt)]
    outer = {c.get('name'): c for c in ds.findall('column')}
    mrs = {m.findtext('local-name'): m for m in ds.findall('connection/metadata-records/metadata-record[@class="column"]')}
    raw = [k for k in keys]
    for n, c in outer.items():
        if c.find('calculation') is None and not n.startswith('[__tableau') and not n.startswith('[:') and n.lower() not in {x.lower() for x in raw} \
                and c.get('datatype') not in (None, 'table') and n != '[Number of Records]':
            raw.append(n)
    cols = []
    for k in raw:
        dtp = outer[k].get('datatype') if k in outer else None
        if not dtp and k in mrs:
            dtp = mrs[k].findtext('local-type')
        cols.append((k[1:-1], dtp or 'string'))
    obj = ds.find('object-graph/objects/object')
    DS[name] = dict(caption=ds.get('caption'), cols=cols, obj_id=obj.get('id'), obj_caption=obj.get('caption'))

# domains per (ds, column) from filters, bins and calc comparisons
dom = collections.defaultdict(list)
def add(dsn, col, v):
    if v is None: return
    if v not in dom[(dsn, col)]: dom[(dsn, col)].append(v)
for f in root.iter('filter'):
    c = f.get('column') or ''
    m = re.match(r"\[(sqlproxy\.\w+)\]\.\[none:(.+?):[no]k\]$", c)
    if not m: continue
    for gf in f.iter('groupfilter'):
        v = gf.get('member')
        if v is None or v.startswith('%'): continue
        add(m.group(1), m.group(2), v[1:-1] if v.startswith('"') else v)
for ds in root.find('datasources'):
    n = ds.get('name')
    if n not in DS: continue
    rawnames = {c.lower(): c for c, _ in DS[n]['cols']}
    for c in ds.findall('column'):
        calc = c.find('calculation')
        if calc is None: continue
        if calc.get('class') == 'categorical-bin':
            col = (calc.get('column') or '')[1:-1]
            if col.lower() in rawnames:
                for v in calc.iter('value'):
                    t = v.text or ''
                    if t.startswith('%'): continue
                    add(n, rawnames[col.lower()], t[1:-1] if t.startswith('"') else t)
        f = calc.get('formula') or ''
        for m in re.finditer(r"(?:\[([^\]]+)\]|\b([A-Za-z_]\w*))\s*(?:=|!=|<>)\s*['\"]([^'\"]+)['\"]", f):
            m = (m, (m.group(1) or m.group(2)), m.group(3))
            col = m[1].strip().lower()
            if col in rawnames and not re.match(r'\d{4}-\d\d-\d\d', m[2]):
                add(n, rawnames[col], m[2])
        for m in re.finditer(r"(?:\[([^\]]+)\]|\b([A-Za-z_]\w*))\s+in\s*\(([^)]*)\)", f, re.I):
            col = (m.group(1) or m.group(2)).strip().lower()
            if col in rawnames:
                for v in re.findall(r"['\"]([^'\"]+)['\"]", m.group(3)):
                    add(n, rawnames[col], v)

for calc in root.iter('calculation'):
    for m in re.finditer(r"\[(sqlproxy\.\w+)\]\.\[([^\]]+)\]\)?\s*(?:=|!=|<>)\s*['\"]([^'\"]+)['\"]", calc.get('formula') or ''):
        if m.group(1) in DS and any(c == m.group(2) for c, _ in DS[m.group(1)]['cols']):
            add(m.group(1), m.group(2), m.group(3))

pref = {}
for f in root.iter('filter'):
    m = re.match(r"\[(sqlproxy\.\w+)\]\.\[none:(.+?):[no]k\]$", f.get('column') or '')
    g = f.find('groupfilter')
    if m and g is not None and g.get('function') == 'member' and g.get('member') and not g.get('member').startswith('%'):
        v = g.get('member')
        pref[(m.group(1), m.group(2))] = v[1:-1] if v.startswith('"') else v
print('preferred filter values:', {f'{DS[k[0]]["caption"]}.{k[1]}': v for k, v in pref.items() if k[0] in DS})

json.dump({'ds': DS, 'dom': {f'{k[0]}|{k[1]}': v for k, v in dom.items()}, 'log': log},
          open(OUT_XLSX + '.analysis.json', 'w'), indent=1, ensure_ascii=False, default=str)
print('anonymised:', dict(log), 'members', len(member_map), 'emails', len(email_map))

# ---------------------------------------------------------------- 3. synthetic data
R = random.Random(20260101)
N_ENT = CFG.get('entities', 300)
ENT_W = [min(40.0, R.paretovariate(1.2)) for _ in range(N_ENT)]  # a few large entities, many small ones
PREF_P = 0.85  # share of rows that take the value a sheet filters on

# one pool per key column, shared by every source (literals used in filters and calcs come first)
pools = {}
for k in sorted(KEYS):
    vals = []
    for (dsn, col), vs in dom.items():
        if col.lower() == k:
            vals += [v for v in vs if v not in vals]
    i = 0
    while len(vals) < N_ENT:
        i += 1
        if f'{k}-{i:04d}' not in vals:
            vals.append(f'{k}-{i:04d}')
    pools[k] = vals

def growth_date():
    """More recent volume (business growing), plus mild seasonality."""
    span = max(1, (TODAY - START).days)
    while True:
        d = START + dt.timedelta(days=R.randint(0, span))
        w = (0.45 + 0.55 * (d - START).days / span) * (0.75 if d.month == 8 else 1.0)
        if R.random() < w:
            return d

def ident(prefix, n=8):
    return prefix + ''.join(R.choice('0123456789') for _ in range(n))

def cast(v, typ):
    """Literal from the workbook -> Python value of the column's type."""
    try:
        if typ == 'integer': return int(float(v))
        if typ == 'real': return float(v)
        if typ == 'boolean': return str(v).lower() == 'true'
        if typ in ('date', 'datetime'): return dt.date.fromisoformat(str(v).strip('#')[:10])
    except ValueError:
        return None
    return v

def gen_value(dsn, col, typ, row):
    """row: {'e': entity index, 'd': reference date}"""
    lc = col.lower()
    if lc in pools:
        v = pools[lc][row['e']]
        if typ == 'string': return v
        if typ in ('integer', 'real'):
            c = cast(v, typ)
            return c if c is not None else 100000 + row['e']
    pv = pref.get((dsn, col))
    if pv is not None and R.random() < PREF_P:
        v = cast(pv, typ)
        if v is not None:
            return v
    D = [v for v in (cast(x, typ) for x in dom.get((dsn, col), [])) if v is not None]
    if typ in ('date', 'datetime'):
        if any(k in lc for k in ('expir', 'due', 'end')):
            return row['d'] + dt.timedelta(days=R.choice([30, 182, 365]))
        if any(k in lc for k in ('created', 'start', 'first')):
            return row['d'] - dt.timedelta(days=R.randint(0, 30))
        return row['d']
    if typ == 'boolean':
        return R.random() < 0.6
    if typ == 'integer':
        if lc.startswith(('is_', 'has_', 'flag', 'n_is_')): return int(R.random() < 0.6)
        if D: return R.choice(D)
        if 'year' in lc: return row['d'].year
        if lc.endswith('id') or lc.startswith('id'): return R.randint(100000, 999999)
        return R.randint(0, 20)
    if typ == 'real':
        if '%' in lc or any(k in lc for k in ('rate', 'ratio', 'pct', 'share')): return round(R.uniform(0.05, 0.95), 3)
        if 'lat' in lc.split('_')[0]: return round(R.uniform(36, 60), 5)
        if 'lon' in lc.split('_')[0] or 'lng' in lc: return round(R.uniform(-5, 20), 5)
        return round(R.lognormvariate(math.log(250), 0.6), 2)
    # --- strings: literals the workbook uses first, then by name
    if D:
        if len(D) == 1:
            return D[0] if R.random() < 0.7 else 'Other'
        return R.choice(D)
    if 'mail' in lc: return f'user{R.randint(1, 99999):05d}@example.com'
    if 'uuid' in lc or 'guid' in lc: return str(uuid.UUID(int=R.getrandbits(128), version=4))
    if 'phone' in lc: return ident('+00 ', 9)
    if 'iban' in lc: return ident('XX00', 12)
    if 'url' in lc or 'website' in lc: return 'https://www.example.com'
    if 'address' in lc or 'street' in lc: return f'Example Street {R.randint(1, 200)}'
    if 'json' in lc: return '[]'
    if lc.endswith('id') or 'code' in lc or 'number' in lc: return ident('ID', 9)
    return f'{col.split()[0]} {R.randint(1, 5)}' if col.split() else 'x'

def sheet_name(caption, taken):
    base = (re.sub(r'[\[\]:*?/\\]', '', caption or '').strip() or 'data')[:28]
    n, i = base, 2
    while n.lower() in taken:
        n, i = f'{base} {i}', i + 1
    taken.add(n.lower())
    return n

wb = Workbook(write_only=True)
SHEETS, taken = {}, set()
for dsn, info in DS.items():
    sname = sheet_name(info['caption'], taken)
    ws = wb.create_sheet(sname)
    ws.append([c for c, _ in info['cols']])
    nrows = CFG.get('rows', {}).get(info['caption'], CFG.get('default_rows', 5000))
    for i in range(nrows):
        e = i if i < N_ENT else R.choices(range(N_ENT), weights=ENT_W)[0]  # every entity at least once
        r = {'e': e, 'd': growth_date()}
        out = []
        for col, typ in info['cols']:
            v = gen_value(dsn, col, typ, r)
            if typ == 'datetime' and isinstance(v, dt.date):
                v = dt.datetime(v.year, v.month, v.day, R.randint(8, 19), R.randint(0, 59))
            out.append(v)
        ws.append(out)
    SHEETS[dsn] = (sname, nrows)
wb.save(OUT_XLSX)
print('xlsx written', {DS[k]['caption']: v for k, v in SHEETS.items()})

# ---------------------------------------------------------------- 4. rewrite datasource XML
RT = {'string': (130, 'WSTR'), 'real': (5, 'R8'), 'integer': (20, 'I8'), 'date': (7, 'DATE'), 'datetime': (7, 'DATE'), 'boolean': (11, 'WINBOOL')}
AGG = {'string': 'Count', 'real': 'Sum', 'integer': 'Sum', 'date': 'Year', 'datetime': 'Year', 'boolean': 'Count'}

def col_letter(n):
    s_ = ''
    while n:
        n, rem = divmod(n - 1, 26)
        s_ = chr(65 + rem) + s_
    return s_

def esc(t):
    return html.escape(t, quote=True).replace('&#x27;', '&apos;')

def conn_xml(dsn, info, ind='      '):
    sname, nrows = SHEETS[dsn]
    cid = 'excel-direct.' + hashlib.md5(dsn.encode()).hexdigest()[:28]
    grid = f"A1:{col_letter(len(info['cols']))}{nrows + 1}:no:A1:{col_letter(len(info['cols']))}{nrows + 1}:0"
    rel_cols = ''.join(f"{ind}      <column datatype='{t}' name='{esc(c)}' ordinal='{i}' />\n" for i, (c, t) in enumerate(info['cols']))
    rel = (f"<relation connection='{cid}' name='{esc(sname)}' table='[{esc(sname)}$]' type='table'>\n"
           f"{ind}    <columns gridOrigin='{grid}' header='yes' outcome='6'>\n{rel_cols}{ind}    </columns>\n{ind}  </relation>")
    mr = [f"""{ind}    <metadata-record class='capability'>
{ind}      <remote-name />
{ind}      <remote-type>0</remote-type>
{ind}      <parent-name>[{esc(sname)}]</parent-name>
{ind}      <remote-alias />
{ind}      <aggregation>Count</aggregation>
{ind}      <contains-null>true</contains-null>
{ind}      <attributes>
{ind}        <attribute datatype='integer' name='context'>0</attribute>
{ind}        <attribute datatype='string' name='gridOrigin'>&quot;{grid}&quot;</attribute>
{ind}        <attribute datatype='boolean' name='header'>true</attribute>
{ind}        <attribute datatype='integer' name='outcome'>6</attribute>
{ind}      </attributes>
{ind}    </metadata-record>\n"""]
    for i, (c, t) in enumerate(info['cols']):
        rt, dbg = RT[t]
        coll = f"{ind}      <collation flag='1' name='LIT_RIT_S2' />\n" if t == 'string' else ''
        mr.append(f"""{ind}    <metadata-record class='column'>
{ind}      <remote-name>{esc(c)}</remote-name>
{ind}      <remote-type>{rt}</remote-type>
{ind}      <local-name>[{esc(c)}]</local-name>
{ind}      <parent-name>[{esc(sname)}]</parent-name>
{ind}      <remote-alias>{esc(c)}</remote-alias>
{ind}      <ordinal>{i}</ordinal>
{ind}      <local-type>{t}</local-type>
{ind}      <aggregation>{AGG[t]}</aggregation>
{ind}      <contains-null>true</contains-null>
{coll}{ind}      <attributes>
{ind}        <attribute datatype='string' name='DebugRemoteType'>&quot;{dbg}&quot;</attribute>
{ind}      </attributes>
{ind}      <object-id>[{info['obj_id']}]</object-id>
{ind}    </metadata-record>\n""")
    xml = (f"<connection class='federated'>\n{ind}  <named-connections>\n"
           f"{ind}    <named-connection caption='{esc(sname)}' name='{cid}'>\n"
           f"{ind}      <connection class='excel-direct' cleaning='no' compat='no' dataRefreshTime='' filename='{XLSX_IN_PKG}' interpretationMode='0' password='' server='' validate='no' workgroup-auth-mode='as-is' />\n"
           f"{ind}    </named-connection>\n{ind}  </named-connections>\n{ind}  {rel}\n"
           f"{ind}  <metadata-records>\n{''.join(mr)}{ind}  </metadata-records>\n{ind}</connection>")
    return xml, rel, sname

a = s.index('<datasources>')
b = s.index('</datasources>', a)
section = s[a:b]
for dsn, info in DS.items():
    masked = re.sub(r'<!\[CDATA\[.*?\]\]>', lambda m: ' ' * len(m.group(0)), section, flags=re.S)
    i = masked.index(f"name='{dsn}'")
    i = masked.rindex('<datasource ', 0, i)
    j = masked.index('</datasource>', i)
    blk = section[i:j]
    mblk = masked[i:j]
    c0 = mblk.index('<connection ')
    c1 = mblk.index('</connection>', c0) + len('</connection>')
    conn, rel, sname = conn_xml(dsn, info)
    blk = blk[:c0] + conn + blk[c1:]
    blk = re.sub(r"\s*<_\.fcp\.ExtendedPublishedDataSourceUI\.true\.\.\.data-source-tree>.*?</_\.fcp\.ExtendedPublishedDataSourceUI\.true\.\.\.data-source-tree>", '', blk, flags=re.S)
    blk = re.sub(r"\s_\.fcp\.ExtendedPublishedDataSourceUI\.true\.\.\.origin-pds='[^']*'", '', blk)
    blk = re.sub(r"(<object [^>]*>\s*<properties context=''>\s*)<relation [^>]*/>",
                 lambda m: m.group(1) + rel.replace('\n      ', '\n          '), blk)
    section = section[:i] + blk + section[j:]
s = s[:a] + section + s[b:]
for dsn in DS:
    s = s.replace(dsn, 'federated.' + dsn.split('.', 1)[1])
s = re.sub(r'sqlproxy\.([0-9a-z]{28})', r'federated.\1', s)  # dangling refs to removed sources
left = [s[m.start() - 200:m.start() + 60] for m in re.finditer('sqlproxy', s)]
if left:
    print(len(left)); [print(repr(x)) for x in left[:4]]; sys.exit(1)

s = s.replace('\r\n', '\n').replace('\n', '\r\n')
with zipfile.ZipFile(OUT_TWBX, 'w', zipfile.ZIP_DEFLATED) as zo:
    zo.writestr(os.path.splitext(os.path.basename(OUT_TWBX))[0] + '.twb', s.encode('utf-8'))
    zo.write(OUT_XLSX, XLSX_IN_PKG)
    for n in z.namelist():  # keep packaged images/shapes (redraw logos in them before sharing)
        if not n.endswith(('.twb', '/')) and not n.startswith('Data/'):
            zo.writestr(apply_text_map(n), z.read(n))
            print('kept from the source, check it yourself:', apply_text_map(n))
open(OUT_TWBX[:-1], 'w', encoding='utf-8', newline='').write(s)
print('written', OUT_TWBX, '- now run check_leaks.py')
