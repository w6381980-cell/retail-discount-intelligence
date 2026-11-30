/* =====================================================================
   04_views.sql - views used by the website's SQL report and Power BI.
   Run in SSMS after features.py, churn_model.py and segment.py have filled customer_features.
   ===================================================================== */
USE RetailDI;
GO

CREATE OR ALTER VIEW dbo.vw_segment_summary AS
SELECT  segment,
        COUNT(*)                               AS customers,
        CAST(AVG(aov) AS DECIMAL(12,2))        AS avg_aov,
        CAST(AVG(CAST(frequency AS FLOAT)) AS DECIMAL(8,2)) AS avg_orders,
        CAST(AVG(discount_share) AS DECIMAL(6,4)) AS avg_dds,
        CAST(AVG(clv_margin_adj) AS DECIMAL(14,2)) AS avg_margin_clv,
        SUM(monetary)                          AS revenue
FROM dbo.customer_features
GROUP BY segment;
GO

CREATE OR ALTER VIEW dbo.vw_platform_repeat AS
WITH cp AS (
    SELECT customer_id, platform_id, COUNT(*) AS n_orders, SUM(order_value) AS revenue
    FROM dbo.orders
    GROUP BY customer_id, platform_id
)
SELECT  p.platform_name,
        COUNT(*)                                AS customers,
        SUM(cp.n_orders)                        AS orders,
        SUM(cp.revenue)                         AS revenue,
        CAST(SUM(CASE WHEN cp.n_orders >= 2 THEN 1 ELSE 0 END) * 100.0 / COUNT(*) AS DECIMAL(5,2)) AS repeat_rate_pct
FROM cp
JOIN dbo.platforms p ON p.platform_id = cp.platform_id
GROUP BY p.platform_name;
GO

CREATE OR ALTER VIEW dbo.vw_monthly_revenue AS
SELECT  DATEFROMPARTS(YEAR(order_date), MONTH(order_date), 1) AS month_start,
        COUNT(*)                AS orders,
        SUM(order_value)        AS revenue,
        SUM(discount_amount)    AS discount_total
FROM dbo.orders
GROUP BY DATEFROMPARTS(YEAR(order_date), MONTH(order_date), 1);
GO

CREATE OR ALTER VIEW dbo.vw_at_risk AS
SELECT TOP 500
        customer_id, segment, churn_prob, clv_estimate, clv_margin_adj, aov, frequency,
        recency_days, discount_share, dds_type
FROM dbo.customer_features
WHERE segment = 'At-Risk'
ORDER BY churn_prob * clv_estimate DESC;
GO

PRINT 'Views ready.';
-- views used by dashboard and report downloads
