#!/usr/bin/env python3
"""Marks the quotes that are used in Postflare. Safe to run at any time; publishes nothing.

  sync.py            record scheduled and published quotes, and free those whose post was cancelled or deleted
  sync.py --release  also free quotes whose request never reached Postflare (not while schedule.py is running)
"""
import argparse

from stoic import Client, HttpError, load_config, same_words, sql_time


def sync(client, account, release=False):
    """Returns (number of changes, the account's posts that are not cancelled)."""
    # Newest first; 1000 is Postflare's maximum, almost three years of daily posts.
    every = client.postflare("GET", f"/posts?accountId={account}&order=desc&limit=1000")
    posts = {p["id"]: p for p in every if p["status"] != "cancelled"}
    used, _ = client.d1("SELECT id, scheduled_at, posted_at, postflare_id FROM quotes "
                        "WHERE scheduled_at IS NOT NULL OR posted_at IS NOT NULL")
    known = {q["postflare_id"]: q for q in used if q["postflare_id"]}
    waiting = {q["id"]: q for q in used if not q["postflare_id"] and not q["posted_at"]}
    changes = 0

    def save(quote, post):
        when = sql_time(post["scheduledAt"]) if post["scheduledAt"] else quote.get("scheduled_at") or sql_time(post["createdAt"])
        posted = quote.get("posted_at")
        if post["status"] == "published" and not posted:
            posted = sql_time(post["publishedAt"] or post["updatedAt"])
        if (when, posted, post["id"]) == (quote.get("scheduled_at"), quote.get("posted_at"), quote.get("postflare_id")):
            return 0
        client.d1("UPDATE quotes SET scheduled_at = ?, posted_at = NULLIF(?, ''), postflare_id = ? WHERE id = ?",
                  when, posted or "", post["id"], quote["id"])
        print(f"quote {quote['id']}: " + (f"posted {posted}" if posted else f"scheduled for {when}"))
        return 1

    def free(quote, why):
        client.d1("UPDATE quotes SET scheduled_at = NULL, postflare_id = NULL WHERE id = ? AND posted_at IS NULL", quote["id"])
        print(f"quote {quote['id']}: free again, {why}")
        return 1

    for post_id, quote in known.items():
        post = posts.get(post_id)
        if not post and not quote["posted_at"]:
            try:
                post = client.postflare("GET", f"/posts/{post_id}")
            except HttpError as err:
                if err.code != 404:
                    raise
            if not post or post["status"] == "cancelled":
                changes += free(quote, "its post was cancelled or deleted")
                continue
        if post:
            changes += save(quote, post)

    # Posts no quote refers to: answers that got lost, or quotes posted some other way. Matched by their words.
    unknown = [p for p in posts.values() if p["id"] not in known]
    if unknown:
        taken = {q["id"]: q for q in used if q["id"] not in waiting}
        by_words = {}
        for q in client.d1("SELECT id, text FROM quotes ORDER BY id")[0]:
            by_words.setdefault(same_words(q["text"]), []).append(q["id"])
        for post in unknown:
            ids = by_words.get(same_words(post["content"].partition("\n\n— ")[0]), [])
            if not ids:
                continue
            if any(i in taken for i in ids):
                print(f"warning: {post['id']} repeats a quote that is already used: {post['content'][:60]!r}")
                continue
            quote = next((waiting.pop(i) for i in ids if i in waiting), {"id": ids[0]})
            changes += save(quote, post)
            taken[quote["id"]] = quote

    for quote in waiting.values():
        if release:
            changes += free(quote, "it never reached Postflare")
        else:
            print(f"warning: quote {quote['id']} is reserved but not in Postflare; run sync.py --release to free it")
    return changes, list(posts.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args()
    client = Client(load_config())
    print(f"{sync(client, client.account(), release=args.release)[0]} changes")
