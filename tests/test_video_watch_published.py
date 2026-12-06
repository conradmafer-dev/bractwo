"""Public RuneScape pilot, discoverability and isolation of unpublished videos."""
import gzip
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

from aiohttp.test_utils import TestClient, TestServer

from server import seo, video_watch
from server.server import create_app
from tests.test_video_watch_prototype import Document


PUBLISHED_PATHS = {
    "pl": "/wideo/runescape-powrot-oficjalny-film",
    "en": "/en/videos/runescape-returning-players-official-video",
    "es": "/es/videos/volver-a-runescape-video-oficial",
    "pt-BR": "/pt-br/videos/voltar-ao-runescape-video-oficial",
}


class WatchPublishedHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.origin = "https://example.org"
        with patch.dict("os.environ", {"PUBLIC_SITE_URL": self.origin}):
            self.client = TestClient(TestServer(create_app(":memory:")))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_four_published_pages_are_indexable_with_complete_video_metadata(self):
        self.assertEqual({page.path for page in video_watch.PUBLISHED_WATCH_PAGES},
                         set(PUBLISHED_PATHS.values()))
        self.assertEqual(set(video_watch.PUBLISHED_PAGE_BY_PATH), set(PUBLISHED_PATHS.values()))
        for language, path in PUBLISHED_PATHS.items():
            with self.subTest(path=path):
                response = await self.client.get(path + "?utm_source=test", headers={"Host": "untrusted.invalid"})
                self.assertEqual(response.status, 200)
                self.assertEqual(response.content_type, "text/html")
                self.assertEqual(response.headers["Content-Language"], language)
                self.assertNotIn("X-Robots-Tag", response.headers)
                self.assertNotIn("no-store", response.headers.get("Cache-Control", ""))
                source = await response.text()
                document = Document(source)
                self.assertEqual(document.find("html")[0]["lang"], language)
                self.assertEqual(len(document.find("h1")), 1)
                robots = document.find("meta", name="robots")
                self.assertEqual(len(robots), 1)
                self.assertNotIn("noindex", robots[0]["content"])
                self.assertIn("index", robots[0]["content"].split(", "))
                self.assertEqual(document.find("link", rel="canonical"),
                                 [{"rel": "canonical", "href": self.origin + path}])
                self.assertEqual({tag["hreflang"]: tag["href"] for tag in document.find("link", rel="alternate")},
                                 {tag: self.origin + target for tag, target in PUBLISHED_PATHS.items()})
                self.assertEqual(len(document.find("iframe")), 1)
                iframe = document.find("iframe")[0]
                self.assertEqual(iframe["src"], "https://www.youtube-nocookie.com/embed/Xxy5QE9gJ0o")
                self.assertEqual(iframe["loading"], "eager")
                self.assertLess(source.index("<iframe"), source.index("<h2"))
                self.assertEqual(len(document.schemas), 1)
                graph = document.schemas[0]["@graph"]
                videos = [item for item in graph if item["@type"] == "VideoObject"]
                self.assertEqual(len(videos), 1)
                video = videos[0]
                webpage = next(item for item in graph if item["@type"] == "WebPage")
                self.assertEqual(webpage["url"], self.origin + path)
                self.assertEqual(webpage["mainEntity"], {"@id": video["@id"]})
                self.assertEqual(video["mainEntityOfPage"], {"@id": webpage["@id"]})
                self.assertEqual(video["embedUrl"], iframe["src"])
                self.assertEqual(video["uploadDate"], "2026-12-02T05:07:16-08:00")
                self.assertEqual(video["duration"], "PT20M27S")
                self.assertEqual(video["author"]["name"], "RuneScape")
                self.assertEqual(video["thumbnailUrl"], "https://i.ytimg.com/vi/Xxy5QE9gJ0o/hqdefault.jpg")
                self.assertEqual(video["description"], document.find("meta", name="description")[0]["content"])
                self.assertIn(video["name"], "".join(document.text))
                self.assertIn(video["description"], "".join(document.text))
                self.assertNotIn("contentUrl", video)
                self.assertNotIn("inLanguage", video)
                self.assertEqual(document.find("link", rel="stylesheet")[0]["href"], "/video-watch.css")
                page = video_watch.PUBLISHED_PAGE_BY_PATH[path]
                self.assertEqual(len(document.find("a", href=page.guide_path)), 1)
                for draft in (item for item in video_watch.WATCH_PAGES if item.key.startswith("vampir")):
                    self.assertNotIn(draft.path, source)

    async def test_unpublished_vampir_routes_and_aliases_remain_404(self):
        draft_pages = [page for page in video_watch.WATCH_PAGES if page.key.startswith("vampir")]
        self.assertEqual(len(draft_pages), 8)
        for page in draft_pages:
            for suffix in ("", "/", ".html"):
                with self.subTest(path=page.path + suffix):
                    response = await self.client.get(page.path + suffix, allow_redirects=False)
                    self.assertEqual(response.status, 404)
                    self.assertIn("noindex", response.headers["X-Robots-Tag"])

    async def test_published_aliases_permanently_redirect_preserving_query(self):
        for path in PUBLISHED_PATHS.values():
            for suffix in ("/", ".html"):
                with self.subTest(path=path + suffix):
                    response = await self.client.get(path + suffix + "?utm_source=test", allow_redirects=False)
                    self.assertEqual(response.status, 301)
                    self.assertEqual(response.headers["Location"], path + "?utm_source=test")

    async def test_public_video_sitemap_advertises_exactly_the_four_published_urls(self):
        robots = await self.client.get("/robots.txt")
        self.assertEqual(robots.status, 200)
        advertised = [line.partition(": ")[2] for line in (await robots.text()).splitlines()
                      if line.startswith("Sitemap: ")]
        self.assertEqual(set(advertised), {self.origin + "/sitemap.xml", self.origin + "/video-sitemap.xml"})
        response = await self.client.get("/video-sitemap.xml", headers={"Host": "untrusted.invalid"})
        self.assertEqual(response.status, 200)
        self.assertEqual(response.content_type, "application/xml")
        self.assertNotIn("X-Robots-Tag", response.headers)
        root = ET.fromstring(await response.text())
        self.assertEqual(len(root), 4)
        self.assertEqual({node.findtext("{*}loc") for node in root},
                         {self.origin + path for path in PUBLISHED_PATHS.values()})
        for node in root:
            path = urlsplit(node.findtext("{*}loc")).path
            page = video_watch.PUBLISHED_PAGE_BY_PATH[path]
            self.assertEqual(len(node.findall("{*}video")), 1)
            self.assertEqual(node.findtext("{*}video/{*}player_loc"), page.video.embed_url)
            self.assertEqual(node.findtext("{*}video/{*}thumbnail_loc"), page.video.thumbnail_url)
            self.assertEqual(node.findtext("{*}video/{*}publication_date"), page.video.upload_date)
            self.assertEqual(node.findtext("{*}video/{*}duration"), "1227")
            self.assertEqual(node.findtext("{*}video/{*}title"), page.title)
            self.assertEqual(node.findtext("{*}video/{*}description"), page.description)
            self.assertIsNone(node.find("{*}video/{*}content_loc"))
            self.assertEqual({link.attrib["hreflang"]: link.attrib["href"] for link in node.findall("{*}link")},
                             {tag: self.origin + target for tag, target in PUBLISHED_PATHS.items()})
            self.assertEqual((await self.client.head(path)).status, 200)
        # Existing documents keep their own sitemap and canonical URLs. The new
        # sitemap is advertised separately; drafts are in neither public file.
        existing = ET.fromstring(await (await self.client.get("/sitemap.xml")).text())
        existing_urls = {node.findtext("{*}loc") for node in existing}
        self.assertEqual(existing_urls, {self.origin + page.path for page in seo.PUBLIC_PAGES})
        self.assertFalse(existing_urls.intersection(self.origin + path for path in PUBLISHED_PATHS.values()))

    async def test_guides_and_indexes_link_only_to_published_video_in_their_language(self):
        draft_paths = {page.path for page in video_watch.WATCH_PAGES if page.key.startswith("vampir")}
        for page in seo.PUBLIC_PAGES:
            with self.subTest(path=page.path):
                source = await (await self.client.get(page.path)).text()
                document = Document(source)
                links = [tag.get("href") for tag in document.find("a")]
                self.assertFalse(draft_paths.intersection(links))
                expected = video_watch.PUBLISHED_PAGE_BY_PATH[PUBLISHED_PATHS[page.language]]
                eligible = page.path in (expected.guide_path, seo.BLOG_INDEXES[page.language].path)
                actual = [path for path in links if path in PUBLISHED_PATHS.values()]
                self.assertEqual(actual, [expected.path] if eligible else [])
                self.assertEqual(document.find("link", rel="canonical")[0]["href"], self.origin + page.path)

    async def test_watch_resources_support_head_compression_and_conditional_cache(self):
        for path in (*PUBLISHED_PATHS.values(), "/video-sitemap.xml"):
            with self.subTest(path=path):
                plain = await self.client.get(path, headers={"Accept-Encoding": "identity"})
                source = await plain.read()
                self.assertEqual(plain.status, 200)
                self.assertNotIn("Content-Encoding", plain.headers)
                compressed = await self.client.get(path, headers={"Accept-Encoding": "gzip"}, auto_decompress=False)
                self.assertEqual(compressed.headers["Content-Encoding"], "gzip")
                self.assertEqual(gzip.decompress(await compressed.read()), source)
                self.assertEqual(compressed.headers["ETag"], plain.headers["ETag"])
                head = await self.client.head(path, headers={"Accept-Encoding": "identity"})
                self.assertEqual(head.status, 200)
                self.assertEqual(await head.read(), b"")
                self.assertEqual(head.headers["ETag"], plain.headers["ETag"])
                self.assertEqual(int(head.headers["Content-Length"]), len(source))
                cached = await self.client.get(path, headers={"If-None-Match": plain.headers["ETag"]})
                self.assertEqual(cached.status, 304)
                self.assertEqual(await cached.read(), b"")
                self.assertNotIn("X-Robots-Tag", head.headers)
                self.assertNotIn("X-Robots-Tag", cached.headers)
                if path in video_watch.PUBLISHED_PAGE_BY_PATH:
                    language = video_watch.PUBLISHED_PAGE_BY_PATH[path].language
                    self.assertEqual(head.headers["Content-Language"], language)
                    self.assertEqual(cached.headers["Content-Language"], language)
        style = await self.client.get("/video-watch.css")
        self.assertEqual(style.status, 200)
        self.assertEqual(style.content_type, "text/css")
        self.assertIn(".watch-video", await style.text())


if __name__ == "__main__":
    unittest.main()
