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
        t.bodies.append(body)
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
        self.db.execute("UPDATE posts SET postflare_id = 'pst_old'")
        self.db.execute("INSERT INTO posts (account_id, quote_id, status, scheduled_at, postflare_id) VALUES (1, 3, 'scheduled', '2026-12-28 14:00:00', 'pst_3')")
        self.db.commit()
        for f in ("migrations/0003_track_on_quotes.sql", "migrations/0004_drop_posts_accounts.sql"):
            self.db.executescript((ROOT / f).read_text())
        self.lock, self.posts, self.creates, self.mode, self.fail_at = threading.Lock(), {}, 0, None, 1
        self.bodies = []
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

    def quotes(self, where="scheduled_at IS NOT NULL"):
        return [dict(r) for r in self.db.execute(
            f"SELECT id, scheduled_at, posted_at, postflare_id FROM quotes WHERE {where} ORDER BY scheduled_at, id")]

    def forget_history(self):
        """Without the two quotes setUp leaves in use, for tests that count."""
        self.db.execute("UPDATE quotes SET scheduled_at = NULL, posted_at = NULL, postflare_id = NULL")
        self.db.commit()

    def content(self, quote):
        return self.db.execute("SELECT trim(q.text) || '\n\n— ' || a.name || '\n\n' || coalesce(trim(q.question), '') FROM quotes q "
                               "JOIN authors a ON a.id = q.author_id WHERE q.id = ?", (quote,)).fetchone()[0]

    def test_migration_moves_history_and_drops_tables(self):
        self.assertEqual(self.quotes(), [
            {"id": 4177, "scheduled_at": "2026-12-27 21:08:26", "posted_at": "2026-12-27 21:08:26", "postflare_id": "pst_old"},
            {"id": 3, "scheduled_at": "2026-12-28 14:00:00", "posted_at": None, "postflare_id": "pst_3"}])
        tables = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertEqual(tables, {"quotes", "authors"})
        self.assertEqual(self.db.execute("SELECT count(*) FROM quotes").fetchone()[0], 5076)

    def test_sync_records_posts_made_elsewhere(self):
        self.forget_history()
        self.add_post(self.content(2), "2027-02-01 14:00:00")
        self.add_post(self.content(4177), "2027-02-01 20:00:00")  # same day, no question
        self.add_post("Not a quote", "2027-03-01 10:00:00")
        self.assertIn("2 changes", self.run_script("sync.py"))
        self.assertEqual([(q["id"], q["scheduled_at"]) for q in self.quotes()], [(2, "2027-02-01 14:00:00"), (4177, "2027-02-01 20:00:00")])
        self.assertIn("0 changes", self.run_script("sync.py"))

    def test_schedule_fills_free_days_without_repeats(self):
        self.forget_history()
        self.add_post(self.content(2), "2027-02-02 14:00:00")
        self.add_post("Not a quote", "2027-02-04 09:00:00")  # its day is taken too
        self.run_script("schedule.py", "--count", "5", "--from", "2027-02-01")
        self.run_script("schedule.py", "--count", "100", "--from", "2027-02-01")
        rows = self.quotes()
        self.assertEqual(len(rows), BATCH_SIZE)
        days = [r["scheduled_at"][:10] for r in rows]
        self.assertEqual(len(set(days)), BATCH_SIZE)
        self.assertNotIn("2027-02-04", days)
        self.assertEqual(days[-1], "2027-03-03")  # no other gaps
        contents = [p["content"] for p in self.posts.values()]
        self.assertEqual(len(contents), len(set(contents)))
        self.assertTrue(all(b["needsReview"] is True for b in self.bodies))
        for r in rows:
            post = self.posts[r["postflare_id"]]
            self.assertEqual((post["content"], post["scheduledAt"]), (self.content(r["id"]), ms(r["scheduled_at"])))
        self.assertIn("no unused quotes", self.run_script("schedule.py", code=1))

    def test_same_sentence_under_two_ids_is_used_once(self):
        # 5 and 105 differ in punctuation; 1097 and 1433 as well.
        self.forget_history()
        self.db.execute("UPDATE quotes SET question = NULL")
        self.db.execute("UPDATE quotes SET question = 'Why?' WHERE id IN (5, 105, 1097, 1433)")
        self.db.commit()
        self.add_post(self.content(105), "2027-02-01 14:00:00")
        self.run_script("schedule.py", "--count", "10", "--from", "2027-02-01")
        self.assertEqual(self.creates, 1)
        self.assertIn(self.quotes("scheduled_at IS NOT NULL AND id > 1000")[0]["id"], (1097, 1433))

    def test_repeat_made_by_hand_is_reported(self):
        self.forget_history()
        self.add_post(self.content(5), "2027-02-01 14:00:00")
        self.add_post(self.content(105), "2027-02-05 14:00:00")
        self.assertIn("repeats a quote", self.run_script("sync.py"))
        self.assertEqual(len(self.quotes()), 1)

    def test_summer_time_and_default_start(self):
        self.run_script("schedule.py", "--count", "1", "--from", "2027-07-01")
        self.run_script("schedule.py", "--count", "1")
        times = [r["scheduled_at"] for r in self.quotes("scheduled_at > '2026-12-29'")]
        self.assertEqual(times[-1], "2027-07-01 13:00:00")
        self.assertGreater(ms(times[0]), datetime.now(timezone.utc).timestamp() * 1000)

    def test_dry_run_schedules_nothing(self):
        self.forget_history()
        self.assertEqual(self.run_script("schedule.py", "--dry-run", "--count", "3").count("--- "), 3)
        self.assertEqual((self.quotes(), self.creates), ([], 0))

    def test_status_changes(self):
        self.forget_history()
        self.run_script("schedule.py", "--count", "5", "--from", "2027-02-01")
        a, b, c, d, e = [r["postflare_id"] for r in self.quotes()]
        self.posts[a].update(status="published", externalId="th_1", publishedAt=ms("2027-02-01 14:00:07"), content="Edited in review")
        self.posts[b].update(status="failed")
        del self.posts[c]
        self.posts[d].update(status="cancelled")
        self.posts[e].update(scheduledAt=ms("2027-04-01 14:00:00"))
        self.run_script("sync.py")
        got = {r["postflare_id"]: r for r in self.quotes()}
        self.assertEqual(set(got), {a, b, e})  # deleted and cancelled ones are free, failed ones stay reserved
        self.assertEqual([got[x]["posted_at"] for x in (a, b, e)], ["2027-02-01 14:00:07", None, None])
        self.assertEqual(got[e]["scheduled_at"], "2027-04-01 14:00:00")
        del self.posts[a]
        self.run_script("sync.py")
        self.assertEqual(len(self.quotes("posted_at IS NOT NULL")), 1)  # a posted quote stays used

    def test_time_set_by_the_callback_is_kept(self):
        self.forget_history()
        self.run_script("schedule.py", "--count", "1", "--from", "2027-02-01")
        [quote] = self.quotes()
        self.db.execute("UPDATE quotes SET posted_at = '2027-02-01 14:00:09' WHERE id = ?", (quote["id"],))
        self.db.commit()
        self.posts[quote["postflare_id"]].update(status="published", publishedAt=ms("2027-02-01 14:00:07"))
        self.assertIn("0 changes", self.run_script("sync.py"))

    def test_lost_answer_after_creation(self):
        self.forget_history()
        self.mode, self.fail_at = "lost after", 2
        self.assertIn("no clear answer", self.run_script("schedule.py", "--count", "3", "--from", "2027-02-01", code=1))
        self.assertEqual(len(self.quotes("scheduled_at IS NOT NULL AND postflare_id IS NULL")), 1)
        self.run_script("sync.py", "--release")  # must attach the post, not free the quote
        self.assertEqual(len(self.quotes("scheduled_at IS NOT NULL AND postflare_id IS NOT NULL")), 2)

    def test_lost_request_stays_reserved_until_released(self):
        self.forget_history()
        self.mode = "lost before"
        self.run_script("schedule.py", "--count", "1", "--from", "2027-02-01", code=1)
        self.assertIn("--release", self.run_script("sync.py"))
        self.assertEqual(len(self.quotes()), 1)
        self.run_script("sync.py", "--release")
        self.assertEqual(self.quotes(), [])

    def test_refused_post_frees_the_quote(self):
        self.forget_history()
        self.mode = "refuse"
        self.assertIn("refused", self.run_script("schedule.py", "--count", "2", code=1))
        self.assertEqual(self.quotes(), [])

    def test_readable_config_is_refused(self):
        self.config.chmod(0o644)
        self.assertIn("chmod 600", self.run_script("sync.py", code=1))


if __name__ == "__main__":
    unittest.main()
