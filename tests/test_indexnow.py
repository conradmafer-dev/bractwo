"""IndexNow publication, durable deduplication and failure handling.

HTTP interactions use an in-memory transport or a local test server. These tests
never notify a search engine, start a production worker or modify the game's database.
"""
import asyncio
from collections import Counter, deque
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import replace
from email.utils import formatdate
import json
import io
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from server import blog_video, indexnow, seo


ROOT = Path(__file__).resolve().parents[1]
NOW = 1_796_457_600.0
INITIAL_PATHS = {
    "/blog/runescape-3-czy-osrs-od-czego-zaczac",
    "/en/blog/runescape-3-vs-osrs-which-to-play",
    "/es/blog/runescape-3-vs-osrs-que-jugar",
    "/pt-br/blog/runescape-3-vs-osrs-qual-jogar",
    "/blog/vampir-swiat-klasy-mechaniki",
    "/en/blog/vampir-world-classes-gameplay",
    "/es/blog/vampir-mejor-clase-pve-pvp",
    "/pt-br/blog/vampir-melhor-classe-pve-pvp",
}
POLISH_RUNESCAPE = "/blog/runescape-3-czy-osrs-od-czego-zaczac"
PAGES = {page.path: page for pages in seo.BLOG_ARTICLES_BY_LANGUAGE.values() for page in pages}


def rendered(page):
    source = (ROOT / "web" / page.template).read_text(encoding="utf-8")
    return seo.render_page(source, seo.SEOConfig(origin=indexnow.ORIGIN), page)


def changed_paths(before, after):
    return {path for path, article in after.items()
            if path not in before or article.fingerprint != before[path].fingerprint}


class FakeHTTP:
    """Record actual requests and return predetermined public pages/API replies."""

    def __init__(self, documents=None, responses=()):
        self.documents = documents or {indexnow.ORIGIN + path: rendered(page)
                                       for path, page in PAGES.items()}
        self.responses = deque(responses)
        self.overrides = {}
        self.gets = []
        self.posts = []

    async def get(self, url):
        self.gets.append(url)
        if url in self.overrides:
            result = self.overrides[url]
            if isinstance(result, BaseException):
                raise result
            return result
        if url == indexnow.ORIGIN + "/" + indexnow.KEY + ".txt":
            return indexnow.HTTPResult(200, indexnow.KEY + "\n", {"Content-Type": "text/plain"})
        page = PAGES.get(url.removeprefix(indexnow.ORIGIN))
        language = page.language if page else (
            "pt-BR" if "/pt-br/" in url else "en" if "/en/" in url else "es" if "/es/" in url else "pl")
        return indexnow.HTTPResult(200, self.documents[url], {
            "Content-Type": "text/html; charset=utf-8", "Content-Language": language})

    async def post(self, url, payload):
        self.posts.append((url, deepcopy(payload)))
        response = self.responses.popleft() if self.responses else indexnow.HTTPResult(200)
        if isinstance(response, BaseException):
            raise response
        return response


class FingerprintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = PAGES[POLISH_RUNESCAPE]
        cls.document = rendered(cls.page)

    def test_presentation_menu_and_whitespace_do_not_change_article_version(self):
        original = self.document
        variants = [
            original.replace("/blog.css?v=20261205-video", "/blog.css?v=20261206"),
            original.replace('class="guide-article"', 'class="guide-article new-colours"'),
            original.replace("</header>", "<!-- formatting only -->\n</header>"),
            original.replace(">\n", ">\n    \n"),
            original.replace("</body>", "<footer>Changed shared footer</footer></body>"),
        ]
        with patch.object(seo, "public_header", return_value="<header>Entirely different menu</header>"):
            variants.append(rendered(self.page))
        fingerprint = indexnow.document_fingerprint(original)
        for document in variants:
            with self.subTest(document=document[:80]):
                self.assertEqual(indexnow.document_fingerprint(document), fingerprint)

    def test_editorial_date_alone_does_not_trigger_notification(self):
        document = rendered(replace(self.page, modified_date="2026-12-06"))
        document = document.replace('datetime="2026-12-05"', 'datetime="2026-12-06"')
        document = document.replace("5 grudnia 2026", "6 grudnia 2026")
        self.assertEqual(indexnow.document_fingerprint(document),
                         indexnow.document_fingerprint(self.document))

    def test_cosmetic_inline_wrappers_preserve_spaces_and_punctuation(self):
        document = (f'<html lang="pl"><head><title>Example</title>'
                    f'<link rel="canonical" href="{indexnow.ORIGIN}/blog/example"></head>'
                    '<body><article><p>Hello world.</p></article></body></html>')
        for content in ("Hello <strong>world</strong>.", "<span>Hello </span>world.",
                        "Hello <em><span>world</span></em>."):
            with self.subTest(content=content):
                self.assertEqual(indexnow.document_fingerprint(document),
                                 indexnow.document_fingerprint(document.replace("Hello world.", content)))

    def test_substantive_text_links_image_alt_and_source_dates_do_change_version(self):
        original = self.document
        variants = [
            original.replace("Remastered Journey", "A materially changed adventure"),
            original.replace("https://support.runescape.com/hc/en-gb/articles/360001247349-RuneScape-and-Old-School",
                             "https://support.runescape.com/hc/en-gb/articles/new-official-source"),
            original.replace("Podróżnik na rozstaju dróg", "Rycerz na rozstaju dróg"),
            original.replace('datetime="2026-11-28"', 'datetime="2026-11-29"'),
            original.replace("<title>", "<title>Updated title: ", 1),
        ]
        fingerprint = indexnow.document_fingerprint(original)
        for document in variants:
            with self.subTest(document=document[:80]):
                self.assertNotEqual(indexnow.document_fingerprint(document), fingerprint)

    def test_one_localized_video_description_changes_only_its_language(self):
        before = indexnow.snapshot()
        original = blog_video.VIDEOS["vampir_carnage"]
        descriptions = dict(original.descriptions, en="A new factual English video description.")
        with patch.dict(blog_video.VIDEOS, {"vampir_carnage": replace(original, descriptions=descriptions)}):
            after = indexnow.snapshot()
        self.assertEqual(changed_paths(before, after), {"/en/blog/vampir-world-classes-gameplay"})

    def test_shared_video_metadata_changes_only_the_four_related_articles(self):
        before = indexnow.snapshot()
        original = blog_video.VIDEOS["runescape_return"]
        with patch.dict(blog_video.VIDEOS, {
            "runescape_return": replace(original, duration="PT20M30S")}):
            after = indexnow.snapshot()
        self.assertEqual(changed_paths(before, after),
                         {path for path in INITIAL_PATHS if "runescape" in path})


class SnapshotTests(unittest.TestCase):
    def test_registry_contains_canonical_articles_in_the_four_actual_languages(self):
        articles = indexnow.snapshot()
        self.assertEqual(set(articles), set(PAGES))
        self.assertEqual({article.language for article in articles.values()},
                         {"pl", "en", "es", "pt-BR"})
        self.assertNotIn("/blog", articles)
        self.assertNotIn("/en/blog", articles)
        self.assertTrue(all(not path.endswith(("/", ".html")) for path in articles))

    def test_baseline_documents_exactly_the_eight_december_fifth_changes(self):
        baseline = indexnow.load_baseline()
        self.assertEqual(set(baseline["initial_paths"]), INITIAL_PATHS)
        self.assertEqual(baseline["source_commit"], "22274745dd0ab704bb146a00527827075899ad04")
        self.assertEqual(len(baseline["pages"]), 80)
        self.assertEqual(Counter(PAGES[path].language for path in INITIAL_PATHS),
                         {"pl": 2, "en": 2, "es": 2, "pt-BR": 2})


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.state_path = Path(self.temporary.name) / "indexnow.sqlite3"
        self.articles = indexnow.snapshot()
        # Keep delivery tests stable when future posts are published. The shipped
        # baseline itself is tested above; this fixture represents a fresh rollout
        # with these eight queued pages and the rest already known.
        self.baseline = indexnow.load_baseline()
        self.baseline["pages"] = {path: article.fingerprint for path, article in self.articles.items()}
        self.store = indexnow.StateStore(self.state_path, baseline=self.baseline)
        self.http = FakeHTTP()

    def tearDown(self):
        self.store.close()

    async def run_at(self, now=NOW, articles=None, transport=None):
        return await indexnow.run_once(self.store,
                                       self.articles if articles is None else articles,
                                       self.http if transport is None else transport,
                                       now=lambda: now)

    def reopen(self):
        self.store.close()
        self.store = indexnow.StateStore(self.state_path)

    def posted_urls(self, transport=None):
        return [url for _, payload in (transport or self.http).posts for url in payload["urlList"]]

    async def test_first_delivery_sends_only_eight_urls_once_and_survives_restart(self):
        await self.run_at()
        self.assertEqual(set(self.posted_urls()), {indexnow.ORIGIN + path for path in INITIAL_PATHS})
        self.assertEqual(len(self.posted_urls()), 8)
        self.assertEqual(len(self.http.posts), 1)
        endpoint, payload = self.http.posts[0]
        self.assertEqual(endpoint, indexnow.ENDPOINT)
        self.assertEqual(payload["host"], "bractwo.up.railway.app")
        self.assertEqual(payload["key"], indexnow.KEY)
        self.assertEqual(payload["keyLocation"], indexnow.ORIGIN + "/" + indexnow.KEY + ".txt")
        await self.run_at(NOW + 3600)
        self.reopen()
        await self.run_at(NOW + 86400)
        self.assertEqual(len(self.http.posts), 1)

    async def test_202_is_recorded_as_accepted_without_resubmitting(self):
        self.http.responses.append(indexnow.HTTPResult(202))
        await self.run_at()
        self.reopen()
        await self.run_at(NOW + 86400)
        self.assertEqual(len(self.http.posts), 1)
        self.assertEqual(self.store.due(self.articles, NOW + 86400), [])

    async def test_single_translation_change_sends_only_its_canonical_url(self):
        await self.run_at()
        path = "/es/blog/vampir-mejor-clase-pve-pvp"
        url = indexnow.ORIGIN + path
        changed_html = self.http.documents[url].replace("</article>", "<p>Nueva información verificada.</p></article>")
        self.http.documents[url] = changed_html
        self.articles[path] = replace(self.articles[path], fingerprint=indexnow.document_fingerprint(changed_html))
        await self.run_at(NOW + 3600)
        self.assertEqual(self.http.posts[-1][1]["urlList"], [url])
        self.assertEqual(len(self.http.posts), 2)

    async def test_new_four_language_article_sends_four_urls(self):
        await self.run_at()
        new_paths = []
        for language, prefix in (("pl", ""), ("en", "/en"), ("es", "/es"), ("pt-BR", "/pt-br")):
            path = prefix + "/blog/a-new-guide"
            original = next(page for page in PAGES.values()
                            if page.language == language and page.video_group == "runescape_return")
            page = replace(original, path=path)
            document = rendered(page)
            self.http.documents[indexnow.ORIGIN + path] = document
            self.articles[path] = indexnow.Article(path, language, indexnow.document_fingerprint(document))
            new_paths.append(indexnow.ORIGIN + path)
        await self.run_at(NOW + 3600)
        self.assertEqual(set(self.http.posts[-1][1]["urlList"]), set(new_paths))
        self.assertEqual(len(self.http.posts), 2)

    async def test_public_page_must_match_deployed_content_canonical_language_and_indexability(self):
        path = POLISH_RUNESCAPE
        url = indexnow.ORIGIN + path
        original = self.http.documents[url]
        cases = {
            "old deployment": indexnow.HTTPResult(200, original.replace("Remastered Journey", "Old deployment"),
                                                   {"Content-Type": "text/html", "Content-Language": "pl"}),
            "redirect": indexnow.HTTPResult(301, "", {"Location": url + "/"}),
            "not found": indexnow.HTTPResult(404, "Missing"),
            "foreign canonical": indexnow.HTTPResult(200, original.replace(
                f'rel="canonical" href="{url}"', 'rel="canonical" href="https://example.org/other"'),
                {"Content-Type": "text/html", "Content-Language": "pl"}),
            "wrong language": indexnow.HTTPResult(200, original, {"Content-Type": "text/html", "Content-Language": "en"}),
            "robots header": indexnow.HTTPResult(200, original, {"Content-Type": "text/html", "Content-Language": "pl", "X-Robots-Tag": "noindex"}),
            "robots meta": indexnow.HTTPResult(200, original.replace('name="robots" content="index, follow',
                                                                       'name="robots" content="noindex, follow'),
                                                {"Content-Type": "text/html", "Content-Language": "pl"}),
        }
        for name, response in cases.items():
            with self.subTest(reason=name):
                temporary = Path(self.temporary.name) / (name.replace(" ", "-") + ".sqlite3")
                store = indexnow.StateStore(temporary, baseline=self.baseline)
                try:
                    http = FakeHTTP()
                    http.overrides[url] = response
                    await indexnow.run_once(store, {path: self.articles[path]}, http, now=lambda: NOW)
                    self.assertEqual(http.posts, [])
                finally:
                    store.close()

    async def test_key_must_be_public_and_exact_before_any_submission(self):
        key_url = indexnow.ORIGIN + "/" + indexnow.KEY + ".txt"
        self.http.overrides[key_url] = indexnow.HTTPResult(200, "wrong-public-key", {"Content-Type": "text/plain"})
        await self.run_at()
        self.assertEqual(self.http.posts, [])

    async def test_permanent_error_is_not_acknowledged_or_automatically_retried(self):
        for status in (400, 403, 422):
            with self.subTest(status=status):
                store = indexnow.StateStore(Path(self.temporary.name) / f"error-{status}.sqlite3", baseline=self.baseline)
                http = FakeHTTP(responses=[indexnow.HTTPResult(status)])
                try:
                    await indexnow.run_once(store, self.articles, http, now=lambda: NOW)
                    await indexnow.run_once(store, self.articles, http, now=lambda: NOW + 86400)
                    self.assertEqual(len(http.posts), 1)
                    store.retry_failed(NOW + 86400)
                    await indexnow.run_once(store, self.articles, http, now=lambda: NOW + 86401)
                    self.assertEqual(len(http.posts), 2)
                    self.assertEqual(len(http.posts[-1][1]["urlList"]), 8)
                finally:
                    store.close()

    async def test_retry_after_seconds_and_http_date_are_respected(self):
        for retry_after in ("7200", formatdate(NOW + 7200, usegmt=True)):
            with self.subTest(retry_after=retry_after):
                state = Path(self.temporary.name) / ("seconds.sqlite3" if retry_after.isdigit() else "date.sqlite3")
                store = indexnow.StateStore(state, baseline=self.baseline)
                http = FakeHTTP(responses=[indexnow.HTTPResult(429, "", {"Retry-After": retry_after})])
                try:
                    await indexnow.run_once(store, self.articles, http, now=lambda: NOW)
                    await indexnow.run_once(store, self.articles, http, now=lambda: NOW + 7199)
                    self.assertEqual(len(http.posts), 1)
                    await indexnow.run_once(store, self.articles, http, now=lambda: NOW + 7201)
                    self.assertEqual(len(http.posts), 2)
                finally:
                    store.close()

    async def test_transient_failure_remains_pending_across_restart(self):
        self.http.responses.append(indexnow.HTTPResult(503))
        await self.run_at()
        self.reopen()
        await self.run_at(NOW + 1)
        self.assertEqual(len(self.http.posts), 1)
        await self.run_at(NOW + indexnow.RETRY_SECONDS + 1)
        self.assertEqual(len(self.http.posts), 2)
        self.assertEqual(self.store.due(self.articles, NOW + 86400), [])

    async def test_repeated_server_errors_stop_after_the_bounded_attempt_budget(self):
        self.http.responses.extend(indexnow.HTTPResult(503) for _ in range(indexnow.MAX_ATTEMPTS + 1))
        for attempt in range(indexnow.MAX_ATTEMPTS + 1):
            await self.run_at(NOW + attempt * 86400)
        self.assertEqual(len(self.http.posts), indexnow.MAX_ATTEMPTS)
        self.reopen()
        await self.run_at(NOW + 30 * 86400)
        self.assertEqual(len(self.http.posts), indexnow.MAX_ATTEMPTS)

    async def test_network_timeout_is_retried_without_losing_pending_urls(self):
        self.http.responses.append(TimeoutError("Simulated network timeout"))
        await self.run_at()
        self.reopen()
        await self.run_at(NOW + 1)
        self.assertEqual(len(self.http.posts), 1)
        await self.run_at(NOW + indexnow.RETRY_SECONDS + 1)
        self.assertEqual(len(self.http.posts), 2)
        self.assertEqual(self.http.posts[0][1]["urlList"], self.http.posts[1][1]["urlList"])

    async def test_concurrent_passes_do_not_send_the_same_article_twice(self):
        class YieldingHTTP(FakeHTTP):
            async def get(self, url):
                await asyncio.sleep(0)
                return await super().get(url)

            async def post(self, url, payload):
                await asyncio.sleep(0)
                return await super().post(url, payload)

        http = YieldingHTTP()
        await asyncio.gather(self.run_at(transport=http), self.run_at(transport=http))
        self.assertEqual(len(http.posts), 1)
        self.assertEqual(len(self.posted_urls(http)), 8)

    async def test_interruption_after_post_keeps_durable_cooldown(self):
        self.http.responses.append(asyncio.CancelledError())
        with self.assertRaises(asyncio.CancelledError):
            await self.run_at()
        self.reopen()
        await self.run_at(NOW + 1)
        self.assertEqual(len(self.http.posts), 1)
        await self.run_at(NOW + indexnow.RETRY_SECONDS + 1)
        self.assertEqual(len(self.http.posts), 2)

    async def test_manual_retry_preserves_active_claim_and_can_resume_stale_claim(self):
        self.store.sync(self.articles, NOW)
        pending = self.store.due(self.articles, NOW)
        claimed = self.store.begin_attempt(pending, NOW)
        self.assertEqual(len(claimed), 8)
        before = self.store.rows()
        self.store.retry_failed(NOW + 1)
        self.assertEqual(self.store.rows(), before)
        self.assertEqual(self.store.begin_attempt(pending, NOW + 1), [])
        self.store.retry_failed(NOW + indexnow.RETRY_SECONDS + 1)
        self.assertEqual(len(self.store.due(self.articles, NOW + indexnow.RETRY_SECONDS + 1)), 8)
        self.assertEqual(self.http.posts, [])

    async def test_accepted_batch_is_not_repeated_when_later_batch_fails(self):
        self.http.responses.extend([indexnow.HTTPResult(200), indexnow.HTTPResult(503)])
        with patch.object(indexnow, "BATCH_SIZE", 1):
            await self.run_at()
        accepted = self.http.posts[0][1]["urlList"][0]
        self.reopen()
        retry_http = FakeHTTP()
        await self.run_at(NOW + 86400, transport=retry_http)
        self.assertNotIn(accepted, self.posted_urls(retry_http))
        self.assertEqual(len(set(self.posted_urls()) | set(self.posted_urls(retry_http))), 8)

    async def test_dry_run_reads_state_without_network_or_mutating_it(self):
        await self.run_at()
        before = self.state_path.read_bytes()
        output = io.StringIO()
        with patch.object(indexnow.aiohttp, "ClientSession", side_effect=AssertionError("No network in dry-run")), \
                redirect_stdout(output):
            result = indexnow.main(["--dry-run", "--state", str(self.state_path)])
        self.assertEqual(result, 0)
        report = json.loads(output.getvalue())
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["pending_count"], 0)
        self.assertEqual(self.state_path.read_bytes(), before)


class StateValidationTests(unittest.TestCase):
    def test_existing_empty_corrupt_or_unrelated_database_is_not_reinitialised(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in ("empty", "corrupt", "unrelated"):
                path = Path(directory) / (name + ".sqlite3")
                if name == "empty":
                    path.touch()
                elif name == "corrupt":
                    path.write_bytes(b"not a SQLite database")
                else:
                    with sqlite3.connect(path) as database:
                        database.execute("CREATE TABLE unrelated (value TEXT)")
                before = path.read_bytes()
                with self.subTest(state=name), self.assertRaises((ValueError, sqlite3.DatabaseError)):
                    indexnow.StateStore(path)
                self.assertEqual(path.read_bytes(), before)


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.database = Path(self.temporary.name) / "world.sqlite3"
        self.environment = {
            "INDEXNOW_ENABLED": "1",
            "RAILWAY_ENVIRONMENT_NAME": "production",
            "RAILWAY_GIT_BRANCH": "main",
            "RAILWAY_PUBLIC_DOMAIN": "bractwo.up.railway.app",
            "RAILWAY_VOLUME_MOUNT_PATH": self.temporary.name,
            "PUBLIC_SITE_URL": indexnow.ORIGIN,
        }

    def test_worker_is_disabled_by_default(self):
        app = web.Application()
        self.assertFalse(indexnow.attach_indexnow(app, self.database, env={}))
        self.assertEqual(len(app.cleanup_ctx), 0)
        self.assertFalse((Path(self.temporary.name) / "indexnow.sqlite3").exists())

    def test_only_opted_in_production_main_with_persistent_state_can_activate(self):
        app = web.Application()
        self.assertTrue(indexnow.attach_indexnow(app, self.database, env=self.environment))
        self.assertEqual(len(app.cleanup_ctx), 1)
        for field, value in (("INDEXNOW_ENABLED", "0"),
                             ("RAILWAY_ENVIRONMENT_NAME", "pr-12"),
                             ("RAILWAY_GIT_BRANCH", "codex/indexnow-automation"),
                             ("RAILWAY_PUBLIC_DOMAIN", "preview.up.railway.app"),
                             ("PUBLIC_SITE_URL", "https://example.org"),
                             ("RAILWAY_VOLUME_MOUNT_PATH", "")):
            with self.subTest(field=field):
                app = web.Application()
                env = dict(self.environment, **{field: value})
                self.assertFalse(indexnow.attach_indexnow(app, self.database, env=env))
                self.assertEqual(len(app.cleanup_ctx), 0)


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_transport_posts_utf8_json_and_does_not_follow_redirects(self):
        # A local-only HTTP server verifies the real adapter in addition to the
        # fake used for state-machine tests. No production host is contacted.
        received = []
        redirect_targets = []
        app = web.Application()

        async def submit(request):
            received.append((request.headers["Content-Type"], await request.json()))
            return web.Response(status=202)

        async def redirect(request):
            raise web.HTTPFound("/target")

        async def target(request):
            redirect_targets.append(request.path)
            return web.Response(text="Unexpected redirected content")

        async def repeated_robots(request):
            response = web.Response(text=rendered(PAGES[POLISH_RUNESCAPE]), content_type="text/html",
                                    headers={"Content-Language": "pl"})
            response.headers.add("X-Robots-Tag", "index, follow")
            response.headers.add("X-Robots-Tag", "noindex")
            return response

        app.router.add_post("/indexnow", submit)
        app.router.add_get("/redirect", redirect)
        app.router.add_get("/target", target)
        app.router.add_get("/noindex", repeated_robots)
        async with TestServer(app) as server, ClientSession() as session:
            transport = indexnow.HTTPTransport(session)
            payload = {"urlList": ["https://example.org/żółw"], "host": "example.org"}
            result = await transport.post(str(server.make_url("/indexnow")), payload)
            self.assertEqual(result.status, 202)
            self.assertEqual(received, [("application/json; charset=utf-8", payload)])
            redirected = await transport.get(str(server.make_url("/redirect")))
            self.assertEqual(redirected.status, 302)
            self.assertEqual(redirect_targets, [])
            response = await transport.get(str(server.make_url("/noindex")))
            article = indexnow.snapshot(pages=[PAGES[POLISH_RUNESCAPE]])[POLISH_RUNESCAPE]
            self.assertFalse(indexnow.live_matches(article, response))


if __name__ == "__main__":
    unittest.main()
