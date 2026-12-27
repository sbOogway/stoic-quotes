"""Runs the real scripts against fake D1 and Postflare servers. Usage: python3 -m unittest discover tests"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
BATCH_SIZE = 30


def ms(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp() * 1000)


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        t, path = self.server.test, urlparse(self.path).path
        if self.headers["Authorization"] != "Bearer pf-key":
            return self.reply(401, {"error": "Unauthorized"})
        if path == "/api/accounts":
            return self.reply(200, [{"id": "acc_1", "provider": "threads", "username": "tester", "name": "T", "status": "active"}])
        if path == "/api/posts":
            return self.reply(200, list(t.posts.values()))
        post = t.posts.get(path.rsplit("/", 1)[1])
        self.reply(200, post) if post else self.reply(404, {"error": "Not found"})

    def do_POST(self):
        t = self.server.test
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.startswith("/cf/"):
            if self.headers["Authorization"] != "Bearer cf-token":
                return self.reply(401, {"success": False})
            with t.lock:
                try:
                    before = t.db.total_changes
                    rows = [dict(r) for r in t.db.execute(body["sql"], body["params"])]
                    t.db.commit()
                except sqlite3.Error as err:
                    t.db.rollback()
                    return self.reply(400, {"success": False, "errors": [{"message": str(err)}]})
                changes = t.db.total_changes - before
            return self.reply(200, {"success": True, "result": [{"results": rows, "success": True, "meta": {"changes": changes}}]})
        t.creates += 1
        mode = t.mode if t.creates == t.fail_at else None
        if mode == "refuse":
            return self.reply(400, {"error": "too long"})
        if mode == "lost before":
            return self.reply(502, {"error": "bad gateway"})
        post = t.add_post(body["posts"][0]["content"], body["scheduledAt"].rstrip("Z"))
        if mode == "lost after":
            return self.reply(502, {"error": "bad gateway"})
        self.reply(201, [post])


class ScriptsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        source = sqlite3.connect(f"file:{ROOT}/quotes.db?mode=ro", uri=True)
        source.backup(self.db)
        source.close()
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("INSERT INTO accounts VALUES (1, 'threads', 'tester')")
        self.db.execute("INSERT INTO posts VALUES (1, 1, 4177, 'th_old', '2026-12-27 21:08:26')")
        self.db.commit()
        for f in ("migrations/0001_add_question.sql", "questions/batch-001.sql", "migrations/0002_track_scheduled_posts.sql"):
            self.db.executescript((ROOT / f).read_text())
        self.lock, self.posts, self.creates, self.mode, self.fail_at = threading.Lock(), {}, 0, None, 1
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        self.server.test = self
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        url = f"http://127.0.0.1:{self.server.server_port}"
        self.config = Path(self.tmp.name) / "env"
        self.config.write_text(f"# test\nCF_ACCOUNT_ID=a\nCF_D1_DATABASE_ID=d\nCF_API_TOKEN='cf-token'\n"
                               f"POSTFLARE_URL={url}\nPOSTFLARE_API_KEY=pf-key\nCF_API_BASE={url}/cf\n")
        self.config.chmod(0o600)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.db.close()
        self.tmp.cleanup()

    def add_post(self, content, when, status="scheduled", **extra):
        n = f"pst_{len(self.posts) + 1}"
        self.posts[n] = {"id": n, "content": content, "status": status, "scheduledAt": ms(when), "createdAt": ms(when),
                         "updatedAt": ms(when), "publishedAt": None, "externalId": None, "error": None, **extra}
        return self.posts[n]

    def run_script(self, name, *args, code=0):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CF_", "POSTFLARE_"))}
        res = subprocess.run([sys.executable, ROOT / "scripts" / name, *args], text=True, capture_output=True, timeout=60,
                             env={**env, "STOIC_CONFIG": str(self.config), "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        return res.stdout + res.stderr

    def rows(self, where="1"):
        return [dict(r) for r in self.db.execute(f"SELECT * FROM posts WHERE {where} ORDER BY scheduled_at")]

    def content(self, quote):
        return self.db.execute("SELECT trim(q.text) || '\n\n— ' || a.name || '\n\n' || trim(q.question) FROM quotes q "
                               "JOIN authors a ON a.id = q.author_id WHERE q.id = ?", (quote,)).fetchone()[0]

    def test_migration_keeps_history_and_enforces_rules(self):
        self.assertEqual(self.rows(), [{"id": 1, "account_id": 1, "quote_id": 4177, "status": "posted", "scheduled_at": "2026-12-27 21:08:26",
                                        "posted_at": "2026-12-27 21:08:26", "postflare_id": None, "post_id": "th_old"}])
        for values in ("1, 4177, 'scheduled', '2027-01-01 14:00:00'",  # same quote
                       "1, 2, 'scheduled', '2026-12-27 09:00:00'",  # same day
                       "1, 2, 'posted', '2027-01-01 14:00:00'",  # posted without an id
                       "1, 2, 'other', '2027-01-01 14:00:00'"):
            with self.assertRaises(sqlite3.IntegrityError, msg=values):
                self.db.execute(f"INSERT INTO posts (account_id, quote_id, status, scheduled_at) VALUES ({values})")

    def test_backfill_of_batch_001(self):
        quotes = [r[0] for r in self.db.execute("SELECT id FROM quotes WHERE question IS NOT NULL")]
        for i, q in enumerate(quotes):
            self.add_post(self.content(q), str(datetime(2026, 12, 28, 14) + timedelta(days=i)))
        self.add_post("Not a quote", "2027-03-01 10:00:00")
        self.run_script("sync.py")
        rows = self.rows("status = 'scheduled'")
        self.assertEqual(len(rows), BATCH_SIZE)
        self.assertEqual({r["quote_id"] for r in rows}, set(quotes))
        self.assertEqual(rows[0]["scheduled_at"], "2026-12-28 14:00:00")
        self.assertIn("0 changes", self.run_script("sync.py"))
        self.assertIn("no unused quotes", self.run_script("schedule.py", code=1))
        self.assertEqual(self.creates, 0)

    def test_schedule_fills_free_days_without_repeats(self):
        self.add_post(self.content(2), "2027-02-02 14:00:00")
        self.run_script("schedule.py", "--count", "5", "--from", "2027-02-01")
        self.run_script("schedule.py", "--count", "100", "--from", "2027-02-01")
        rows = self.rows("status = 'scheduled'")
        self.assertEqual(len(rows), BATCH_SIZE)
        self.assertEqual(len({r["scheduled_at"][:10] for r in rows}), BATCH_SIZE)
        self.assertEqual(rows[-1]["scheduled_at"][:10], "2027-03-02")  # no gaps
        contents = [p["content"] for p in self.posts.values()]
        self.assertEqual(len(contents), len(set(contents)))
        for r in rows:
            post = self.posts[r["postflare_id"]]
            self.assertEqual((post["content"], post["scheduledAt"]), (self.content(r["quote_id"]), ms(r["scheduled_at"])))

    def test_summer_time_and_default_start(self):
        self.run_script("schedule.py", "--count", "1", "--from", "2027-07-01")
        self.run_script("schedule.py", "--count", "1")
        future, summer = self.rows("status = 'scheduled'")
        self.assertEqual(summer["scheduled_at"], "2027-07-01 13:00:00")
        self.assertGreater(ms(future["scheduled_at"]), datetime.now(timezone.utc).timestamp() * 1000)

    def test_dry_run_changes_nothing(self):
        self.assertEqual(self.run_script("schedule.py", "--dry-run", "--count", "3").count("--- "), 3)
        self.assertEqual((len(self.rows()), self.creates), (1, 0))

    def test_status_changes(self):
        self.run_script("schedule.py", "--count", "5", "--from", "2027-02-01")
        a, b, c, d, e = [r["postflare_id"] for r in self.rows("status = 'scheduled'")]
        self.posts[a].update(status="published", externalId="th_1", publishedAt=ms("2027-02-01 14:00:07"))
        self.posts[b].update(status="failed", error="token expired")
        del self.posts[c]
        self.posts[d].update(scheduledAt=ms("2027-04-01 14:00:00"))
        self.posts[e].update(status="draft", scheduledAt=None)
        out = self.run_script("sync.py")
        self.assertIn("token expired", out)
        self.assertIn("draft", out)
        got = {r["postflare_id"]: r for r in self.rows("postflare_id IS NOT NULL")}
        self.assertEqual([got[x]["status"] for x in (a, b, c, d, e)], ["posted", "failed", "failed", "scheduled", "scheduled"])
        self.assertEqual((got[a]["post_id"], got[a]["posted_at"]), ("th_1", "2027-02-01 14:00:07"))
        self.assertEqual(got[d]["scheduled_at"], "2027-04-01 14:00:00")
        self.posts[b].update(status="published", externalId="th_2", publishedAt=ms("2027-02-02 18:00:00"))  # retried by hand
        self.run_script("sync.py")
        self.assertEqual(self.rows(f"postflare_id = '{b}'")[0]["status"], "posted")

    def test_lost_answer_after_creation(self):
        self.mode, self.fail_at = "lost after", 2
        self.assertIn("no clear answer", self.run_script("schedule.py", "--count", "3", "--from", "2027-02-01", code=1))
        self.assertEqual(len(self.rows("status = 'scheduled' AND postflare_id IS NULL")), 1)
        self.run_script("sync.py", "--release")  # must attach the post, not free the quote
        self.assertEqual(len(self.rows("status = 'scheduled' AND postflare_id IS NOT NULL")), 2)

    def test_lost_request_stays_reserved_until_released(self):
        self.mode = "lost before"
        self.run_script("schedule.py", "--count", "1", "--from", "2027-02-01", code=1)
        self.assertIn("--release", self.run_script("sync.py"))
        self.assertEqual(len(self.rows("status = 'scheduled'")), 1)
        self.run_script("sync.py", "--release")
        self.assertEqual(self.rows("status = 'scheduled'"), [])

    def test_refused_post_frees_the_quote(self):
        self.mode = "refuse"
        self.assertIn("refused", self.run_script("schedule.py", "--count", "2", code=1))
        self.assertEqual(self.rows("status = 'scheduled'"), [])

    def test_real_double_post_is_reported(self):
        self.add_post(self.content(2), "2027-02-01 14:00:00")
        self.add_post(self.content(2), "2027-02-05 14:00:00")
        self.assertIn("repeats quote 2", self.run_script("sync.py"))
        self.assertEqual(len(self.rows("quote_id = 2")), 1)

    def test_readable_config_is_refused(self):
        self.config.chmod(0o644)
        self.assertIn("chmod 600", self.run_script("sync.py", code=1))


if __name__ == "__main__":
    unittest.main()
