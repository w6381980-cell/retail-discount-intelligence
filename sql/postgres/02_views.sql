/* sql/postgres/02_views.sql - the 4 reporting views (PostgreSQL). Safe to re-run. */

CREATE OR REPLACE VIEW vw_segment_summary AS
SELECT  segment,
        COUNT(*)                                        AS customers,
        ROUND(AVG(aov)::numeric, 2)                     AS avg_aov,
        ROUND(AVG(frequency::float)::numeric, 2)        AS avg_orders,
        ROUND(AVG(discount_share)::numeric, 4)          AS avg_dds,
        ROUND(AVG(clv_margin_adj)::numeric, 2)          AS avg_margin_clv,
        SUM(monetary)                                   AS revenue
FROM customer_features
GROUP BY segment;

CREATE OR REPLACE VIEW vw_platform_repeat AS
WITH cp AS (
    SELECT customer_id, platform_id, COUNT(*) AS n_orders, SUM(order_value) AS revenue
    FROM orders
    GROUP BY customer_id, platform_id
)
SELECT  p.platform_name,
        COUNT(*)                                AS customers,
        SUM(cp.n_orders)                        AS orders,
        SUM(cp.revenue)                         AS revenue,
        ROUND((SUM(CASE WHEN cp.n_orders >= 2 THEN 1 ELSE 0 END) * 100.0 / COUNT(*))::numeric, 2) AS repeat_rate_pct
FROM cp
JOIN platforms p ON p.platform_id = cp.platform_id
GROUP BY p.platform_name;

CREATE OR REPLACE VIEW vw_monthly_revenue AS
SELECT  date_trunc('month', order_date)::date AS month_start,
        COUNT(*)                AS orders,
        SUM(order_value)        AS revenue,
        SUM(discount_amount)    AS discount_total
FROM orders
GROUP BY date_trunc('month', order_date)::date;

CREATE OR REPLACE VIEW vw_at_risk AS
SELECT  customer_id, segment, churn_prob, clv_estimate, clv_margin_adj, aov, frequency,
        recency_days, discount_share, dds_type
FROM customer_features
WHERE segment = 'At-Risk'
ORDER BY churn_prob * clv_estimate DESC
LIMIT 500;
