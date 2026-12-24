# 01 · Power Query

Every query reads one table of the `star` schema in the local PostgreSQL. Nothing is cleaned in Power
Query: `load.py` cleans and checks the data, so each query only picks its table, gives its columns their
report names (Title Case, the warehouse's snake_case names in `sql/02_star.sql`) and sets the column types.

The finished `SupplierScorecard.SemanticModel` already holds these queries as the table partitions; this file is the same M code
for rebuilding by hand. **Before you start:** `docker compose up -d`, `python load.py`, Ollama running, `python summarize.py`.
The database is at `warehouse.host`:`warehouse.port`, database `warehouse.database`, user `warehouse.user` (all in
`config/client.yaml`), password `DB_PASSWORD` (in `.env`). The M code uses the demo's values (port 5435, `scorecard`).

## 1. Warehouse: the connection (staging, not loaded)

**Home → Get data → Blank query**, rename it `Warehouse`, **Advanced Editor**, paste, **Done**:

```m
let
    Source = PostgreSQL.Database("127.0.0.1:5435", "scorecard")
in
    Source
```

Choose **Database** credentials (demo: `scorecard` and `scorecard`). Right-click `Warehouse` → untick **Enable load**.
Every other query starts from `Warehouse`, so the server address lives in one place.

## 2. The 13 loaded queries

For each: **Home → New source → Blank query**, rename it to the heading, **Advanced Editor**, paste, **Done**.
Applied steps: `Source` (pick the table), `Renamed`, `Typed`, and for `Weekly Summary` also `Kept` (drops `created_at`).

### Order Line

Fact. One row per order line: one item of one order from one supplier, with the supplier's hand-over deadline. The status and the dates of the order are in Order Header. 112,650 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "fact_order_line"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"order_key", "Order Key"}, {"line_number", "Line Number"}, {"supplier_key", "Supplier Key"}, {"product_key", "Product Key"}, {"handover_due", "Hand-over Due"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Order Key", Int64.Type},
        {"Line Number", Int64.Type},
        {"Supplier Key", Int64.Type},
        {"Product Key", Int64.Type},
        {"Hand-over Due", type datetime}
    })
in
    Typed
```

### Order Header

Header. One row per order that has at least one line: its status and the dates of the order, the promise to the customer and the delivery. The scorecard judges every line of an order by these dates. 98,666 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "order_header"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"order_key", "Order Key"}, {"order_id", "Order ID"}, {"order_status_key", "Order Status Key"}, {"order_date", "Order Date"}, {"promised_date", "Promised Date"}, {"delivered_date", "Delivered Date"}, {"handed_over", "Handed Over"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Order Key", Int64.Type},
        {"Order ID", type text},
        {"Order Status Key", Int64.Type},
        {"Order Date", type date},
        {"Promised Date", type date},
        {"Delivered Date", type date},
        {"Handed Over", type datetime}
    })
in
    Typed
```

### Order Status

Dimension. One row per order status in use (delivered, shipped, canceled ...). 7 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "dim_order_status"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"order_status_key", "Order Status Key"}, {"status", "Status"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Order Status Key", Int64.Type},
        {"Status", type text}
    })
in
    Typed
```

### Date

Dimension, the one calendar. One row per day from the first order to the last promised or delivered day, no gaps. Order Header joins it three times: promised date (active), order date and delivery date (inactive, used by USERELATIONSHIP measures). 782 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "dim_date"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"date", "Date"}, {"year", "Year"}, {"month", "Month"}, {"month_sort", "Month Sort"}, {"week_start", "Week Start"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Date", type date},
        {"Year", Int64.Type},
        {"Month", type text},
        {"Month Sort", Int64.Type},
        {"Week Start", type date}
    })
in
    Typed
```

### Supplier

Dimension. One row per supplier (a marketplace seller). Sellers have no names, so each has a short code. 3,095 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "dim_supplier"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"supplier_key", "Supplier Key"}, {"supplier", "Supplier"}, {"seller_id", "Seller ID"}, {"city_key", "City Key"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Supplier Key", Int64.Type},
        {"Supplier", type text},
        {"Seller ID", type text},
        {"City Key", Int64.Type}
    })
in
    Typed
```

### Supplier City

Dimension. One row per city and state of the suppliers. The same city name in two states is two rows. 636 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "dim_supplier_city"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"city_key", "City Key"}, {"city", "City"}, {"state_key", "State Key"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"City Key", Int64.Type},
        {"City", type text},
        {"State Key", Int64.Type}
    })
in
    Typed
```

### Supplier State

Dimension. One row per Brazilian state of the suppliers. The sellers file has no region, so the chain stops here. 23 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "dim_supplier_state"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"state_key", "State Key"}, {"state", "State"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"State Key", Int64.Type},
        {"State", type text}
    })
in
    Typed
```

### Product

Dimension. One row per product; its category and department are in Category and Department. 32,951 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "dim_product"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"product_key", "Product Key"}, {"product_id", "Product ID"}, {"category_key", "Category Key"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Product Key", Int64.Type},
        {"Product ID", type text},
        {"Category Key", Int64.Type}
    })
in
    Typed
```

### Category

Dimension. One row per product category, plus Unknown for the products with no category. 74 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "dim_category"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"category_key", "Category Key"}, {"category", "Category"}, {"department_key", "Department Key"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Category Key", Int64.Type},
        {"Category", type text},
        {"Department Key", Int64.Type}
    })
in
    Typed
```

### Department

Dimension. One row per department that buys a group of categories. Row-level security filters this table. 10 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "dim_department"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"department_key", "Department Key"}, {"department", "Department"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Department Key", Int64.Type},
        {"Department", type text}
    })
in
    Typed
```

### Buyer

Security table, no relationship on purpose. One row per buyer: the sign-in and the department they own. Only the Buyer role reads it. 10 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "buyer"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"buyer_email", "Buyer Email"}, {"department", "Department"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Buyer Email", type text},
        {"Department", type text}
    })
in
    Typed
```

### Client Setting

Parameter table, no relationship on purpose. One row with the client's rule values from config/client.yaml. The DAX reads them, so no measure holds a client's number. 1 rows.

```m
let
    Source = Warehouse{[Schema = "star", Item = "client_setting"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"on_time_grace_days", "On Time Grace Days"}, {"handover_grace_hours", "Handover Grace Hours"}, {"watch_list_min_lines", "Watch List Min Lines"}, {"watch_list_times_overall", "Watch List Times Overall"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"On Time Grace Days", Int64.Type},
        {"Handover Grace Hours", Int64.Type},
        {"Watch List Min Lines", Int64.Type},
        {"Watch List Times Overall", type number}
    })
in
    Typed
```

### Weekly Summary

Summary table, no relationship on purpose. One short written summary per department per week, written by summarize.py. Only its own security rule filters it.

```m
let
    Source = Warehouse{[Schema = "star", Item = "weekly_summary"]}[Data],
    Renamed = Table.RenameColumns(Source, {{"week_start", "Week Start"}, {"department", "Department"}, {"summary", "Summary"}}),
    Typed = Table.TransformColumnTypes(Renamed, {
        {"Week Start", type date},
        {"Department", type text},
        {"Summary", type text}
    }),
    Kept = Table.SelectColumns(Typed, {"Week Start", "Department", "Summary"})
in
    Kept
```

`_Measures` is a one-column placeholder table (`#table(type table [Measures = text], {})`), hidden; it only holds the measures.
