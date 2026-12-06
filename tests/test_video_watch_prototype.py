"""Watch-page rendering contracts and noindex preview HTTP delivery."""
from dataclasses import replace
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

from aiohttp.test_utils import TestClient, TestServer

from server import seo
from server.blog_video import VIDEOS
from server.video_watch import (
    LABELS, LANGUAGES, PAGE_BY_PATH, WATCH_PAGES, alternatives,
    _read_content, duration_seconds, render_watch_page, structured_data, video_sitemap,
)
from tools.preview_video_watch import create_preview_app, export_prototype


class Document(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.tags = []
        self.schemas = []
        self.text = []
        self._schema = None
        self.feed(source)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        self.tags.append((tag, attrs))
        if tag == "script" and attrs.get("type") == "application/ld+json":
            self._schema = ""

    def handle_data(self, data):
        if self._schema is not None:
            self._schema += data
        else:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._schema is not None:
            self.schemas.append(json.loads(self._schema))
            self._schema = None

    def find(self, tag, **attributes):
        return [attrs for name, attrs in self.tags
                if name == tag and all(attrs.get(key) == value for key, value in attributes.items())]


class WatchRenderingTests(unittest.TestCase):
    def test_twelve_complete_pages_use_unique_paths_titles_and_descriptions(self):
        self.assertEqual(len(WATCH_PAGES), 12)
        self.assertEqual({page.key for page in WATCH_PAGES}, {"runescape_return", "vampir_carnage", "vampir_akasha"})
        for field in ("path", "title", "description"):
            self.assertEqual(len({getattr(page, field) for page in WATCH_PAGES}), 12, field)
        for key in VIDEOS:
            self.assertEqual({page.language for page in WATCH_PAGES if page.key == key}, set(LANGUAGES))

    def test_viewing_notes_reject_a_string_instead_of_a_list(self):
        source = Path(__file__).resolve().parents[1] / "server" / "video_watch_content.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        data["videos"]["runescape_return"]["pl"]["watch_for"] = "A sentence is not a list of viewing notes"
        with patch("server.video_watch.Path.read_text", return_value=json.dumps(data)):
            with self.assertRaisesRegex(ValueError, "Missing viewing notes"):
                _read_content()

    def test_one_eager_visible_player_is_the_main_entity_of_each_page(self):
        for page in WATCH_PAGES:
            with self.subTest(path=page.path):
                html = render_watch_page(page)
                doc = Document(html)
                self.assertEqual(len(doc.find("h1")), 1)
                self.assertEqual(len(doc.find("iframe")), 1)
                self.assertEqual(len(doc.find("video")), 0)
                iframe = doc.find("iframe")[0]
                self.assertEqual(iframe["src"], page.video.embed_url)
                self.assertEqual(iframe["loading"], "eager")
                self.assertNotIn("data-src", iframe)
                self.assertNotIn("autoplay", iframe["src"])
                self.assertNotIn("autoplay", iframe["allow"])
                self.assertIn("allowfullscreen", iframe)
                self.assertEqual(iframe["referrerpolicy"], "strict-origin-when-cross-origin")
                self.assertLess(html.index("<iframe"), html.index('class="watch-description"'))
                self.assertLess(html.index("<iframe"), html.index("<h2"))
                self.assertEqual(doc.find("script", src="/video-loader.js"), [])
                self.assertEqual(len(doc.schemas), 1)
                graph = doc.schemas[0]["@graph"]
                videos = [item for item in graph if item["@type"] == "VideoObject"]
                self.assertEqual(len(videos), 1)
                video = videos[0]
                webpage = next(item for item in graph if item["@type"] == "WebPage")
                self.assertEqual(webpage["mainEntity"], {"@id": video["@id"]})
                self.assertEqual(video["mainEntityOfPage"], {"@id": webpage["@id"]})
                self.assertEqual(video["embedUrl"], iframe["src"])
                self.assertEqual(video["name"], page.title)
                self.assertEqual(video["description"], page.description)
                self.assertIn(page.title, "".join(doc.text))
                self.assertIn(page.description, "".join(doc.text))

    def test_source_metadata_remains_original_across_translations(self):
        expected = {
            "runescape_return": ("2026-12-02T05:07:16-08:00", "PT20M27S", "RuneScape"),
            "vampir_carnage": ("2026-08-26T18:58:37-07:00", "PT0M44S", "VAMPIR"),
            "vampir_akasha": ("2026-08-30T18:59:09-07:00", "PT0M45S", "VAMPIR"),
        }
        for page in WATCH_PAGES:
            with self.subTest(path=page.path):
                doc = Document(render_watch_page(page))
                graph = doc.schemas[0]["@graph"]
                video = next(item for item in graph if item["@type"] == "VideoObject")
                webpage = next(item for item in graph if item["@type"] == "WebPage")
                upload, duration, author = expected[page.key]
                self.assertEqual(video["uploadDate"], upload)
                self.assertEqual(video["duration"], duration)
                self.assertEqual(video["author"]["name"], author)
                self.assertEqual(video["thumbnailUrl"], page.video.thumbnail_url)
                self.assertEqual(video["alternateName"], page.video.name)
                self.assertEqual(doc.find("time")[0]["datetime"], upload)
                self.assertIn(page.video.duration_label, "".join(doc.text))
                for field in ("contentUrl", "inLanguage", "transcript", "hasPart", "publisher", "datePublished"):
                    self.assertNotIn(field, video, field)
                for field in ("datePublished", "dateModified"):
                    self.assertNotIn(field, webpage, field)
                self.assertEqual(doc.find("meta", property="article:published_time"), [])
                self.assertIn(LABELS[page.language]["version"], "".join(doc.text))

    def test_shared_source_updates_schema_visible_markup_and_sitemap(self):
        page = next(page for page in WATCH_PAGES if page.key == "vampir_carnage")
        updated = replace(page.video, upload_date="2026-08-26T19:00:00-07:00", duration="PT0M46S", duration_label="0:46")
        with patch.dict(VIDEOS, {page.key: updated}):
            html = render_watch_page(page)
            video = next(item for item in structured_data(page)["@graph"] if item["@type"] == "VideoObject")
            self.assertIn(updated.upload_date, html)
            self.assertIn(updated.duration_label, html)
            self.assertEqual(video["duration"], updated.duration)
            root = ET.fromstring(video_sitemap(pages=WATCH_PAGES))
            node = next(url for url in root if url.findtext("{*}loc") == seo.DEFAULT_ORIGIN + page.path)
            self.assertEqual(node.findtext("{*}video/{*}publication_date"), updated.upload_date)
            self.assertEqual(node.findtext("{*}video/{*}duration"), "46")

    def test_canonicals_reciprocal_hreflang_and_localized_navigation(self):
        origin = "https://example.org"
        public = {page.path: page for page in seo.PUBLIC_PAGES}
        for page in WATCH_PAGES:
            with self.subTest(path=page.path):
                doc = Document(render_watch_page(page, origin))
                self.assertEqual(doc.find("html")[0]["lang"], page.language)
                canonical = doc.find("link", rel="canonical")
                self.assertEqual([link["href"] for link in canonical], [origin + page.path])
                links = {link["hreflang"]: link["href"] for link in doc.find("link", rel="alternate")}
                self.assertEqual(set(links), set(LANGUAGES))
                self.assertEqual(links[page.language], origin + page.path)
                for language, target in alternatives(page).items():
                    target_page = PAGE_BY_PATH[target]
                    self.assertEqual(target_page.key, page.key)
                    self.assertEqual(target_page.language, language)
                    self.assertEqual(alternatives(target_page), alternatives(page))
                    self.assertEqual(links[language], origin + target)
                self.assertEqual(public[page.guide_path].language, page.language)
                self.assertEqual(len(doc.find("a", href=page.guide_path)), 1)
                self.assertEqual(len(doc.find("a", href=page.video.source_url)), 1)
                self.assertEqual(len(doc.find("a", href=page.video.watch_url)), 1)
                webpage = next(item for item in doc.schemas[0]["@graph"] if item["@type"] == "WebPage")
                self.assertEqual(webpage["inLanguage"], seo.PUBLIC_LANGUAGES[page.language].tag)

    def test_video_social_metadata_uses_real_thumbnail_and_player(self):
        for page in WATCH_PAGES:
            doc = Document(render_watch_page(page))
            values = {tag["property"]: tag["content"] for tag in doc.find("meta") if "property" in tag}
            self.assertEqual(values["og:type"], "video.other")
            self.assertEqual(values["og:image"], page.video.thumbnail_url)
            self.assertEqual(values["og:video"], page.video.embed_url)
            self.assertEqual(values["og:video:type"], "text/html")
            self.assertEqual(values["og:description"], page.description)
            self.assertEqual(doc.find("meta", name="twitter:card")[0]["content"], "summary_large_image")

    def test_preview_default_and_explicit_release_render_have_distinct_robots(self):
        page = WATCH_PAGES[0]
        preview = Document(render_watch_page(page))
        candidate = Document(render_watch_page(page, indexable=True))
        self.assertIn("noindex", preview.find("meta", name="robots")[0]["content"])
        self.assertNotIn("noindex", candidate.find("meta", name="robots")[0]["content"])
        self.assertEqual(preview.schemas, candidate.schemas)
        self.assertEqual(preview.find("link", rel="canonical"), candidate.find("link", rel="canonical"))

    def test_editorial_text_cannot_escape_html_attributes_or_json_script(self):
        attack = '</script><script>alert("test")</script> & <b>title</b>'
        page = replace(WATCH_PAGES[0], title=attack, description=attack, context=attack, watch_for=(attack,))
        html = render_watch_page(page)
        doc = Document(html)
        self.assertEqual(len(doc.find("script")), 1)
        self.assertEqual(len(doc.find("b")), 0)
        self.assertNotIn('<script>alert("test")', html)
        self.assertEqual(doc.find("iframe")[0]["title"], attack)
        self.assertEqual(doc.find("meta", name="description")[0]["content"], attack)
        self.assertEqual(doc.schemas[0]["@graph"][1]["name"], attack)

    def test_draft_video_sitemap_contains_only_watch_pages_and_real_player_facts(self):
        root = ET.fromstring(video_sitemap("https://example.org", pages=WATCH_PAGES))
        expected_seconds = {"runescape_return": 1227, "vampir_carnage": 44, "vampir_akasha": 45}
        self.assertEqual(len(root), 12)
        self.assertEqual([node.findtext("{*}loc") for node in root], ["https://example.org" + page.path for page in WATCH_PAGES])
        for node, page in zip(root, WATCH_PAGES):
            with self.subTest(path=page.path):
                self.assertIsNone(node.find("{*}lastmod"))
                videos = node.findall("{*}video")
                self.assertEqual(len(videos), 1)
                video = videos[0]
                self.assertEqual(video.findtext("{*}title"), page.title)
                self.assertEqual(video.findtext("{*}description"), page.description)
                self.assertEqual(video.findtext("{*}thumbnail_loc"), page.video.thumbnail_url)
                self.assertEqual(video.findtext("{*}player_loc"), page.video.embed_url)
                self.assertEqual(video.findtext("{*}publication_date"), page.video.upload_date)
                self.assertEqual(int(video.findtext("{*}duration")), expected_seconds[page.key])
                self.assertIsNone(video.find("{*}content_loc"))
                self.assertEqual({link.attrib["hreflang"] for link in node.findall("{*}link")}, set(LANGUAGES))
                self.assertLessEqual(len(video.findtext("{*}title")), 100)
                self.assertLessEqual(len(video.findtext("{*}description")), 2048)

    def test_sitemap_escapes_text_and_rejects_bad_durations(self):
        original = WATCH_PAGES[0]
        changed = replace(original, title="RuneScape & VAMPIR <test>", description="A & B < C")
        root = ET.fromstring(video_sitemap(pages=(changed, *WATCH_PAGES[1:])))
        self.assertEqual(root[0].findtext("{*}video/{*}title"), changed.title)
        self.assertEqual(root[0].findtext("{*}video/{*}description"), changed.description)
        for value in ("PT", "0:44", "PT0S", "PT9H", "garbage"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                duration_seconds(value)

    def test_export_preserves_noindex_and_has_all_pages_and_style(self):
        with tempfile.TemporaryDirectory() as directory:
            exported = export_prototype(directory)
            self.assertTrue((exported / "index.html").is_file())
            self.assertTrue((exported / "video-watch.css").is_file())
            readme = (exported / "README.md").read_text(encoding="utf-8")
            self.assertIn("index.html", readme)
            self.assertIn("153", readme)
            self.assertIn("python -m http.server 8765 --bind 127.0.0.1 --directory .", readme)
            self.assertEqual(len(ET.parse(exported / "video-sitemap.xml").getroot()), 12)
            for page in WATCH_PAGES:
                doc = Document((exported / page.path.lstrip("/") / "index.html").read_text(encoding="utf-8"))
                self.assertIn("noindex", doc.find("meta", name="robots")[0]["content"])
                self.assertEqual(len(doc.find("a", href=seo.DEFAULT_ORIGIN + page.guide_path)), 1)
                self.assertEqual(doc.find("link", rel="canonical")[0]["href"], seo.DEFAULT_ORIGIN + page.path)
                self.assertEqual({tag["href"] for tag in doc.find("link", rel="alternate")},
                                 {seo.DEFAULT_ORIGIN + path for path in alternatives(page).values()})
                self.assertEqual(doc.schemas, Document(render_watch_page(page)).schemas)
                self.assertIn(seo.DEFAULT_ORIGIN + page.path, readme)

    def test_every_local_export_link_and_stylesheet_resolves_from_its_html_file(self):
        with tempfile.TemporaryDirectory() as directory:
            exported = export_prototype(directory)
            html_files = list(exported.rglob("*.html"))
            self.assertEqual(len(html_files), 13)
            for html_file in html_files:
                with self.subTest(path=html_file.relative_to(exported)):
                    doc = Document(html_file.read_text(encoding="utf-8"))
                    for tag in (*doc.find("a"), *doc.find("link")):
                        url = tag.get("href", "")
                        parsed = urlsplit(url)
                        if parsed.scheme or parsed.netloc or not parsed.path:
                            continue
                        self.assertFalse(parsed.path.startswith("/"), url)
                        target = (html_file.parent / unquote(parsed.path)).resolve()
                        self.assertTrue(target.is_relative_to(exported), url)
                        self.assertTrue(target.is_file(), f"{html_file}: {url}")
                    stylesheet = doc.find("link", rel="stylesheet")[0]["href"]
                    self.assertEqual((html_file.parent / stylesheet).resolve(), exported / "video-watch.css")


class WatchPreviewHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.origin = "https://example.org"
        self.client = TestClient(TestServer(create_preview_app(self.origin)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_all_twelve_routes_are_noindex_and_ignore_request_host(self):
        for page in WATCH_PAGES:
            with self.subTest(path=page.path):
                response = await self.client.get(page.path + "?utm_source=preview", headers={"Host": "untrusted.invalid"})
                self.assertEqual(response.status, 200)
                self.assertEqual(response.content_type, "text/html")
                self.assertEqual(response.headers["Content-Language"], page.language)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertIn("noindex", response.headers["X-Robots-Tag"])
                doc = Document(await response.text())
                self.assertEqual(doc.find("link", rel="canonical")[0]["href"], self.origin + page.path)
                self.assertIn("noindex", doc.find("meta", name="robots")[0]["content"])
                head = await self.client.head(page.path)
                self.assertIn("noindex", head.headers["X-Robots-Tag"])

    async def test_local_guides_and_indexes_have_localized_return_links_without_changing_source(self):
        pages = {page.path: page for page in seo.PUBLIC_PAGES}
        paths = {watch.guide_path for watch in WATCH_PAGES} | {index.path for index in seo.BLOG_INDEXES.values()}
        for path in paths:
            response = await self.client.get(path)
            self.assertEqual(response.status, 200)
            self.assertIn("noindex", response.headers["X-Robots-Tag"])
            doc = Document(await response.text())
            self.assertIn("noindex", doc.find("meta", name="robots")[0]["content"])
            language = pages[path].language
            links = {link["href"] for link in doc.find("a")}
            self.assertTrue({page.path for page in WATCH_PAGES if page.language == language} <= links)

    async def test_preview_index_assets_sitemap_and_unknown_routes(self):
        index = await self.client.get("/")
        self.assertEqual(index.status, 200)
        links = {link["href"] for link in Document(await index.text()).find("a")}
        self.assertTrue(set(PAGE_BY_PATH) <= links)
        style = await self.client.get("/video-watch.css")
        self.assertEqual(style.content_type, "text/css")
        self.assertIn("noindex", style.headers["X-Robots-Tag"])
        sitemap = await self.client.get("/video-sitemap.xml")
        self.assertEqual(sitemap.content_type, "application/xml")
        self.assertIn("noindex", sitemap.headers["X-Robots-Tag"])
        self.assertEqual(len(ET.fromstring(await sitemap.text())), 12)
        robots = await self.client.get("/robots.txt")
        self.assertNotIn("Sitemap:", await robots.text())
        for path in ("/wideo/missing", "/en/videos/missing", "/sitemap.xml", "/server/video_watch_content.json", "/run.py"):
            response = await self.client.get(path)
            self.assertEqual(response.status, 404, path)
            self.assertIn("noindex", response.headers["X-Robots-Tag"])



if __name__ == "__main__":
    unittest.main()
