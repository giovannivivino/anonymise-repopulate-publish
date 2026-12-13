"""Consistently remap the remaining identifying values of a demo workbook (twb literals + packaged xlsx) after
the last Desktop save. See references/anonymise.md.

Usage: remap_demo_workbook.py SRC.twbx OUT.twbx OUT.xlsx config.json
config.json (every key optional; keep it private, it lists the real values):
  {"code_prefixes": "AB", "code_digits": 4,            # codes such as A0123 get a random one-to-one code
   "value_map": {"Real Brand": "Brand"},               # literal values, in data and formulas
   "field_map": {"real_brand_flag": "brand_flag"},     # field names, in the twb and the xlsx header
   "text_map": {"Real Brand": "Demo"}}                 # replaced everywhere, in the twb, the xlsx and file names
"""
import html, io, json, os, re, secrets, sys, zipfile, openpyxl

if len(sys.argv) < 5:
    sys.exit(__doc__)
SRC, OUT, OUT_XLSX, CONFIG = sys.argv[1:5]
CFG = json.load(open(CONFIG, encoding='utf-8'))
VALUE_MAP = list(CFG.get('value_map', {}).items())
FIELD_MAP = list(CFG.get('field_map', {}).items())
PREFIXES, DIGITS = CFG.get('code_prefixes', ''), CFG.get('code_digits', 4)

def apply_text_map(t):
    """Replace every text_map entry anywhere in a text or file name, plain or XML-escaped, longest first."""
    for a, b in sorted(CFG.get('text_map', {}).items(), key=lambda kv: -len(kv[0])):
        t = t.replace(html.escape(a, quote=True).replace('&#x27;', '&apos;'), html.escape(b, quote=True).replace('&#x27;', '&apos;'))
        t = t.replace(a, b)
    return t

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

def code(letter, num):
    return letter + new_code(num)

CODE_RE = re.compile(r"(?<![A-Za-z0-9_.\-])([%s])(\d{%d})(?![A-Za-z0-9_])" % (re.escape(PREFIXES), DIGITS)) if PREFIXES else None
LOW_CODE_RE = re.compile(r"(?<![a-z0-9])([%s])(\d{%d})(?=@)" % (re.escape(PREFIXES.lower()), DIGITS)) if PREFIXES else None

def remap_value(v):
    if CODE_RE:
        v = CODE_RE.sub(lambda m: code(m.group(1), m.group(2)), v)
        v = LOW_CODE_RE.sub(lambda m: code(m.group(1).upper(), m.group(2)).lower(), v)
    for a, b in VALUE_MAP:
        v = re.sub(r"(?<![\w.])%s(?![\w])" % re.escape(a), lambda m: b, v)
    return v

def reesc(v):
    return html.escape(v, quote=True).replace('&#x27;', '&apos;').replace('\n', '&#10;').replace('\r', '&#13;').replace('\t', '&#9;')

def attr_sub(text, names):
    pat = re.compile(r"(\s(?:%s)=')([^']*)(')" % '|'.join(names))
    def f(m):
        v = html.unescape(m.group(2))
        nv = remap_value(v)
        return m.group(0) if nv == v else m.group(1) + reesc(nv) + m.group(3)
    return pat.sub(f, text)

z = zipfile.ZipFile(SRC)
twb_name = [n for n in z.namelist() if n.endswith('.twb')][0]
xlsx_name = [n for n in z.namelist() if n.endswith('.xlsx')][0]
s = z.read(twb_name).decode('utf-8')

s = attr_sub(s, ['formula', 'member', 'from', 'to', 'value', 'key', 'alias'])
s = re.sub(r"(<bucket>)([^<]*)(</bucket>)", lambda m: m.group(1) + (reesc(remap_value(html.unescape(m.group(2))))
                                                                      if remap_value(html.unescape(m.group(2))) != html.unescape(m.group(2)) else m.group(2)) + m.group(3), s)
s = re.sub(r"(<run\b[^>]*>)([^<]*)(</run>)", lambda m: m.group(0) if remap_value(html.unescape(m.group(2))) == html.unescape(m.group(2))
           else m.group(1) + reesc(remap_value(html.unescape(m.group(2)))) + m.group(3), s)
for a, b in FIELD_MAP:
    s = s.replace(a, b)
s = apply_text_map(s)
s = re.sub(r"(<setting key='dashboardUrl' value=')[^']*'", r"\1https://example.com/dashboard'", s)
# sanitise what the last Desktop save re-added
s = re.sub(r"\s_\.fcp\.WorkbookFingerprinting\.true\.\.\.[\w-]+='[^']*'", '', s)
s = re.sub(r"\s*<thumbnails>.*?</thumbnails>", '', s, flags=re.S)
s = re.sub(r"\s*<repository-location [^>]*/>", '', s)
s = re.sub(r"\sxml:base='[^']*'", '', s)
s = s.replace('\r\n', '\n').replace('\n', '\r\n')

wb = openpyxl.load_workbook(io.BytesIO(z.read(xlsx_name)))
changed = 0
for ws in wb.worksheets:
    if apply_text_map(ws.title) != ws.title:
        ws.title = apply_text_map(ws.title)
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str):
                nv = c.value
                for a, b in FIELD_MAP:
                    if c.row == 1: nv = nv.replace(a, b)
                if c.row > 1:
                    nv = remap_value(nv)
                nv = apply_text_map(nv)
                if nv != c.value:
                    c.value = nv
                    changed += 1
wb.save(OUT_XLSX)
print('xlsx cells changed', changed)

with zipfile.ZipFile(OUT, 'w', zipfile.ZIP_DEFLATED) as zo:
    zo.writestr(os.path.splitext(os.path.basename(OUT))[0] + '.twb', s.encode('utf-8'))
    zo.write(OUT_XLSX, apply_text_map(xlsx_name))
    for n in z.namelist():
        if n not in (twb_name, xlsx_name):
            zo.writestr(apply_text_map(n), z.read(n))
            print('kept from the source, check it yourself:', apply_text_map(n))
open(OUT[:-1], 'w', encoding='utf-8', newline='').write(s)
print('written', OUT, '- now run check_leaks.py')
