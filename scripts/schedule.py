#!/usr/bin/env python3
"""Schedules unused quotes that have a question in Postflare, one per free day at 15:00 Europe/Rome.

  schedule.py --dry-run          show what would be scheduled; schedules nothing
  schedule.py --count 10         schedule 10 quotes (default: 30)
  schedule.py --from 2027-02-01  first day to fill (default: the next free day)

Runs sync.py's sync first, so quotes already in Postflare are never picked, whoever scheduled them. A sentence that is
in the database twice is used once. Posts are flagged "needs review" in Postflare.
"""
import argparse
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from stoic import Client, HttpError, load_config, same_words, sql_time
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


def pick(client, count):
    """Random unused quotes that fit a post, none with the same words as a used one."""
    used, _ = client.d1("SELECT text FROM quotes WHERE scheduled_at IS NOT NULL OR posted_at IS NOT NULL")
    seen = {same_words(q["text"]) for q in used}
    rows, _ = client.d1("""SELECT q.id, q.text, trim(q.text) || char(10) || char(10) || '— ' || a.name
                             || char(10) || char(10) || trim(q.question) AS content
                           FROM quotes q JOIN authors a ON a.id = q.author_id
                           WHERE q.language = 'en' AND trim(q.question) <> '' AND q.scheduled_at IS NULL AND q.posted_at IS NULL""")
    random.shuffle(rows)
    picked = []
    for quote in rows:
        words = same_words(quote["text"])
        if len(quote["text"]) >= MIN_LEN and len(quote["content"]) <= MAX_LEN and words not in seen and len(picked) < count:
            seen.add(words)
            picked.append(quote)
    return picked


def schedule(client, count, first, dry_run):
    account = client.account()
    _, posts = sync(client, account)
    quotes = pick(client, count)
    if not quotes:
        sys.exit("error: no unused quotes with a question left; add a new batch from questions/")
    if len(quotes) < count:
        print(f"note: only {len(quotes)} unused quotes with a question left")
    reserved, _ = client.d1("SELECT date(scheduled_at) AS day FROM quotes WHERE scheduled_at IS NOT NULL")
    taken = {r["day"] for r in reserved} | {sql_time(p["scheduledAt"])[:10] for p in posts if p["scheduledAt"]}
    slots = free_slots(first, taken, len(quotes), datetime.now(timezone.utc))

    for quote, slot in zip(quotes, slots):
        if dry_run:
            print(f"--- {slot:%Y-%m-%d %H:%M} UTC, quote {quote['id']}\n{quote['content']}\n")
            continue
        # Reserved before Postflare is called, so an interrupted run can't lead to a double post.
        _, reserved = client.d1("UPDATE quotes SET scheduled_at = ? WHERE id = ? AND scheduled_at IS NULL",
                                f"{slot:%Y-%m-%d %H:%M:%S}", quote["id"])
        if not reserved:
            sys.exit(f"error: quote {quote['id']} was just taken by another run")
        try:
            created = client.postflare("POST", "/posts", {
                "scheduledAt": f"{slot:%Y-%m-%dT%H:%M:%SZ}", "needsReview": True,
                "posts": [{"accountId": account, "content": quote["content"], "media": [], "settings": {}, "thread": []}]})
        except OSError as err:
            sys.exit(f"error: no clear answer for quote {quote['id']} ({err}); run sync.py to find out if it was scheduled")
        except HttpError as err:
            if 400 <= err.code < 500:  # refused, so nothing was created
                client.d1("UPDATE quotes SET scheduled_at = NULL WHERE id = ? AND postflare_id IS NULL", quote["id"])
                sys.exit(f"error: Postflare refused quote {quote['id']}: {err}")
            sys.exit(f"error: no clear answer for quote {quote['id']} ({err}); run sync.py to find out if it was scheduled")
        client.d1("UPDATE quotes SET postflare_id = ? WHERE id = ?", created[0]["id"], quote["id"])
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
