-- Encrypted Windows credentials and one-time remote launch tickets.
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS remote_password_encrypted TEXT;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS remote_launch_token_hash VARCHAR(64);
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS remote_launch_token_expires_at TIMESTAMPTZ;
