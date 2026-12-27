#!/usr/bin/env python3
"""Schedules unused quotes that have a question in Postflare, one per free day at 15:00 Europe/Rome.

  schedule.py --dry-run          show what would be scheduled; schedules nothing
  schedule.py --count 10         schedule 10 quotes (default: 30)
  schedule.py --from 2027-02-01  first day to fill (default: the next free day)

Runs sync.py's sync first, so quotes already in Postflare are never picked, whoever scheduled them.
"""
import argparse
import sys
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from stoic import Client, HttpError, load_config
from sync import sync

MIN_LEN, MAX_LEN = 20, 480  # skips stray fragments; Threads allows 500
SLOT, ZONE = time(15), ZoneInfo("Europe/Rome")


def free_slots(first, taken, count, now):
    """The next `count` slots, in UTC, from `first` on that are in the future and on days without a post."""
    slots, day = [], first
    while len(slots) < count:
        slot = datetime.combine(day, SLOT, ZONE).astimezone(timezone.utc)
        if slot > now and str(slot.date()) not in taken:
            slots.append(slot)
        day += timedelta(days=1)
    return slots


def schedule(client, count, first, dry_run):
    account, account_row = client.account()
    sync(client, account, account_row)
    quotes, _ = client.d1(f"""
        SELECT * FROM (
          SELECT q.id, trim(q.text) || char(10) || char(10) || '— ' || a.name
                   || char(10) || char(10) || trim(q.question) AS content
          FROM quotes q JOIN authors a ON a.id = q.author_id
          WHERE q.language = 'en' AND length(q.text) >= {MIN_LEN} AND trim(q.question) <> ''
            AND NOT EXISTS (SELECT 1 FROM posts p WHERE p.quote_id = q.id AND p.account_id = ?))
        WHERE length(content) <= {MAX_LEN} ORDER BY random() LIMIT {count}""", account_row)
    if not quotes:
        sys.exit("error: no unused quotes with a question left; add a new batch from questions/")
    if len(quotes) < count:
        print(f"note: only {len(quotes)} unused quotes with a question left")
    days, _ = client.d1("SELECT date(scheduled_at) AS day FROM posts WHERE account_id = ?", account_row)
    slots = free_slots(first, {d["day"] for d in days}, len(quotes), datetime.now(timezone.utc))

    for quote, slot in zip(quotes, slots):
        if dry_run:
            print(f"--- {slot:%Y-%m-%d %H:%M} UTC, quote {quote['id']}\n{quote['content']}\n")
            continue
        # Reserved before Postflare is called, so an interrupted run can't lead to a double post.
        client.d1("INSERT INTO posts (account_id, quote_id, status, scheduled_at) VALUES (?, ?, 'scheduled', ?)",
                  account_row, quote["id"], f"{slot:%Y-%m-%d %H:%M:%S}")
        try:
            created = client.postflare("POST", "/posts", {
                "scheduledAt": f"{slot:%Y-%m-%dT%H:%M:%SZ}",
                "posts": [{"accountId": account, "content": quote["content"], "media": [], "settings": {}, "thread": []}]})
        except HttpError as err:
            if 400 <= err.code < 500:  # refused, so nothing was created
                client.d1("DELETE FROM posts WHERE account_id = ? AND quote_id = ? AND postflare_id IS NULL",
                          account_row, quote["id"])
                sys.exit(f"error: Postflare refused quote {quote['id']}: {err}")
            sys.exit(f"error: no clear answer for quote {quote['id']} ({err}); run sync.py to find out if it was scheduled")
        except OSError as err:
            sys.exit(f"error: no clear answer for quote {quote['id']} ({err}); run sync.py to find out if it was scheduled")
        client.d1("UPDATE posts SET postflare_id = ? WHERE account_id = ? AND quote_id = ?",
                  created[0]["id"], account_row, quote["id"])
        print(f"{slot:%Y-%m-%d %H:%M} UTC: quote {quote['id']} ({created[0]['id']})")


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=positive, default=30)
    parser.add_argument("--from", dest="first", type=date.fromisoformat, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    schedule(Client(load_config()), args.count, args.first or datetime.now(ZONE).date(), args.dry_run)
