-- No retention period has been chosen. NULL means "not chosen": nothing is deleted.
ALTER TABLE settings
    ALTER COLUMN retention_days DROP DEFAULT,
    ALTER COLUMN retention_days DROP NOT NULL;
UPDATE settings SET retention_days = NULL;
