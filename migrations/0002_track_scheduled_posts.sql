-- Tracks scheduled posts as well as published ones. Run once, after 0001:
--   wrangler d1 execute stoic-quotes --remote --file migrations/0002_track_scheduled_posts.sql
-- The table is rebuilt because post_id and posted_at used to be NOT NULL. Existing rows become 'posted'.
CREATE TABLE posts_new (
  id           INTEGER PRIMARY KEY,
  account_id   INTEGER NOT NULL REFERENCES accounts(id),
  quote_id     INTEGER NOT NULL REFERENCES quotes(id),
  status       TEXT NOT NULL CHECK (status IN ('scheduled', 'posted', 'failed')),
  scheduled_at TEXT NOT NULL,  -- UTC, YYYY-MM-DD HH:MM:SS
  posted_at    TEXT,           -- UTC, empty until published
  postflare_id TEXT UNIQUE,    -- empty while the request to Postflare is unconfirmed
  post_id      TEXT,           -- the platform's id, empty until published
  UNIQUE (account_id, post_id),
  UNIQUE (account_id, quote_id),
  CHECK (status <> 'posted' OR (posted_at IS NOT NULL AND post_id IS NOT NULL))
);
INSERT INTO posts_new (id, account_id, quote_id, status, scheduled_at, posted_at, post_id)
  SELECT id, account_id, quote_id, 'posted', posted_at, posted_at, post_id FROM posts;
DROP TABLE posts;
ALTER TABLE posts_new RENAME TO posts;
CREATE INDEX idx_posts_quote_id ON posts(quote_id);
-- One post per account and UTC day.
CREATE UNIQUE INDEX idx_posts_account_day ON posts(account_id, date(scheduled_at));
