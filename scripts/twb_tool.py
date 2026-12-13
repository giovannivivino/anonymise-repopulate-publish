#!/usr/bin/env python3
"""Inspect, validate and (un)pack Tableau .twb/.twbx workbooks (stdlib only).

Read-side commands mirror the twbparser R package (github.com/PrigasG/twbparser),
but target the XML Tableau Desktop actually writes today (2024+ builds).

  twb_tool.py unpack   <book.twbx> <dir>
  twb_tool.py pack     <dir> <book.twbx>            # backs up an existing target first
  twb_tool.py pages    <book.twb|twbx>
  twb_tool.py layout   <book> <dashboard> [--device]
  twb_tool.py sheet    <book> <worksheet>
  twb_tool.py actions  <book> [--dashboard NAME]
  twb_tool.py calcs    <book> [--order]
  twb_tool.py params   <book>
  twb_tool.py unused   <book>                         # unused calcs, incl. dead chains and comment-only mentions
  twb_tool.py validate <book> [--against <original.twb>]
  twb_tool.py xsd      <book> [--against <original.twb>] [--schema 2026.2]   # official XSD via xmllint
  twb_tool.py lint     <book> [--set RULE=N] [--warn-only]                   # Workbook Optimizer-style checks
  twb_tool.py corpus   <regex> [ROOTS...] [--count]   # how Desktop writes X, from workbooks on this machine
  twb_tool.py diff     <old> <new> [--full]           # object-level diff: sheets, dashboards, calcs, actions
  twb_tool.py extract  <book> worksheet|dashboard|window|calc <name>   # raw XML of one object
  twb_tool.py refs     <book> <text>                  # every object that mentions a sheet/field/calc
  twb_tool.py agent    status | get <out.twb> | apply <book.twb>   # live Tableau Desktop (Agent API)
  twb_tool.py render   <book> -d DASHBOARD ... --yes [--out DIR]  # macOS, ASK USER FIRST: PNG per dashboard
"""
import argparse, os, re, shutil, sys, time, zipfile
import xml.etree.ElementTree as ET


# ---------------------------------------------------------------- IO
def read_twb_text(path):
    if path.endswith(".twbx"):
        with zipfile.ZipFile(path) as z:
            twbs = [n for n in z.namelist() if n.endswith(".twb")]
            name = max(twbs, key=lambda n: z.getinfo(n).file_size)
            return z.read(name).decode("utf-8")
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def load(path):
    return ET.fromstring(read_twb_text(path).encode("utf-8"))


def cmd_unpack(a):
    os.makedirs(a.dir, exist_ok=True)
    with zipfile.ZipFile(a.twbx) as z:
        z.extractall(a.dir)
        for n in z.namelist():
            print(n)


def unique_backup_path(path):
    """'<stem> (backup YYYYmmdd-HHMMSS[-n]).<ext>' that does not exist yet: apply --write then pack
    in the same second used to overwrite the only copy of the original."""
    stem, ext = os.path.splitext(str(path))
    base = stem + time.strftime(" (backup %Y%m%d-%H%M%S")
    cand, n = base + ")" + ext, 2
    while os.path.exists(cand):
        cand, n = f"{base}-{n}){ext}", n + 1
    return cand


def cmd_pack(a):
    twbs = [f for f in os.listdir(a.dir) if f.endswith(".twb")]
    if len(twbs) != 1:
        sys.exit(f"expected exactly one .twb in {a.dir}, found {twbs}")
    if os.path.exists(a.twbx):
        bak = unique_backup_path(a.twbx)
        shutil.copy2(a.twbx, bak)
        print("backup:", bak)
    tmp = a.twbx + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(a.dir, twbs[0]), twbs[0])
        for root, _, files in os.walk(a.dir):
            for f in files:
                full = os.path.join(root, f)
                rel = os.path.relpath(full, a.dir)
                if rel != twbs[0] and not rel.startswith(".") and not f.endswith(".tmp"):
                    z.write(full, rel)
    os.replace(tmp, a.twbx)
    print("wrote:", a.twbx)


# ---------------------------------------------------------------- helpers
def top_datasources(root):
    return root.findall("./datasources/datasource")


def dashboards(root):
    return root.findall("./dashboards/dashboard")


def worksheets(root):
    return root.findall("./worksheets/worksheet")


def main_zones(dash):
    z = dash.find("./zones")
    return z if z is not None else ET.Element("zones")


def is_sheet_zone(z):
    return z.get("name") is not None and z.get("type-v2") is None


def field_refs(text):
    return re.findall(r"\[[^\]]+\]\.\[[^\]]+\]", text or "")


def ds_caption(root):
    return {d.get("name"): d.get("caption", d.get("name")) for d in top_datasources(root)}


# ---------------------------------------------------------------- read commands
def cmd_pages(a):
    root = load(a.book)
    hidden = {w.get("name") for w in root.findall("./windows/window") if w.get("hidden") == "true"}
    print("# dashboards")
    for d in dashboards(root):
        s = d.find("./size")
        sz = f"{s.get('sizing-mode')} {s.get('maxwidth')}x{s.get('maxheight')}" if s is not None else "?"
        sheets = [z.get("name") for z in main_zones(d).iter("zone") if is_sheet_zone(z)]
        print(f"- {d.get('name')} [{sz}] sheets={len(sheets)} device-layouts={len(d.findall('./devicelayouts/devicelayout'))}")
    print("# worksheets (mark | rows | cols)")
    for w in worksheets(root):
        marks = sorted({m.get("class") for m in w.findall("./table/panes/pane/mark")})
        rows = w.findtext("./table/rows") or ""
        cols = w.findtext("./table/cols") or ""
        flag = " (hidden)" if w.get("name") in hidden else ""
        print(f"- {w.get('name')}{flag} | {','.join(marks)} | {short(rows)} | {short(cols)}")


def short(t, n=90):
    t = re.sub(r"\[federated\.[^\]]+\]\.", "", t)
    return t if len(t) <= n else t[: n - 3] + "..."


def cmd_layout(a):
    root = load(a.book)
    d = next((d for d in dashboards(root) if d.get("name") == a.dashboard), None)
    if d is None:
        sys.exit(f"dashboard not found: {a.dashboard}")
    tops = [main_zones(d)]
    if a.device:
        tops += d.findall("./devicelayouts/devicelayout/zones")

    def walk(z, depth):
        kind = z.get("type-v2") or ("worksheet" if z.get("name") else "?")
        label = z.get("name") or z.get("friendly-name") or z.get("param") or ""
        cap = z.find("./button/button-visual-state/caption")
        if cap is not None:
            label = f"button '{cap.text}'"
        txt = "".join(r.text or "" for r in z.findall("./formatted-text/run"))
        if kind == "text" and txt:
            label = f"text '{txt[:40]}'"
        extra = " ".join(f"{k}={z.get(k)}" for k in ("fixed-size", "is-fixed", "hidden-by-user", "layout-strategy-id") if z.get(k))
        print(f"{'  ' * depth}#{z.get('id')} {kind} {label} [x{z.get('x')} y{z.get('y')} w{z.get('w')} h{z.get('h')}] {extra}")
        for c in z.findall("./zone"):
            walk(c, depth + 1)

    for t in tops:
        print("== main layout ==" if t is tops[0] else "== device layout ==")
        for z in t.findall("./zone"):
            walk(z, 0)


def cmd_sheet(a):
    root = load(a.book)
    w = next((w for w in worksheets(root) if w.get("name") == a.worksheet), None)
    if w is None:
        sys.exit(f"worksheet not found: {a.worksheet}")
    title = "".join(r.text or "" for r in w.findall("./layout-options/title/formatted-text/run"))
    print("title:", title or "-")
    print("datasources:", [d.get("caption", d.get("name")) for d in w.findall("./table/view/datasources/datasource")])
    print("rows:", short(w.findtext("./table/rows") or "", 400))
    print("cols:", short(w.findtext("./table/cols") or "", 400))
    for dep in w.findall("./table/view/datasource-dependencies"):
        for c in dep.findall("./column"):
            calc = c.find("./calculation")
            if calc is not None:
                print(f"calc {c.get('caption') or c.get('name')}: {calc.get('formula')}")
    for f in w.findall("./table/view/filter"):
        mem = [g.get("member") for g in f.iter("groupfilter") if g.get("member")]
        fn = [g.get("function") for g in f.iter("groupfilter")]
        print(f"filter {short(f.get('column'))} group={f.get('filter-group')} fn={fn[:1]} members={mem[:6]}")
    for i, p in enumerate(w.findall("./table/panes/pane")):
        m = p.find("./mark")
        enc = [(e.tag, short(e.get("column", ""))) for e in p.findall("./encodings/*")]
        col = [f.get("value") for f in p.iter("format") if f.get("attr") == "mark-color"]
        print(f"pane {p.get('id', i)} mark={m.get('class') if m is not None else '-'} color={col} enc={enc}")


def iter_actions(root):
    for act in root.findall("./actions/*"):
        src = act.find("./source")
        cmd = act.find("./command")
        params = {p.get("name"): p.get("value") for p in act.iter("param")}
        yield {
            "kind": act.tag, "caption": act.get("caption"), "name": act.get("name"),
            "dashboard": src.get("dashboard") if src is not None else None,
            "worksheet": src.get("worksheet") if src is not None else None,
            "command": cmd.get("command") if cmd is not None else None,
            "params": params,
        }


def cmd_actions(a):
    for x in iter_actions(load(a.book)):
        if a.dashboard and x["dashboard"] != a.dashboard:
            continue
        print(f"{x['kind']:22} {x['caption']!s:28} src={x['dashboard']}/{x['worksheet']} cmd={x['command']} {x['params']}")


def calc_columns(root):
    out = []
    for d in top_datasources(root):
        for c in d.findall("./column"):
            calc = c.find("./calculation")
            if calc is not None and calc.get("formula") is not None:
                out.append((d.get("caption", d.get("name")), c.get("name"), c.get("caption") or c.get("name"), calc.get("formula")))
    return out


def cmd_calcs(a):
    calcs = calc_columns(load(a.book))
    if not a.order:
        for ds, name, cap, f in calcs:
            print(f"[{ds}] {cap} ({name}) = {f!r}")
        return
    # dependency order (like twb_calc_build_order): dependencies first, cycles flagged
    by_name = {}
    for ds, name, cap, f in calcs:
        by_name.setdefault(name, (cap, f))
    deps = {n: {r for r in re.findall(r"\[[^\]\[]+\]", f) if r in by_name and r != n} for n, (_, f) in by_name.items()}
    done, order = set(), []

    def visit(n, stack):
        if n in done:
            return
        if n in stack:
            print("CYCLE:", " -> ".join(stack + [n]))
            return
        for d in deps[n]:
            visit(d, stack + [n])
        done.add(n)
        order.append(n)

    for n in by_name:
        visit(n, [])
    for i, n in enumerate(order, 1):
        print(f"{i:4} {by_name[n][0]} ({n}) <- {sorted(by_name[d][0] for d in deps[n])}")


def cmd_params(a):
    root = load(a.book)
    text = read_twb_text(a.book)
    ps = root.find("./datasources/datasource[@name='Parameters']")
    if ps is None:
        print("no parameters")
        return
    for c in ps.findall("./column"):
        ref = f"[Parameters].{c.get('name')}"
        n_formula = sum(ref in (f or "") for *_, f in calc_columns(root))
        n_ctrl = text.count(f"param='{ref}'")
        n_act = sum(1 for x in iter_actions(root) if x["params"].get("target-parameter") == ref)
        n_ws = sum(1 for w in worksheets(root) if ref in ET.tostring(w, encoding="unicode"))
        print(f"{c.get('caption') or c.get('name')} {c.get('name')} value={c.get('value')} "
              f"formulas={n_formula} worksheets={n_ws} controls={n_ctrl} param-actions={n_act}")


def strip_formula(f):
    """Formula without // comments and string literals (Tableau escapes a quote by doubling it)."""
    f = re.sub(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"", "''", f or "")
    return re.sub(r"//[^\r\n]*", "", f)


def _name_re(name):
    key = name[1:-1] if name.startswith("[") and name.endswith("]") else name
    return re.compile(r"(?<=[\[:])" + re.escape(key) + r"(?=[\]:])")


def calc_usage(root):
    """Classify every non-parameter calc: 'used', 'unused', 'dead-chain' (only used by unused calcs) or
    'comment-only' (only mentioned in a // comment). Usage roots are worksheets, dashboards, actions,
    the datagraph (dynamic zone visibility), windows and datasource groups/sets, but not folders,
    drill-paths, data-pane layout or colour/style rules, which list fields without using them."""
    calcs = [c for c in calc_columns(root) if c[0] != "Parameters"]
    def values(e):
        for x in e.iter():
            yield from x.attrib.values()
            if x.text and x.text.strip():
                yield x.text

    parts = [v for tag in ("worksheets", "dashboards", "actions", "datagraph", "windows")
             for e in root.findall(f"./{tag}") for v in values(e)]
    skip = {"column", "folders-common", "drill-paths", "layout", "style", "folder"}
    for d in top_datasources(root):
        for ch in d:
            if ch.tag not in skip or d.get("name") == "Parameters":  # e.g. default-value-field on a parameter
                parts.extend(values(ch))
    roots_text = "\n".join(parts)
    names = {n for _, n, _, _ in calcs}
    stripped = {n: strip_formula(f) for _, n, _, f in calcs}
    regs = {n: _name_re(n) for n in names}
    live = {n for n in names if regs[n].search(roots_text)}
    todo = list(live)
    while todo:
        src = todo.pop()
        for n in names - live:
            if regs[n].search(stripped.get(src, "")):
                live.add(n)
                todo.append(n)
    dead = names - live
    status = {}
    for n in names:
        if n in live:
            status[n] = "used"
        elif any(regs[n].search(stripped[o]) for o in dead if o != n):
            status[n] = "dead-chain"
        elif any(regs[n].search(f) for _, o, _, f in calcs if o != n):
            status[n] = "comment-only"
        else:
            status[n] = "unused"
    return calcs, status


def cmd_unused(a):
    calcs, status = calc_usage(load(a.book))
    label = {"unused": "unused", "dead-chain": "unused (only referenced by other unused calcs)",
             "comment-only": "unused (mentioned only in a // comment)"}
    seen = set()
    for ds, name, cap, f in calcs:
        if status[name] != "used" and (ds, name) not in seen:
            seen.add((ds, name))
            print(f"[{ds}] {cap} ({name}): {label[status[name]]}")


AGG_FN = re.compile(r"\b(SUM|AVG|COUNTD?|MEDIAN|ATTR|STDEVP?|VARP?|PERCENTILE|COLLECT|CORR|COVARP?|WINDOW_\w+|RUNNING_\w+"
                    r"|TOTAL|INDEX|RANK(?:_\w+)?|LOOKUP|PREVIOUS_VALUE|SIZE|FIRST|LAST|MIN|MAX)\s*\(", re.I)


def has_aggregate(formula):
    """True if the formula aggregates at view level. LOD bodies {…} and two-argument MIN/MAX are row-level."""
    s, prev = strip_formula(formula), None
    while prev != s:
        prev, s = s, re.sub(r"\{[^{}]*\}", " 0 ", s)
    for m in AGG_FN.finditer(s):
        if m.group(1).upper() in ("MIN", "MAX"):
            depth, i, comma = 0, m.end(), False
            while i < len(s):
                c = s[i]
                if c == "(":
                    depth += 1
                elif c == ")":
                    if depth == 0:
                        break
                    depth -= 1
                elif c == "," and depth == 0:
                    comma = True
                i += 1
            if comma:
                continue
        return True
    return False


# ---------------------------------------------------------------- xsd
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_DIR = os.path.join(SKILL_DIR, "schemas")
# workbook-level "missing child" errors that Desktop-saved files show against a newer schema (version shifts)
XSD_BENIGN = re.compile(r"Element 'workbook': Missing child element\(s\)\. Expected is .*\b(explain-data|datagraph|thumbnails"
                        r"|external|referenced-extensions)\b")


def normalize_fcp(text):
    """Resolve Tableau feature-flag variants (`_.fcp.<Feature>.true...x` / `.false...x`), which the XSD doesn't
    describe: keep the true branch, drop the false one. Newlines are kept so line numbers still match."""
    nl = lambda m: "\n" * m.group(0).count("\n")
    fcp = r"_\.fcp\.[A-Za-z0-9_]+"
    text = re.sub(rf"<({fcp}\.false\.\.\.[\w-]+)\b(?:(?!/>)[^>])*>.*?</\1>", nl, text, flags=re.S)
    text = re.sub(rf"<{fcp}\.false\.\.\.[\w-]+\b[^>]*/>", nl, text)
    text = re.sub(rf"\s{fcp}\.false\.\.\.[\w-]+='[^']*'", "", text)
    return re.sub(rf"(</?|\s){fcp}\.true\.\.\.", r"\1", text)


def pick_schema(text, want=None):
    avail = {m.group(1): os.path.join(SCHEMA_DIR, f) for f in sorted(os.listdir(SCHEMA_DIR))
             for m in [re.fullmatch(r"twb_(\d{4}\.\d)\.0\.xsd", f)] if m}
    if not avail:
        sys.exit(f"no schemas in {SCHEMA_DIR}")
    if want:
        if want not in avail:
            sys.exit(f"schema {want} not available: {sorted(avail)}")
        return want, avail[want]
    head = text[:3000]
    m = re.search(r"<workbook\b[^>]*?\sversion='(\d+)\.(\d+)'", head)
    v = f"20{m.group(1)}.{m.group(2)}" if m and int(m.group(1)) >= 26 else None
    if v is None:
        m = re.search(r"source-build='(\d{4})\.(\d)", head)
        v = f"{m.group(1)}.{m.group(2)}" if m else max(avail)
    older = [k for k in avail if k <= v]
    k = max(older) if older else min(avail)
    return k, avail[k]


def run_xsd(text, schema):
    """Validate normalised text against schema. Returns ([(line, message)], normalised_text)."""
    import subprocess, tempfile
    norm = normalize_fcp(text)
    with tempfile.NamedTemporaryFile("w", suffix=".twb", delete=False, encoding="utf-8", newline="") as f:
        f.write(norm)
    try:
        if shutil.which("xmllint"):
            r = subprocess.run(["xmllint", "--noout", "--schema", schema, f.name], capture_output=True, text=True)
            errs = []
            for ln in r.stderr.splitlines():
                m = re.match(r"^.*?:(\d+): (.*error.*)$", ln)
                if m:
                    errs.append((int(m.group(1)), re.sub(r"^(element [^:]+|parser error) : ?", "", m.group(2))))
            if r.returncode not in (0, 3) and not errs:
                sys.exit(f"xmllint failed: {r.stderr[:500]}")
            return errs, norm
        try:
            from lxml import etree
        except ImportError:
            sys.exit("XSD validation needs xmllint (preinstalled on macOS; apt install libxml2-utils) or lxml")
        xs = etree.XMLSchema(etree.parse(schema))
        xs.validate(etree.parse(f.name))
        return [(e.line, e.message) for e in xs.error_log], norm
    finally:
        os.unlink(f.name)


def _xsd_key(msg):
    return re.sub(r"\d+", "#", msg)


def cmd_xsd(a):
    text = read_twb_text(a.book)
    ver, schema = pick_schema(text, a.schema)
    errs, norm = run_xsd(text, schema)
    benign = [e for e in errs if XSD_BENIGN.search(e[1])]
    errs = [e for e in errs if not XSD_BENIGN.search(e[1])]
    pre = 0
    if a.against:
        from collections import Counter
        old, _ = run_xsd(read_twb_text(a.against), schema)
        budget = Counter(_xsd_key(m) for _, m in old if not XSD_BENIGN.search(m))
        new = []
        for e in errs:
            k = _xsd_key(e[1])
            if budget[k] > 0:
                budget[k] -= 1
                pre += 1
            else:
                new.append(e)
        errs = new
    lines = norm.split("\n")
    print(f"schema: twb_{ver}.0.xsd (fcp feature-flag variants normalised)")
    for ln, msg in errs[: a.max]:
        src = lines[ln - 1].strip() if 0 < ln <= len(lines) else ""
        print(f"ERROR L{ln}: {msg}\n        {short(src, 160)}")
    if len(errs) > a.max:
        print(f"... {len(errs) - a.max} more")
    for ln, msg in benign:
        print(f"WARN  L{ln}: {msg}  (version shift, Desktop opens it)")
    if a.against:
        print(f"pre-existing errors also in {os.path.basename(a.against)}: {pre}")
    print(f"{'FAIL' if errs else 'OK'}: {len(errs)} {'new ' if a.against else ''}schema errors")
    sys.exit(1 if errs else 0)


# ---------------------------------------------------------------- corpus
def corpus_files(roots):
    import subprocess
    files = []
    if roots:
        for r in roots:
            if os.path.isfile(r):
                files.append(r)
            for dp, _, fs in os.walk(os.path.expanduser(r)):
                files += [os.path.join(dp, f) for f in fs if f.endswith((".twb", ".twbx"))]
    elif shutil.which("mdfind"):
        for ext in (".twbx", ".twb"):
            out = subprocess.run(["mdfind", "-name", ext], capture_output=True, text=True).stdout
            files += [f for f in out.splitlines() if f.endswith(ext)]
    else:
        for dp, _, fs in os.walk(os.path.expanduser("~")):
            files += [os.path.join(dp, f) for f in fs if f.endswith((".twb", ".twbx"))]
    keep = [f for f in set(files) if "(backup " not in f and "/.Trash/" not in f and not f.startswith(("/tmp/", "/private/"))
            and not re.search(r"/(skills|fixtures|tests?|node_modules)/", f) and not _dataless(f)]
    return sorted(keep, key=lambda f: os.path.getmtime(f) if os.path.exists(f) else 0, reverse=True)


def _dataless(f):
    """macOS cloud placeholder (Google Drive/iCloud, SF_DATALESS): reading it downloads the file,
    which stalled `corpus` for minutes."""
    try:
        return bool(getattr(os.stat(f), "st_flags", 0) & 0x40000000)
    except OSError:
        return True


def cmd_corpus(a):
    """How does Desktop write X? grep the Desktop-saved workbooks on this machine."""
    from collections import Counter
    rx = re.compile(a.pattern, re.S if a.dotall else 0)
    files = corpus_files(a.roots)
    counts, nfiles, shown, scanned = Counter(), Counter(), 0, 0
    for f in files:
        try:
            text = read_twb_text(f)
        except Exception:
            continue
        scanned += 1
        ms = list(rx.finditer(text))
        if not ms:
            continue
        if a.count:
            vals = {m.group(1) if rx.groups else m.group(0) for m in ms}
            for m in ms:
                counts[m.group(1) if rx.groups else m.group(0)] += 1
            for v in vals:
                nfiles[v] += 1
            continue
        if shown >= a.max:
            continue
        shown += 1
        b = re.search(r"source-build='([^']*)'", text[:3000])
        print(f"=== {f}  [{b.group(1) if b else '?'}]  {len(ms)} match(es)")
        for m in ms[: a.per_file]:
            s = text.rfind("\n", 0, m.start())
            for _ in range(a.context):
                s = text.rfind("\n", 0, s) if s > 0 else s
            e = m.end()
            for _ in range(a.context + 1):
                n = text.find("\n", e + 1)
                e = n if n != -1 else len(text)
            print(text[s + 1:e][: a.chars])
            print("---")
    if a.count:
        print(f"{'occurrences':>11} {'files':>5}  value")
        for v, n in counts.most_common(a.max * 5):
            print(f"{n:11} {nfiles[v]:5}  {short(v, 150)}")
    print(f"# scanned {scanned} workbooks; NB files you generated yourself are not evidence of what Desktop writes")


# ---------------------------------------------------------------- lint (Workbook Optimizer-style)
LINT_DEFAULTS = {"calc-length": 600, "calc-depth": 5, "lod-count": 15, "datasource-count": 10, "views-per-dashboard": 10,
                 "containers-per-dashboard": 50, "filters-per-sheet": 10, "visible-sheets": 20}


def cmd_lint(a):
    root = load(a.book)
    th = dict(LINT_DEFAULTS)
    for kv in a.set or []:
        k, v = kv.split("=", 1)
        if k not in th:
            sys.exit(f"unknown threshold {k}: {sorted(th)}")
        th[k] = int(v)
    out = []
    add = lambda sev, rule, obj, msg: out.append((sev, rule, obj, msg))
    dss = [d for d in top_datasources(root) if d.get("name") != "Parameters"]
    capt = ds_caption(root)
    calcs = [c for c in calc_columns(root) if c[0] != "Parameters"]

    if len(dss) > th["datasource-count"]:
        add("WARN", "datasource-count", "workbook", f"{len(dss)} data sources (> {th['datasource-count']})")
    used_ds = {d.get("name") for w in worksheets(root) for d in w.findall("./table/view/datasources/datasource")}
    for d in dss:
        cap = d.get("caption", d.get("name"))
        if d.get("name") not in used_ds:
            add("WARN", "unused-datasource", cap, "not used by any worksheet")
        ex = d.find("./extract")
        if ex is None or ex.get("enabled") != "true":
            add("INFO", "live-connection", cap, "live connection (no enabled extract)")
        nconn = len(d.findall("./connection/named-connections/named-connection"))
        if nconn > 1:
            add("INFO", "multiple-connections", cap, f"{nconn} connections in one data source (cross-database join)")
        if d.find(".//relation[@type='text']") is not None:
            add("INFO", "custom-sql", cap, "uses Custom SQL (Tableau can't push filters into it efficiently)")
        if any(c.get("one-time-sql") for c in d.iter("connection")):
            add("INFO", "initial-sql", cap, "has Initial SQL")

    # calcs
    by_name = {n: f for _, n, _, f in calcs}
    deps = {n: {r for r in re.findall(r"\[[^\]\[]+\]", strip_formula(f)) if r in by_name and r != n} for n, f in by_name.items()}
    depth_cache = {}

    def depth(n, stack=()):
        if n in depth_cache:
            return depth_cache[n]
        if n in stack:
            return 0
        d = 1 + max((depth(x, stack + (n,)) for x in deps[n]), default=0)
        depth_cache[n] = d
        return d

    lods, formulas = 0, {}
    for ds, name, cap, f in calcs:
        if len(f) > th["calc-length"]:
            add("WARN", "calc-length", f"[{ds}] {cap}", f"{len(f)} chars (> {th['calc-length']}; comments count)")
        if depth(name) > th["calc-depth"]:
            add("WARN", "calc-depth", f"[{ds}] {cap}", f"nested {depth(name)} calcs deep (> {th['calc-depth']})")
        n_lod = len(re.findall(r"\{\s*(FIXED|INCLUDE|EXCLUDE)\b", f, re.I))
        lods += n_lod
        if re.search(r"\{[^{}]*\{\s*(FIXED|INCLUDE|EXCLUDE)", strip_formula(f), re.I):
            add("INFO", "nested-lod", f"[{ds}] {cap}", "LOD nested inside an LOD")
        if re.search(r"\[federated\.[^\]]+\]\.", f):
            add("WARN", "calc-multi-datasource", f"[{ds}] {cap}", "references another data source (blending)")
        if re.search(r"\bDATEPARSE\s*\(|\bDATE\s*\(\s*STR\s*\(", f, re.I):
            add("INFO", "date-calc", f"[{ds}] {cap}", "string→date conversion; prefer a native date column")
        key = (ds, re.sub(r"\s+", "", re.sub(r"//[^\r\n]*", "", f)))
        formulas.setdefault(key, []).append(cap)
    if lods > th["lod-count"]:
        add("WARN", "lod-count", "workbook", f"{lods} LOD expressions (> {th['lod-count']})")
    for (ds, _), caps in formulas.items():
        if len(caps) > 1:
            add("INFO", "duplicate-formula", f"[{ds}]", f"same formula in {sorted(set(caps))}")
    by_cap = {}
    for ds, name, cap, f in calcs:
        by_cap.setdefault(cap, set()).add(re.sub(r"\s+", "", re.sub(r"//[^\r\n]*", "", f)))
    for cap, fs in by_cap.items():
        if len(fs) > 1:
            add("INFO", "same-name-different-formula", cap, f"{len(fs)} different formulas share this caption")
    _, status = calc_usage(root)
    n_unused = sum(1 for s in status.values() if s != "used")
    if n_unused:
        add("INFO", "unused-fields", "workbook", f"{n_unused} unused calcs (run `unused` for the list)")

    # worksheets
    for w in worksheets(root):
        wds = [d.get("name") for d in w.findall("./table/view/datasources/datasource") if d.get("name") != "Parameters"]
        if len(wds) > 1:
            add("WARN", "data-blending", w.get("name"), f"blends {[capt.get(x, x) for x in wds]}")
        flt = w.findall("./table/view/filter")
        if len(flt) > th["filters-per-sheet"]:
            add("WARN", "filters-per-sheet", w.get("name"), f"{len(flt)} filters (> {th['filters-per-sheet']})")
        for f in flt:
            if any(g.get("function") == "filter" or g.get("expression") for g in f.iter("groupfilter")):
                add("INFO", "filter-conditional", w.get("name"), f"condition/formula filter on {short(f.get('column', ''), 60)}")
    vis = [x for x in root.findall("./windows/window") if x.get("class") == "worksheet" and x.get("hidden") != "true"]
    if len(vis) > th["visible-sheets"]:
        add("WARN", "visible-sheets", "workbook", f"{len(vis)} visible worksheet tabs (> {th['visible-sheets']}); hide sheets used only on dashboards")

    # dashboards
    for d in dashboards(root):
        dn, zs = d.get("name"), main_zones(d)
        s = d.find("./size")
        if s is not None and s.get("sizing-mode") not in ("fixed",):
            add("INFO", "dashboard-not-fixed", dn, f"sizing-mode={s.get('sizing-mode') or 'automatic'}; fixed size caches better")
        views = [z for z in zs.iter("zone") if is_sheet_zone(z)]
        if len(views) > th["views-per-dashboard"]:
            add("WARN", "views-per-dashboard", dn, f"{len(views)} views (> {th['views-per-dashboard']})")
        cont = [z for z in zs.iter("zone") if (z.get("type-v2") or "").startswith("layout")]
        if len(cont) > th["containers-per-dashboard"]:
            add("WARN", "containers-per-dashboard", dn, f"{len(cont)} layout containers (> {th['containers-per-dashboard']})")
        rel = [z for z in zs.iter("zone") if z.get("type-v2") == "filter" and z.get("values") == "relevant"]
        if rel:
            add("INFO", "filter-relevant-values", dn, f"{len(rel)} filter cards use 'Only Relevant Values' (extra query each)")

    order = {"WARN": 0, "INFO": 1}
    for sev, rule, obj, msg in sorted(out, key=lambda x: (order[x[0]], x[1], x[2])):
        if sev == "INFO" and a.warn_only:
            continue
        print(f"{sev:4} {rule:28} {short(obj, 50):50} {msg}")
    print(f"{sum(o[0] == 'WARN' for o in out)} warnings, {sum(o[0] == 'INFO' for o in out)} info "
          f"(thresholds: {', '.join(f'{k}={v}' for k, v in th.items())})")


# ---------------------------------------------------------------- validate
# Desktop's loader gates XML constructs on the workbook's top-level <document-format-change-manifest>. The
# bundled XSDs don't, so a missing flag passes `xsd` but fails to open with D2E8DA72 "no declaration found
# for element ...". (construct regex, required flag, is_error, evidence). Find new rules with `manifest-flags`.
MANIFEST_RULES = [
    (r"<button[\s>]", "dashboard button", "BasicButtonObject", True,
     "else D2E8DA72 no declaration found for element 'button'"),
    (r"<toggle-action>|active-visual-state-index=", "show/hide button", "CollapsiblePane", True,
     "else D2E8DA72 no declaration found for element 'toggle-action'; in 127/127 Desktop workbooks with toggles, 0/75 with only plain buttons"),
    (r"<shelf-sorts>", "worksheet shelf-sorts", "IntuitiveSorting", True,
     "else D2E8DA72 no declaration found for element 'shelf-sorts'; Desktop writes it with IntuitiveSorting(_SP2) (11/13 vs 0/208)"),
    (r"<shelf-sorts>", "worksheet shelf-sorts", "IntuitiveSorting_SP2", True,
     "else D2E8DA72 no declaration found for element 'shelf-sorts' (11/13 vs 0/208)"),
    (r"<default-calendar-type>", "datasource default-calendar-type", "ISO8601DefaultCalendarPref", True,
     "else D2E8DA72 no declaration found for element 'default-calendar-type'; 108/108 Desktop workbooks with it, 0/104 without"),
    (r"<toggle-action>", "show/hide button", "ZoneVisibilityControl", False,
     "Desktop writes it with show/hide buttons (124/127); not proven required"),
    (r"<add-in\s", "dashboard extension", "Extensions", False,
     "Desktop writes it with dashboard extensions; not proven required"),
]


def manifest_flags(root):
    m = root.find("./document-format-change-manifest")
    return {re.sub(r"^_\.fcp\.\w+\.(?:true|false)\.\.\.", "", c.tag) for c in m} if m is not None else set()


def check_silent_failures(root):
    """Constructs that pass the XSD but break at open or render silently (all seen on a generated workbook).
    Returns (problems, warnings)."""
    problems, warns = [], []
    for d in root.findall("./datasources/datasource"):
        dn = d.get("caption") or d.get("name")
        c = d.find("./connection")
        if c is not None and c.get("class") == "sqlproxy":
            if not any(a.get("name") == "dialect-definition"
                       for a in c.findall("./metadata-records/metadata-record[@class='capability']/attributes/attribute")):
                problems.append(f"published source '{dn}' has no capability metadata-record with a dialect-definition: "
                                "when the opening dashboard does not use it, Desktop lazy-loads it with a null dialect "
                                "and crashes (copy the record from a Desktop-saved workbook on the same server)")
        insts = {ci.get("name") for ci in d.findall("./column-instance")}
        for e in d.findall("./style/style-rule/encoding[@type='palette']"):
            f = e.get("field") or ""
            if "\n" not in f and f.startswith("[") and f not in insts and not f.startswith("[:"):
                warns.append(f"'{dn}': colour map on {f} has no datasource-level <column-instance>: on a generated "
                             "workbook Tableau ignored such maps and used its default palette")
    for w in worksheets(root):
        wn = w.get("name")
        names = [x.get("name") for x in w.findall("./table/view/datasources/datasource")]
        if len(names) > 1 and names[0] == "Parameters":
            warns.append(f"worksheet '{wn}': Parameters is the first view datasource, which makes it the primary; the "
                         "data source becomes an unlinked secondary and the sheet is never queried (list it last)")
        for e in w.findall("./table/style/style-rule/encoding[@type='palette']"):
            if "].[" in (e.get("field") or ""):
                warns.append(f"worksheet '{wn}': datasource-qualified colour map {e.get('field')} is ignored; put it in "
                             "the datasource <style> with the bare instance name")
        for pane in w.findall("./table/panes/pane"):
            enc = {x.get("column") for x in pane.findall("./encodings/*")}
            for tag in ("customized-label",):  # tooltips resolve parameters without encoding
                txt = "".join(r.text or "" for r in pane.findall(f"./{tag}/formatted-text/run"))
                for ref in set(re.findall(r"<(\[Parameters\]\.\[[^\]]+\])>", txt)):
                    if ref not in enc:
                        warns.append(f"worksheet '{wn}': {tag} shows {ref} but the parameter is not on the pane "
                                     "encodings; it renders blank (add <text column='...'/> as Desktop does)")
    return problems, warns


def check_feature_wiring(root, wins):
    """Manifest flags for buttons/toggles/extensions (errors: load fails), show/hide toggle wiring (warnings: Desktop
    keeps stale wiring in copied dashboards and still opens them), extension instance ids."""
    problems, warns = [], []
    flags = manifest_flags(root)
    body = ET.tostring(root, encoding="unicode")
    for rx, label, flag, is_err, why in MANIFEST_RULES:
        if re.search(rx, body) and flag not in flags and "ManifestByVersion" not in flags:
            (problems if is_err else warns).append(
                f"{label} needs <{flag} /> in the top-level <document-format-change-manifest> ({why})")

    inst_ids, ext_count = {}, {}
    for d in dashboards(root):
        dn = d.get("name")
        win = wins.get(("dashboard", dn))
        sid = win.find("./simple-id") if win is not None else None
        own = sid.get("uuid") if sid is not None else None
        zs = main_zones(d)
        ids = {z.get("id") for z in zs.iter("zone")}
        for z in zs.iter("zone"):
            ta = z.findtext("./button/toggle-action")
            if ta:
                m = re.search(r'window-id="(\{[^}]+\})" zone-id="(\d+)" zone-ids=\[([\d, ]*)\]', ta)
                if not m:
                    warns.append(f"{dn}: unparseable toggle-action {short(ta, 120)}")
                    continue
                if own and m.group(1) != own:
                    warns.append(f"{dn}: show/hide button {z.get('id')} has window-id {m.group(1)}; must be this dashboard's simple-id {own} or it won't toggle (copied dashboards keep the source's)")
                if m.group(2) != z.get("id"):
                    warns.append(f"{dn}: show/hide button zone {z.get('id')} has toggle zone-id={m.group(2)}; must be its own id or it won't toggle")
                for t in re.findall(r"\d+", m.group(3)):
                    if t not in ids:
                        warns.append(f"{dn}: show/hide button {z.get('id')} targets missing zone {t}")
                if len(z.findall("./button/button-visual-state")) != 2:
                    warns.append(f"{dn}: show/hide button {z.get('id')} should have exactly 2 button-visual-state (shown, hidden)")
        for ad in zs.iter("add-in"):
            iid = ad.get("instance-id")
            if iid in inst_ids:
                warns.append(f"{dn}: extension instance-id {iid} already used on '{inst_ids[iid]}' (give each copy a new 32-hex id so instances don't share settings)")
            inst_ids[iid] = dn
            ext_count[(ad.get("add-in-id"), dn)] = ext_count.get((ad.get("add-in-id"), dn), 0) + 1
    for re_ in root.findall("./referenced-extensions/referenced-extension"):
        de = re_.find("./manifest/dashboard-extension")
        eid = de.get("id") if de is not None else None
        listed = {v.get("viewId"): int(v.get("instances", "0")) for v in re_.findall("./referenced-views/referenced-view")}
        actual = {dn: n for (i, dn), n in ext_count.items() if i == eid}
        if listed != actual:
            warns.append(f"<referenced-extension> {eid}: referenced-views {listed} != add-in zones per dashboard {actual}")
    known = {de.get("id") for de in root.iter("dashboard-extension")}
    for i in {i for i, _ in ext_count} - known:
        warns.append(f"add-in {i} has no <referenced-extensions> manifest entry: clone one from a workbook where Desktop inserted it")
    return problems, warns


def cmd_manifest_flags(a):
    """Which manifest flags go with a construct? Compare Desktop-saved workbooks with/without the regex."""
    from collections import Counter
    rx = re.compile(a.pattern)
    base = re.compile(a.baseline) if a.baseline else None
    hit, miss = [], []
    for f in corpus_files(a.roots):
        try:
            text = read_twb_text(f)
        except Exception:
            continue
        m = re.search(r"<document-format-change-manifest>(.*?)</document-format-change-manifest>", text, re.S)
        if not m:
            continue
        fl = {re.sub(r"^_\.fcp\.\w+\.(?:true|false)\.\.\.", "", x) for x in re.findall(r"<([\w.]+) />", m.group(1))}
        if rx.search(text):
            hit.append(fl)
        elif base is None or base.search(text):
            miss.append(fl)
    if not hit:
        sys.exit("no workbook matches the pattern")
    ch, cm = Counter(x for s in hit for x in s), Counter(x for s in miss for x in s)
    lift = lambda k: ch[k] / len(hit) - (cm[k] / len(miss) if miss else 0)
    print(f"with construct: {len(hit)}   without{' (baseline)' if base else ''}: {len(miss)}")
    print(f"{'with':>9} {'without':>9}  flag   (top = most specific to the construct)")
    for k in sorted(ch, key=lift, reverse=True)[: a.max]:
        print(f"{ch[k]:4}/{len(hit):<4} {cm[k]:4}/{len(miss):<4}  {k}")


def cmd_validate(a):
    text = read_twb_text(a.book)
    problems, warns = [], []
    crlf, lf = text.count("\r\n"), len(re.findall(r"(?<!\r)\n", text))
    if crlf and lf:
        problems.append(f"mixed line endings: {crlf} CRLF vs {lf} bare LF (write with newline='')")
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        sys.exit(f"XML PARSE ERROR: {e}")

    ws_names = [w.get("name") for w in worksheets(root)]
    dash_names = [d.get("name") for d in dashboards(root)]
    for kind, names in (("worksheet", ws_names), ("dashboard", dash_names)):
        dup = {n for n in names if names.count(n) > 1}
        if dup:
            problems.append(f"duplicate {kind} names: {dup}")
    wins = {(w.get("class"), w.get("name")): w for w in root.findall("./windows/window")}
    uuids = {s.get("uuid") for w in wins.values() for s in w.findall("./simple-id")}
    for n in ws_names:
        if ("worksheet", n) not in wins:
            problems.append(f"worksheet '{n}' has no <window class='worksheet'>")
    for n in dash_names:
        if ("dashboard", n) not in wins:
            problems.append(f"dashboard '{n}' has no <window class='dashboard'>")

    for d in dashboards(root):
        dn = d.get("name")
        layouts = [("main", main_zones(d))] + [(f"device:{x.get('name')}", x.find("./zones")) for x in d.findall("./devicelayouts/devicelayout")]
        for lname, zs in layouts:
            if zs is None:
                continue
            ids = [z.get("id") for z in zs.iter("zone")]
            dup = {i for i in ids if ids.count(i) > 1}
            if dup:
                problems.append(f"{dn} [{lname}] duplicate zone ids {sorted(dup)}")
        placed = {z.get("name") for z in main_zones(d).iter("zone") if is_sheet_zone(z)}
        for s in placed - set(ws_names):
            problems.append(f"{dn}: zone references missing worksheet '{s}'")
        win = wins.get(("dashboard", dn))
        vps = {v.get("name") for v in win.findall("./viewpoints/viewpoint")} if win is not None else set()
        for s in placed - vps:
            problems.append(f"{dn}: sheet '{s}' has no <viewpoint> in the dashboard window (load fails: Internal Error 2805CF18)")
        main_ids = {z.get("id") for z in main_zones(d).iter("zone")}
        for dl in d.findall("./devicelayouts/devicelayout"):
            for z in dl.iter("zone"):
                if z.get("id") not in main_ids and not (z.get("type-v2") or "").startswith("layout"):
                    warns.append(f"{dn} [device {dl.get('name')}]: zone id {z.get('id')} not in main layout")
        for b in main_zones(d).iter("button"):
            m = re.search(r"window-id=\"(\{[^}]+\})\"", b.get("action", ""))
            if m and m.group(1) not in uuids:
                problems.append(f"{dn}: button targets unknown window {m.group(1)}")

    paused = [f"{e.tag} '{e.get('name')}'" for e in list(worksheets(root)) + list(dashboards(root)) if e.get("lock-updates") == "true"]
    if paused:
        # Desktop sends no viz query for paused sheets: they open empty
        warns.append(f"auto-updates paused (lock-updates='true') on {', '.join(paused)}: they open empty until resumed")

    ws_on = {d.get("name"): {z.get("name") for z in main_zones(d).iter("zone") if is_sheet_zone(z)} for d in dashboards(root)}
    for x in iter_actions(root):
        if x["dashboard"] and x["dashboard"] not in ws_on:
            problems.append(f"action {x['caption']}: unknown source dashboard {x['dashboard']}")
        elif x["dashboard"] and x["worksheet"] and x["worksheet"] not in ws_on[x["dashboard"]]:
            warns.append(f"action {x['caption']}: '{x['worksheet']}' is not on dashboard '{x['dashboard']}'")

    for w in worksheets(root):
        inst = {c.get("name") for c in w.iter("column-instance")} | {c.get("name") for c in w.iter("column")}
        used = field_refs(w.findtext("./table/rows")) + field_refs(w.findtext("./table/cols"))
        used += [e.get("column") for e in w.iter() if e.tag in ("text", "color", "size", "tooltip", "lod", "path", "shape", "wedge-size") and e.get("column")]
        used += [f.get("column") for f in w.iter("filter") if f.get("column")]
        for ref in used:
            m = re.match(r"\[[^\]]+\]\.(\[.+\])$", ref)
            # [:Measure Names], [Action (...)], viz-in-tooltip [Tooltip (...)] filters and '(generated)'
            # geo fields are implicit, never declared (seen in a Desktop-saved workbook)
            if not m or m.group(1).startswith(("[:", "[Action (", "[Tooltip (")) or m.group(1).endswith("(generated)]"):
                continue
            if m.group(1) not in inst and m.group(1) != "[Multiple Values]":
                problems.append(f"worksheet '{w.get('name')}': {m.group(1)} used but not declared in datasource-dependencies")
        # a calc copy must bring the fields its formula reads (set_calc_formula does not add them)
        for dep in w.iter("datasource-dependencies"):
            if dep.get("datasource") == "Parameters":
                continue
            declared = {c.get("name") for c in dep.findall("./column")}
            missing = set()
            for c in dep.findall("./column"):
                calc = c.find("./calculation")
                f = calc.get("formula") if calc is not None else None
                if not f:
                    continue
                f = re.sub(r"\"[^\"]*\"|'[^']*'", "", re.sub(r"//[^\n]*", "", f))
                missing |= {r for r in re.findall(r"(?<![\].])(\[[^\]\[]+\])(?!\.)", f) if r not in declared}
            if missing:
                warns.append(f"worksheet '{w.get('name')}': calc copies read {sorted(missing)} not declared in its "
                             f"datasource-dependencies (copy the column declarations in)")

    names = {c.get("name") for d in top_datasources(root) for c in d.findall("./column")}
    for ds, name, cap, f in calc_columns(root):
        for r in re.findall(r"\[(Calculation_\d+)\]", f):
            if f"[{r}]" not in names:
                warns.append(f"calc '{cap}' references unknown [{r}]")

    if root.get("source-build") is None:
        problems.append("<workbook> has no source-build attribute (load fails: missing required attribute)")

    # an aggregating calc declared as a dimension crashes the loader
    for d in top_datasources(root):
        if d.get("name") == "Parameters":
            continue
        for c in d.findall("./column"):
            calc = c.find("./calculation")
            if calc is not None and c.get("role") == "dimension" and has_aggregate(calc.get("formula")):
                problems.append(f"calc '{c.get('caption') or c.get('name')}' aggregates but has role='dimension' (use role='measure')")

    defined = {p.get("name") for p in root.findall("./preferences/color-palette")}
    for p in sorted({e.get("palette") for e in root.iter("encoding") if e.get("attr") == "color" and e.get("palette")}):
        if p not in defined and not re.search(r"_\d+_\d+$|^tableau", p):
            warns.append(f"colour palette '{p}' is not defined in <preferences>: it only exists in a local Preferences.tps,"
                         " so it renders differently on other machines and on Server/Cloud")

    for d in top_datasources(root):
        cap = d.get("caption", d.get("name"))
        ids = {o.get("id") for o in d.iter("object")}
        fields = {m.findtext("local-name") for m in d.iter("metadata-record")} | {c.get("name") for c in d.iter("column")}
        for r in d.iter("relationship"):
            for ep in ("first-end-point", "second-end-point"):
                e = r.find(ep)
                if e is not None and e.get("object-id") not in ids:
                    problems.append(f"[{cap}] relationship {ep} points at unknown object '{e.get('object-id')}'")
            for e in r.iter("expression"):
                op = e.get("op", "")
                if re.fullmatch(r"\[[^\]]+\]", op) and op not in fields:
                    warns.append(f"[{cap}] relationship joins on {op}, which is not a column of this data source")

    # A related published data source (2026.2) that failed to load when the user opened the workbook is re-saved by
    # Desktop as ONE table: the other tables' metadata records, relationships, dependent calcs and shelf sorts vanish,
    # but their <column> definitions and the sheets' copies stay, so the sheets just go empty. Flag raw fields that sheets use but that have no metadata record in their published data source.
    for d in root.findall("./datasources/datasource"):
        conn = d.find("connection")
        if conn is None or conn.get("class") != "sqlproxy" or d.find(".//metadata-record") is None:
            continue
        name = d.get("name")
        known = {m.findtext("remote-alias") for m in d.iter("metadata-record")} | \
                {m.findtext("local-name") for m in d.iter("metadata-record")}
        missing = {}
        for ws in root.findall("./worksheets/worksheet"):
            for dep in ws.findall(f"./table/view/datasource-dependencies[@datasource='{name}']"):
                for c in dep.findall("column"):
                    if c.find("calculation") is None and c.get("name") not in known \
                            and not c.get("name", "").startswith("[:"):
                        missing.setdefault(c.get("name"), set()).add(ws.get("name"))
        if missing:
            ex = ", ".join(f"{k} in '{sorted(v)[0]}'" for k, v in sorted(missing.items())[:4])
            problems.append(f"[{d.get('caption', name)}] {len(missing)} field(s) used by sheets have no metadata in the "
                            f"published data source ({ex}). A related published data source saved after failing to "
                            "load keeps one table only; restore the <datasource> from a good copy")

    ptype = {c.get("name"): c.get("datatype") for c in root.findall("./datasources/datasource[@name='Parameters']/column")}
    tag = {"string": "s:LROOT:", "integer": "i:", "boolean": "b:"}
    for act in root.findall("./actions/edit-parameter-action"):
        co = act.find("./clear-option")
        target = next((p.get("value") for p in act.iter("param") if p.get("name") == "target-parameter"), "")
        if co is None:
            continue
        if co.get("value") is None:
            problems.append(f"parameter action '{act.get('caption')}': <clear-option> without value (load fails: CB5AF9D4)")
        elif ptype.get(target.replace("[Parameters].", "", 1)) == "string" and not co.get("value").startswith("s:LROOT:"):
            # Desktop writes s:LROOT:<text> for string targets (155/155 in the corpus); with 's:' the workbook loads but
            # clicking the source sheet never sets the parameter (verified with real clicks)
            problems.append(f"parameter action '{act.get('caption')}': string parameter needs clear-option value "
                            f"'s:LROOT:…', not '{co.get('value')}' (the action silently never fires)")
        elif co.get("type") == "assign-fixed-value":
            want = tag.get(ptype.get(target.replace("[Parameters].", "", 1)))
            if want and not co.get("value").startswith(want):
                warns.append(f"parameter action '{act.get('caption')}': clear value '{co.get('value')}' should start with "
                             f"'{want}' for a {ptype.get(target.replace('[Parameters].', '', 1))} parameter")

    # Tableau MCP rule 'calc-field-names': new datasource calcs should be [Calculation_<id>] (caption = display
    # name). Only flag names absent from --against, since Tableau's own '(copy)_<digits>' names are fine.
    old_names = set()
    if a.against:
        old_names = {c[1] for c in calc_columns(load(a.against))}
    for ds, name, cap, f in calc_columns(root):
        if ds != "Parameters" and name not in old_names and a.against \
                and not re.fullmatch(r"\[Calculation_[A-Za-z0-9_]+\]", name) and not re.search(r"_\d{10,}\]$", name):
            warns.append(f"new calc '{cap}' has non-standard internal name {name}: use [Calculation_<digits>] + caption")

    p2, w2 = check_feature_wiring(root, wins)
    problems += p2
    warns += w2
    p3, w3 = check_silent_failures(root)
    problems += p3
    warns += w3

    if a.against:
        old = load(a.against)
        o_ws = {w.get("name") for w in worksheets(old)}
        o_act = {x["name"] for x in iter_actions(old)}
        print("added worksheets:", sorted(set(ws_names) - o_ws))
        print("removed worksheets:", sorted(o_ws - set(ws_names)))
        print("added actions:", sorted({x["caption"] for x in iter_actions(root) if x["name"] not in o_act}))
        for d in dashboards(root):
            od = next((x for x in dashboards(old) if x.get("name") == d.get("name")), None)
            if od is None:
                print("added dashboard:", d.get("name"))
                continue
            nz = {z.get("id"): z for z in main_zones(d).iter("zone")}
            oz = {z.get("id"): z for z in main_zones(od).iter("zone")}
            add, rem = set(nz) - set(oz), set(oz) - set(nz)
            if add or rem:
                print(f"{d.get('name')}: +zones {sorted(add)} -zones {sorted(rem)}")

    for p in problems:
        print("ERROR:", p)
    for w in warns:
        print("WARN: ", w)
    print(f"{'FAIL' if problems else 'OK'}: {len(problems)} errors, {len(warns)} warnings")
    sys.exit(1 if problems else 0)


# ---------------------------------------------------------------- diff / extract / refs
def _objects(root):
    """Serialisable objects keyed by kind/name, used for semantic diffs."""
    out = {}
    for w in worksheets(root):
        out[("worksheet", w.get("name"))] = w
    for d in dashboards(root):
        out[("dashboard", d.get("name"))] = d
    for x in root.findall("./windows/window"):
        out[("window", f"{x.get('class')}:{x.get('name')}")] = x
    for ds in top_datasources(root):
        for c in ds.findall("./column"):
            out[("column", f"{ds.get('caption', ds.get('name'))}:{c.get('caption') or c.get('name')}")] = c
    for act in root.findall("./actions/*"):
        out[("action", f"{act.get('caption')} [{act.get('name')}]")] = act
    return out


def _canon(el):
    for e in el.iter():
        if e.text is not None and not e.text.strip():
            e.text = None
        if e.tail is not None and not e.tail.strip():
            e.tail = None
    return ET.tostring(el, encoding="unicode")


def cmd_diff(a):
    import difflib
    ro, rn = load(a.old), load(a.new)
    o, n = _objects(ro), _objects(rn)
    tabs = lambda r: [w.get("name") for w in r.findall("./windows/window") if w.get("hidden") != "true"]
    if tabs(ro) != tabs(rn):
        print("~ tab order:", " | ".join(tabs(rn)))
    for k in sorted(set(o) | set(n)):
        if k not in o:
            print(f"+ {k[0]:9} {k[1]}")
        elif k not in n:
            print(f"- {k[0]:9} {k[1]}")
        else:
            so, sn = _canon(o[k]), _canon(n[k])
            if so != sn:
                print(f"~ {k[0]:9} {k[1]}")
                if a.full:
                    lo = re.sub(r"(<[^/])", r"\n\1", so).splitlines()
                    ln = re.sub(r"(<[^/])", r"\n\1", sn).splitlines()
                    for l in difflib.unified_diff(lo, ln, n=0, lineterm=""):
                        if not l.startswith(("---", "+++", "@@")):
                            print("    " + l[:220])


def cmd_extract(a):
    text = read_twb_text(a.book)
    pats = {
        # attributes may follow name (e.g. worksheet windows carry tab-color='...')
        "worksheet": r"<worksheet [^>]*name='%s'[^>]*>.*?</worksheet>",
        "dashboard": r"<dashboard [^>]*name='%s'[^>]*>.*?</dashboard>",
        "window": r"<window [^>]*name='%s'[^>]*>.*?</window>",
        "calc": r"<column [^>]*(?:caption|name)='\[?%s\]?'[^>]*>\s*<calculation[^>]*/>\s*</column>",
    }
    m = re.search(pats[a.kind] % re.escape(a.name), text, re.S)
    if not m:
        sys.exit(f"{a.kind} not found: {a.name}")
    print(m.group(0).replace("\r\n", "\n"))


def cmd_refs(a):
    root = load(a.book)
    for (kind, name), el in sorted(_objects(root).items()):
        n = ET.tostring(el, encoding="unicode").count(a.text)
        if n:
            print(f"{n:5}  {kind:9} {name}")


# ---------------------------------------------------------------- Tableau Desktop Agent API
# Same protocol as tableau-mcp (src/desktop, src/sdks/desktop/agentApi). Untested: Desktop 2026.1 lacks it.
def _agent_call(inst, method, path, body=None, timeout=120):
    import json, urllib.request
    req = urllib.request.Request(f"http://127.0.0.1:{inst['port']}/api/v1{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {inst['secret']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def _agent_command(inst, command, args):
    r = _agent_call(inst, "POST", "/commands", {"namespace": "tabui", "command": command, "args": args})
    deadline = time.time() + 300
    while r.get("status") in ("queued", "running") and time.time() < deadline:
        time.sleep(0.5)
        r = _agent_call(inst, "GET", f"/commands/{r['command_id']}")
    if r.get("status") != "completed":
        sys.exit(f"agent command {command} failed: {r.get('error') or r.get('status')}")
    return r.get("result") or {}


def cmd_agent(a):
    import json
    manifest = os.path.expanduser("~/.tableau/agent-manifest.json")
    if not os.path.exists(manifest):
        sys.exit("no Tableau Desktop Agent API (~/.tableau/agent-manifest.json missing): use the unpack/pack flow")
    insts = json.load(open(manifest)).get("instances", [])
    if not insts:
        sys.exit("no running Tableau Desktop instance in the agent manifest")
    inst = next((i for i in insts if str(i["pid"]) == str(a.pid)), insts[-1]) if a.pid else insts[-1]
    if a.action == "status":
        for i in insts:
            try:
                h = _agent_call(i, "GET", "/health", timeout=5)
            except Exception as e:  # noqa: BLE001 - report any connection problem
                h = {"status": f"unreachable ({e.__class__.__name__})"}
            print(f"pid={i['pid']} port={i['port']} started={i.get('start_time')} -> {h}")
    elif a.action == "get":
        text = _agent_command(inst, "save-underlying-metadata", {"is-json": False})["text"]
        with open(a.path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        print(f"wrote {a.path} ({len(text)} chars) from pid {inst['pid']}")
    elif a.action == "apply":
        _agent_command(inst, "load-underlying-metadata", {"text": read_twb_text(a.path)})
        print(f"applied {a.path} to pid {inst['pid']}")


# ---------------------------------------------------------------- render (macOS + Tableau Desktop)
def _osa(script):
    import subprocess
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return r.stdout.strip(), r.returncode


def _tableau_pids():
    import subprocess
    out = subprocess.run(["pgrep", "-x", "Tableau"], capture_output=True, text=True).stdout.split()
    return set(out)


def _close_instance(before):
    """Terminate only the Tableau process(es) render started: SIGTERM exits with no save dialog."""
    import signal
    mine = _tableau_pids() - before
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in mine:
            try:
                os.kill(int(pid), sig)
            except ProcessLookupError:
                pass
        for _ in range(15):
            if not (_tableau_pids() & mine):
                return
            time.sleep(1)


def cmd_render(a):
    import glob, subprocess, tempfile
    if not a.yes:
        sys.exit("render opens Tableau Desktop on screen: ask the user first, then re-run with --yes")
    app = a.app or next(iter(sorted(glob.glob("/Applications/Tableau Desktop*.app"), reverse=True)), None)
    if not app:
        sys.exit("Tableau Desktop not found in /Applications")
    if _tableau_pids():
        sys.exit("Tableau Desktop is already running: ask the user to close it first (render never touches their session)")
    text = read_twb_text(a.book)
    root = ET.fromstring(text.encode("utf-8"))
    names = a.dashboard or [w.get("name") for w in root.findall("./windows/window[@class='dashboard']") if w.get("hidden") != "true"]
    os.makedirs(a.out, exist_ok=True)
    for dn in names:
        esc = dn.replace("&", "&amp;").replace("'", "&apos;")
        if f"<window class='dashboard'" not in text or f"name='{esc}'>" not in text:
            print(f"skip {dn}: no dashboard window"); continue
        # the maximized window is the tab Tableau opens on
        t = text.replace(" maximized='true'", "")
        t, k = re.subn(r"<window class='dashboard'([^>]*) name='%s'>" % re.escape(esc),
                       lambda m: f"<window class='dashboard'{m.group(1)} maximized='true' name='{esc}'>", t, count=1)
        if not k:
            print(f"skip {dn}: no dashboard window"); continue
        stem = "render_" + re.sub(r"[^A-Za-z0-9]+", "_", dn).strip("_")
        tmpd = tempfile.mkdtemp(prefix="twbrender_")
        if a.book.endswith(".twbx"):
            dst = os.path.join(tmpd, stem + ".twbx")
            with zipfile.ZipFile(a.book) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
                twb = max((n for n in zin.namelist() if n.endswith(".twb")), key=lambda n: zin.getinfo(n).file_size)
                for n in zin.namelist():
                    zout.writestr(n, t.encode("utf-8") if n == twb else zin.read(n))
        else:
            dst = os.path.join(tmpd, stem + ".twb")
            open(dst, "w", encoding="utf-8", newline="").write(t)
        before = _tableau_pids()
        subprocess.run(["open", "-a", app, dst], check=True)
        deadline = time.time() + 180
        while time.time() < deadline:
            # every window: the workbook window is not always "window 1" (dialogs, Start page)
            title, _ = _osa('tell application "System Events" to tell (first process whose name is "Tableau") to get name of every window')
            if stem in title:
                break
            if any(k in title for k in ("Unable", "Error", "error", "Impossibile")):
                # load error dialog ("Unable to complete action", window title "Book1"): fail fast
                _close_instance(before)
                sys.exit(f"ERROR DIALOG for {dn}: {title} - see ~/Documents/My Tableau Repository/Logs/log.txt")
            time.sleep(2)
        else:
            _close_instance(before)
            sys.exit(f"Tableau window for {dn} did not appear")
        time.sleep(a.wait)
        _osa('tell application "System Events" to set frontmost of (first process whose name is "Tableau") to true')
        time.sleep(1)
        # capture the largest Tableau window (window 1 can be a small toolbar/dialog)
        best = None
        for _try in range(10):
            allb, _ = _osa('tell application "System Events" to tell (first process whose name is "Tableau") to get {position, size} of every window')
            vals = [int(v) for v in allb.replace(" ", "").split(",") if v.lstrip("-").isdigit()]
            wins = [vals[i:i + 4] for i in range(0, len(vals) - 3, 4)]
            if wins:
                best = max(wins, key=lambda b: b[2] * b[3])
                if best[2] * best[3] > 800 * 600:
                    break
            time.sleep(2)
        if not best:
            _close_instance(before)
            sys.exit(f"no Tableau window to capture for {dn}")
        x, y, w, h = best
        png = os.path.join(a.out, stem + ".png")
        r = subprocess.run(["screencapture", "-x", "-o", f"-R{x},{y},{w},{h}", png])
        _close_instance(before)
        if r.returncode != 0:
            sys.exit("screencapture failed: grant Screen Recording to the terminal (System Settings > Privacy)")
        subprocess.run(["sips", "-Z", str(a.max_px), png], capture_output=True)
        print("rendered:", png)
        for f in glob.glob(os.path.expanduser(f"~/Library/Caches/com.tableau.caching/WorkbookThumbnails/*/*_{stem}")):
            shutil.rmtree(f, ignore_errors=True) if os.path.isdir(f) else os.remove(f)
        shutil.rmtree(tmpd, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("unpack"); p.add_argument("twbx"); p.add_argument("dir"); p.set_defaults(f=cmd_unpack)
    p = sp.add_parser("pack"); p.add_argument("dir"); p.add_argument("twbx"); p.set_defaults(f=cmd_pack)
    p = sp.add_parser("pages"); p.add_argument("book"); p.set_defaults(f=cmd_pages)
    p = sp.add_parser("layout"); p.add_argument("book"); p.add_argument("dashboard"); p.add_argument("--device", action="store_true"); p.set_defaults(f=cmd_layout)
    p = sp.add_parser("sheet"); p.add_argument("book"); p.add_argument("worksheet"); p.set_defaults(f=cmd_sheet)
    p = sp.add_parser("actions"); p.add_argument("book"); p.add_argument("--dashboard"); p.set_defaults(f=cmd_actions)
    p = sp.add_parser("calcs"); p.add_argument("book"); p.add_argument("--order", action="store_true"); p.set_defaults(f=cmd_calcs)
    p = sp.add_parser("params"); p.add_argument("book"); p.set_defaults(f=cmd_params)
    p = sp.add_parser("unused"); p.add_argument("book"); p.set_defaults(f=cmd_unused)
    p = sp.add_parser("validate"); p.add_argument("book"); p.add_argument("--against"); p.set_defaults(f=cmd_validate)
    p = sp.add_parser("xsd", help="validate against the official Tableau XSD (xmllint)"); p.add_argument("book")
    p.add_argument("--against", help="report only errors not already in this original"); p.add_argument("--schema", help="e.g. 2026.2")
    p.add_argument("--max", type=int, default=40); p.set_defaults(f=cmd_xsd)
    p = sp.add_parser("corpus", help="grep Desktop-saved workbooks on this machine"); p.add_argument("pattern")
    p.add_argument("roots", nargs="*", help="folders/files (default: mdfind all .twb/.twbx)")
    p.add_argument("--count", action="store_true", help="tally group(1) (or the match) across files")
    p.add_argument("--max", type=int, default=5); p.add_argument("--per-file", type=int, default=2)
    p.add_argument("--context", type=int, default=1); p.add_argument("--chars", type=int, default=1500)
    p.add_argument("--dotall", action="store_true"); p.set_defaults(f=cmd_corpus)
    p = sp.add_parser("manifest-flags", help="which <document-format-change-manifest> flags a construct needs (corpus diff)")
    p.add_argument("pattern", help="regex for the construct, e.g. '<toggle-action>'")
    p.add_argument("roots", nargs="*", help="folders/files (default: mdfind all .twb/.twbx)")
    p.add_argument("--baseline", help="regex the 'without' group must match (e.g. '<button' to compare toggles vs plain buttons)")
    p.add_argument("--max", type=int, default=12); p.set_defaults(f=cmd_manifest_flags)
    p = sp.add_parser("lint", help="Workbook Optimizer-style checks"); p.add_argument("book")
    p.add_argument("--set", action="append", metavar="RULE=N", help=f"override a threshold: {sorted(LINT_DEFAULTS)}")
    p.add_argument("--warn-only", action="store_true"); p.set_defaults(f=cmd_lint)
    p = sp.add_parser("diff"); p.add_argument("old"); p.add_argument("new"); p.add_argument("--full", action="store_true"); p.set_defaults(f=cmd_diff)
    p = sp.add_parser("extract"); p.add_argument("book"); p.add_argument("kind", choices=["worksheet", "dashboard", "window", "calc"]); p.add_argument("name"); p.set_defaults(f=cmd_extract)
    p = sp.add_parser("refs"); p.add_argument("book"); p.add_argument("text"); p.set_defaults(f=cmd_refs)
    p = sp.add_parser("agent"); p.add_argument("action", choices=["status", "get", "apply"]); p.add_argument("path", nargs="?"); p.add_argument("--pid"); p.set_defaults(f=cmd_agent)
    p = sp.add_parser("render"); p.add_argument("book"); p.add_argument("-d", "--dashboard", action="append")
    p.add_argument("--out", default="/tmp/twb_render"); p.add_argument("--wait", type=int, default=12)
    p.add_argument("--max-px", type=int, default=1600); p.add_argument("--app")
    p.add_argument("--yes", action="store_true", help="confirm the user agreed to a Tableau window opening"); p.set_defaults(f=cmd_render)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
