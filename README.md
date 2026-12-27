# stoic-quotes

About 5,000 quotes from the ancient Stoics in a SQLite database, and scripts that schedule one a day on Threads
through [Postflare](https://github.com/sbOogway/postflare).

| File | |
|---|---|
| `quotes.db` | The database |
| `quotes.d1.sql` | The same data as SQL |
| `quotes.json` | The original collection it started from |
| `scripts/` | Schedules the posts in Postflare |
| `migrations/` | One-off schema changes |
| `questions/` | Batches of strategist questions (`UPDATE`s keyed by quote id) |

## Database

- `quotes`: `text`, `author_id`, `source` (citation, when known), `origin` (which collection it came from), `language`,
  `question` (strategist question appended to the post; added by `migrations/0001_add_question.sql`)
- `authors`: `name`
- `accounts`: `platform`, `username`
- `posts`: which quote is `scheduled`, `posted` or `failed` on which account, when, and its Postflare and platform ids
  (since `migrations/0002_track_scheduled_posts.sql`). A quote is used once per account, with one post per UTC day

```bash
sqlite3 quotes.db "SELECT text, name, source FROM quotes JOIN authors ON authors.id = author_id
  WHERE language = 'en' ORDER BY random() LIMIT 1"
```

Languages were detected automatically and quotes were not checked against the original works, so expect some
misattributions and paraphrases.

## Scripts

They need Python 3.9+ and work on the D1 database. Copy `env.example` to `~/.config/stoic-quotes/env`, fill it in and
`chmod 600` it.

```bash
scripts/schedule.py --dry-run    # show what would be scheduled
scripts/schedule.py --count 30   # schedule unused quotes that have a question, one per free day at 15:00 Rome time
scripts/sync.py                  # mark posts as posted or failed, and record posts scheduled some other way
python3 -m unittest discover tests
```

`schedule.py` syncs first and reserves each quote in D1 before calling Postflare. If an answer gets lost, the quote stays
reserved: `sync.py` finds out whether it was scheduled, and `sync.py --release` frees it if it was not. Failed posts keep
their quote and day reserved; delete the row from `posts` to use them again.

`scripts/postflare.py` is a Postflare client for Muse's own environment and does not run elsewhere.

New question batches and migrations are applied by hand, once, in order:

```bash
wrangler d1 execute stoic-quotes --remote --file questions/batch-002.sql
```

## Sources

Quotes come from `quotes.json`, [awesome-stoicism](https://github.com/DavidWells/awesome-stoicism) and
[this gist](https://gist.github.com/miharekar/d57b58b017c457cd18062a1c36d82e02). Translations belong to their
respective translators and publishers.
