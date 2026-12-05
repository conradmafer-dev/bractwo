"""Opt-in, post-publication IndexNow notifications for the four-language blog.

The CLI only inspects the queue or clears failed attempts; it never sends HTTP.
Only the production launcher installs the worker, after explicit activation.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import timezone
from email.utils import parsedate_to_datetime
import hashlib
from html.parser import HTMLParser
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import time

import aiohttp

from . import seo

ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = ROOT / "web"
BASELINE_FILE = Path(__file__).with_name("indexnow_baseline.json")
ORIGIN = "https://bractwo.up.railway.app"
HOST = "bractwo.up.railway.app"
KEY = "feedf4e5396d4f7f890cd2146555ebc6"
KEY_URL = f"{ORIGIN}/{KEY}.txt"
ENDPOINT = "https://api.indexnow.org/indexnow"
RETRY_SECONDS = 600
MAX_ATTEMPTS = 6
BATCH_SIZE = 10_000
POLL_SECONDS = 60
LOG = logging.getLogger("bractwo.indexnow")
PATH_RE = re.compile(r"/(?:(?:en|es|pt-br)/)?blog/[a-z0-9]+(?:-[a-z0-9]+)*\Z")
HASH_RE = re.compile(r"[a-f0-9]{64}\Z")


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _text(value):
    return " ".join(value.split())


class ArticleDocument(HTMLParser):
    """Semantic article content; shared navigation and cosmetic markup are ignored."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    CONTENT_TAGS = {
        "h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "ul", "ol", "table", "tr", "th", "td",
        "caption", "blockquote", "pre", "code", "br", "hr", "figure", "figcaption", "a", "img",
        "iframe", "video", "source", "track", "audio", "time",
    }
    CONTENT_ATTRS = {"href", "src", "srcset", "alt", "title", "poster", "datetime", "lang",
                     "colspan", "rowspan", "scope", "data-quest-video"}
    META = {"description", "og:title", "og:description", "og:image", "og:image:alt", "article:section"}
    SCHEMA_TYPES = {"Article", "NewsArticle", "BlogPosting", "WebPage", "ImageObject", "VideoObject"}

    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.tokens = []
        self.titles = []
        self.metadata = {}
        self.canonicals = []
        self.language = ""
        self.robots = []
        self.schemas = []
        self.article_count = 0
        self.schema_parts = None
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "html":
            self.language = attrs.get("lang", "").lower()
        if tag == "meta":
            name = (attrs.get("name") or attrs.get("property") or "").lower()
            if name in self.META:
                self.metadata[name] = _text(attrs.get("content", ""))
            if name in {"robots", "bingbot", "googlebot"}:
                self.robots.append(attrs.get("content", ""))
        if tag == "link" and "canonical" in (attrs.get("rel") or "").lower().split():
            self.canonicals.append(attrs.get("href", ""))
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self.schema_parts = []
        inside = tag == "article" or bool(self.stack and self.stack[-1][1])
        skipped = (bool(self.stack and self.stack[-1][2]) or tag in {"script", "style"}
                   or bool({"article-meta", "blog-latest"} & set((attrs.get("class") or "").split())))
        if tag == "article":
            self.article_count += 1
        if inside and not skipped and tag in self.CONTENT_TAGS:
            significant = {key: _text(value or "") for key, value in attrs.items() if key in self.CONTENT_ATTRS}
            self.tokens.append(["start", tag, significant])
        if tag not in self.VOID:
            self.stack.append((tag, inside, skipped))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "script" and self.schema_parts is not None:
            value = json.loads("".join(self.schema_parts))
            values = value if isinstance(value, list) else value.get("@graph", [value])
            for node in values:
                if isinstance(node, dict) and node.get("@type") in self.SCHEMA_TYPES:
                    node = dict(node)
                    if node.get("@type") != "VideoObject":
                        # Editorial date changes alone must not trigger notifications.
                        node.pop("dateModified", None)
                        node.pop("datePublished", None)
                    self.schemas.append(node)
            self.schema_parts = None
        for index in range(len(self.stack) - 1, -1, -1):
            name, inside, skipped = self.stack[index]
            if name == tag:
                if inside and not skipped and tag in self.CONTENT_TAGS:
                    self.tokens.append(["end", tag])
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self.schema_parts is not None:
            self.schema_parts.append(data)
        if self.stack and self.stack[-1][0] == "title":
            self.titles.append(data)
        if self.stack and self.stack[-1][1] and not self.stack[-1][2]:
            # Preserve the actual text boundary around ignored inline styling.
            # E.g. <strong>word</strong>. must remain "word.", not "word .".
            if self.tokens and self.tokens[-1][0] == "text":
                self.tokens[-1][1] += data
            else:
                self.tokens.append(["text", data])

    def fingerprint(self):
        if self.article_count != 1 or len(self.canonicals) != 1 or not self.titles or not self.tokens:
            raise ValueError("Expected one rendered article with title and canonical URL")
        tokens = [(["text", _text(token[1])] if token[0] == "text" else token)
                  for token in self.tokens if token[0] != "text" or _text(token[1])]
        data = {"article": tokens, "canonical": self.canonicals[0], "language": self.language,
                "title": _text("".join(self.titles)), "metadata": self.metadata,
                "schemas": sorted(self.schemas, key=_json)}
        return hashlib.sha256(_json(data).encode("utf-8")).hexdigest()


def document_fingerprint(html):
    return ArticleDocument(html).fingerprint()


@dataclass(frozen=True)
class Article:
    path: str
    language: str
    fingerprint: str

    @property
    def url(self):
        return ORIGIN + self.path


def snapshot(web_root=WEB_ROOT, pages=None, config=None):
    config = config or seo.SEOConfig(origin=ORIGIN)
    if config.origin != ORIGIN:
        raise ValueError("IndexNow is restricted to the production blog origin")
    pages = (page for group in seo.BLOG_ARTICLES_BY_LANGUAGE.values() for page in group) if pages is None else pages
    result = {}
    for page in pages:
        if not PATH_RE.fullmatch(page.path) or page.language not in seo.PUBLIC_LANGUAGES or not page.published_date:
            raise ValueError(f"Not a published canonical blog article: {page.path}")
        if page.path in result:
            raise ValueError(f"Duplicate article path: {page.path}")
        template = Path(web_root) / page.template
        html = seo.render_page(template.read_text(encoding="utf-8"), config, page)
        result[page.path] = Article(page.path, page.language, document_fingerprint(html))
    return result


def load_baseline(path=BASELINE_FILE):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if (value.get("schema") != 1 or value.get("origin") != ORIGIN
            or not isinstance(value.get("pages"), dict) or not isinstance(value.get("initial_paths"), list)
            or not set(value["initial_paths"]) <= value["pages"].keys()
            or len(value["initial_paths"]) != len(set(value["initial_paths"]))):
        raise ValueError("Invalid IndexNow baseline; refusing to reinitialise history")
    for path, digest in value["pages"].items():
        if not PATH_RE.fullmatch(path) or not HASH_RE.fullmatch(digest):
            raise ValueError("Invalid path or content fingerprint in IndexNow baseline")
    return value


class StateStore:
    """Persistent acknowledgement and retry ledger, separate from the game database."""

    def __init__(self, path, baseline=None):
        self.path = Path(path)
        existed = self.path.exists()
        self.db = sqlite3.connect(self.path, timeout=1)
        self.db.row_factory = sqlite3.Row
        try:
            if existed:
                # An empty/truncated/foreign file is not a first installation.
                # Fail closed instead of silently replaying the initial eight URLs.
                version = self.db.execute("SELECT value FROM meta WHERE name='schema'").fetchone()
                if version is None or version[0] != "1" or self.meta("origin") != ORIGIN:
                    raise ValueError("Invalid existing IndexNow state; restore its history")
                self.db.execute("SELECT path, acknowledged, target, status, attempts FROM pages LIMIT 0")
            with self.db:
                self.db.execute("CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
                self.db.execute("""CREATE TABLE IF NOT EXISTS pages (
                    path TEXT PRIMARY KEY, acknowledged TEXT, target TEXT NOT NULL, status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0, last_attempt REAL NOT NULL DEFAULT 0,
                    next_attempt REAL NOT NULL DEFAULT 0, http_status INTEGER, message TEXT NOT NULL DEFAULT '')""")
                version = self.db.execute("SELECT value FROM meta WHERE name='schema'").fetchone()
                if version is None:
                    if self.db.execute("SELECT count(*) FROM pages").fetchone()[0]:
                        raise ValueError("Incomplete IndexNow state; restore it instead of resetting history")
                    baseline = load_baseline() if baseline is None else baseline
                    for article_path, digest in baseline["pages"].items():
                        pending = article_path in baseline["initial_paths"]
                        self.db.execute("INSERT INTO pages(path, acknowledged, target, status) VALUES(?,?,?,?)",
                                        (article_path, None if pending else digest, digest,
                                         "pending" if pending else "baseline"))
                    self.db.executemany("INSERT INTO meta VALUES(?,?)", [("schema", "1"), ("origin", ORIGIN),
                                       ("baseline_commit", baseline.get("source_commit", ""))])
                elif version[0] != "1" or self.meta("origin") != ORIGIN:
                    raise ValueError("Unsupported IndexNow state version or origin")
        except Exception:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def meta(self, name, default=""):
        row = self.db.execute("SELECT value FROM meta WHERE name=?", (name,)).fetchone()
        return row[0] if row else default

    def _meta(self, name, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (name, str(value)))

    def rows(self):
        return [dict(row) for row in self.db.execute("SELECT * FROM pages ORDER BY path")]

    def sync(self, articles, now):
        with self.db:
            for path, article in articles.items():
                if path != article.path or not PATH_RE.fullmatch(path) or not HASH_RE.fullmatch(article.fingerprint):
                    raise ValueError("Invalid canonical article in snapshot")
                row = self.db.execute("SELECT * FROM pages WHERE path=?", (path,)).fetchone()
                if row is None:
                    self.db.execute("INSERT INTO pages(path, target, status) VALUES(?,?,'pending')",
                                    (path, article.fingerprint))
                elif row["target"] != article.fingerprint:
                    self.db.execute("""UPDATE pages SET target=?, status=?, attempts=0, message='',
                        next_attempt=? WHERE path=?""", (article.fingerprint,
                        "unchanged" if row["acknowledged"] == article.fingerprint else "pending",
                        max(now, row["last_attempt"] + RETRY_SECONDS) if row["last_attempt"] else now, path))

    def due(self, articles, now):
        if self.meta("blocked") or float(self.meta("not_before", "0")) > now:
            return []
        rows = self.db.execute("""SELECT path FROM pages WHERE (acknowledged IS NULL OR acknowledged != target)
            AND status != 'failed' AND attempts < ? AND next_attempt <= ? ORDER BY path""", (MAX_ATTEMPTS, now))
        return [articles[row[0]] for row in rows if row[0] in articles]

    def defer(self, articles, now, reason):
        with self.db:
            for article in articles:
                self.db.execute("UPDATE pages SET next_attempt=?, message=? WHERE path=? AND target=?",
                                (now + POLL_SECONDS, reason, article.path, article.fingerprint))

    def begin_attempt(self, articles, now):
        # Commit before the HTTP request: a crash cannot forget the cooldown.
        claimed = []
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.meta("blocked") or float(self.meta("not_before", "0")) > now:
                return claimed
            for article in articles:
                cursor = self.db.execute("""UPDATE pages SET attempts=attempts+1, last_attempt=?, next_attempt=?,
                    status='inflight', message='' WHERE path=? AND target=?
                    AND (acknowledged IS NULL OR acknowledged != target) AND status != 'failed'
                    AND attempts < ? AND next_attempt <= ?""",
                                (now, now + RETRY_SECONDS, article.path, article.fingerprint, MAX_ATTEMPTS, now))
                if cursor.rowcount:
                    claimed.append(article)
        return claimed

    def finish(self, articles, status, now, retry_after=None, error=""):
        transient = status is None or status == 429 or 500 <= status < 600
        with self.db:
            for article in articles:
                row = self.db.execute("SELECT * FROM pages WHERE path=? AND target=?",
                                      (article.path, article.fingerprint)).fetchone()
                if row is None:
                    continue
                if status in {200, 202}:
                    self.db.execute("""UPDATE pages SET acknowledged=target, status='accepted',
                        attempts=0, next_attempt=0, http_status=?, message='' WHERE path=?""", (status, article.path))
                else:
                    failed = not transient or row["attempts"] >= MAX_ATTEMPTS
                    delay = min(86400, RETRY_SECONDS * 2 ** max(0, row["attempts"] - 1))
                    next_attempt = max(now + delay, retry_after_time(retry_after, now))
                    self.db.execute("""UPDATE pages SET status=?, next_attempt=?, http_status=?, message=?
                        WHERE path=?""", ("failed" if failed else "retry", next_attempt, status,
                                          error or f"HTTP {status}", article.path))
                    if transient:
                        self._meta("not_before", max(next_attempt, float(self.meta("not_before", "0"))))
            if status not in {200, 202} and not transient:
                self._meta("blocked", error or f"HTTP {status}: fix configuration, then --retry-failed")

    def retry_failed(self, now):
        with self.db:
            self.db.execute("DELETE FROM meta WHERE name='blocked'")
            # Preserve Retry-After and the global cooldown, including across this reset.
            self.db.execute("""UPDATE pages SET status='pending', attempts=0, message='',
                next_attempt=max(next_attempt, ?, last_attempt+?)
                WHERE (acknowledged IS NULL OR acknowledged != target)
                AND (status != 'inflight' OR next_attempt <= ?)""", (now, RETRY_SECONDS, now))


def retry_after_time(value, now):
    if value is None:
        return now
    try:
        if re.fullmatch(r"[0-9]+", str(value).strip()):
            return now + int(value)
        parsed = parsedate_to_datetime(str(value))
        return max(now, parsed.replace(tzinfo=timezone.utc).timestamp() if parsed.tzinfo is None else parsed.timestamp())
    except (ValueError, TypeError, OverflowError):
        return now


@dataclass(frozen=True)
class HTTPResult:
    status: int
    body: str = ""
    headers: dict = field(default_factory=dict)


class HTTPTransport:
    def __init__(self, session):
        self.session = session

    async def _request(self, method, url, **kwargs):
        async with self.session.request(method, url, allow_redirects=False, **kwargs) as response:
            # Bound preflight reads; do not download video, images or arbitrary redirects.
            chunks, length = [], 0
            async for chunk in response.content.iter_chunked(65536):
                length += len(chunk)
                if length > 2 * 1024 * 1024:
                    raise ValueError("IndexNow preflight response exceeds 2 MiB")
                chunks.append(chunk)
            headers = dict(response.headers)
            if response.headers.getall("X-Robots-Tag", []):
                # Multiple header lines are all binding; a dict alone loses later noindex values.
                headers["X-Robots-Tag"] = ", ".join(response.headers.getall("X-Robots-Tag"))
            return HTTPResult(response.status, b"".join(chunks).decode("utf-8"), headers)

    async def get(self, url):
        return await self._request("GET", url, headers={"Cache-Control": "no-cache"})

    async def post(self, url, payload):
        return await self._request("POST", url, data=_json(payload).encode("utf-8"),
                                   headers={"Content-Type": "application/json; charset=utf-8"})


def live_matches(article, response):
    headers = {key.lower(): value for key, value in response.headers.items()}
    if response.status != 200 or "text/html" not in headers.get("content-type", "").lower():
        return False
    languages = {article.language.lower(), seo.PUBLIC_LANGUAGES[article.language].tag.lower()}
    if headers.get("content-language", "").lower() not in languages:
        return False
    try:
        document = ArticleDocument(response.body)
        robots = " ".join([*document.robots, headers.get("x-robots-tag", "")]).lower()
        return (document.canonicals == [article.url] and document.language in languages
                and re.search(r"\b(noindex|none)\b", robots) is None
                and document.fingerprint() == article.fingerprint)
    except (ValueError, TypeError):
        return False


async def run_once(store, articles, transport, now=time.time):
    """One reconciliation; injected transport/clock keep tests completely offline."""
    store.sync(articles, now())
    pending = store.due(articles, now())
    result = {"pending": len(pending), "accepted": 0, "deferred": 0, "requests": 0}
    if not pending:
        return result
    try:
        key_response = await transport.get(KEY_URL)
        if key_response.status != 200 or key_response.body.strip() != KEY:
            raise ValueError("Public IndexNow key is unavailable or incorrect")
    except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError) as error:
        store.defer(pending, now(), str(error))
        result["deferred"] = len(pending)
        LOG.warning("IndexNow key preflight deferred: %s", error)
        return result
    ready = []
    for article in pending:
        try:
            response = await transport.get(article.url)
            if not live_matches(article, response):
                raise ValueError("Live page does not match the published, indexable article")
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError) as error:
            store.defer([article], now(), str(error))
            result["deferred"] += 1
            LOG.warning("IndexNow deferred %s: %s", article.path, error)
        else:
            ready.append(article)
    for offset in range(0, len(ready), BATCH_SIZE):
        batch = store.begin_attempt(ready[offset:offset + BATCH_SIZE], now())
        if not batch:
            continue
        payload = {"host": HOST, "key": KEY, "keyLocation": KEY_URL,
                   "urlList": [article.url for article in batch]}
        result["requests"] += 1
        try:
            response = await transport.post(ENDPOINT, payload)
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError) as error:
            store.finish(batch, None, now(), error=type(error).__name__)
            LOG.warning("IndexNow network failure (%d URLs): %s", len(batch), type(error).__name__)
            break
        headers = {key.lower(): value for key, value in response.headers.items()}
        store.finish(batch, response.status, now(), headers.get("retry-after"))
        LOG.info("IndexNow HTTP %s, %d URLs: %s", response.status, len(batch), ", ".join(item.path for item in batch))
        if response.status not in {200, 202}:
            break
        result["accepted"] += len(batch)
    return result


@contextmanager
def state_lock(path):
    """One sender per ledger; Linux releases the lock even after a process crash."""
    import fcntl
    with Path(str(path) + ".lock").open("a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


async def worker(state_path):
    try:
        with state_lock(state_path):
            store = StateStore(state_path)
            try:
                articles = snapshot()
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15),
                                                 headers={"User-Agent": "Bractwo-IndexNow/1.0"}) as session:
                    transport = HTTPTransport(session)
                    # The app can start listening and Railway can switch traffic first.
                    await asyncio.sleep(30)
                    while True:
                        await run_once(store, articles, transport)
                        await asyncio.sleep(POLL_SECONDS)
            finally:
                store.close()
    except asyncio.CancelledError:
        raise
    except Exception:
        # Never take the game down or erase a damaged ledger to 'fix' a failure.
        LOG.exception("IndexNow worker stopped; inspect its persistent state before restarting")


def attach_indexnow(app, database, env=None):
    env = os.environ if env is None else env
    if env.get("INDEXNOW_ENABLED") != "1":
        return False
    expected = {"RAILWAY_ENVIRONMENT_NAME": "production", "RAILWAY_GIT_BRANCH": "main",
                "RAILWAY_PUBLIC_DOMAIN": HOST}
    if any(env.get(key) != value for key, value in expected.items()):
        LOG.warning("IndexNow disabled: production environment, main branch and public domain are required")
        return False
    if env.get("PUBLIC_SITE_URL", ORIGIN).rstrip("/") != ORIGIN:
        LOG.warning("IndexNow disabled: PUBLIC_SITE_URL must match the production blog")
        return False
    mount = Path(env.get("RAILWAY_VOLUME_MOUNT_PATH", ""))
    database = Path(database).resolve()
    if not mount.is_absolute() or not mount.is_dir() or not database.is_relative_to(mount.resolve()):
        LOG.warning("IndexNow disabled: state must live on the existing persistent Railway volume")
        return False
    state_path = database.parent / "indexnow.sqlite3"

    async def lifecycle(_app):
        task = asyncio.create_task(worker(state_path), name="indexnow")
        yield
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    app.cleanup_ctx.append(lifecycle)
    return True


def read_state(path):
    """Read-only inspection: a missing/corrupt state never becomes a fresh ledger."""
    with sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        meta = {row[0]: row[1] for row in db.execute("SELECT name,value FROM meta")}
        if meta.get("schema") != "1" or meta.get("origin") != ORIGIN:
            raise ValueError("Unsupported IndexNow state version or origin")
        return meta, [dict(row) for row in db.execute("SELECT * FROM pages ORDER BY path")]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Print the plan without HTTP or state writes (default)")
    mode.add_argument("--status", action="store_true", help="Read the persistent ledger")
    mode.add_argument("--retry-failed", action="store_true", help="After fixing the cause, clear errors; no HTTP")
    parser.add_argument("--state", type=Path, help="Existing ledger; never created by this CLI")
    args = parser.parse_args(argv)
    if (args.status or args.retry_failed) and args.state is None:
        parser.error("--state is required")
    if args.retry_failed:
        read_state(args.state)
        # SQLite transactions serialize this operator action; the sender's lifetime
        # lock must not prevent recovery. Active in-flight claims stay untouched.
        store = StateStore(args.state)
        try:
            store.retry_failed(time.time())
        finally:
            store.close()
        print("Retry errors cleared; acknowledgements and retry deadlines retained. No HTTP sent.")
        return 0
    meta, rows = read_state(args.state) if args.state is not None else ({}, [])
    if args.status:
        print(json.dumps({"meta": meta, "pages": rows}, ensure_ascii=False, indent=2))
        return 0
    current = snapshot()
    baseline = load_baseline()
    previous = {row["path"]: row.get("acknowledged") for row in rows} if args.state else {
        path: digest for path, digest in baseline["pages"].items() if path not in baseline["initial_paths"]}
    pending = [article for path, article in sorted(current.items()) if previous.get(path) != article.fingerprint]
    print(json.dumps({"dry_run": True, "origin": ORIGIN, "registered_articles": len(current),
                      "pending_count": len(pending), "blocked": meta.get("blocked", ""),
                      "not_before": meta.get("not_before", "0"),
                      "articles": [{"url": article.url, "language": article.language,
                                    "fingerprint": article.fingerprint} for article in pending]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
