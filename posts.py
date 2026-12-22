"""Normalize official API responses and local browser exports without executing page scripts."""
import base64
from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from html import unescape
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
import ijson


@dataclass
class Post:
    key: str
    title: str
    # One list per attachment. URLs within a list are alternatives, in preference order.
    media: list[list[str]]


def choices(*urls):
    return list(dict.fromkeys(u.replace("&amp;", "&") for u in urls
                              if isinstance(u, str) and u.startswith("https://")))


def image(url):
    if not url:
        return []
    parsed = urlsplit(url)
    if parsed.hostname == "preview.redd.it":
        # Modern previews often have a title slug before the actual image ID.
        match = re.search(r"(?:^/|-v0-)([a-zA-Z0-9]+\.(?:jpe?g|png|gif|webp))$", parsed.path, re.I)
        if match:
            return choices("https://i.redd.it/" + match[1], url)
    return choices(url)


def reddit_link(url):
    if not url:
        return []
    parsed = urlsplit(url)
    if parsed.hostname in ("www.reddit.com", "reddit.com") and parsed.path.rstrip("/") == "/media":
        target = parse_qs(parsed.query).get("url", [""])[0]
        if urlsplit(target).hostname in ("i.redd.it", "preview.redd.it"):
            return image(target)
    if parsed.hostname == "v.redd.it":
        match = re.match(r"/([a-zA-Z0-9]+)(?:/|$)", parsed.path)
        if match:
            return choices(f"https://v.redd.it/{match[1]}/DASHPlaylist.mpd",
                           url if parsed.path.lower().endswith(".mp4") else None)
    if parsed.hostname in ("redgifs.com", "www.redgifs.com", "gfycat.com",
                           "www.gfycat.com", "gifdeliverynetwork.com"):
        return choices(url)
    if parsed.hostname in ("imgur.com", "i.imgur.com", "www.imgur.com"):
        if parsed.path.lower().endswith(".gifv"):
            return choices(parsed._replace(netloc="i.imgur.com", path=parsed.path[:-5]+".mp4").geturl())
    if re.search(r"\.(?:jpg|jpeg|png|webp|gif|mp4|webm|mov|avif)$", parsed.path, re.I):
        return image(url)
    return []


def reddit_post(data):
    key = "reddit-" + (data.get("id") or data.get("name", "").removeprefix("t3_"))
    title = unescape(data.get("title") or key)
    source = (data.get("crosspost_parent_list") or [data])[0]
    metadata = source.get("media_metadata") or {}
    gallery = (source.get("gallery_data") or {}).get("items") or []
    media = []
    if gallery or source.get("is_gallery"):
        ids = [item.get("media_id") for item in gallery] or list(metadata)
        for item_id in ids:
            item = metadata.get(item_id) or {}
            original = item.get("s") or {}
            preview = (item.get("p") or [{}])[-1]
            media.append(choices(original.get("gif"), original.get("mp4"),
                                 *image(original.get("u") or original.get("url")),
                                 *image(preview.get("u") or preview.get("url"))))
    elif not source.get("is_self"):
        link = source.get("url_overridden_by_dest") or source.get("url")
        embedded = source.get("secure_media") or source.get("media") or {}
        video = embedded.get("reddit_video") or {}
        if video:
            options = choices(video.get("dash_url"), *reddit_link(link), video.get("fallback_url"))
        else:
            options = reddit_link(link)
            if not options and (embedded.get("oembed") or {}).get("html"):
                frame = BeautifulSoup(unescape(embedded["oembed"]["html"]), "html.parser").find("iframe")
                if frame:
                    options = reddit_link(frame.get("src"))
        if options:
            media.append(options)
    return Post(key, title, media)


def reddit_export(item):
    key = "reddit-" + item["id"]
    post = Post(key, item.get("title") or key, [])
    nested = (item.get("crosspost") or {}).get("nested_posts") or []
    link = (nested[0].get("content_href") if nested else None) or item.get("content_href")
    parts = item.get("media") or []
    gallery = [m for m in parts if m["kind"] == "gallery_item"]
    if gallery or item.get("gallery"):
        slides = (item.get("gallery") or {}).get("slides", 0)
        numbered = {m.get("index", i): image(m["url"]) for i, m in enumerate(gallery)}
        # These values come from the file. A sparse index must not allocate
        # arbitrarily many placeholder lists.
        if any(type(n) is not int or not 0 <= n < 1000 for n in numbered):
            raise ValueError("Invalid gallery index")
        if type(slides) is not int or not 0 <= slides <= 1000:
            raise ValueError("Invalid gallery size")
        count = max(slides, max(numbered, default=-1) + 1)
        post.media = [numbered.get(i, []) for i in range(count)] or [[]]
    elif item.get("post_type") not in ("text", "self", "poll"):
        packaged = sorted((m for m in parts if m["kind"] in ("video_mp4", "video_source")),
                          key=lambda m: m.get("height") or 0, reverse=True)
        direct = reddit_link(link)
        video = reddit_link((item.get("video") or {}).get("base_url"))
        options = choices(*(m["url"] for m in packaged if ".mp4" in m["url"]), *direct, *video)
        for kind in ("video_stream", "embed", "image", "image_preview"):
            for m in parts:
                if not options and m["kind"] == kind:
                    options = reddit_link(m["url"])
        if options:
            post.media = [options]
    return post


def dictionaries(obj):
    if isinstance(obj, dict):
        yield obj
        for child in obj.values():
            yield from dictionaries(child)
    elif isinstance(obj, list):
        for child in obj:
            yield from dictionaries(child)


def html_posts(text):
    soup = BeautifulSoup(text, "html.parser")
    for outer in soup.select("shreddit-post"):
        if outer.find_parent(["shreddit-post", "shreddit-profile-comment", "aside"]):
            continue
        if any(outer.has_attr(k) and outer[k] != "false" for k in ("promoted", "is-promoted")):
            continue
        post_id = outer.get("id") or outer.get("post-id") or outer.get("thingid")
        if not post_id:
            continue
        el = outer.find("shreddit-post") or outer
        parts = []
        item = dict(id=post_id.removeprefix("t3_"), title=outer.get("post-title"),
                    content_href=el.get("content-href"), post_type=el.get("post-type"), media=parts)
        carousel = el.select_one("gallery-carousel, shreddit-gallery, shreddit-gallery-carousel")
        if carousel or item["post_type"] == "gallery":
            container = carousel or el
            slides = container.select("li") or container.select("img")
            item["gallery"] = {"slides": len(slides)}
        else:
            slides = el.select("img")
        for n, slide in enumerate(slides):
            img = slide if slide.name == "img" else slide.find("img")
            if not img:
                continue
            srcset = img.get("srcset") or img.get("data-srcset") or ""
            candidates = re.findall(r"(https://\S+?)\s+(\d+)w", srcset)
            urls = [u for u, w in sorted(candidates, key=lambda p: int(p[1]), reverse=True)]
            urls += [img.get(a) for a in ("src", "data-src", "data-lazy-src")]
            for url in urls:
                if url and urlsplit(url).hostname in ("i.redd.it", "preview.redd.it", "i.imgur.com"):
                    kind = "gallery_item" if "gallery" in item else "image"
                    parts.append(dict(kind=kind, url=url, index=n))
                    break
        for player in el.select("shreddit-player, shreddit-player-2, video, source"):
            if player.get("src"):
                parts.append(dict(kind="video_stream", url=player["src"]))
            try:
                packaged = json.loads(player.get("packaged-media-json", "{}"))
            except ValueError:
                continue
            if not isinstance(packaged, dict):
                continue
            for part in dictionaries(packaged.get("playbackMp4s", {})):
                if part.get("url"):
                    parts.append(dict(kind="video_mp4", url=part["url"],
                                      height=(part.get("dimensions") or {}).get("height")))
        yield reddit_export(item)


def x_post(tweet, attachments):
    key = "x-" + str(tweet.get("id") or tweet.get("id_str"))
    title = re.sub(r"https?://t\.co/\S+", "", tweet.get("text") or tweet.get("full_text") or "").strip()
    post = Post(key, title or key, [])
    for item in attachments:
        if item.get("type") == "photo":
            # Browser exports also include a t.co link in "url". Only API v2
            # uses that field for the photo itself.
            url = item.get("media_url_https") or item.get("url")
            if url:
                parsed = urlsplit(url)
                ext = Path(parsed.path).suffix.lower()
                if ext in (".png", ".jpg", ".jpeg", ".webp"):
                    orig = parsed._replace(path=parsed.path[:-len(ext)], query=f"format={ext[1:]}&name=orig")
                    post.media.append(choices(orig.geturl(), url))
                else:
                    post.media.append(choices(url))
                continue
        variants = item.get("variants") or (item.get("video_info") or {}).get("variants") or []
        mp4 = sorted((v for v in variants if v.get("content_type") == "video/mp4"),
                     key=lambda v: v.get("bit_rate") or v.get("bitrate") or 0, reverse=True)
        post.media.append(choices(*(v.get("url") for v in mp4)))
    return post


def x_page(page):
    media = {m["media_key"]: m for m in page.get("includes", {}).get("media", [])}
    for tweet in page.get("data") or []:
        keys = tweet.get("attachments", {}).get("media_keys", [])
        yield x_post(tweet, [media.get(k, {}) for k in keys])


def json_posts(page):
    if page.get("format") == "reddit-saved-export":
        for item in page["items"]:
            yield reddit_export(item)
    elif isinstance(page.get("data"), list):
        yield from x_page(page)
    elif "children" in (page.get("data") or {}):
        for child in page["data"]["children"]:
            if child.get("kind") == "t3":
                yield reddit_post(child["data"])
    elif "log" in page:
        yield from har_posts(page["log"]["entries"])
    else:
        # X's Bookmarks and BookmarkTimeline responses use different field names.
        # Read only top-level tweet entries, not every embedded or quoted tweet.
        for obj in dictionaries(page.get("data")):
            entry_id = obj.get("entry_id") or obj.get("entryId") or ""
            if not isinstance(entry_id, str) or not entry_id.startswith("tweet-"):
                continue
            content = obj.get("content") or {}
            item = content.get("itemContent") or content.get("item_content") or {}
            results = item.get("tweet_results") or {}
            result = results.get("result") or {}
            tweet = result.get("tweet") or result
            legacy = tweet.get("legacy") or {}
            details = tweet.get("details") or {}
            if not (legacy or details or tweet.get("media_entities2")):
                continue
            post_id = (tweet.get("rest_id") or legacy.get("id_str") or results.get("rest_id")
                       or entry_id.removeprefix("tweet-"))
            text = details.get("full_text") or legacy.get("full_text") or legacy.get("text")
            attachments = tweet.get("media_entities2") or (legacy.get("extended_entities") or {}).get("media")
            yield x_post({"id": post_id, "text": text}, attachments or [])


def har_posts(entries):
    # Only parse Saved/Bookmarks response bodies. Never replay requests or use headers.
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        req, response = entry.get("request"), entry.get("response")
        if not isinstance(req, dict) or not isinstance(response, dict):
            continue
        raw = req.get("url")
        if not isinstance(raw, str):
            continue
        try:
            url = urlsplit(raw)
        except ValueError:
            continue
        if url.scheme != "https" or url.netloc.lower() != url.hostname:
            continue
        path = url.path.lower()
        reddit = url.hostname in ("www.reddit.com", "reddit.com", "old.reddit.com") and (
            re.match(r"^/(user|u)/[^/]+/saved(?:[/.]|$)", path) or
            (path.startswith("/svc/shreddit/") and "saved" in path))
        x = url.hostname in ("x.com", "api.x.com", "twitter.com", "api.twitter.com") and (
            path.rstrip("/").split("/")[-1] in ("bookmarks", "bookmarktimeline", "bookmarkfoldertimeline"))
        if not (reddit or x):
            continue
        body = response.get("content")
        if not isinstance(body, dict) or not isinstance(body.get("text"), str):
            continue
        text = body["text"]
        if body.get("encoding") == "base64":
            try:
                text = base64.b64decode(text).decode("utf-8", "replace")
            except ValueError:
                continue
        if text.lstrip().startswith("{"):
            try:
                page = json.loads(text)
            except ValueError:
                continue
            if "log" not in page:
                yield from json_posts(page)
        elif reddit and "shreddit-post" in text:
            yield from html_posts(text)


def read_file(path):
    path = Path(path)
    if path.suffix.lower() == ".har":
        with path.open("rb") as file:
            try:
                yield from har_posts(ijson.items(file, "log.entries.item"))
            except ijson.JSONError:
                raise ValueError("Incomplete browser capture") from None
    elif path.suffix.lower() in (".mhtml", ".mht"):
        with path.open("rb") as file:
            doc = BytesParser(policy=policy.default).parse(file)
        part = doc.get_body(("html",))
        if part:
            yield from html_posts(part.get_content())
    elif path.suffix.lower() in (".html", ".htm"):
        yield from html_posts(path.read_text("utf-8-sig"))
    else:
        with path.open(encoding="utf-8-sig") as file:
            yield from json_posts(json.load(file))
