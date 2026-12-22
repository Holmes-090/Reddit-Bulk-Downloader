"""Offline regression tests. No browser accounts or web requests required."""
import base64
from email.message import EmailMessage
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory, gettempdir
import unittest
from unittest.mock import patch

import requests

import archive
from Bulk_Downloader import collect, run_job
from posts import Post, read_file, reddit_post, x_page


def noop(*args):
    pass


def response(value, status=200, url="https://v.redd.it/id/DASHPlaylist.mpd"):
    r = requests.Response()
    r.status_code = status
    r.url = url
    r.raw = BytesIO(value if isinstance(value, bytes) else json.dumps(value).encode())
    return r


class Imports(unittest.TestCase):
    def test_saved_export(self):
        example = {"format": "reddit-saved-export", "items": [
            {"id": "sample", "title": "Album", "gallery": {"slides": 3}, "media": [
                {"kind": "gallery_item", "index": 0, "url": "https://i.redd.it/a.jpg"},
                {"kind": "gallery_item", "index": 2, "url": "https://i.redd.it/c.png"}]},
            {"id": "single", "content_href": "https://www.reddit.com/media?url=https%3A%2F%2Fi.redd.it%2Fa.gif"}
        ]}
        with TemporaryDirectory() as folder:
            file = Path(folder) / "posts.json"
            file.write_text(json.dumps(example))
            album, single = read_file(file)
            self.assertEqual(album.media, [["https://i.redd.it/a.jpg"], [], ["https://i.redd.it/c.png"]])
            self.assertEqual(single.media, [["https://i.redd.it/a.gif"]])

    def test_fixture(self):
        file = Path(__file__).parent / "fixtures" / "reddit_saved.html"
        html = file.read_text(encoding="utf8")
        mime = EmailMessage()
        mime.set_content(html, subtype="html", cte="quoted-printable")
        mime.make_related()
        with TemporaryDirectory() as folder:
            doc = Path(folder) / "test.mhtml"
            doc.write_bytes(mime.as_bytes())
            self.assertEqual(list(read_file(file)), list(read_file(doc)))
        posts = {p.title: p.media for p in read_file(file)}
        self.assertEqual(len(posts), 9)
        self.assertEqual(posts["Gallery complete"][1][-1], "https://preview.redd.it/g2.jpg?width=1080&s=c")
        self.assertEqual(posts["Gallery lazy"][-1], [])
        self.assertEqual(posts["Crosspost"], [["https://i.redd.it/orig11.jpg"]])
        self.assertFalse(posts["Text post"])
        self.assertFalse(posts["External link"])
        self.assertIn("DASHPlaylist.mpd", posts["Reddit video"][0][0])

    def test_browser_capture(self):
        legacy = dict(id_str="909", full_text="X post https://t.co/link",
                      extended_entities={"media": [{"type": "animated_gif", "video_info": {"variants": [
                          {"content_type": "video/mp4", "url": "https://video.twimg.com/gif.mp4?tag=1"}
                      ]}}, {"type": "photo", "url": "https://t.co/link",
                            "media_url_https": "https://pbs.twimg.com/media/abc.jpg"}]})
        entry = {"entryId": "tweet-909", "content": {"itemContent": {
            "tweet_results": {"result": {"legacy": legacy}}}}}
        data = {"data": {"bookmark_timeline_v2": {"timeline": {"instructions": [{"entries": [entry]}]}}}}
        x = {"request": {"url": "https://x.com/i/api/graphql/example/Bookmarks?test=1"},
             "response": {"content": {"text": json.dumps(data)}}}
        html = b'<shreddit-post id="t3_abc" post-title="Example" content-href="https://i.redd.it/m.gif"/>'
        r = {"request": {"url": "https://www.reddit.com/user/example/saved/"},
             "response": {"content": {"encoding": "base64", "text": base64.b64encode(html).decode()}}}
        other = {"request": {"url": "https://www.reddit.com/r/popular/"},
                 "response": {"content": {"text": '<shreddit-post id="t3_unrelated"/>'}}}
        with TemporaryDirectory() as folder:
            file = Path(folder) / "test.har"
            file.write_text(json.dumps({"log": {"entries": [x, r, r, other]}}))
            posts = collect(file, 0, noop)
            self.assertEqual([p.title for p in posts], ["X post", "Example"])
            self.assertEqual(posts[0].media[0], ["https://video.twimg.com/gif.mp4?tag=1"])
            self.assertEqual(posts[0].media[1][0], "https://pbs.twimg.com/media/abc?format=jpg&name=orig")
            self.assertEqual(posts[1].media, [["https://i.redd.it/m.gif"]])

    def test_x_bookmark_timeline(self):
        def entry(key, result):
            return {"entry_id": key, "content": {"itemContent": {"tweet_results": {"result": result}}}}

        video = {"type": "video", "video_info": {"variants": [
            {"content_type": "application/x-mpegURL", "url": "https://video.twimg.com/a.m3u8"},
            {"content_type": "video/mp4", "url": "https://video.twimg.com/small.mp4", "bitrate": 10},
            {"content_type": "video/mp4", "url": "https://video.twimg.com/large.mp4?tag=1", "bitrate": 20}
        ]}}
        photo = {"type": "photo", "media_url_https": "https://pbs.twimg.com/media/abc.jpg"}
        tweet = {"rest_id": "101", "details": {"full_text": "A day out https://t.co/example"},
                 "legacy": {"lang": "en"}, "media_entities2": [photo, video]}
        entries = [entry("tweet-101", tweet),
                   entry("tweet-102", {"__typename": "TweetWithVisibilityResults",
                                       "tweet": {"rest_id": "102", "media_entities2": [video]}}),
                   entry("tweet-103", {"rest_id": "103", "details": {"full_text": "Text only"}}),
                   entry("tweet-104", {"__typename": "TweetUnavailable"}),
                   entry("cursor-bottom", tweet)]
        data = {"data": {"bookmark_timeline_v2": {"timeline": {"instructions": [{"entries": entries}]}}}}
        request = {"url": "https://x.com/i/api/graphql/example/BookmarkTimeline?test=1"}
        capture = {"request": request, "response": {"content": {"text": json.dumps(data)}}}
        empty = {"request": request, "response": {"content": {}}}
        unrelated = {"request": {"url": "https://x.com/i/api/graphql/example/HomeTimeline"},
                     "response": capture["response"]}
        with TemporaryDirectory() as folder:
            file = Path(folder) / "example.har"
            file.write_text(json.dumps({"log": {"entries": [empty, capture, unrelated]}}))
            posts = list(read_file(file))
        self.assertEqual([p.key for p in posts], ["x-101", "x-102", "x-103"])
        self.assertEqual(posts[0].title, "A day out")
        self.assertEqual(posts[0].media[0][0], "https://pbs.twimg.com/media/abc?format=jpg&name=orig")
        self.assertEqual(posts[0].media[1][0], "https://video.twimg.com/large.mp4?tag=1")
        self.assertEqual(posts[1].media, [posts[0].media[1]])
        self.assertEqual(posts[2].media, [])

    def test_reddit_order_and_urls(self):
        post = reddit_post(dict(id="123", title="A &amp; B", is_gallery=True,
            gallery_data={"items": [{"media_id": "b"}, {"media_id": "a"}]},
            media_metadata={"a": {"s": {"u": "https://preview.redd.it/title-v0-pic.png?w=1&amp;s=2"}},
                            "b": {"s": {"gif": "https://i.redd.it/b.gif"}}}))
        self.assertEqual(post.title, "A & B")
        self.assertEqual(post.media, [["https://i.redd.it/b.gif"],
                         ["https://i.redd.it/pic.png", "https://preview.redd.it/title-v0-pic.png?w=1&s=2"]])

    def test_x_expanded(self):
        page = {"data": [{"id": "4", "text": "", "attachments": {"media_keys": ["b", "a"]}}],
                "includes": {"media": [
                    {"media_key": "a", "type": "photo", "url": "https://pbs.twimg.com/media/a.jpg"},
                    {"media_key": "b", "type": "video", "variants": [
                        {"bit_rate": 1, "url": "https://video.twimg.com/small.mp4", "content_type": "video/mp4"},
                        {"bit_rate": 2, "url": "https://video.twimg.com/big.mp4", "content_type": "video/mp4"}]}]}}
        post = next(x_page(page))
        self.assertEqual(post.title, "x-4")
        self.assertTrue(post.media[0][0].endswith("big.mp4"))
        self.assertTrue(post.media[1][0].endswith("format=jpg&name=orig"))


class LocalJobs(unittest.TestCase):
    @patch("requests.sessions.Session.request")
    def test_limit_and_duplicates(self, request):
        data = {"format": "reddit-saved-export", "items": [
            {"id": "a", "title": "First"},
            {"id": "a", "title": "First", "content_href": "https://i.redd.it/photo.jpg"},
            {"id": "b", "title": "Second"},
            {"id": "c", "title": "Third"}]}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "posts.json"
            path.write_text(json.dumps(data))
            batch = collect(path, 2, noop)
            self.assertEqual([post.key for post in batch], ["reddit-a", "reddit-b"])
            self.assertEqual(batch[0].media, [["https://i.redd.it/photo.jpg"]])
            self.assertEqual(len(collect(path, 0, noop)), 3)
        request.assert_not_called()

    @patch("requests.sessions.Session.request")
    def test_empty_or_malformed_capture(self, request):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "empty.har"
            for data, message in [('{"log":{"entries":[]}}', "No posts recognized"),
                                  ("broken", "Could not read")]:
                path.write_text(data)
                logs = []
                run_job(path, 0, folder, noop, logs.append, noop)
                self.assertIn(message, logs[-1])
        request.assert_not_called()

    @patch("archive.requests.get")
    def test_export_to_folder(self, get):
        data = {"data": [{"id": "1", "text": "Photo", "attachments": {"media_keys": ["m"]}}],
                "includes": {"media": [{"media_key": "m", "type": "photo",
                                        "url": "https://pbs.twimg.com/media/one.jpg"}]}}
        get.return_value = response(b"\xff\xd8\xff" + bytes(32))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "bookmarks.json"
            path.write_text(json.dumps(data))
            for _ in range(2):
                run_job(path, 0, folder, noop, noop, noop)
            self.assertTrue((Path(folder) / "Photo" / "Photo.jpg").is_file())
        get.assert_called_once()
        self.assertEqual(get.call_args.args[0], "https://pbs.twimg.com/media/one?format=jpg&name=orig")
        self.assertNotIn("Authorization", get.call_args.kwargs["headers"])


class Files(unittest.TestCase):
    @patch("archive.requests.get")
    def test_redirect_validation(self, get):
        redirect = response({}, 302)
        redirect.headers["Location"] = "https://localhost/other"
        get.return_value = redirect
        with TemporaryDirectory() as folder:
            self.assertIsNone(archive.download(["https://i.redd.it/a.jpg"], Path(folder), noop, noop))
            self.assertEqual(get.call_count, 1)

    def test_validation(self):
        for url in ("https://i.redd.it.evil.com/foo.jpg", "https://i.redd.it@localhost/x",
                    "http://i.redd.it/a.jpg", "https://127.0.0.1/"):
            with self.assertRaises(ValueError):
                archive.trusted_host(url)
        self.assertEqual(archive.clean_filename("CON.jpg"), "_CON.jpg")
        self.assertEqual(archive.clean_filename(" ../ "), "untitled")

    @patch("archive.requests.get")
    def test_archive(self, get):
        valid = b"GIF89a" + bytes(30)
        get.side_effect = [response(b"<html>login"), response(valid), response(valid),
                           response(valid), response(b"bad")]
        url = "https://i.redd.it/foo.gif"
        posts = [Post("r-1", "Same", [[url, url], [url]]), Post("r-2", "Same", [[url]]),
                 Post("r-3", "Text", []), Post("r-4", "Bad", [[url]])]
        with TemporaryDirectory() as folder:
            archive.archive(posts, folder, noop, noop, noop)
            root = Path(folder)
            self.assertEqual((root/"Same"/"Same.gif").read_bytes(), valid)
            self.assertEqual((root/"Same"/"Same 2.gif").read_bytes(), valid)
            self.assertTrue((root/"Same [r-2]"/"Same [r-2].gif").is_file())
            self.assertFalse((root/"Bad").exists())
            self.assertFalse((root/"Text").exists())
            archive.archive(posts[:2][::-1], folder, noop, noop, noop)
            self.assertEqual(get.call_count, 5)
            self.assertNotIn("Authorization", get.call_args.kwargs["headers"])

    @patch("archive.requests.get")
    def test_gallery_uses_folder_name_and_preserves_missing_positions(self, get):
        jpg = b"\xff\xd8\xff" + bytes(32)
        gif = b"GIF89a" + bytes(30)
        get.side_effect = [response(jpg), response(gif), response(jpg)]
        url = "https://i.redd.it/image.jpg"
        post = Post("r-gallery", "Views: [v1.2]?", [[url], [], [url]])
        with TemporaryDirectory() as root:
            archive.archive([post], root, noop, noop, noop)
            folder = Path(root) / "Views [v1.2]"
            self.assertEqual((folder / "Views [v1.2].jpg").read_bytes(), jpg)
            self.assertEqual((folder / "Views [v1.2] 3.gif").read_bytes(), gif)
            post.media[1] = [url]
            archive.archive([post], root, noop, noop, noop)
            self.assertEqual((folder / "Views [v1.2] 2.jpg").read_bytes(), jpg)
            self.assertEqual(get.call_count, 3)

    @patch("archive.requests.get")
    def test_legacy_files_are_preserved_on_retry(self, get):
        url = "https://i.redd.it/image.jpg"
        post = Post("r-old", "Views", [[url], [url], [url]])
        get.side_effect = [response(b"GIF89a" + bytes(30)), response(b"\xff\xd8\xff" + bytes(32))]
        with TemporaryDirectory() as root:
            folder = Path(root) / "Views"
            archive.archive([Post(post.key, post.title, [[url]])], root, noop, noop, noop)
            (folder / "Views.gif").rename(folder / "01.gif")
            (folder / "02.png").write_bytes(b"existing")
            archive.archive([post], root, noop, noop, noop)
            self.assertEqual({p.name for p in folder.iterdir()}, {"01.gif", "02.png", "Views 3.jpg"})
            self.assertEqual(get.call_count, 2)

    @unittest.skipUnless(os.name == "nt", "Windows extended paths")
    @patch("archive.requests.get")
    def test_long_windows_gallery_paths(self, get):
        url = "https://i.redd.it/image.jpg"
        title = "Sunrise " + "\U0001f304" * 90
        post = Post("r-long", title, [[url], [url]])
        get.side_effect = [response(b"GIF89a" + bytes(30)) for _ in range(2)]
        # Let tempfile clean up extended paths, but give the app a normal path.
        temp = Path(gettempdir()).resolve()
        with TemporaryDirectory(dir=archive.media_root(temp)) as root:
            for _ in range(2):
                archive.archive([post], temp / Path(root).name, noop, noop, noop)
            self.assertTrue((Path(root) / title / f"{title} 2.gif").is_file())
            self.assertEqual(get.call_count, 2)

    @patch("archive.requests.get")
    def test_numeric_title_does_not_mask_a_missing_gallery_item(self, get):
        url = "https://i.redd.it/image.jpg"
        get.side_effect = [response(b"GIF89a" + bytes(30)) for _ in range(2)]
        with TemporaryDirectory() as root:
            archive.archive([Post("r-num", "02", [[url]])], root, noop, noop, noop)
            archive.archive([Post("r-num", "02", [[url], [url]])], root, noop, noop, noop)
            self.assertEqual({p.name for p in (Path(root) / "02").iterdir()}, {"02.gif", "02 2.gif"})

    @patch("archive.requests.get")
    def test_stop(self, get):
        get.return_value = response(b"GIF89a" + bytes(30))
        def stop():
            if get.called:
                raise archive.Cancelled()
        with TemporaryDirectory() as folder:
            with self.assertRaises(archive.Cancelled):
                archive.archive([Post("id", "Title", [["https://i.redd.it/a.gif"]])], folder, stop, noop, noop)
            self.assertFalse(any(p.is_dir() for p in Path(folder).iterdir()))

    @patch("archive.requests.get")
    def test_audio_video(self, get):
        ffmpeg = archive.ffmpeg_path()
        if not ffmpeg:
            self.skipTest("Install imageio-ffmpeg to test merging")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for source, name in [("color=red:s=64x64", "v.mp4"), ("sine=frequency=330", "a.mp4")]:
                subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", source, "-t", "0.25",
                                str(root/name)], check=True)
            mpd = b"""<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period>
              <AdaptationSet mimeType="video/mp4"><Representation bandwidth="100">
              <BaseURL>DASH_720.mp4</BaseURL></Representation></AdaptationSet>
              <AdaptationSet contentType="audio"><Representation bandwidth="5">
              <BaseURL>DASH_AUDIO_128.mp4</BaseURL></Representation></AdaptationSet>
              </Period></MPD>"""
            get.side_effect = [response(mpd), response((root/"v.mp4").read_bytes()),
                               response((root/"a.mp4").read_bytes())]
            archive.archive([Post("r-id", "Movie", [["https://v.redd.it/id/DASHPlaylist.mpd"]])],
                            folder, noop, noop, noop)
            subprocess.run([ffmpeg, "-loglevel", "error", "-i", str(root/"Movie"/"Movie.mp4"),
                            "-map", "0:v", "-map", "0:a", "-f", "null", "-"], check=True)


if __name__ == "__main__":
    unittest.main()
