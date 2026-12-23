"""Release checks with synthetic inputs and intercepted network calls."""
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import requests

import archive
from Bulk_Downloader import run_job
from posts import Post, har_posts, reddit_export


def noop(*args):
    pass


def reply(body=b"", status=200):
    result = requests.Response()
    result.status_code = status
    result.raw = BytesIO(body)
    return result


URL = "https://i.redd.it/example.gif?signature=private-placeholder"
GIF = b"GIF89a" + bytes(30)


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.logs = []

    @patch("requests.sessions.get_netrc_auth", return_value=("example", "dummy"))
    @patch("requests.sessions.Session.send")
    def test_only_explicit_api_auth(self, send, netrc):
        send.side_effect = [reply(b'{"token":"test-only"}'),
                            reply(b'{"gif":{"urls":{"hd":"https://media.redgifs.com/demo.gif"}}}'),
                            reply(GIF), reply(GIF)]
        for url in ("https://www.redgifs.com/watch/demo", URL):
            self.assertIsNotNone(archive.download([url], self.root, noop, self.logs.append))
        netrc.assert_not_called()
        headers = [call.args[0].headers for call in send.call_args_list]
        self.assertEqual([h.get("Authorization") for h in headers],
                         [None, "Bearer test-only", None, None])
        self.assertFalse(any("Cookie" in h for h in headers))

    @patch("archive.requests.get")
    def test_unavailable_or_timeout_then_next_post(self, get):
        get.side_effect = [reply(status=403), reply(status=404), reply(status=410),
                           requests.Timeout(URL), requests.ConnectionError(URL), reply(GIF)]
        posts = [Post(str(i), str(i), [[URL]]) for i in range(6)]
        archive.archive(posts, self.root, noop, self.logs.append, noop)
        self.assertEqual([p.name for p in self.root.iterdir() if p.is_dir()], ["5"])
        self.assertIn("5 failed", self.logs[-1])
        self.assertNotIn("private-placeholder", str(self.logs))
        self.assertEqual(get.call_args.kwargs["timeout"], (10, 45))

    @patch("archive.requests.get")
    def test_short_transfer_and_invalid_resolver_response(self, get):
        short = reply(GIF)
        short.headers["Content-Length"] = "500"
        get.side_effect = [short, reply(b'{"token":"test-only"}'), reply(b'{"gif":[]}'), reply(GIF)]
        post = Post("one", "One", [[URL], ["https://redgifs.com/watch/demo"], [URL]])
        archive.archive([post], self.root, noop, self.logs.append, noop)
        self.assertEqual([p.name for p in (self.root / "One").iterdir()], ["One 3.gif"])
        self.assertIn("2 failed", self.logs[-1])

    @patch("archive.requests.get")
    def test_invalid_urls_never_requested(self, get):
        for url in ("file:///tmp/test", "https://[", "https://i.redd.it:8443/x.jpg",
                    "http://redgifs.com/watch/demo", "https://user@redgifs.com/watch/demo",
                    "https://example.org/a.png", "https://127.0.0.1/"):
            self.assertIsNone(archive.download([url], self.root, noop, self.logs.append))
        get.assert_not_called()

    def test_bad_entries_do_not_hide_later_posts(self):
        def entry(url, content):
            return {"request": {"url": url}, "response": {"content": content}}

        url = "https://www.reddit.com/user/example/saved/"
        good = {"text": '<shreddit-post id="t3_valid" content-href="https://i.redd.it/file.gif"/>'}
        entries = [None, {}, entry("https://[", good), entry(url, None),
                   entry(url, {"text": "a", "encoding": "base64"}),
                   entry("https://user@www.reddit.com/user/example/saved/", good), entry(url, good)]
        self.assertEqual([p.key for p in har_posts(entries)], ["reddit-valid"])

    def test_bad_gallery_counts(self):
        for count in (1001, -1, "2", True):
            with self.assertRaises(ValueError):
                reddit_export({"id": "demo", "gallery": {"slides": count}})
        with self.assertRaises(ValueError):
            reddit_export({"id": "demo", "media": [{"kind": "gallery_item",
                                                       "index": 1000, "url": URL}]})

    @patch("archive.requests.get")
    def test_existing_file_as_destination(self, get):
        source, target = self.root / "input.json", self.root / "existing"
        source.write_text(json.dumps({"format": "reddit-saved-export",
                                     "items": [{"id": "1", "content_href": URL}]}))
        target.write_bytes(b"preserve")
        run_job(source, 0, target, noop, self.logs.append, noop)
        self.assertIn("File error", self.logs[-1])
        self.assertEqual(target.read_bytes(), b"preserve")
        get.assert_not_called()

    @patch("archive.requests.get")
    def test_index_cannot_redirect_output(self, get):
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE folders (id TEXT, name TEXT)")
            db.execute("INSERT INTO folders VALUES ('1','../outside')")
            with self.assertRaises(ValueError):
                archive.folder_for(db, self.root, Post("1", "Title", [[URL]]))
        db.close()
        get.assert_not_called()

    def test_linked_index_refused(self):
        target = self.root / "other.db"
        target.touch()
        try:
            (self.root / ".saved-media.sqlite3").symlink_to(target)
        except OSError:
            self.skipTest("Symlink creation unavailable")
        with self.assertRaises(OSError):
            archive.archive([], self.root, noop, noop, noop)
        self.assertEqual(target.stat().st_size, 0)


class PackagedHelper(unittest.TestCase):
    def test_portable_build_only_uses_its_own_helper(self):
        with TemporaryDirectory() as root:
            exe = Path(root) / "Reddit and X Bulk Downloader.exe"
            helper = exe.parent / "tools" / "ffmpeg.exe"
            with patch("sys.executable", str(exe)), patch("sys.frozen", True, create=True):
                self.assertIsNone(archive.ffmpeg_path())
                helper.parent.mkdir()
                helper.touch()
                self.assertEqual(Path(archive.ffmpeg_path()), helper.resolve())

    def test_missing_helper_keeps_video(self):
        mp4 = bytes([0, 0, 0, 24]) + b"ftypisom" + bytes(32)
        manifest = b"""<MPD><Period>
        <AdaptationSet contentType="video"><Representation><BaseURL>video.mp4</BaseURL></Representation></AdaptationSet>
        <AdaptationSet contentType="audio"><Representation><BaseURL>audio.mp4</BaseURL></Representation></AdaptationSet>
        </Period></MPD>"""
        result = reply(manifest)
        result.url = "https://v.redd.it/test/DASHPlaylist.mpd"
        messages = []
        with TemporaryDirectory() as root, patch("archive.ffmpeg_path", return_value=None), \
                patch("archive.requests.get", side_effect=[result, reply(mp4), reply(mp4)]):
            media, ext = archive.dash(result.url, Path(root), noop, messages.append)
            self.assertEqual(ext, ".mp4")
            self.assertEqual(media.read_bytes(), mp4)
            self.assertIn("Saving video only", messages[-1])
