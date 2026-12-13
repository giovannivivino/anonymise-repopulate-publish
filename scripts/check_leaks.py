"""Search a finished workbook for names that must not be there. Run it on every file before sharing.

Usage: check_leaks.py FILE... --terms terms.txt
terms.txt: one real name, code, server or address per line (UTF-8, case ignored). Keep it private.

Looks at file names and contents, inside nested packages (.twbx, .xlsx, .tdsx), in UTF-8 and UTF-16, raw and
XML-unescaped. Hyper extracts are compressed, so their text columns are queried (needs tableauhyperapi).
Also reports e-mail addresses and the metadata that Tableau adds on save.
Exit code: 0 = nothing found, 1 = found something, 2 = some files could not be checked.
Images are listed, not read: look at them yourself. A clean result covers only the terms you listed.
"""
import argparse, html, io, os, re, sys, tempfile, zipfile

PACKAGES = ('.twbx', '.tdsx', '.xlsx', '.xlsm', '.zip', '.tflx')
IMAGES = ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.svg', '.webp', '.ico', '.tif', '.tiff')
EMAIL = re.compile(r"[\w.+-]+@(?!example\.(?:com|org|net)\b)[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
MARKERS = ('<repository-location', '<thumbnails>', 'WorkbookFingerprinting', 'xml:base=')


class Scan:
    def __init__(self, terms):
        self.terms, self.found, self.unchecked, self.images = terms, [], [], []

    def add(self, where, what):
        if (where, what) not in self.found:
            self.found.append((where, what))

    def text(self, where, text):
        low = text.lower()
        for t in self.terms:
            n = low.count(t.lower())
            if n:
                self.add(where, f"{t!r} x{n}")

    def data(self, where, name, data):
        self.text(where + ' (file name)', name)
        ext = os.path.splitext(name)[1].lower()
        if ext in PACKAGES:
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for n in z.namelist():
                        if not n.endswith('/'):
                            self.data(f'{where} > {n}', n, z.read(n))
                return
            except zipfile.BadZipFile:
                self.unchecked.append(f'{where}: not a readable package')
        if ext in IMAGES:
            self.images.append(where)
        if ext == '.hyper':
            self.hyper(where, data)
            return
        raw = data.decode('utf-8', 'replace')
        plain = html.unescape(html.unescape(raw))
        self.text(where, plain if plain.lower() != raw.lower() else raw)
        for enc, start in (('utf-16-le', 0), ('utf-16-le', 1)):
            self.text(where + ' (UTF-16)', data[start:].decode(enc, 'ignore'))
        if ext not in IMAGES:
            for e in sorted(set(EMAIL.findall(plain))):
                self.add(where, f'e-mail {e}')
        if ext in ('.twb', '.tds'):
            for m in MARKERS:
                if m in raw:
                    self.add(where, f'Tableau metadata {m}')

    def hyper(self, where, data):
        try:
            from tableauhyperapi import Connection, HyperProcess, Telemetry, TypeTag, escape_string_literal
        except ImportError:
            self.unchecked.append(f'{where}: install tableauhyperapi to check Hyper extracts')
            return
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'x.hyper')
            with open(path, 'wb') as f:
                f.write(data)
            with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={'log_config': ''}) as hp, \
                    Connection(hp.endpoint, path) as c:
                for schema in c.catalog.get_schema_names():
                    for table in c.catalog.get_table_names(schema):
                        self.text(f'{where} (table name)', str(table))
                        for col in c.catalog.get_table_definition(table).columns:
                            self.text(f'{where} {table} (column name)', str(col.name))
                            if col.type.tag not in (TypeTag.TEXT, TypeTag.VARCHAR, TypeTag.CHAR):
                                continue
                            text = f'lower(CAST({col.name} AS text) COLLATE "binary")'
                            for t in self.terms:
                                n = c.execute_scalar_query(f'SELECT COUNT(*) FROM {table} WHERE strpos({text}, '
                                                           f'{escape_string_literal(t.lower())}) > 0')
                                if n:
                                    self.add(f'{where} {table}.{col.name}', f'{t!r} in {n} rows')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('files', nargs='+')
    p.add_argument('--terms', required=True)
    a = p.parse_args()
    with open(a.terms, encoding='utf-8-sig') as f:
        terms = [t.strip() for t in f if t.strip()]
    if not terms:
        sys.exit('the terms file is empty')
    s = Scan(terms)
    for path in a.files:
        with open(path, 'rb') as f:
            s.data(os.path.basename(path), os.path.basename(path), f.read())
    for where, what in s.found:
        print(f'FOUND  {where}: {what}')
    for u in s.unchecked:
        print(f'NOT CHECKED  {u}')
    for i in s.images:
        print(f'LOOK AT  {i}')
    print(f'{len(s.found)} findings, {len(s.unchecked)} not checked, {len(s.images)} images to look at, {len(terms)} terms')
    sys.exit(1 if s.found else 2 if s.unchecked else 0)


if __name__ == '__main__':
    main()
