-- Run once against the remote D1 database:
--   wrangler d1 execute stoic-quotes --remote --file ../migrations/0001_add_question.sql
-- (from worker/). SQLite has no ADD COLUMN IF NOT EXISTS, so re-running this fails harmlessly.
ALTER TABLE quotes ADD COLUMN question TEXT;
