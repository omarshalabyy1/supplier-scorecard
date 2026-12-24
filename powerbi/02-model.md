# 02 · The model

One order-line fact, one order header, a shared calendar played three times, and two normalized chains
(product and supplier). Written as TMDL in `SupplierScorecard.SemanticModel/definition/`; Model view opens laid out as the diagram
below (`diagramLayout.json`: the fact and header in the middle, dimensions around them).

![Semantic model: the Order Line fact and the Order Header, the Supplier and Product chains, the Date table joined three times, 14 tables and 11 relationships](../docs/star-schema.drawio.svg)

Row counts are in [`numbers.json`](numbers.json) (`python analysis/baseline.py --counts`: `sql/02_star.sql` run on the input files
in DuckDB). Table view in Desktop must show the same numbers (`06-checks.md`). **Not opened in Power BI Desktop yet.**

## Process and grain (M1)

The business process is one: a supplier sells an item in an order and the customer receives the order, on time or late. The scorecard
judges each order line against two promises (the supplier's hand-over deadline, the customer's promised date).

| Table | Kind | Business process and grain (one row per) | Rows |
|---|---|---|---|
| `Order Line` | Fact, transaction | One **order line**: one item of one order from one supplier. Counts add up across every dimension. | 112,650 |
| `Order Header` | Header (M3) | One **order that has at least one line**: its status and the dates of the order, the promise and the delivery. | 98,666 |
| `Order Status` | Dimension | One **order status** in use (delivered, shipped, canceled ...). | 7 |
| `Date` | Dimension, role-playing | One **calendar day**, 4 Sep 2016 to 25 Oct 2018, no gaps. Order, promised and delivery dates all join it. | 782 |
| `Supplier` | Dimension | One **supplier** (a marketplace seller), with a short code. | 3,095 |
| `Supplier City` | Dimension (chain) | One **city and state** of the suppliers. | 636 |
| `Supplier State` | Dimension (chain) | One **state** of the suppliers. | 23 |
| `Product` | Dimension | One **product**. | 32,951 |
| `Category` | Dimension (chain) | One **product category**, plus Unknown. | 74 |
| `Department` | Dimension (chain) | One **buying department**. Row-level security filters it. | 10 |
| `Buyer` | Security table | One **buyer**: sign-in and department. | 10 |
| `Client Setting` | Parameter table | The client's rule values, **one row**. | 1 |
| `Weekly Summary` | Summary table | One **department and week**: the text `summarize.py` writes. | 11 in the last run |
| `_Measures` | Measures | Holds the 21 measures only (one hidden placeholder column). | 0 |

## Relationships (M9, M12)

All one to many, single direction, from the one side to the many side. No bridge, no bidirectional filter, no ambiguous path.

| From (many) | To (one) | Cardinality | Direction | Active |
|---|---|---|---|---|
| `Order Line`[Order Key] | `Order Header`[Order Key] | many to one | single | yes |
| `Order Line`[Supplier Key] | `Supplier`[Supplier Key] | many to one | single | yes |
| `Order Line`[Product Key] | `Product`[Product Key] | many to one | single | yes |
| `Supplier`[City Key] | `Supplier City`[City Key] | many to one | single | yes |
| `Supplier City`[State Key] | `Supplier State`[State Key] | many to one | single | yes |
| `Product`[Category Key] | `Category`[Category Key] | many to one | single | yes |
| `Category`[Department Key] | `Department`[Department Key] | many to one | single | yes |
| `Order Header`[Order Status Key] | `Order Status`[Order Status Key] | many to one | single | yes |
| `Order Header`[Promised Date] | `Date`[Date] | many to one | single | **yes** |
| `Order Header`[Order Date] | `Date`[Date] | many to one | single | no |
| `Order Header`[Delivered Date] | `Date`[Date] | many to one | single | no |

Longest chain from the fact: `Order Line` > `Product` > `Category` > `Department` (3 hops); `Date` reaches the fact through the header
(2 hops). The trade-off: three more hops than the old model for the product and supplier attributes, bought with a department and a
state that are stored once. No refresh or query timing was measured, so no speed claim is made.

## Role-playing date (M5)

The scorecard question (who is late) needs three days of one order. `Date` is one table, joined by `Order Header`:

| Role | Column | Active | Used by |
|---|---|---|---|
| Promised | `Order Header`[Promised Date] | yes | every card, chart and slicer: a month means deliveries promised that month, as before |
| Ordered | `Order Header`[Order Date] | no | measure `Lines Ordered` (`USERELATIONSHIP`) |
| Delivered | `Order Header`[Delivered Date] | no | measure `Lines Received` (`USERELATIONSHIP`) |

`Lines Ordered` and `Lines Received` (display folder `Date roles`) are the two tooltip fields of the line chart on the Supplier detail page:
hover a promised month and see how many of this supplier's lines were ordered and received in that calendar month. The checks in
`baseline.json` prove the roles join (lines ordered, promised and delivered in 2018).

## Header and line (M3)

What I checked: the orders file has one row per order with the status and four dates; the order-items file has one row per line with the
supplier, the product and the hand-over deadline. 98,666 orders have 112,650 lines, so orders and lines really differ (1.3% of orders
have several suppliers). All the dates the rules compare, except the hand-over deadline, belong to the order, not to the line, so they
sit once in `Order Header` instead of being repeated on every line. The `Delivery` rule is a calculated column of the header and
`Handover` one of the line (it reads the header's carrier date through the relationship).

- **775 orders have no line** (603 unavailable, 164 canceled, 5 created, 2 invoiced, 1 shipped). With no line they have no supplier or
  product to score, so the header holds only the 98,666 orders with a line. They were never in the old model either (`Orders` was
  `DISTINCTCOUNT` of the fact).
- `Orders` stays a distinct count of `Order Line`[Order Key], not a row count of the header: a filter on a supplier reaches the fact, not
  the header above it.

## Hierarchies (M4)

- **Product > Category > Department** from `categories.csv` (73 categories, 10 departments, each category in one department). 610 products
  have no category: they point at the member `Unknown` (key -1), which sits in department `Other`, exactly where the old model put them.
- **Supplier > City > State** from the sellers file (3,095 suppliers, 636 city-state pairs, 23 states). 611 distinct city names make 636 city-state pairs, so a city name that occurs
  in more than one state is its own row per state.
- **No region.** The brief asked for city > state > region, but the sellers file has no region and no state-to-region list exists in this
  repo's inputs. The chain stops at the state: a region table would be invented data.

## Second-fact check (M2) and bridge (M6)

- **No second fact.** The inputs hold one process: lines sold and delivered. The Olist files for payments and reviews are other
  processes (payments belong to the cash repo) and this report's questions do not read them, so a fact for them would be a table with no
  measure (M10). `Weekly Summary` is text, not a measure of a process. `Order Header` is a header, not a fact: it carries no amount.
- **No bridge.** A line has one supplier and one product, so there is no many-to-many.

## Small tables (M7) and keys (M8)

`Order Status` is the one small repeating attribute; it is a table with a surrogate key and is shown in the supplier detail table (it
tells a buyer whether a not-delivered line was canceled or is still on its way). Every key is a whole number numbered in sort order by
`sql/02_star.sql`; the source's own text ids stay as columns (`Order ID` shown as the order number; `Product ID` and `Seller ID` hidden).
`Unknown` (key -1) exists only in `Category`, where 610 products need it. No attribute text is empty.

**One exception to "no null foreign keys":** `Order Header`[Delivered Date] is blank for the 2,190 orders that never arrived. The header
behaves like an accumulating snapshot: a milestone date stays empty until it is reached, and "not delivered" is a real state the rules
read. An Unknown date would put a fake day in the calendar and in every date slicer, and `Lines Received` would count it. Power BI maps
a blank key to the blank member, and `Lines Received` is built on `Delivered Lines`, so the blank never counts as a delivery.

## Tables that have no relationship (M10)

Each is read by a measure, a visual or a security rule, which is why it stays:

| Table | Why it stays without a relationship |
|---|---|
| `Client Setting` | A parameter table: the measures and the two rules read its four thresholds with `MAX()`. One row, nothing to join. Hidden. |
| `Buyer` | The `Buyer` role reads it inside its own filter (`USERPRINCIPALNAME()`). Hidden. |
| `Weekly Summary` | A summary table: the text visual on page 1 shows it; the role filters it by department with its own rule, so the "All departments" row is hidden from buyers. |

## Security

Role `Buyer` has three rules, all by the buyer's department (`Buyer` table, `USERPRINCIPALNAME()`):

| Table | Rule | Reaches |
|---|---|---|
| `Department` | `Department[Department]` is one of the buyer's | `Category`, `Product` and `Order Line` (the filter flows down) |
| `Order Header` | the header has at least one line in the buyer's department: `[Order Key] IN CALCULATETABLE ( VALUES ( 'Order Line'[Order Key] ), TREATAS ( <the buyer's departments>, Department[Department] ) )` | the header itself, and its lines (intersected with the department rule, so no line of another department is added) |
| `Weekly Summary` | `Weekly Summary[Department]` is one of the buyer's | the summary text (no relationship) |

**Why the header needs its own rule.** A filter flows from the one side to the many side. `Department` filters `Order Line`, but
`Order Header` sits one side *above* the line, so without a rule a visual built only of header columns (an order-id slicer, say) would
list every department's orders. With the rule a buyer sees only the orders that have a line in their department. An order whose lines
sit in two departments is visible to both buyers (the order is theirs), but each buyer's measures still count only their own lines.

**What the rule does to the numbers:** nothing. `analysis/rls_check.py` (no Desktop, no Docker) reads the TMDL and the PBIR on disk and
replays the three rules on the model tables for each of the 10 departments: the orders and lines kept equal `baseline.json` in every
department (Electronics: 15,383 orders and 17,271 lines kept, 83,283 other orders hidden), all 21 measures end in an `Order Line`
aggregation (`Order Header` appears in them only as a filter, `RELATED` or `USERELATIONSHIP`), and the one visual with header or status
columns (the order table on Supplier detail) also holds line, category and measure fields, so its rows come from the filtered lines.

**What stays readable by every buyer, on purpose or as before:** `Supplier`, `Supplier City`, `Supplier State` (a supplier list shows
all 3,095 codes, as in the old model; any number next to it is the buyer's own), `Date`, `Order Status` (seven status words, no order
attached), and the hidden tables `Client Setting` and `Buyer` (thresholds; the example buyer addresses). Hidden tables are not security:
give report viewers no Build permission on the model.

**Not run in the engine:** the `Order Header` rule is syntax-checked (DaxFormatter) and replayed in SQL, but whether it performs well on
98,666 headers, and that View as returns the numbers above, is a Desktop check (`06-checks.md`).

## Where the tables come from

Power BI reads one table of the `star` schema per model table (`sql/02_star.sql`, rebuilt by `load.py` in one transaction, checked by
`sql/03_checks.sql`): `fact_order_line`, `order_header`, `dim_order_status`, `dim_date`, `dim_supplier`, `dim_supplier_city`,
`dim_supplier_state`, `dim_product`, `dim_category`, `dim_department`, `buyer`, `client_setting`, `weekly_summary`. The M code is in
`01-power-query.md`. **Not run on PostgreSQL yet** (Docker was kept off): the same SQL ran on DuckDB with the checks and the headline
numbers (`python analysis/baseline.py`).

## Settings, sort, formats, hidden columns

- **Auto date/time off** (File > Options > Current file > Data load): `Date` is the one calendar. `Date` has `dataCategory: Time` and
  the `Date` column as its key.
- **Sort by column:** `Date`[Month] by `Month Sort`.
- **Hidden:** every key and foreign key, the three date-role columns and `Handed Over` / `Hand-over Due` (used by the rules), `Days Late`
  (used by `Avg Days Late`), `Seller ID`, `Product ID`, `Month Sort`; the tables `Buyer` and `Client Setting`. The detail table on the hidden page
  still reads the hidden date columns.
- **Descriptions:** every table, column and measure has one (Model view tooltips).
- **Display folders:** `Scorecard` (Order Lines, Orders, Delivered Lines, On-Time Lines, Late Lines, OTIF %, Fill Rate %, Late Rate %,
  Avg Days Late), `Suppliers` (Share of Late Deliveries %, Watch List Threshold %, On Watch List, Watch List Suppliers, Watch List Share
  of Delivered %, Watch List Share of Late %), `Hand-over` (Handed Over Lines, Late Hand-over Lines, Late Hand-over Rate %, Late After
  Late Hand-over %), `Date roles` (Lines Ordered, Lines Received).

## What changed from the old model (8 tables, 3 relationships)

| Old | New | Why |
|---|---|---|
| `fact_order_line` with the order's dates, status and the rules | `Order Line` + `Order Header` | M3: the order's dates are stored once per order; `Delivery` moved to the header |
| `dim_date`, one relationship (promised date) | `Date`, three roles | M5; the range now starts at the first order date |
| `dim_product` with category and department | `Product` > `Category` > `Department` | M4 |
| `dim_supplier` with city and state | `Supplier` > `Supplier City` > `Supplier State` | M4 |
| `order_status` text on the fact | `Order Status` | M7; shown in the detail table |
| `buyer`, `client_setting`, `weekly_summary` | `Buyer`, `Client Setting`, `Weekly Summary`, kept, documented | M10 |
| 3 relationships | 11 (9 active, 2 inactive) | |
| role `Buyer` with 2 rules (`dim_product`, `weekly_summary`) | 3 rules (`Department`, `Order Header`, `Weekly Summary`) | the header sits above the line, so the department filter does not reach it |
| 2 of 35 objects described | every table, column and measure | M11 |
| `REMOVEFILTERS ( dim_supplier )` in two measures | the same on `Supplier`, `Supplier City` and `Supplier State` | the supplier now spans three tables; the denominator must still be all suppliers |
