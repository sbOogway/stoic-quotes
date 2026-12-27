// Once a day (see "crons" in wrangler.jsonc): picks an unused quote that has a strategist question from D1,
// publishes quote + question to Threads through Postflare and records the Threads post id in D1.

const MAX_LEN = 480; // Threads allows 500; leave some margin
const MIN_LEN = 20; // skips stray fragments
const POLLS = 40; // every 10 s; the free plan allows 50 requests per run

export default {
  async scheduled(controller, env) {
    await run(env, new Date(controller.scheduledTime));
  },

  // POST /post posts today's quote now, POST /post?dry=1 only shows one. Both need "Authorization: Bearer <TRIGGER_TOKEN>".
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname !== "/post") return new Response("Not found\n", { status: 404 });
    if (!(await authorized(request, env))) return new Response("Unauthorized\n", { status: 401 });
    if (request.method !== "POST") return new Response("Use POST\n", { status: 405, headers: { allow: "POST" } });
    const job = run(env, new Date(), url.searchParams.has("dry"));
    ctx.waitUntil(job.catch(() => {})); // keeps going for a while if the caller disconnects
    try {
      return Response.json(await job);
    } catch (err) {
      console.error(err);
      return Response.json({ error: err.message }, { status: 502 });
    }
  },
};

async function run(env, now, dry = env.DRY_RUN === "1") {
  const account = await threadsAccount(env);

  const today = `${now.toISOString().slice(0, 10)} 00:00:00`; // UTC, like posted_at
  const done = await env.DB.prepare(
    `SELECT 1 FROM posts p JOIN accounts a ON a.id = p.account_id
     WHERE a.platform = 'threads' AND a.username = ? AND p.posted_at >= ?`,
  ).bind(account.username, today).first();
  if (done && !dry) {
    console.log("already posted today");
    return { status: "already posted today" };
  }

  // Only quotes with a question are eligible, and quote + author + question must fit the post.
  // The +8 covers the two blank lines and the "— " before the author.
  const quote = await env.DB.prepare(
    `SELECT q.id, trim(q.text) || char(10) || char(10) || '— ' || a.name
              || char(10) || char(10) || trim(q.question) AS content
     FROM quotes q JOIN authors a ON a.id = q.author_id
     WHERE q.language = 'en' AND length(q.text) >= ?
       AND q.question IS NOT NULL AND trim(q.question) <> ''
       AND length(trim(q.text)) + length(a.name) + length(trim(q.question)) + 8 <= ?
       AND NOT EXISTS (SELECT 1 FROM posts p JOIN accounts ac ON ac.id = p.account_id
                       WHERE p.quote_id = q.id AND ac.platform = 'threads' AND ac.username = ?)
     ORDER BY random() LIMIT 1`,
  ).bind(MIN_LEN, MAX_LEN, account.username).first();
  if (!quote) throw new Error("no unused quotes with a question left; add a new batch from questions/");

  if (dry) {
    console.log(`DRY RUN, would post quote ${quote.id} to @${account.username}:\n${quote.content}`);
    return { status: "dry run", quoteId: quote.id, content: quote.content };
  }

  // If anything fails from here on, the log says which quote it was.
  console.log(`posting quote ${quote.id}`);
  const [created] = await postflare(env, "/posts", {
    scheduledAt: "now",
    posts: [{ accountId: account.id, content: quote.content, media: [], settings: {}, thread: [] }],
  });
  const post = await published(env, created.id);
  console.log(`published as ${post.externalId}: ${post.externalUrl ?? "(no link)"}`);

  await env.DB.batch([
    env.DB.prepare("INSERT OR IGNORE INTO accounts (platform, username) VALUES ('threads', ?)").bind(account.username),
    env.DB.prepare(
      `INSERT INTO posts (account_id, quote_id, post_id, posted_at)
       SELECT id, ?, ?, ? FROM accounts WHERE platform = 'threads' AND username = ?`,
    ).bind(quote.id, post.externalId ?? post.id, sqlTime(post.publishedAt ?? post.updatedAt), account.username),
  ]);
  return { status: "published", quoteId: quote.id, content: quote.content, url: post.externalUrl };
}

/** Compares hashes, so the check takes the same time however much of the token is right. */
async function authorized(request, env) {
  if (!env.TRIGGER_TOKEN) return false;
  const hash = (text) => crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  const [given, expected] = await Promise.all([hash(request.headers.get("authorization") ?? ""), hash(`Bearer ${env.TRIGGER_TOKEN}`)]);
  return crypto.subtle.timingSafeEqual(given, expected);
}

/** Waits until Postflare has published the post and returns it. */
async function published(env, id) {
  for (let i = 0; i < POLLS; i++) {
    const post = await postflare(env, `/posts/${id}`);
    if (post.status === "published") return post;
    if (["failed", "cancelled", "needs_check"].includes(post.status)) {
      throw new Error(`Postflare post ${id} ${post.status}: ${post.error ?? "no reason given"}`);
    }
    await new Promise((r) => setTimeout(r, Number(env.POLL_MS ?? 10_000)));
  }
  throw new Error(`Postflare post ${id} is still not published, giving up`);
}

async function threadsAccount(env) {
  const all = (await postflare(env, "/accounts")).filter((a) => a.provider === "threads");
  const matches = env.POSTFLARE_ACCOUNT_ID ? all.filter((a) => a.id === env.POSTFLARE_ACCOUNT_ID) : all;
  if (!matches.length) throw new Error("no matching Threads account in Postflare");
  if (matches.length > 1) {
    throw new Error(`several Threads accounts, set POSTFLARE_ACCOUNT_ID to one of: ${matches.map((a) => `${a.id} (@${a.username})`).join(", ")}`);
  }
  const [{ id, username, name, status }] = matches;
  if (status !== "active") throw new Error(`@${username} needs attention in Postflare (${status})`);
  return { id, username: username ?? name };
}

/** GET, or POST when there is a body. */
async function postflare(env, path, body) {
  const res = await fetch(new URL(`/api${path}`, env.POSTFLARE_URL), {
    method: body ? "POST" : "GET",
    headers: { authorization: `Bearer ${env.POSTFLARE_API_KEY}`, ...(body && { "content-type": "application/json" }) },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(60_000),
  });
  if (!res.ok) throw new Error(`Postflare HTTP ${res.status} on ${path.split("?")[0]}: ${(await res.text()).slice(0, 300)}`);
  return res.json();
}

/** Epoch ms as "YYYY-MM-DD HH:MM:SS" in UTC, like SQLite's CURRENT_TIMESTAMP. */
const sqlTime = (ms) => new Date(ms).toISOString().slice(0, 19).replace("T", " ");
