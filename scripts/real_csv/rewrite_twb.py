"""Rewrite a workbook so every published (sqlproxy) source becomes a packaged CSV (textscan).

Literals that hold anonymised values (filter members, formula strings, aliases, groups) are remapped with the
same maps used for the CSVs (work.hyper), so filters and calculations keep matching.
Usage: rewrite_twb.py SRC.twbx OUT.twbx CSV_DIR config.json [--no-pack]
Run export_csv.py first; config format in its docstring, method in references/real-data-csv.md.
"""
import html, json, re, sys, zipfile, hashlib, collections, os
import xml.etree.ElementTree as ET
from tableauhyperapi import HyperProcess, Telemetry, Connection, CreateMode

if len(sys.argv) < 5:
    sys.exit(__doc__)
SRC, OUT_TWBX, CSV_DIR, CONFIG = sys.argv[1:5]
CFG = json.load(open(CONFIG, encoding='utf-8'))
ROOT = CFG['root']
PKG_DIR = 'Data'
rep = json.load(open(f'{ROOT}/work/export_report.json', encoding='utf-8'))
HI_PATH = f'{ROOT}/api/dl/hyper_info.json'
hi = json.load(open(HI_PATH)) if os.path.exists(HI_PATH) else {}
def apply_text_map(t):
    """Replace every text_map entry anywhere in a text or file name, plain or XML-escaped, longest first."""
    for a, b in sorted(CFG.get('text_map', {}).items(), key=lambda kv: -len(kv[0])):
        t = t.replace(html.escape(a, quote=True).replace('&#x27;', '&apos;'), html.escape(b, quote=True).replace('&#x27;', '&apos;'))
        t = t.replace(a, b)
    return t

z = zipfile.ZipFile(SRC)
twb_name = [n for n in z.namelist() if n.endswith('.twb')][0]
s = z.read(twb_name).decode('utf-8')
log = collections.Counter()

def reesc(v):
    return html.escape(v, quote=True).replace('&#x27;', '&apos;').replace('\n', '&#10;').replace('\r', '&#13;').replace('\t', '&#9;')


# ------------------------------------------------------------ 0. expand range filters on anonymised names
# Tableau stores long member selections as binary-ordered ranges; renamed members sort differently, so each
# range is expanded on the real domain into explicit members (members absent from the data are dropped).
with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as hp, \
        Connection(hp.endpoint, f'{ROOT}/work/work.hyper', CreateMode.NONE) as c:
    MAPS = {cat: dict(c.execute_list_query(f'SELECT v, a FROM "w".m_{cat}'))
            for cat in set(CFG.get('range_filters', {}).values())}
for lvl, cat in CFG.get('range_filters', {}).items():
    fakes = MAPS[cat]
    domain = list(fakes)
    for m in list(re.finditer(r"<filter class='categorical' column='[^']*\]\.%s'>" % re.escape(lvl), s)):
        e = s.index('</filter>', m.start())
        blk = s[m.start():e]
        g0 = re.search(r"<groupfilter function='union'[^>]*>", blk)
        items = re.findall(r"<groupfilter (?:function='member' level='[^']*' member='([^']*)'|from='([^']*)' function='range' level='[^']*' to='([^']*)') />", blk)
        assert len(items) == blk.count('<groupfilter ') - 1, 'unexpected groupfilter shape'
        uq = lambda v: html.unescape(v)[1:-1]
        sel = {uq(mm) for mm, _, _ in items if mm}
        for mm, a, b in items:
            if a:
                a, b = uq(a), uq(b)
                sel.update(v for v in domain if a <= v <= b)
        fake = sorted(fakes[v] for v in sel if v in fakes)
        log['range-dropped'] = sum(v not in fakes for v in sel)
        log['range-members'] = len(fake)
        ind = '\n' + ' ' * 14
        inner = ''.join(f"{ind}<groupfilter function='member' level='{lvl}' member='{reesc(chr(34) + v + chr(34))}' />" for v in fake)
        new = blk[:g0.end()] + inner + '\n' + ' ' * 12 + '</groupfilter>\n' + ' ' * 10
        s = s[:m.start()] + new + s[e:]

# ------------------------------------------------------------ 1. literal remap with the CSV maps
masked = re.sub(r'<!\[CDATA\[.*?\]\]>', lambda m: ' ' * len(m.group(0)), s, flags=re.S)
STR = re.compile(r"'((?:[^']|'')*)'|\"((?:[^\"]|\"\")*)\"")
cands = set()
for m in re.finditer(r"\sformula='([^']*)'", masked):
    for sm in STR.finditer(html.unescape(m.group(1))):
        cands.add((sm.group(1) if sm.group(1) is not None else sm.group(2)))
for m in re.finditer(r"\s(?:member|from|to|key|value|alias)='([^']*)'", masked):
    v = html.unescape(m.group(1))
    cands.add(v[1:-1] if len(v) > 1 and v[0] == v[-1] == '"' else v)
for m in re.finditer(r"<(?:bucket|value)>([^<]*)</", masked):
    v = html.unescape(m.group(1))
    cands.add(v[1:-1] if len(v) > 1 and v[0] == v[-1] == '"' else v)
cands = sorted(c for c in cands if c and len(c) < 400)

lit = {}
with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU) as hp, \
        Connection(hp.endpoint, f'{ROOT}/work/work.hyper', CreateMode.NONE) as c:
    c.execute_command('CREATE TEMPORARY TABLE cands (v TEXT)')
    from tableauhyperapi import Inserter, TableDefinition, SqlType, TableName
    with Inserter(c, TableName('cands')) as ins:
        ins.add_rows([[x] for x in cands]); ins.execute()
    for cat in rep['stats']:
        for v, a in c.execute_list_query(f'SELECT m.v, m.a FROM "w".m_{cat} m JOIN cands x ON x.v = m.v'):
            plausible = (cat == 'EMAIL' and '@' in v) or (len(v) >= 4 and re.search('[A-Za-z]', v)) or \
                (cat in ('PHONE', 'TAXID') and len(re.sub(r'\D', '', v)) >= 8)
            if not plausible:
                print('skip literal', cat, repr(v)); continue
            if v in lit and lit[v][1] != a:
                print('CONFLICT', cat, lit[v][0])
            lit[v] = (cat, a)
by_cat = collections.Counter(c_ for c_, _ in lit.values())
print('non-email literals:', [(k, v) for k, v in lit.items() if v[0] != 'EMAIL'])
print('literals remapped:', dict(by_cat))

EMAIL_RE = re.compile(r'[\w.+-]+@[\w-]+(\.[\w-]+)+')
extra = {}

def map_str(v):
    if v not in lit and EMAIL_RE.fullmatch(v) and not v.endswith('@example.com'):
        # literal e-mail absent from every source: it matches nothing, replace it anyway
        extra.setdefault(v, f'user_extra{len(extra) + 1:03d}@example.com')
        lit[v] = ('EMAIL-extra', extra[v])
    if v in lit:
        log['lit-' + lit[v][0]] += 1
        return lit[v][1]
    return v

def map_formula(f):
    def r(sm):
        q = "'" if sm.group(1) is not None else '"'
        inner = sm.group(1) if sm.group(1) is not None else sm.group(2)
        nv = map_str(inner)
        return sm.group(0) if nv == inner else q + nv.replace(q, q + q) + q
    return STR.sub(r, f)

def map_member(v):
    if len(v) > 1 and v[0] == v[-1] == '"':
        nv = map_str(v[1:-1])
        return v if nv == v[1:-1] else '"' + nv + '"'
    return map_str(v)

def sub_attrs(text, names, fn):
    pat = re.compile(r"(\s(?:%s)=')([^']*)(')" % '|'.join(names))
    def r(m):
        v = html.unescape(m.group(2)); nv = fn(v)
        return m.group(0) if nv == v else m.group(1) + reesc(nv) + m.group(3)
    return pat.sub(r, text)

def outside_cdata(text, fn):
    parts = re.split(r'(<!\[CDATA\[.*?\]\]>)', text, flags=re.S)
    return ''.join(p if p.startswith('<![CDATA[') else fn(p) for p in parts)

s = outside_cdata(s, lambda t: sub_attrs(t, ['formula'], map_formula))
s = outside_cdata(s, lambda t: sub_attrs(t, ['member', 'from', 'to', 'key', 'value', 'alias'], map_member))
s = outside_cdata(s, lambda t: re.sub(r"(<(bucket|value)>)([^<]*)(</\2>)",
                                      lambda m: m.group(0) if map_member(html.unescape(m.group(3))) == html.unescape(m.group(3))
                                      else m.group(1) + reesc(map_member(html.unescape(m.group(3)))) + m.group(4), t))

# ------------------------------------------------------------ 2. identifying workbook metadata
s = re.sub(r"\s_\.fcp\.WorkbookFingerprinting\.true\.\.\.[\w-]+='[^']*'", '', s)
s = re.sub(r"\sxml:base='[^']*'", '', s)
s = re.sub(r"\s*<repository-location [^>]*/>", '', s)
s = re.sub(r"\s*<thumbnails>.*?</thumbnails>", '', s, flags=re.S)
s = re.sub(r"(<setting key='dashboardUrl' value=')[^']*(')", r"\1\2", s)

# ------------------------------------------------------------ 3. datasources -> textscan
root = ET.fromstring(s.encode('utf-8'))
TM = {'TEXT': 'string', 'BIG_INT': 'integer', 'DOUBLE': 'real', 'DATE': 'date', 'TIMESTAMP': 'datetime', 'BOOL': 'boolean'}
XT = {'STRING': 'string', 'REAL': 'real', 'DATE': 'date', 'INTEGER': 'integer'}
RT = {'string': 129, 'real': 5, 'integer': 20, 'date': 133, 'datetime': 135, 'boolean': 11}
AGG = {'string': 'Count', 'real': 'Sum', 'integer': 'Sum', 'date': 'Year', 'datetime': 'Year', 'boolean': 'Count'}
DS = collections.OrderedDict()
for ds in root.find('datasources'):
    name = ds.get('name')
    if not name.startswith('sqlproxy.'):
        continue
    db = ds.find('connection').get('dbname')
    if db in hi:
        cols = [(c.strip('"'), TM[re.sub(r'\(.*', '', t).strip()]) for c, t in hi[db]['cols']]
    else:
        cols = [(c, XT[t]) for c, t in rep['xlcols'][db]]
    outer = {c.get('name'): c.get('datatype') for c in ds.findall('column')}
    bad = [(c, t, outer['[' + c + ']']) for c, t in cols if outer.get('[' + c + ']') not in (None, t)]
    if bad:
        print('TYPE MISMATCH', ds.get('caption'), bad)
    coll = {m.findtext('local-name'): m.find('collation') for m in ds.findall('connection/metadata-records/metadata-record[@class="column"]')}
    obj = ds.find('object-graph/objects/object')
    DS[name] = dict(caption=ds.get('caption'), db=db, cols=cols, obj_id=obj.get('id'), file=rep['files'][db]['file'],
                    rows=rep['files'][db]['rows'], coll={k: (v.get('flag'), v.get('name')) for k, v in coll.items() if v is not None})

def esc(t):
    return html.escape(t, quote=True).replace('&#x27;', '&apos;')

def conn_xml(dsn, info, ind='      '):
    stem = info['file'][:-4]
    tname = f'{stem}#csv'
    cid = 'textscan.' + hashlib.md5(dsn.encode()).hexdigest()[:28]
    rel_cols = ''.join(f"{ind}      <column datatype='{t}' name='{esc(c)}' ordinal='{i}' />\n" for i, (c, t) in enumerate(info['cols']))
    rel = (f"<relation connection='{cid}' name='{esc(tname)}' table='[{esc(tname)}]' type='table'>\n"
           f"{ind}    <columns character-set='UTF-8' header='yes' locale='en_US' separator=',' text-qualifier='&quot;'>\n"
           f"{rel_cols}{ind}    </columns>\n{ind}  </relation>")
    mr = [f"""{ind}    <metadata-record class='capability'>
{ind}      <remote-name />
{ind}      <remote-type>0</remote-type>
{ind}      <parent-name>[{esc(tname)}]</parent-name>
{ind}      <remote-alias />
{ind}      <aggregation>Count</aggregation>
{ind}      <contains-null>true</contains-null>
{ind}      <attributes>
{ind}        <attribute datatype='string' name='character-set'>&quot;UTF-8&quot;</attribute>
{ind}        <attribute datatype='string' name='collation'>&quot;en_US&quot;</attribute>
{ind}        <attribute datatype='string' name='field-delimiter'>&quot;,&quot;</attribute>
{ind}        <attribute datatype='string' name='header-row'>&quot;true&quot;</attribute>
{ind}        <attribute datatype='string' name='locale'>&quot;en_US&quot;</attribute>
{ind}        <attribute datatype='string' name='quote-char'>&quot;\\&quot;&quot;</attribute>
{ind}        <attribute datatype='string' name='single-char'>&quot;&quot;</attribute>
{ind}      </attributes>
{ind}    </metadata-record>\n"""]
    for i, (c, t) in enumerate(info['cols']):
        coll = ''
        if t == 'string':
            flag, cname = info['coll'].get('[' + c + ']', ('0', 'LEN_RUS'))
            if cname == 'binary':
                flag, cname = '0', 'LEN_RUS'
            coll = f"{ind}      <scale>1</scale>\n{ind}      <width>1073741823</width>\n"
            tail = f"{ind}      <collation flag='{flag}' name='{cname}' />\n"
        else:
            tail = ''
        mr.append(f"""{ind}    <metadata-record class='column'>
{ind}      <remote-name>{esc(c)}</remote-name>
{ind}      <remote-type>{RT[t]}</remote-type>
{ind}      <local-name>[{esc(c)}]</local-name>
{ind}      <parent-name>[{esc(tname)}]</parent-name>
{ind}      <remote-alias>{esc(c)}</remote-alias>
{ind}      <ordinal>{i}</ordinal>
{ind}      <local-type>{t}</local-type>
{ind}      <aggregation>{AGG[t]}</aggregation>
{coll}{ind}      <contains-null>true</contains-null>
{tail}{ind}      <object-id>[{info['obj_id']}]</object-id>
{ind}    </metadata-record>\n""")
    xml = (f"<connection class='federated'>\n{ind}  <named-connections>\n"
           f"{ind}    <named-connection caption='{esc(stem)}' name='{cid}'>\n"
           f"{ind}      <connection character-set='UTF-8' class='textscan' directory='{PKG_DIR}' filename='{esc(info['file'])}' header='yes' "
           f"password='' separator=',' server='' text-qualifier='&quot;' />\n"
           f"{ind}    </named-connection>\n{ind}  </named-connections>\n{ind}  {rel}\n"
           f"{ind}  <metadata-records>\n{''.join(mr)}{ind}  </metadata-records>\n{ind}</connection>")
    return xml, rel

a = s.index('<datasources>')
b = s.index('</datasources>', a)
section = s[a:b]
for dsn, info in DS.items():
    masked = re.sub(r'<!\[CDATA\[.*?\]\]>', lambda m: ' ' * len(m.group(0)), section, flags=re.S)
    i = masked.index(f"name='{dsn}'")
    i = masked.rindex('<datasource ', 0, i)
    j = masked.index('</datasource>', i)
    blk, mblk = section[i:j], masked[i:j]
    c0 = mblk.index('<connection ')
    c1 = mblk.index('</connection>', c0) + len('</connection>')
    conn, rel = conn_xml(dsn, info)
    blk = blk[:c0] + conn + blk[c1:]
    blk = re.sub(r"\s*<_\.fcp\.ExtendedPublishedDataSourceUI\.true\.\.\.data-source-tree>.*?</_\.fcp\.ExtendedPublishedDataSourceUI\.true\.\.\.data-source-tree>", '', blk, flags=re.S)
    blk = re.sub(r"\s_\.fcp\.ExtendedPublishedDataSourceUI\.true\.\.\.origin-pds='[^']*'", '', blk)
    blk, k = re.subn(r"(<object [^>]*>\s*<properties context=''>\s*)<relation [^>]*/>",
                     lambda m: m.group(1) + rel.replace('\n      ', '\n          '), blk)
    assert k == 1, (info['caption'], k)
    section = section[:i] + blk + section[j:]
s = s[:a] + section + s[b:]
for dsn in DS:
    s = s.replace(dsn, 'federated.' + dsn.split('.', 1)[1])
s = re.sub(r'sqlproxy\.([0-9a-z]{28})', r'federated.\1', s)  # stale refs to sources no longer in the workbook
left = [s[m.start() - 150:m.start() + 60] for m in re.finditer('sqlproxy', s)]
if left:
    print(len(left)); [print(repr(x)) for x in left[:4]]; sys.exit(1)

for v in DS.values():
    renamed = [c for c, _ in v['cols'] if apply_text_map(c) != c]
    if renamed:
        sys.exit(f"text_map would rename columns {renamed} of {v['file']}, but not the CSV header: rename them first")
s = re.sub(r"(<run\b[^>]*>)([^<]*)(</run>)", lambda m: m.group(1) + EMAIL_RE.sub(
    lambda e: map_str(e.group(0)), m.group(2)) + m.group(3), s)
s = apply_text_map(s)
s = s.replace('\r\n', '\n').replace('\n', '\r\n')
open(OUT_TWBX[:-1], 'w', encoding='utf-8', newline='').write(s)
print('remaps:', dict(log))
print('datasources:', {v['caption']: (v['file'], v['rows']) for v in DS.values()})
if '--no-pack' in sys.argv:
    sys.exit(0)
with zipfile.ZipFile(OUT_TWBX, 'w', zipfile.ZIP_DEFLATED, allowZip64=True, compresslevel=6) as zo:
    zo.writestr(os.path.splitext(os.path.basename(OUT_TWBX))[0] + '.twb', s.encode('utf-8'))
    for v in DS.values():
        zo.write(os.path.join(CSV_DIR, v['file']), f"{PKG_DIR}/{apply_text_map(v['file'])}")
        print('packed', v['file'], flush=True)
dropped = [n for n in z.namelist() if not n.endswith(('.twb', '/')) and not n.startswith('Data/')]
if dropped:
    print('not copied (add them back once checked):', dropped)
print('written', OUT_TWBX, '- now run check_leaks.py')
