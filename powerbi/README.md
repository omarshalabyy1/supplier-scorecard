# The Power BI report

## The finished file

Open `supplier-scorecard.pbip` in Power BI Desktop. It is a TMDL semantic model
(`SupplierScorecard.SemanticModel`, with the `Buyer` security role) and a PBIR report
(`SupplierScorecard.Report`), written from the plan in this folder. It holds no data. To fill it:

1. Start Docker Desktop, then `docker compose up -d` and `python load.py` (needs the four order files in
   `data/input/`, see `data/input/README.md`), then `python summarize.py` for the weekly summaries.
2. Open `supplier-scorecard.pbip`, press **Home > Refresh**, sign in to the database with the user and
   password from `config/client.yaml` and `.env` (`DB_PASSWORD`).
3. Check the numbers against `06-checks.md`.

The four pages are the ones in `04-pages.md`, at the same positions with the same visuals. Page and visual
titles are plain-words questions (the page tabs keep their names):

| Page | Title on the page | What it shows |
|---|---|---|
| Scorecard | How many customers get their order late? | six cards (the watch-list card is the highlighted one), late rate by month and department, this week's summaries |
| Suppliers | Which suppliers make you late? | the watch list: its size, its share of deliveries and of late deliveries, every supplier with a flag, volume against late rate |
| Why late | Did the lateness start with the supplier? | late rate after an on-time and a late hand-over, by department, by month |
| Supplier detail | (hidden) opened by drill-through from Suppliers | one supplier's late rate by month and its order lines |

| To change | Edit |
|---|---|
| a rule (grace days, watch-list size) | `config/client.yaml`, then `python load.py` |
| a measure | `SupplierScorecard.SemanticModel/definition/tables/_Measures.tmdl` (same DAX as `03-measures.dax`) |
| a table or a relationship | `sql/02_star.sql`, then the table's file in `SupplierScorecard.SemanticModel/definition/tables/` and `relationships.tmdl` |
| colours and fonts | `05-theme.json` (copy in `SupplierScorecard.Report/StaticResources/RegisteredResources/`) |
| the drawn cards behind the visuals | `backgrounds/*.svg` (rendered at 2560 x 1440 into the report) |
| trend months | the date filter on the two month line charts, `report.trend_from` and `trend_to` |

The model is 9 tables and 6 relationships, drawn in `docs/star-schema.drawio.svg`: a star with the `Order Line` fact in the middle,
`Supplier` (with city and state), `Product` (with category and department), `Order Status` and a `Date` joined three times (promised
active, ordered and delivered inactive), and three tables kept without a relationship on purpose (`Buyer`, `Client Setting`, `Weekly Summary`).

Checked with the real data on 2026-12-25: `python load.py` ran in PostgreSQL 17 (`All checks passed`, 112,650 order lines), `summarize.py`
wrote the 11 weekly summaries again, and the report was refreshed in Power BI Desktop on a CSV export of the same tables: no table or
measure error, and the cards of pages 1 to 3 show the numbers of `06-checks.md`. Not checked: the database sign-in in Desktop, the click
and drill-through checks, and View as role.

## Plan from nothing

Everything needed to build the supplier scorecard in Power BI Desktop from nothing, by copy and paste,
click by click. Nothing is left to choose: every query, column, relationship, measure, visual, colour,
interaction and filter is written down, with the number to check at each step.

## What it answers

- How are deliveries doing: on time and in full, fill rate and late rate, by month and department?
- Which suppliers make deliveries late, and which belong on the watch list?
- Did a late delivery start with the supplier (a late hand-over to the carrier) or after it?
- What changed this week, in two or three sentences per department?
- And each buyer sees only their own department.

## Pages

4 pages, 39 visuals, 21 measures, 3 calculated columns, 1 security role, 9 tables, 6 relationships.

1. **Scorecard** (12 visuals): the headline cards, the late rate by month and by department, and this
   week's summaries.
2. **Suppliers** (9): the watch list, the supplier table and volume against late rate.
3. **Why late** (10): the supplier's hand-over against the customer's delivery.
4. **Supplier detail** (8): one supplier's lines, opened by drill-through from page 2.

## The files

| File | What it holds |
|---|---|
| `01-power-query.md` | the connection and the eight table queries: M code, column names, types |
| `02-model.md` | the model: grain per table, relationships, the three date roles, order and line, hierarchies, tables without a relationship, security, what changed |
| `numbers.json`, `baseline.json` | row count per table, and the headline numbers captured before the redesign (`python analysis/baseline.py`) |
| `03-measures.dax` | the three calculated columns and the 21 measures, grouped by display folder, each with its format |
| `04-pages.md` | every page and visual in build order: fields, titles, sort, colours, positions, slicers |
| `05-theme.json` | the theme shared by all the portfolio reports, written by `python theme.py` from `report.colours` |
| `06-checks.md` | the number every card, chart and table must show, including the view as one buyer |
| `07-interactions.md` | what each click filters, the drill-through, and every filter |
| `08-build-checklist.md` | the whole build as 38 numbered steps, from `docker compose up -d` to the last screenshot |
| `screenshots/` | one image per finished page |

## Start here

Follow `08-build-checklist.md` from step 1; it points into the other files at each stage.
