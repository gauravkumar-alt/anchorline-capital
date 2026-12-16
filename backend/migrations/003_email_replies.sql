-- Owner BCC on emails to squad_1, and replies inside the original Gmail thread (16 Dec 2026)
ALTER TABLE email_reports ADD COLUMN IF NOT EXISTS bcc JSONB;
ALTER TABLE email_reports ADD COLUMN IF NOT EXISTS bcc_confirmed BOOLEAN;
ALTER TABLE email_reports ADD COLUMN IF NOT EXISTS thread_gmail_id VARCHAR(128);
