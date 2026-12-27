# stoic-quotes

About 5,000 quotes from the ancient Stoics in a SQLite database, and a Cloudflare Worker that posts one a day to Threads
through [Postflare](https://github.com/sbOogway/postflare).

| File | |
|---|---|
| `quotes.db` | The database |
| `quotes.d1.sql` | The same data as SQL, ready to import into Cloudflare D1 |
| `quotes.json` | The original collection it started from |
| `worker/` | The Worker |

## Database

- `quotes`: `text`, `author_id`, `source` (citation, when known), `origin` (which collection it came from), `language`
- `authors`: `name`
- `accounts`: `platform`, `username`
- `posts`: which quote went out on which account, with the platform's post id

```bash
sqlite3 quotes.db "SELECT text, name, source FROM quotes JOIN authors ON authors.id = author_id
  WHERE language = 'en' ORDER BY random() LIMIT 1"
```

Languages were detected automatically and quotes were not checked against the original works, so expect some
misattributions and paraphrases.

## Worker

Runs once a day (`crons` in `worker/wrangler.jsonc`, in UTC), picks an unused English quote that fits in a Threads post,
publishes it and records it in `posts`.

```bash
cd worker
wrangler d1 create stoic-quotes        # put the id, your domain and your Postflare URL in wrangler.jsonc
wrangler d1 execute stoic-quotes --remote --file ../quotes.d1.sql
wrangler deploy
wrangler secret put POSTFLARE_API_KEY
wrangler secret put TRIGGER_TOKEN      # any long random string, e.g. from: openssl rand -hex 32
```

Post on demand (at most one post per UTC day), or add `?dry=1` to only see a quote:

```bash
curl -X POST -H "Authorization: Bearer $TRIGGER_TOKEN" https://<your-domain>/post
```

## Sources

Quotes come from `quotes.json`, [awesome-stoicism](https://github.com/DavidWells/awesome-stoicism) and
[this gist](https://gist.github.com/miharekar/d57b58b017c457cd18062a1c36d82e02). Translations belong to their
respective translators and publishers.
