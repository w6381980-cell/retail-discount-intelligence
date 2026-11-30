/* =====================================================================
   01_schema.sql  -  MS SQL Server (T-SQL)
   Retail Discount Intelligence
   Run in SSMS. Creates the database and all tables (safe to re-run).
   ===================================================================== */

IF DB_ID(N'RetailDI') IS NULL
    CREATE DATABASE RetailDI;
GO
USE RetailDI;
GO

/* ---------- dimension tables ---------- */
IF OBJECT_ID(N'dbo.platforms', N'U') IS NULL
CREATE TABLE dbo.platforms (
    platform_id        INT           NOT NULL PRIMARY KEY,
    platform_name      VARCHAR(50)   NOT NULL UNIQUE,   -- Flipkart, Amazon, Myntra, Meesho, JioMart
    approx_launch_date DATE          NULL
);
GO

IF OBJECT_ID(N'dbo.customers', N'U') IS NULL
CREATE TABLE dbo.customers (
    customer_id  INT          NOT NULL PRIMARY KEY,
    city         VARCHAR(80)  NULL,
    signup_date  DATE         NULL
);
GO

IF OBJECT_ID(N'dbo.sale_calendar', N'U') IS NULL
CREATE TABLE dbo.sale_calendar (
    sale_id     INT IDENTITY(1,1) PRIMARY KEY,
    start_date  DATE         NOT NULL,
    end_date    DATE         NOT NULL,
    sale_name   VARCHAR(80)  NOT NULL
);
GO

/* ---------- fact table ---------- */
IF OBJECT_ID(N'dbo.orders', N'U') IS NULL
CREATE TABLE dbo.orders (
    order_id         BIGINT         NOT NULL PRIMARY KEY,
    customer_id      INT            NOT NULL REFERENCES dbo.customers(customer_id),
    platform_id      INT            NOT NULL REFERENCES dbo.platforms(platform_id),
    order_date       DATE           NOT NULL,
    category         VARCHAR(60)    NULL,
    order_value      DECIMAL(12,2)  NOT NULL,           -- amount actually paid (after discount)
    discount_amount  DECIMAL(12,2)  NOT NULL DEFAULT 0  -- discount given on this order
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'idx_orders_customer')
    CREATE INDEX idx_orders_customer ON dbo.orders(customer_id);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'idx_orders_date')
    CREATE INDEX idx_orders_date ON dbo.orders(order_date);
GO

/* ---------- hot/cold storage: old orders are rolled up into this table ---------- */
IF OBJECT_ID(N'dbo.daily_customer_summary', N'U') IS NULL
CREATE TABLE dbo.daily_customer_summary (
    customer_id      INT            NOT NULL REFERENCES dbo.customers(customer_id),
    summary_date     DATE           NOT NULL,
    platform_id      INT            NOT NULL REFERENCES dbo.platforms(platform_id),
    orders           INT            NOT NULL,
    revenue          DECIMAL(14,2)  NOT NULL,
    discount_total   DECIMAL(14,2)  NOT NULL,
    discount_orders  INT            NOT NULL,
    sale_day_orders  INT            NOT NULL,
    CONSTRAINT pk_daily_customer_summary PRIMARY KEY (customer_id, summary_date, platform_id)
);
GO

/* ---------- model outputs (filled by Python) ---------- */
IF OBJECT_ID(N'dbo.customer_features', N'U') IS NULL
CREATE TABLE dbo.customer_features (
    customer_id       INT            NOT NULL PRIMARY KEY REFERENCES dbo.customers(customer_id),
    recency_days      INT            NULL,
    frequency         INT            NULL,
    monetary          DECIMAL(14,2)  NULL,
    aov               DECIMAL(12,2)  NULL,
    discount_share    DECIMAL(5,4)   NULL,   -- Discount Dependency Score (DDS)
    dds_type          VARCHAR(30)    NULL,   -- sale_only / mixed / full_price_loyal
    clv_estimate      DECIMAL(14,2)  NULL,
    clv_margin_adj    DECIMAL(14,2)  NULL,   -- CLV after discount cost
    churn_prob        DECIMAL(5,4)   NULL,
    segment           VARCHAR(30)    NULL,
    updated_at        DATETIME2      NOT NULL DEFAULT SYSDATETIME()
);
GO

/* ---------- login ---------- */
IF OBJECT_ID(N'dbo.app_users', N'U') IS NULL
CREATE TABLE dbo.app_users (
    user_id        INT IDENTITY(1,1) PRIMARY KEY,
    email          VARCHAR(120)   NOT NULL UNIQUE,
    password_hash  NVARCHAR(255)  NOT NULL,            -- bcrypt hash, never plain text
    role           VARCHAR(20)    NOT NULL DEFAULT 'viewer',   -- admin / viewer
    created_at     DATETIME2      NOT NULL DEFAULT SYSDATETIME(),
    last_login     DATETIME2      NULL
);
GO

PRINT 'RetailDI schema ready.';-- tables: platforms, customers, orders, orders_hot, daily_customer_summary, customer_features, app_users, sale_calendar
