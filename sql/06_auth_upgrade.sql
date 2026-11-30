/* 06_auth_upgrade.sql - audit table for the login system. Run once in SSMS (safe to re-run). */
USE RetailDI;
GO
IF OBJECT_ID(N'dbo.login_log', N'U') IS NULL
CREATE TABLE dbo.login_log (
    log_id  BIGINT IDENTITY(1,1) PRIMARY KEY,
    email   VARCHAR(120) NULL,
    ip      VARCHAR(60)  NULL,
    event   VARCHAR(30)  NOT NULL,      -- login_ok, login_fail, logout, password_changed, user_created, ...
    at      DATETIME2    NOT NULL DEFAULT SYSDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'idx_login_log_at')
    CREATE INDEX idx_login_log_at ON dbo.login_log(at DESC);
GO
PRINT 'login_log ready.';
