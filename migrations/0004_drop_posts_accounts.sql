-- Postflare already has this. Run once, after 0003 and once Postflare's onPublished callback updates quotes:
--   wrangler d1 execute stoic-quotes --remote --file migrations/0004_drop_posts_accounts.sql
DROP TABLE posts;
DROP TABLE accounts;
