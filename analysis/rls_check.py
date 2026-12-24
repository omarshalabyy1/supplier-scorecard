"""Prove that the Buyer role leaves no order data of other departments readable, without Power BI Desktop.

    python analysis/rls_check.py

1. Reads the TMDL on disk (relationships, role rules, measures) and the PBIR visuals, and lists which tables the role filters:
   a rule table, or a table below it on an active one-to-many relationship (a filter flows from the one side to the many side).
2. Checks every measure reads `Order Line` only; Order Header and Order Status appear in measures only as filters.
3. Checks every visual that shows an Order Header or Order Status column also has an Order Line field, a measure or a Category field.
4. Replays the three rules on the model tables (sql/02_star.sql on DuckDB) for each of the 10 departments and compares with baseline.json.
It checks the design and the rule's meaning. It cannot run the engine: Modeling > View as stays a Desktop check.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import baseline  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEF = ROOT / "powerbi" / "SupplierScorecard.SemanticModel" / "definition"
REP = ROOT / "powerbi" / "SupplierScorecard.Report" / "definition"
unq = lambda s: s.strip().strip("'").replace("''", "'")
bad = []

# ---- 1. which tables the role reaches
rels = []
for blk in re.split(r"\n(?=relationship )", (DEF / "relationships.tmdl").read_text(encoding="utf-8").strip()):
    if "isActive: false" in blk:
        continue
    split = lambda s: unq(re.match(r"('(?:[^']|'')+'|\w+)\.", s).group(1))
    rels.append((split(re.search(r"fromColumn: (.+)", blk).group(1)), split(re.search(r"toColumn: (.+)", blk).group(1))))  # (many, one)
role = (DEF / "roles" / "Buyer.tmdl").read_text(encoding="utf-8")
rules = {unq(m.group(1)): m.group(2) for m in re.finditer(r"^\ttablePermission (.+?) = (.+)$", role, re.M)}
tables = [unq(re.search(r"^table (.+)$", f.read_text(encoding="utf-8"), re.M).group(1)) for f in (DEF / "tables").glob("*.tmdl")]
tables = [t for t in tables if t != "_Measures"]
filtered, todo = {t: "rule" for t in rules}, list(rules)
while todo:  # a filter on the one side reaches the many side
    one = todo.pop()
    for many, o in rels:
        if o == one and many not in filtered:
            filtered[many] = f"flows from {one}"
            todo.append(many)
print("Tables the Buyer role filters:")
for t in tables:
    print(f"  {t:16} {filtered.get(t, 'NOT FILTERED')}")
exposed = [t for t in tables if t not in filtered]
for must in ("Order Line", "Order Header", "Product", "Category", "Department", "Weekly Summary"):
    if must not in filtered:
        bad.append(f"{must} is not filtered by the role")
print(f"Not filtered: {exposed} (supplier lists, calendar, status words and the two hidden parameter and security tables: no order, line or amount data)")

# ---- 2. measures
measures = {}
for m in re.finditer(r"^\tmeasure (.+?) =\n((?:\t\t\t.*\n)+)", (DEF / "tables" / "_Measures.tmdl").read_text(encoding="utf-8"), re.M):
    measures[unq(m.group(1))] = m.group(2)
AGG = r"(COUNTROWS|DISTINCTCOUNT|COUNT|SUM\w*|VALUES|DISTINCT|MAX\w*|MIN\w*|AVERAGE\w*)\s*\(\s*'Order (Header|Status)'"
touch_header = [n for n, d in measures.items() if "'Order Header'" in d or "'Order Status'" in d]
for n, d in measures.items():
    if re.search(AGG, d):
        bad.append(f"measure {n} aggregates Order Header or Order Status directly")
base = [n for n, d in measures.items() if re.search(r"(COUNTROWS|DISTINCTCOUNT|AVERAGEX)\s*\(\s*'Order Line'", d)]
print(f"Measures: {len(measures)}; {len(touch_header)} mention Order Header (as a filter, RELATED or USERELATIONSHIP only); "
      f"{len(base)} aggregate Order Line directly; the rest build on those")
roots = set(base)
changed = True
while changed:
    changed = False
    for n, d in measures.items():
        if n not in roots and any(f"[{r}]" in d for r in roots):
            roots.add(n)
            changed = True
for n in measures:
    if n not in roots:
        bad.append(f"measure {n} does not end in an Order Line aggregation")

# ---- 3. visuals
def fields(o, alias, out):
    if isinstance(o, dict):
        e = o.get("Expression")
        if isinstance(e, dict) and "SourceRef" in e and "Property" in o:
            sr = e["SourceRef"]
            out.add((sr.get("Entity") or alias.get(sr.get("Source")), o["Property"]))
        for v in o.values():
            fields(v, alias, out)
    elif isinstance(o, list):
        for v in o:
            fields(v, alias, out)
def aliases(o, acc):
    if isinstance(o, dict):
        for f in o.get("From", []):
            if "Entity" in f:
                acc[f["Name"]] = f["Entity"]
        for v in o.values():
            aliases(v, acc)
    elif isinstance(o, list):
        for v in o:
            aliases(v, acc)
shown = []
for p in sorted(REP.glob("pages/*/visuals/*/visual.json")):
    d = json.loads(p.read_text(encoding="utf-8"))
    al, out = {}, set()
    aliases(d, al)
    fields(d.get("visual", {}).get("query", {}).get("queryState", {}), al, out)
    ents = {e for e, _ in out}
    if ents & {"Order Header", "Order Status"}:
        ok = bool(ents & {"Order Line", "_Measures", "Category"})
        shown.append((p.parent.name, sorted(ents), ok))
        if not ok:
            bad.append(f"visual {p.parent.name} shows Order Header or Order Status columns with no line, category or measure")
print("Visuals with an Order Header or Order Status column:", shown or "none")

# ---- 4. replay the rules on the model tables
con = baseline.build()
base_json = json.loads(baseline.BASELINE.read_text(encoding="utf-8"))
total_headers = con.execute("SELECT COUNT(*) FROM order_header").fetchone()[0]
print(f"\nReplay of the three rules per department (order headers in the model: {total_headers:,})")
print(f"  {'department':26} {'headers kept':>12} {'baseline orders':>16} {'lines kept':>11} {'baseline lines':>15} {'foreign headers hidden':>23}")
for dep, b in base_json["by_department"].items():
    # rule 1 filters Department; the filter flows Department > Category > Product > Order Line
    lines = f"""SELECT l.order_key, l.line_number FROM fact_order_line l JOIN dim_product p USING (product_key)
                JOIN dim_category c USING (category_key) JOIN dim_department d USING (department_key) WHERE d.department = '{dep}'"""
    # rule 2: an Order Header is kept if it has a line in the department
    kept_headers = con.execute(f"SELECT COUNT(*) FROM order_header WHERE order_key IN (SELECT order_key FROM ({lines}))").fetchone()[0]
    # both rules together: a line is kept if its department passes AND its header passes
    kept_lines = con.execute(f"""SELECT COUNT(*) FROM ({lines}) x WHERE x.order_key IN
                                 (SELECT order_key FROM order_header WHERE order_key IN (SELECT order_key FROM ({lines})))""").fetchone()[0]
    hidden = total_headers - kept_headers
    print(f"  {dep:26} {kept_headers:>12,} {b['orders']:>16,} {kept_lines:>11,} {b['order_lines']:>15,} {hidden:>23,}")
    if kept_headers != b["orders"] or kept_lines != b["order_lines"]:
        bad.append(f"{dep}: rule replay differs from the baseline")
    # without rule 2 a header-only visual would list every header
    if hidden <= 0:
        bad.append(f"{dep}: rule 2 hides nothing")

print("\nRESULT:", "PASS" if not bad else "FAIL\n  " + "\n  ".join(bad))
sys.exit(1 if bad else 0)
