#!/usr/bin/env python3
"""Brings the posts table in D1 up to date with Postflare. Safe to run at any time; publishes nothing.

  sync.py            mark scheduled posts as posted or failed, and add quote posts D1 does not know about
  sync.py --release  also free quotes whose request never reached Postflare (not while schedule.py is running)
"""
import argparse

from stoic import Client, HttpError, load_config, sql_time

STATUS = {"scheduled": "scheduled", "publishing": "scheduled", "needs_check": "scheduled", "draft": "scheduled",
          "published": "posted", "failed": "failed", "cancelled": "failed"}


def split_content(content):
    """(quote, author) of a post made by these scripts or the old Worker, else None."""
    text, sep, rest = content.partition("\n\n— ")
    return (text, rest.split("\n")[0].strip()) if sep else None


def quote_id(client, post):
    parts = split_content(post["content"])
    if not parts:
        return None
    rows, _ = client.d1("SELECT q.id FROM quotes q JOIN authors a ON a.id = q.author_id "
                        "WHERE trim(q.text) = ? AND a.name = ?", *parts)
    return rows[0]["id"] if rows else None


def update(client, row, post):
    """Copies the state of a Postflare post to its row. Returns whether anything changed."""
    status, changed = STATUS[post["status"]], False
    if post["status"] == "needs_check":
        print(f"warning: Postflare can't tell whether {post['id']} went live, resolve it there")
    elif post["status"] == "draft":
        print(f"warning: {post['id']} is now a draft in Postflare; its quote and day stay reserved")
    if row["postflare_id"] != post["id"]:
        client.d1("UPDATE posts SET postflare_id = ? WHERE id = ?", post["id"], row["id"])
        changed = True
    if status == "posted" and row["status"] != "posted":
        client.d1("UPDATE posts SET status = 'posted', post_id = ?, posted_at = ? WHERE id = ?",
                  post["externalId"] or post["id"], sql_time(post["publishedAt"] or post["updatedAt"]), row["id"])
        changed = True
    elif status != row["status"] and row["status"] != "posted":
        client.d1("UPDATE posts SET status = ? WHERE id = ?", status, row["id"])
        changed = True
    if post["scheduledAt"] and row["status"] != "posted" and sql_time(post["scheduledAt"]) != row["scheduled_at"]:
        _, moved = client.d1("UPDATE OR IGNORE posts SET scheduled_at = ? WHERE id = ?", sql_time(post["scheduledAt"]), row["id"])
        if not moved:
            print(f"warning: {post['id']} was moved to {sql_time(post['scheduledAt'])[:10]}, which already has a post")
        changed = changed or bool(moved)
    if changed:
        print(f"quote {row['quote_id']}: {status}" + (f" ({post['error']})" if post.get("error") else ""))
    return changed


def sync(client, account, account_row, release=False):
    # Newest first; 1000 is Postflare's maximum, almost three years of daily posts.
    posts = [p for p in client.postflare("GET", f"/posts?accountId={account}&order=desc&limit=1000") if p["status"] != "draft"]
    rows, _ = client.d1("SELECT * FROM posts WHERE account_id = ?", account_row)
    by_id = {p["id"]: p for p in posts}
    by_external = {p["externalId"]: p for p in posts if p["externalId"]}
    changes, claimed, open_rows = 0, set(), {}

    for row in rows:
        post = by_id.get(row["postflare_id"]) or (by_external.get(row["post_id"]) if row["post_id"] else None)
        if not post and row["postflare_id"] and row["status"] == "scheduled":
            try:
                post = client.postflare("GET", f"/posts/{row['postflare_id']}")
            except HttpError as err:
                if err.code != 404:
                    raise
                print(f"quote {row['quote_id']}: failed (deleted in Postflare)")
                client.d1("UPDATE posts SET status = 'failed' WHERE id = ?", row["id"])
                changes += 1
        if post:
            claimed.add(post["id"])
            changes += update(client, row, post)
        elif not row["postflare_id"] and row["status"] == "scheduled":
            open_rows[row["quote_id"]] = row

    # Posts no row refers to: answers that got lost, or posts scheduled some other way. Live ones first.
    unclaimed = sorted((p for p in posts if p["id"] not in claimed), key=lambda p: STATUS[p["status"]] == "failed")
    for post in unclaimed:
        quote = quote_id(client, post)
        if quote in open_rows:
            changes += update(client, open_rows.pop(quote), post)
        elif quote and STATUS[post["status"]] != "failed":
            when = sql_time(post["scheduledAt"] or post["publishedAt"] or post["createdAt"])
            _, added = client.d1("INSERT OR IGNORE INTO posts (account_id, quote_id, status, scheduled_at, postflare_id) "
                                 "VALUES (?, ?, 'scheduled', ?, ?)", account_row, quote, when, post["id"])
            if not added:
                print(f"warning: {post['id']} repeats quote {quote} or shares {when[:10]} with another post, not recorded")
                continue
            changes += 1
            print(f"quote {quote}: added, scheduled for {when}")
            if STATUS[post["status"]] == "posted":
                new, _ = client.d1("SELECT * FROM posts WHERE postflare_id = ?", post["id"])
                update(client, new[0], post)

    for quote, row in open_rows.items():
        if release:
            client.d1("DELETE FROM posts WHERE id = ? AND postflare_id IS NULL", row["id"])
            changes += 1
            print(f"quote {quote}: released, it never reached Postflare")
        else:
            print(f"warning: quote {quote} is reserved but not in Postflare; run sync.py --release to free it")
    return changes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args()
    client = Client(load_config())
    print(f"{sync(client, *client.account(), release=args.release)} changes")
