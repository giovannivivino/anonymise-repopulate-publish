"""Offline check for synthetic data: apply each worksheet's primary-source filters to the generated Excel rows and
count the survivors. See references/synthetic-data.md.

Usage: verify_excel_filters.py book.twb data.xlsx
Evaluates raw columns, plain aliases ([field]) and bins/groups. Filters on other calculations are reported as
"unevaluated": add them to CALCS below for your workbook."""
import sys, re, datetime as dt, collections, xml.etree.ElementTree as ET, openpyxl

if len(sys.argv) < 3:
    sys.exit(__doc__)
TWB, XLSX = sys.argv[1], sys.argv[2]
TODAY = dt.date.today()
r = ET.parse(TWB).getroot()
wb = openpyxl.load_workbook(XLSX, read_only=True)
DS = {}
for ds in r.find('datasources'):
    rel = ds.find('connection/relation')
    if rel is None or not (rel.get('connection') or '').startswith('excel-direct'): continue
    calcs = {c.get('name')[1:-1]: (c.get('caption'), c.find('calculation')) for c in ds.findall('column') if c.find('calculation') is not None}
    DS[ds.get('name')] = dict(caption=ds.get('caption'), sheet=rel.get('table')[1:-2], calcs=calcs, rows=None)

def rows(dsn):
    d = DS[dsn]
    if d['rows'] is None:
        it = wb[d['sheet']].iter_rows(values_only=True)
        h = next(it)
        d['rows'] = [dict(zip(h, x)) for x in it]
    return d['rows']

def day(v):
    if v is None: return None
    return v.date() if isinstance(v, dt.datetime) else v

# Optional, workbook-specific: calc caption -> function(row) returning the calc's value, for example
# CALCS = {'is_recent': lambda row: int((TODAY - day(row['order_date'])).days <= 30)}
CALCS = {}

def calc_value(dsn, name, row):
    if name not in DS[dsn]['calcs']:
        raise KeyError(name)
    cap, calc = DS[dsn]['calcs'][name]
    f = (calc.get('formula') or '')
    cls = calc.get('class')
    if cls == 'categorical-bin':
        src = calc.get('column')[1:-1]
        v = row.get(src) if src in row else calc_value(dsn, src, row)
        for b in calc.findall('bin'):
            if any((x.text or '').strip('"') == str(v) for x in b.findall('value')):
                return b.get('value').strip('"')
        return v
    sm = re.fullmatch(r"\s*\[([^\]]+)\]\s*", f)
    if sm and sm.group(1) in row:
        return row[sm.group(1)]
    if cap in CALCS:
        return CALCS[cap](row)
    raise KeyError(cap or name)

def rel_ok(v, f):
    v = day(v)
    if v is None: return f.get('include-null') == 'true'
    p, a, b = f.get('period-type-v2') or f.get('period-type') or 'year', int(f.get('first-period')), int(f.get('last-period'))
    if p == 'day': k = (v - TODAY).days
    elif p == 'month': k = (v.year - TODAY.year) * 12 + v.month - TODAY.month
    else: k = v.year - TODAY.year
    return a <= k <= b

def parse_lit(t):
    if t is None: return None
    if t.startswith('#'): return dt.date.fromisoformat(t.strip('#')[:10])
    try: return float(t)
    except ValueError: return t

def norm(v):
    if isinstance(v, bool): return 'true' if v else 'false'
    if isinstance(v, float) and v.is_integer(): return str(int(v))
    return None if v is None else str(v)

def gf_ok(g, v):
    fn = g.get('function')
    if fn == 'level-members': return True
    if fn == 'member':
        m = g.get('member')
        if m == '%null%': return v is None
        return norm(v) == (m[1:-1] if m.startswith('"') else m)
    if fn == 'range':
        a, b = g.get('from'), g.get('to')
        a = a[1:-1] if a and a.startswith('"') else a
        b = b[1:-1] if b and b.startswith('"') else b
        nv = norm(v)
        if nv is None: return False
        try: return float(a) <= float(nv) <= float(b)
        except (TypeError, ValueError): return a.lower() <= nv.lower() <= b.lower()
    kids = g.findall('groupfilter')
    if fn == 'union': return any(gf_ok(k, v) for k in kids)
    if fn == 'except': return gf_ok(kids[0], v) and not gf_ok(kids[1], v)
    if fn == 'crossjoin': return True
    return True

report = []
for ws in r.find('worksheets'):
    view = ws.find('table/view')
    dss = [d.get('name') for d in view.find('datasources') if d.get('name') in DS]
    if not dss: continue
    prim = dss[0]
    data = rows(prim)
    keep = data
    notes = []
    for f in view.findall('filter'):
        m = re.match(r"\[([^\]]+)\]\.\[(.+)\]$", f.get('column') or '')
        if not m or m.group(1) != prim: continue
        fld = m.group(2)
        if fld.startswith(':') or fld.startswith('pcdf:') or fld.startswith('pcto:'): continue
        mm = re.match(r"^(?:none|usr|tmn|yr|mn|qr|attr):(.+?):(?:nk|ok|qk)$", fld)
        base = mm.group(1) if mm else fld
        cls = f.get('class')
        g = f.find('groupfilter')
        if cls == 'categorical' and g is not None and g.get('function') == 'level-members': continue
        def get(row, base=base):
            if base in row: return row[base]
            return calc_value(prim, base, row)
        try:
            if cls == 'relative-date':
                keep = [x for x in keep if rel_ok(get(x), f)]
            elif cls == 'quantitative':
                lo, hi = parse_lit(f.findtext('min')), parse_lit(f.findtext('max'))
                inc_null = 'null' in (f.get('included-values') or '')
                def qok(v):
                    v = day(v) if isinstance(v, (dt.date, dt.datetime)) else v
                    if v is None: return inc_null
                    if isinstance(lo, dt.date) or isinstance(hi, dt.date): v = day(v)
                    return (lo is None or v >= lo) and (hi is None or v <= hi)
                keep = [x for x in keep if qok(get(x))]
            elif cls == 'categorical':
                keep = [x for x in keep if gf_ok(g, get(x))]
        except KeyError as e:
            notes.append(f'unevaluated {e}')
            continue
        if not keep:
            notes.append(f'EMPTY after {base}')
            break
    report.append((ws.get('name'), DS[prim]['caption'], len(keep), notes))
for n, c, k, notes in report:
    print(f"{'OK ' if k >= 20 else 'LOW' if k else '!!!'} {k:6d}  {n}  [{c}] {'; '.join(notes)}")
