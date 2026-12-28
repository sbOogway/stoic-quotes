-- Tracks use on the quote itself, instead of in posts and accounts. Run once, after 0002:
--   wrangler d1 execute stoic-quotes --remote --file migrations/0003_track_on_quotes.sql
ALTER TABLE quotes ADD COLUMN scheduled_at TEXT;  -- UTC, YYYY-MM-DD HH:MM:SS; set = used, never picked again
ALTER TABLE quotes ADD COLUMN posted_at TEXT;     -- UTC, set by Postflare's onPublished callback
ALTER TABLE quotes ADD COLUMN postflare_id TEXT;  -- how the callback finds the quote
UPDATE quotes SET scheduled_at = p.scheduled_at, posted_at = p.posted_at, postflare_id = p.postflare_id
  FROM posts AS p WHERE p.quote_id = quotes.id;
CREATE UNIQUE INDEX idx_quotes_postflare_id ON quotes(postflare_id);
