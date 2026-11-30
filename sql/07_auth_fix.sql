/* 07_auth_fix.sql - the audit column was too short for events like 'user_created:someone@example.com'.
   Run once in SSMS (safe to re-run). */
USE RetailDI;
GO
IF OBJECT_ID(N'dbo.login_log', N'U') IS NOT NULL
    ALTER TABLE dbo.login_log ALTER COLUMN event VARCHAR(160) NOT NULL;
GO
PRINT 'login_log.event widened.';
