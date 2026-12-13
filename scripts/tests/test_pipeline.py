"""End-to-end test on a small invented workbook: no listed real value may survive in any output."""
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile

SCRIPTS = Path(__file__).resolve().parents[1]
REAL = ("Acme", "joe@real.example", "A0123", "real.server", "Globex")
COLS = (("customer", "string"), ("code", "string"), ("mail", "string"), ("amount", "real"), ("status", "string"))


def workbook():
    name = "sqlproxy." + "a" * 28
    maps = "".join(f"<map key='[{c}]' value='[sqlproxy].[{c}]' />" for c, _ in COLS)
    records = "".join(f"<metadata-record class='column'><remote-name>{c}</remote-name><local-name>[{c}]</local-name>"
                      f"<local-type>{t}</local-type></metadata-record>" for c, t in COLS)
    columns = "".join(f"<column datatype='{t}' name='[{c}]' />" for c, t in COLS)
    relation = "<relation name='sqlproxy' table='[sqlproxy]' type='table' />"
    return f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook source-build='2026.1' version='26.1' xml:base='https://real.server'><datasources><datasource caption='Orders' name='{name}'><connection class='sqlproxy' dbname='orders'>{relation}<metadata-records><metadata-record class='capability'><attributes><attribute datatype='string' name='datasource'>"<![CDATA[<datasource><connection><cols>{maps}</cols></connection></datasource>]]>"</attribute></attributes></metadata-record>{records}</metadata-records></connection>{columns}<column caption='Flag' datatype='boolean' name='[Calculation_1]'><calculation class='tableau' formula='[code] = &quot;A0123&quot; or [code] = &quot;A0456&quot; or [mail]=&quot;joe@real.example&quot; or [status]=&quot;Globex&quot;' /></column><object-graph><objects><object caption='o' id='obj_orders'><properties context=''>{relation}</properties></object></objects></object-graph></datasource></datasources><worksheets><worksheet name='Globex S1'><layout-options><title><formatted-text><run>Globex sales, ask joe@real.example about A0123</run></formatted-text></title></layout-options><table><view><datasources><datasource caption='Orders' name='{name}' /></datasources><filter class='categorical' column='[{name}].[none:customer:nk]'><groupfilter function='member' level='[none:customer:nk]' member='&quot;Acme&quot;' /></filter></view></table></worksheet></worksheets><dashboards><dashboard name='Globex overview'><zones><zone id='1' type-v2='bitmap' param='Image/Globex logo.png' /></zones></dashboard></dashboards></workbook>""".replace("\n", "\r\n")


@unittest.skipUnless(importlib.util.find_spec("openpyxl"), "openpyxl not installed")
class PipelineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        with zipfile.ZipFile(self.dir / "src.twbx", "w") as z:
            z.writestr("Globex.twb", workbook())
            z.writestr("Image/Globex logo.png", b"image")
        (self.dir / "terms.txt").write_text("\n".join(REAL), encoding="utf-8")
        self.config("c.json", {"key_columns": ["customer"], "member_labels": {"customer": "Customer"},
                               "code_prefixes": "AB", "default_rows": 200, "entities": 20,
                               "text_map": {"Globex": "Demo"}})
        self.config("r.json", {"code_prefixes": "AB", "value_map": {"Demo": "Label"}, "text_map": {"Demo": "Sample"}})

    def config(self, name, data):
        (self.dir / name).write_text(json.dumps(data), encoding="utf-8")

    def run_script(self, script, *args):
        p = subprocess.run([sys.executable, str(SCRIPTS / script), *args], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def content(self, twbx):
        out = []
        with zipfile.ZipFile(self.dir / twbx) as z:
            for n in z.namelist():
                out.append(n)
                if n.endswith(".xlsx"):
                    with z.open(n) as f, zipfile.ZipFile(f) as x:
                        out += [x.read(m).decode("utf-8", "replace") for m in x.namelist()]
                else:
                    out.append(z.read(n).decode("utf-8", "replace"))
        return "\n".join(out)

    def test_no_listed_value_survives(self):
        self.run_script("sqlproxy_to_excel.py", "src.twbx", "demo.twbx", "demo.xlsx", "c.json")
        self.assertIn("S1", self.run_script("verify_excel_filters.py", "demo.twb", "demo.xlsx"))
        self.run_script("remap_demo_workbook.py", "demo.twbx", "final.twbx", "final.xlsx", "r.json")
        for book in ("demo.twbx", "final.twbx"):
            text = self.content(book)
            for value in REAL:
                self.assertNotIn(value, text, f"{value} in {book}")
        self.run_script("check_leaks.py", "demo.twbx", "demo.xlsx", "final.twbx", "final.xlsx", "--terms", "terms.txt")

    def test_leak_check_finds_every_listed_value(self):
        p = subprocess.run([sys.executable, str(SCRIPTS / "check_leaks.py"), "src.twbx", "--terms", "terms.txt"],
                           cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stderr)
        for value in REAL:
            self.assertIn(repr(value), p.stdout)
        self.assertIn("(file name)", p.stdout)

    def test_code_map_is_one_to_one_and_not_a_fixed_formula(self):
        seen = set()
        for _ in range(3):
            self.run_script("sqlproxy_to_excel.py", "src.twbx", "demo.twbx", "demo.xlsx", "c.json")
            codes = re.findall(r"\[code\] = &quot;(A\d{4})&quot;", (self.dir / "demo.twb").read_text(encoding="utf-8"))
            self.assertEqual(len(set(codes)), 2)
            seen.add(tuple(codes))
        self.assertGreater(len(seen), 1)


if __name__ == "__main__":
    unittest.main()
