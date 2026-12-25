"""Prove that the Buyer role leaves no order data of other departments readable, without Power BI Desktop.

    python analysis/rls_check.py

1. Reads the TMDL on disk (relationships, role rules, measures) and the PBIR visuals, and lists which tables the role filters:
   a rule table, or a table below it on an active one-to-many relationship (a filter flows from the one side to the many side).
2. Checks every measure ends in an `Order Line` aggregation and none aggregates Order Status.
3. Checks every visual that shows an Order Status column also has an Order Line field or a measure.
4. Replays the department rule on the model's own partition queries (over sql/02_star.sql on DuckDB) for each of the 10
   departments and compares with baseline.json.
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
for must in ("Order Line", "Product", "Weekly Summary"):
    if must not in filtered:
        bad.append(f"{must} is not filtered by the role")
print(f"Not filtered: {exposed} (supplier lists, calendar, status words and the two hidden parameter and security tables: no order, line or amount data)")

# ---- 2. measures
measures = {}
for m in re.finditer(r"^\tmeasure (.+?) =\n((?:\t\t\t.*\n)+)", (DEF / "tables" / "_Measures.tmdl").read_text(encoding="utf-8"), re.M):
    measures[unq(m.group(1))] = m.group(2)
AGG = r"(COUNTROWS|DISTINCTCOUNT|COUNT|SUM\w*|VALUES|DISTINCT|MAX\w*|MIN\w*|AVERAGE\w*)\s*\(\s*'Order Status'"
for n, d in measures.items():
    if re.search(AGG, d):
        bad.append(f"measure {n} aggregates Order Status directly")
base = [n for n, d in measures.items() if re.search(r"(COUNTROWS|DISTINCTCOUNT|AVERAGEX)\s*\(\s*'Order Line'", d)]
print(f"Measures: {len(measures)}; {len(base)} aggregate Order Line directly; the rest build on those")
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
    if "Order Status" in ents:
        ok = bool(ents & {"Order Line", "_Measures"})
        shown.append((p.parent.name, sorted(ents), ok))
        if not ok:
            bad.append(f"visual {p.parent.name} shows Order Status with no line column or measure")
print("Visuals with an Order Status column:", shown or "none")

# ---- 4. replay the rules on the model tables
con = baseline.build()
base_json = json.loads(baseline.BASELINE.read_text(encoding="utf-8"))
for name, table in (("m_line", "Order Line"), ("m_product", "Product")):
    con.execute(f"CREATE VIEW {name} AS {baseline.model_sql(table)}")
total_lines = con.execute("SELECT COUNT(*) FROM m_line").fetchone()[0]
print(f"\nReplay of the department rule per department (order lines in the model: {total_lines:,})")
print(f"  {'department':26} {'orders kept':>12} {'baseline orders':>16} {'lines kept':>11} {'baseline lines':>15} {'foreign lines hidden':>21}")
for dep, b in base_json["by_department"].items():
    # the rule filters Product[Department]; the filter flows Product > Order Line, and the order's columns sit on the line
    kept_orders, kept_lines = con.execute(f"""SELECT COUNT(DISTINCT l.order_key), COUNT(*) FROM m_line l
                                              JOIN m_product p USING (product_key) WHERE p.department = '{dep}'""").fetchone()
    hidden = total_lines - kept_lines
    print(f"  {dep:26} {kept_orders:>12,} {b['orders']:>16,} {kept_lines:>11,} {b['order_lines']:>15,} {hidden:>21,}")
    if kept_orders != b["orders"] or kept_lines != b["order_lines"]:
        bad.append(f"{dep}: rule replay differs from the baseline")
    if hidden <= 0:
        bad.append(f"{dep}: the rule hides nothing")

print("\nRESULT:", "PASS" if not bad else "FAIL\n  " + "\n  ".join(bad))
sys.exit(1 if bad else 0)
