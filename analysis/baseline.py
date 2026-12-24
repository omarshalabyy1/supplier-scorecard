"""Headline numbers of the supplier scorecard, computed from the input CSVs, so a redesign cannot change a figure.

The numbers were captured once, before the model was redesigned (`--capture`), and saved in powerbi/baseline.json. After the
redesign, the default run rebuilds the model tables from sql/02_star.sql, joins them back to one flat list by key, recomputes the
same numbers and fails if one differs.

    python analysis/baseline.py --capture   # rules replayed straight from data/input/*.csv  -> powerbi/baseline.json
    python analysis/baseline.py             # the model tables of sql/02_star.sql (DuckDB), joined by key, vs baseline.json
    python analysis/baseline.py --counts    # row count of every model table -> powerbi/numbers.json

No PostgreSQL and no Docker: sql/02_star.sql runs on DuckDB after a few mechanical edits (see adapt()). `pip install duckdb pandas pyyaml`.
The rules (on time, late, hand-over, watch list) are the ones of powerbi/03-measures.dax and analysis/analysis.ipynb, written in pandas.
They check the data and the model's keys; the DAX itself is checked in Power BI Desktop.
"""
import json
import re
import sys
from pathlib import Path

import duckdb
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "powerbi" / "baseline.json"
NUMBERS = ROOT / "powerbi" / "numbers.json"
CFG = yaml.safe_load((ROOT / "config" / "client.yaml").read_text(encoding="utf-8"))
RULES = CFG["rules"]
IN = ROOT / "data" / "input"
FILES = CFG["inputs"]
WEEK = pd.Timestamp(CFG["summary"]["week"])
TREND = (CFG["report"]["trend_from"][:7], CFG["report"]["trend_to"][:7])
MODEL_TABLES = ["fact_order_line", "order_header", "dim_order_status", "dim_date", "dim_supplier", "dim_supplier_city",
                "dim_supplier_state", "dim_product", "dim_category", "dim_department", "buyer", "client_setting"]  # weekly_summary is filled by summarize.py


def read(key, **kw):
    return pd.read_csv(IN / FILES[key], encoding="utf-8-sig", **kw)


def flat_from_csv():
    """One row per order line, straight from the input files (the rules of analysis/analysis.ipynb)."""
    orders = read("orders", parse_dates=["order_purchase_timestamp", "order_delivered_carrier_date",
                                         "order_delivered_customer_date", "order_estimated_delivery_date"])
    items = read("order_items", parse_dates=["shipping_limit_date"])
    products, categories = read("products"), read("categories")
    sellers = read("sellers").sort_values("seller_id").reset_index(drop=True)
    sellers["supplier"] = "S" + (sellers.index + 1).astype(str).str.zfill(4)
    lines = (items.merge(orders, on="order_id").merge(sellers[["seller_id", "supplier", "seller_state"]], on="seller_id")
                  .merge(products[["product_id", "product_category_name"]], on="product_id")
                  .merge(categories, on="product_category_name", how="left"))
    lines["department"] = lines["department"].fillna("Other")
    return pd.DataFrame({
        "order_id": lines["order_id"], "line": lines["order_item_id"], "supplier": lines["supplier"],
        "state": lines["seller_state"], "department": lines["department"], "order_status": lines["order_status"],
        "purchase_date": lines["order_purchase_timestamp"].dt.normalize(),
        "due_date": lines["order_estimated_delivery_date"].dt.normalize(),
        "delivered_date": lines["order_delivered_customer_date"].dt.normalize(),
        "handed_over": lines["order_delivered_carrier_date"], "handover_due": lines["shipping_limit_date"]})


def score(g):
    """The scorecard measures for one group of order lines."""
    delivered = g["delivered_date"].notna()
    on_time = delivered & (g["delivered_date"] <= g["due_date"] + pd.Timedelta(days=RULES["on_time_grace_days"]))
    late = delivered & ~on_time
    handed = g["handed_over"].notna()
    late_handover = handed & (g["handed_over"] > g["handover_due"] + pd.Timedelta(hours=RULES["handover_grace_hours"]))
    days_late = (g["delivered_date"] - g["due_date"]).dt.days[late]
    rate = lambda a, b: round(100 * a / b, 2) if b else None
    return {
        "orders": int(g["order_id"].nunique()), "order_lines": len(g), "delivered_lines": int(delivered.sum()),
        "on_time_lines": int(on_time.sum()), "late_lines": int(late.sum()),
        "otif_pct": rate(on_time.sum(), len(g)), "fill_rate_pct": rate(delivered.sum(), len(g)),
        "late_rate_pct": rate(late.sum(), delivered.sum()),
        "avg_days_late": round(float(days_late.mean()), 2) if len(days_late) else None,
        "handed_lines": int(handed.sum()), "late_handover_lines": int(late_handover.sum()),
        "late_handover_rate_pct": rate(late_handover.sum(), handed.sum()),
        "late_after_late_handover_pct": rate((late & late_handover).sum(), late.sum()),
    }


def watch_list(g):
    """Suppliers with enough delivered lines and a late rate of at least `times` the rate of all suppliers in g."""
    delivered = g["delivered_date"].notna()
    late = delivered & (g["delivered_date"] > g["due_date"] + pd.Timedelta(days=RULES["on_time_grace_days"]))
    s = pd.DataFrame({"supplier": g["supplier"], "delivered": delivered, "late": late}).groupby("supplier").sum()
    threshold = RULES["watch_list_times_overall"] * late.sum() / delivered.sum()
    watched = s[(s["delivered"] >= RULES["watch_list_min_lines"]) & (s["delivered"] > 0) & (s["late"] / s["delivered"] >= threshold)]
    return {"threshold_pct": round(100 * threshold, 2), "suppliers": len(watched),
            "share_of_delivered_pct": round(100 * watched["delivered"].sum() / delivered.sum(), 2),
            "share_of_late_pct": round(100 * watched["late"].sum() / late.sum(), 2),
            "late_rate_pct": round(100 * watched["late"].sum() / watched["delivered"].sum(), 2)}


def headline(flat):
    f = flat.copy()
    f["due_month"] = f["due_date"].dt.to_period("M")
    overall = score(f)
    total_late = overall["late_lines"]

    by_department = {}
    for dep, g in f.groupby("department"):
        by_department[dep] = {**score(g), "watch_list_suppliers": watch_list(g)["suppliers"]}

    by_state = {}
    for st, g in f.groupby("state"):
        s = score(g)
        by_state[st] = {"order_lines": s["order_lines"], "delivered_lines": s["delivered_lines"], "late_lines": s["late_lines"],
                        "late_rate_pct": s["late_rate_pct"], "share_of_late_pct": round(100 * s["late_lines"] / total_late, 2)}

    by_month = {}
    for m, g in f.groupby("due_month"):
        if TREND[0] <= str(m) <= TREND[1]:
            s = score(g)
            by_month[str(m)] = {"late_rate_pct": s["late_rate_pct"], "late_handover_rate_pct": s["late_handover_rate_pct"]}

    suppliers = {}
    for sup, g in f.groupby("supplier"):
        s = score(g)
        suppliers[sup] = {"state": g["state"].iloc[0], "delivered_lines": s["delivered_lines"], "late_lines": s["late_lines"],
                          "late_rate_pct": s["late_rate_pct"], "otif_pct": s["otif_pct"],
                          "late_handover_rate_pct": s["late_handover_rate_pct"],
                          "share_of_late_pct": round(100 * s["late_lines"] / total_late, 2)}
    top = sorted(suppliers.items(), key=lambda kv: (-kv[1]["late_lines"], kv[0]))[:10]

    delivered = f["delivered_date"].notna() & f["handed_over"].notna()
    late = f["delivered_date"] > f["due_date"] + pd.Timedelta(days=RULES["on_time_grace_days"])
    late_handover = f["handed_over"] > f["handover_due"] + pd.Timedelta(hours=RULES["handover_grace_hours"])
    after = f[delivered].groupby(late_handover[delivered])
    week = f[f["due_date"].dt.to_period("W-SUN").dt.start_time == WEEK]

    return {
        "overall": overall,
        "suppliers_with_a_delivered_line": sum(1 for s in suppliers.values() if s["delivered_lines"] > 0),
        "watch_list": watch_list(f),
        "late_rate_after_late_handover_pct": round(100 * late[delivered][late_handover[delivered]].mean(), 2),
        "late_rate_after_on_time_handover_pct": round(100 * late[delivered][~late_handover[delivered]].mean(), 2),
        "by_department": by_department,
        "by_state": by_state,
        "by_promised_month": by_month,
        "top_10_suppliers_by_late_lines": dict(top),
        "supplier_S0082": suppliers["S0082"],
        "supplier_S0082_lines": {"all": int((f["supplier"] == "S0082").sum()),
                                 "late": int(score(f[f["supplier"] == "S0082"])["late_lines"])},
        "summary_week": {"week_start": str(WEEK.date()), **{k: score(week)[k] for k in ("order_lines", "late_rate_pct", "otif_pct")}},
        "date_roles": {"lines_by_order_month_first_3": dict(list(f.groupby(f["purchase_date"].dt.to_period("M").astype(str)).size().items())[:3]),
                       "lines_ordered_in_2018": int((f["purchase_date"].dt.year == 2018).sum()),
                       "lines_delivered_in_2018": int((f["delivered_date"].dt.year == 2018).sum()),
                       "lines_promised_in_2018": int((f["due_date"].dt.year == 2018).sum())},
    }


# ---- the redesigned model: sql/02_star.sql on DuckDB ------------------------------------------------------------

def adapt(sql):
    """Postgres SQL of this repo -> DuckDB: settings as literals, no drops, INITCAP and TO_CHAR by their DuckDB equivalents."""
    sql = re.sub(r"current_setting\('client\.(\w+)'\)(::\w+)?", lambda m: str(RULES[m.group(1)]), sql)
    sql = re.sub(r"^DROP .*?;\s*$", "", sql, flags=re.M)
    sql = re.sub(r"^CREATE SCHEMA \w+;\s*$", "", sql, flags=re.M)
    sql = sql.replace("INITCAP(", "initcap_(")
    sql = re.sub(r"TO_CHAR\((\w+), 'Mon YYYY'\)", r"strftime(\1, '%b %Y')", sql)
    return sql.replace("star.", "").replace("raw.", "raw_")


def build():
    con = duckdb.connect()
    con.execute("""CREATE MACRO initcap_(s) AS array_to_string(list_transform(string_split(s, ' '),
                   x -> upper(x[1]) || lower(x[2:])), ' ')""")
    for table, key in [("orders", "orders"), ("order_items", "order_items"), ("products", "products"),
                       ("sellers", "sellers"), ("categories", "categories"), ("buyers", "buyers")]:
        con.execute(f"CREATE TABLE raw_{table} AS SELECT * FROM read_csv('{(IN / FILES[key]).as_posix()}', header = true, "
                    f"all_varchar = true)")
    con.execute("""ALTER TABLE raw_orders ALTER order_purchase_timestamp SET DATA TYPE timestamp;
                   ALTER TABLE raw_orders ALTER order_delivered_carrier_date SET DATA TYPE timestamp;
                   ALTER TABLE raw_orders ALTER order_delivered_customer_date SET DATA TYPE timestamp;
                   ALTER TABLE raw_orders ALTER order_estimated_delivery_date SET DATA TYPE timestamp;
                   ALTER TABLE raw_order_items ALTER shipping_limit_date SET DATA TYPE timestamp;
                   ALTER TABLE raw_order_items ALTER order_item_id SET DATA TYPE int""")
    con.execute(adapt((ROOT / "sql" / "02_star.sql").read_text(encoding="utf-8")))
    return con


def flat_from_model(con):
    """The model's tables joined back by key, the way the report's relationships join them."""
    return con.execute("""
        SELECT h.order_id, l.line_number AS line, s.supplier, st.state, d.department, os.status AS order_status,
               h.order_date AS purchase_date, h.promised_date AS due_date, h.delivered_date, h.handed_over, l.handover_due
        FROM fact_order_line l
        JOIN order_header h USING (order_key)
        JOIN dim_order_status os USING (order_status_key)
        JOIN dim_supplier s USING (supplier_key)
        JOIN dim_supplier_city c USING (city_key)
        JOIN dim_supplier_state st USING (state_key)
        JOIN dim_product p USING (product_key)
        JOIN dim_category cat USING (category_key)
        JOIN dim_department d USING (department_key)""").df().astype({
            "purchase_date": "datetime64[ns]", "due_date": "datetime64[ns]", "delivered_date": "datetime64[ns]"})


def diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            yield from diff(a.get(k, "<missing>"), b.get(k, "<missing>"), f"{path}/{k}")
    elif a != b:
        yield f"{path}: baseline {a} vs model {b}"


POWER_BI_NAME = {"fact_order_line": "Order Line", "order_header": "Order Header", "dim_order_status": "Order Status", "dim_date": "Date",
                 "dim_supplier": "Supplier", "dim_supplier_city": "Supplier City", "dim_supplier_state": "Supplier State",
                 "dim_product": "Product", "dim_category": "Category", "dim_department": "Department", "buyer": "Buyer",
                 "client_setting": "Client Setting"}


def counts(con):
    """Rows of every model table by its Power BI name. Weekly Summary is filled by summarize.py (needs Ollama), so it has no count here."""
    return {POWER_BI_NAME[t]: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in MODEL_TABLES}


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "--capture":
        BASELINE.write_text(json.dumps(headline(flat_from_csv()), indent=2, default=int), encoding="utf-8")
        print(f"captured -> {BASELINE.relative_to(ROOT)}")
    else:
        con = build()
        if mode == "--counts":
            NUMBERS.write_text(json.dumps(counts(con), indent=2), encoding="utf-8")
            print(json.dumps(counts(con), indent=2))
        else:
            old = json.loads(BASELINE.read_text(encoding="utf-8"))
            new = json.loads(json.dumps(headline(flat_from_model(con)), default=int))
            bad = list(diff(old, new))
            print("\n".join(bad) if bad else f"baseline = model: {len(old['by_department'])} departments, "
                  f"{len(old['by_state'])} states, {len(old['top_10_suppliers_by_late_lines'])} top suppliers, all numbers identical")
            sys.exit(1 if bad else 0)
