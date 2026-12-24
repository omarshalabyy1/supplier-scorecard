-- Each row is one rule and the number of rows that break it. load.py stops if any number is above 0.
-- (A product category missing from categories.csv is already stopped by the foreign key in 01_raw.sql.)

SELECT 'every order line reached the fact table' AS rule,
       (SELECT COUNT(*) FROM raw.order_items) - (SELECT COUNT(*) FROM star.fact_order_line) AS bad_rows
UNION ALL
SELECT 'every order in the header has at least one line',
       COUNT(*)
FROM star.order_header h
WHERE NOT EXISTS (SELECT 1 FROM star.fact_order_line f WHERE f.order_key = h.order_key)
UNION ALL
SELECT 'every department has a buyer',
       COUNT(*)
FROM star.dim_department d
LEFT JOIN star.buyer b USING (department)
WHERE b.buyer_email IS NULL
UNION ALL
SELECT 'every order, promised and delivery date is in dim_date',
       COUNT(*)
FROM star.order_header h
WHERE NOT EXISTS (SELECT 1 FROM star.dim_date d WHERE d.date = h.order_date)
   OR NOT EXISTS (SELECT 1 FROM star.dim_date d WHERE d.date = h.promised_date)
   OR (h.delivered_date IS NOT NULL AND NOT EXISTS (SELECT 1 FROM star.dim_date d WHERE d.date = h.delivered_date))
UNION ALL
SELECT 'no delivery before the purchase',
       COUNT(*)
FROM star.order_header
WHERE delivered_date < order_date;
