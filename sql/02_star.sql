-- Warehouse for the supplier scorecard: one fact and one header, normalized product and supplier chains. The Power BI
-- queries join the header and the chains (powerbi/01-power-query.md), so the report model is a star.
-- Grain of the fact: one order line (one item of one order, sold by one supplier).
-- Grain of the header: one order that has at least one line (its status and its dates).
-- The tables keep only facts and dates; the scorecard rules (on time, in full, late) are DAX measures,
-- and the thresholds they use are in star.client_setting, written from config/client.yaml.
-- Every key is a whole number numbered in sort order. Only the products with no category need an Unknown member (key -1).

DROP SCHEMA IF EXISTS star CASCADE;
CREATE SCHEMA star;

-- The client's rule values (rules in config/client.yaml), one row. load.py passes them in as settings.
CREATE TABLE star.client_setting AS
SELECT current_setting('client.on_time_grace_days')::int          AS on_time_grace_days,
       current_setting('client.handover_grace_hours')::int        AS handover_grace_hours,
       current_setting('client.watch_list_min_lines')::int        AS watch_list_min_lines,
       current_setting('client.watch_list_times_overall')::numeric AS watch_list_times_overall;

-- Department > Category > Product: the chain of categories.csv. A product with no category goes to category Unknown, department Other
-- (Other is added here if categories.csv has no such department).
CREATE TABLE star.dim_department AS
SELECT ROW_NUMBER() OVER (ORDER BY department)::int AS department_key,
       department
FROM (SELECT department FROM raw.categories
      UNION
      SELECT 'Other' WHERE EXISTS (SELECT 1 FROM raw.products WHERE product_category_name IS NULL)) d;

CREATE TABLE star.dim_category AS
SELECT ROW_NUMBER() OVER (ORDER BY c.category)::int AS category_key,
       c.category,
       d.department_key
FROM raw.categories c
JOIN star.dim_department d USING (department)
UNION ALL
SELECT -1, 'Unknown', department_key
FROM star.dim_department
WHERE department = 'Other';

CREATE TABLE star.dim_product AS
SELECT ROW_NUMBER() OVER (ORDER BY p.product_id)::int AS product_key,
       p.product_id,
       COALESCE(c.category_key, -1)                   AS category_key
FROM raw.products p
LEFT JOIN raw.categories rc USING (product_category_name)
LEFT JOIN star.dim_category c ON c.category = rc.category;

-- State > City > Supplier: the geography of the sellers file (it holds no region, so the chain stops at the state).
CREATE TABLE star.dim_supplier_state AS
SELECT ROW_NUMBER() OVER (ORDER BY seller_state)::int AS state_key,
       seller_state                                   AS state
FROM (SELECT DISTINCT seller_state FROM raw.sellers) s;

CREATE TABLE star.dim_supplier_city AS
SELECT ROW_NUMBER() OVER (ORDER BY st.state, c.city)::int AS city_key,
       c.city,
       st.state_key
FROM (SELECT DISTINCT INITCAP(seller_city) AS city, seller_state FROM raw.sellers) c
JOIN star.dim_supplier_state st ON st.state = c.seller_state;

-- One row per supplier. Sellers may have no names, so each gets a short code.
CREATE TABLE star.dim_supplier AS
SELECT ROW_NUMBER() OVER (ORDER BY s.seller_id)::int                         AS supplier_key,
       'S' || LPAD((ROW_NUMBER() OVER (ORDER BY s.seller_id))::text, 4, '0') AS supplier,
       s.seller_id,
       c.city_key
FROM raw.sellers s
JOIN star.dim_supplier_state st ON st.state = s.seller_state
JOIN star.dim_supplier_city c   ON c.city = INITCAP(s.seller_city) AND c.state_key = st.state_key;

-- One row per order status in use.
CREATE TABLE star.dim_order_status AS
SELECT ROW_NUMBER() OVER (ORDER BY order_status)::int AS order_status_key,
       order_status                                   AS status
FROM (SELECT DISTINCT o.order_status
      FROM raw.orders o
      WHERE EXISTS (SELECT 1 FROM raw.order_items i WHERE i.order_id = o.order_id)) s;

-- One row per order that has at least one line: its status and the dates of the order, the promise and the delivery.
CREATE TABLE star.order_header AS
SELECT ROW_NUMBER() OVER (ORDER BY o.order_id)::int AS order_key,
       o.order_id,
       s.order_status_key,
       o.order_purchase_timestamp::date             AS order_date,      -- the customer ordered
       o.order_estimated_delivery_date::date        AS promised_date,   -- the date promised to the customer
       o.order_delivered_customer_date::date        AS delivered_date,  -- when the customer got it (empty if never)
       o.order_delivered_carrier_date               AS handed_over      -- when the carrier got it
FROM raw.orders o
JOIN star.dim_order_status s ON s.status = o.order_status
WHERE EXISTS (SELECT 1 FROM raw.order_items i WHERE i.order_id = o.order_id);

-- One row per order line, with the supplier's deadline; the dates of the order sit in the header.
CREATE TABLE star.fact_order_line AS
SELECT h.order_key,
       i.order_item_id        AS line_number,
       s.supplier_key,
       p.product_key,
       i.shipping_limit_date  AS handover_due   -- the supplier promised to hand it to the carrier by
FROM raw.order_items i
JOIN star.order_header h  USING (order_id)
JOIN star.dim_supplier s  USING (seller_id)
JOIN star.dim_product p   USING (product_id);

-- One row per day across the order, promised and delivery dates: the one calendar all three dates share.
CREATE TABLE star.dim_date AS
SELECT day::date                                                   AS date,
       EXTRACT(year FROM day)::int                                 AS year,
       TO_CHAR(day, 'Mon YYYY')                                    AS month,
       (EXTRACT(year FROM day) * 100 + EXTRACT(month FROM day))::int AS month_sort,
       DATE_TRUNC('week', day)::date                               AS week_start
FROM GENERATE_SERIES(
         (SELECT LEAST(MIN(order_date), MIN(promised_date), MIN(delivered_date)) FROM star.order_header),
         (SELECT GREATEST(MAX(order_date), MAX(promised_date), MAX(delivered_date)) FROM star.order_header),
         INTERVAL '1 day') AS t(day);

-- Row-level security: which buyer sees which department.
CREATE TABLE star.buyer AS
SELECT buyer_email, department FROM raw.buyers;

-- Filled by summarize.py: one short written summary per department per week.
CREATE TABLE star.weekly_summary (
    week_start date,
    department text,
    summary    text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (week_start, department)
);
