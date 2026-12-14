-- Add Windows device login metadata and explicit remote assistance consent.
-- Safe to run repeatedly; existing tickets and all existing columns are preserved.
ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS device_username VARCHAR(120);

ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS device_domain VARCHAR(120);

ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS remote_access_consent BOOLEAN NOT NULL DEFAULT FALSE;
