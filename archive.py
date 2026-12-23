"""Download only known media hosts. Keep browser credentials out of requests."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urljoin, urlsplit
import xml.etree.ElementTree as ET

import requests

HOSTS = {"i.redd.it", "v.redd.it", "preview.redd.it", "packaged-media.redd.it",
         "i.imgur.com", "pbs.twimg.com", "video.twimg.com"}
HEADERS = {"User-Agent": "SavedMedia/2.0"}
ERRORS = (requests.RequestException, ValueError, ET.ParseError, subprocess.SubprocessError)
MEDIA_EXTENSIONS = {".gif", ".mp4", ".mov", ".jpg", ".png", ".webp", ".webm", ".avif"}


class Cancelled(Exception):
    pass


def clean_filename(title):
    title = re.sub(r'[\x00-\x1f\\/*?:"<>|]', " ", title)
    name = " ".join(title.split())[:100].rstrip(" .") or "untitled"
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", name.split(".")[0].strip(), re.I):
        name = "_" + name
    return name


def trusted_host(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.netloc.lower() != host or
            not (host in HOSTS or re.fullmatch(r"(?:media|thumbs)\d*\.redgifs\.com", host))):
        raise ValueError("Unsupported media host")
    return host


def explicit_auth(prepared):
    # An explicit auth handler prevents Requests from adding .netrc credentials.
    # Preserve the temporary token supplied only for RedGIFs API lookups.
    return prepared


@contextmanager
def request(url):
    for _ in range(5):
        host = trusted_host(url)
        headers = HEADERS.copy()
        if host.endswith(".redgifs.com"):
            headers["Referer"] = "https://www.redgifs.com/"
        elif host.endswith(".redd.it"):
            headers["Referer"] = "https://www.reddit.com/"
        with requests.get(url, auth=explicit_auth, headers=headers, stream=True, timeout=(10, 45),
                          allow_redirects=False) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["Location"])
                continue
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}")
            yield response
            return
    raise ValueError("Too many redirects")


def extension(header):
    for signature, ext in [(b"\xff\xd8\xff", ".jpg"), (b"\x89PNG\r\n\x1a\n", ".png"),
                           (b"GIF87a", ".gif"), (b"GIF89a", ".gif"), (b"\x1aE\xdf\xa3", ".webm")]:
        if header.startswith(signature):
            return ext
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return ".webp"
    if header[4:8] == b"ftyp":
        return {b"avif": ".avif", b"avis": ".avif", b"qt  ": ".mov"}.get(header[8:12], ".mp4")
    raise ValueError("Unrecognized media or login page")


def stream(url, target, check):
    with request(url) as response, target.open("wb") as file:
        for block in response.iter_content(256 * 1024):
            check()
            file.write(block)
        size = response.headers.get("Content-Length")
        if size and not response.headers.get("Content-Encoding") and file.tell() != int(size):
            raise ValueError("Incomplete file")
    with target.open("rb") as file:
        return extension(file.read(32))


def ffmpeg_path():
    if getattr(sys, "frozen", False):
        # Only use the helper shipped in this release, never the current directory.
        helper = Path(sys.executable).resolve().parent / "tools" / "ffmpeg.exe"
        return str(helper) if helper.is_file() else None
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return shutil.which("ffmpeg")


def combine(video, audio, output):
    ffmpeg = ffmpeg_path()
    if not ffmpeg:
        raise ValueError("FFmpeg unavailable")
    command = [ffmpeg, "-nostdin", "-loglevel", "error", "-y"]
    for track in (video, audio):
        command += ["-protocol_whitelist", "file", "-f", "mov", "-i", str(track)]
    command += ["-map", "0:v:0", "-map", "1:a:0", "-c", "copy", str(output)]
    subprocess.run(command, check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def dash(url, temp, check, log):
    with request(url) as response:
        manifest = bytearray()
        for block in response.iter_content(65536):
            check()
            manifest.extend(block)
            if len(manifest) > 2_000_000:
                raise ValueError("Oversize playlist")
        if b"<!DOCTYPE" in manifest.upper():
            raise ValueError("Invalid playlist")
        root = ET.fromstring(manifest)
        base = response.url
    tracks = {"video": [], "audio": []}
    for group in root.findall(".//{*}AdaptationSet"):
        for rep in group.findall("{*}Representation"):
            attrs = {**group.attrib, **rep.attrib}
            kind = attrs.get("contentType") or attrs.get("mimeType", "").split("/")[0]
            path = rep.findtext("{*}BaseURL")
            if path and kind in tracks:
                tracks[kind].append((int(attrs.get("bandwidth", 0)), urljoin(base, path.strip())))
    if not tracks["video"]:
        raise ValueError("No direct video stream")
    video = temp / "video.mp4"
    if stream(max(tracks["video"])[1], video, check) != ".mp4":
        raise ValueError("Invalid video track")
    if tracks["audio"]:
        audio, output = temp / "audio.mp4", temp / "merged.mp4"
        try:
            if stream(max(tracks["audio"])[1], audio, check) != ".mp4":
                raise ValueError("Invalid audio track")
            combine(video, audio, output)
            return output, ".mp4"
        except ERRORS:
            log("Could not merge audio. Saving video only.")
    return video, ".mp4"


def redgifs(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc.lower() != parsed.hostname:
        return []
    slug = parsed.path.rstrip("/").split("/")[-1]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", slug):
        return []
    base = "https://api.redgifs.com/v2/"
    with requests.get(base+"auth/temporary", auth=explicit_auth, headers=HEADERS,
                      timeout=15, allow_redirects=False) as auth:
        data = auth.json() if auth.status_code == 200 else None
    token = data.get("token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token:
        return []
    headers = {**HEADERS, "Authorization": "Bearer "+token}
    with requests.get(base+"gifs/"+slug, auth=explicit_auth, headers=headers,
                      timeout=20, allow_redirects=False) as result:
        payload = result.json() if result.status_code == 200 else None
    gif = payload.get("gif") if isinstance(payload, dict) else None
    urls = gif.get("urls") if isinstance(gif, dict) else None
    if not isinstance(urls, dict):
        return []
    return [urls[k] for k in ("hd", "sd", "gif") if urls.get(k)]


def download(options, temp, check, log):
    failure = "missing attachment URL"
    candidates = list(options)
    while candidates:
        check()
        url = candidates.pop(0)
        try:
            parsed = urlsplit(url)
            if parsed.hostname in ("redgifs.com", "www.redgifs.com", "gfycat.com",
                                   "www.gfycat.com", "gifdeliverynetwork.com"):
                candidates.extend(u for u in redgifs(url) if isinstance(u, str) and
                                  re.fullmatch(r"(?:media|thumbs)\d*\.redgifs\.com",
                                               urlsplit(u).hostname or ""))
                failure = "RedGifs did not return a usable file"
                continue
            if parsed.hostname == "v.redd.it" and parsed.path.endswith(".mpd"):
                return dash(url, temp, check, log)
            target = temp / "media.part"
            ext = stream(url, target, check)
            if parsed.hostname == "v.redd.it" and ext == ".mp4":
                log("Used a fallback Reddit video. It may have no audio.")
            return target, ext
        except ERRORS as exc:
            # Never include URLs or signed query parameters in the log.
            failure = str(exc) if type(exc) is ValueError and str(exc).startswith(
                ("HTTP ", "Unsupported media", "Unrecognized media", "No direct video")) else type(exc).__name__
    log(f"Attachment failed ({failure}).")
    return None


def media_root(root):
    # Repeating the title in the filename can exceed Windows' 260-character limit.
    # Only use the extended form for file operations, after resolving the root.
    path = str(root)
    if os.name != "nt" or path.startswith("\\\\?\\"):
        return root
    if path.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + path[2:])
    return Path("\\\\?\\" + path)


def folder_for(db, root, post):
    row = db.execute("SELECT name FROM folders WHERE id = ?", (post.key,)).fetchone()
    if row:
        name = row[0]
        if not name or Path(name).name != name or name in (".", "..") or ":" in name:
            raise ValueError("Invalid folder in archive index")
    else:
        title = clean_filename(post.title)
        name = title
        suffix = clean_filename(post.key)[:40]
        n = 1
        while (root / name).exists() or db.execute("SELECT 1 FROM folders WHERE name = ?", (name,)).fetchone():
            name = f"{title} [{suffix}]" if n == 1 else f"{title} [{suffix}-{n}]"
            n += 1
        with db:
            db.execute("INSERT INTO folders VALUES (?, ?)", (post.key, name))
    folder = root / name
    if folder.is_symlink() or folder.resolve().parent != root:
        raise ValueError("Folder outside archive")
    return folder


def completed_stems(folder):
    # Compare literal stems so dots and brackets in post titles work on retries.
    if not folder.is_dir():
        return set()
    return {p.stem for p in folder.iterdir()
            if p.suffix.lower() in MEDIA_EXTENSIONS and p.is_file() and p.stat().st_size}


def archive(posts, root, check, log, progress):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    folders = media_root(root)
    saved = existing = failed = skipped = 0
    index = root / ".saved-media.sqlite3"
    if index.is_symlink() or index.resolve().parent != root:
        raise OSError("Unsafe archive index")
    db = sqlite3.connect(index)
    try:
        db.execute("CREATE TABLE IF NOT EXISTS folders (id TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE)")
        for n, post in enumerate(posts, 1):
            check()
            progress(n, len(posts))
            if not post.media:
                skipped += 1
                continue
            folder = folder_for(db, folders, post)
            log(f"{folder.name}  ·  {len(post.media)} attachment(s)")
            completed = completed_stems(folder)
            for i, options in enumerate(post.media, 1):
                check()
                stem = folder.name if i == 1 else f"{folder.name} {i}"
                # Earlier versions used 01.jpg, 02.jpg, etc. A numeric title
                # such as "02" belongs to the first file in the new layout.
                legacy = f"{i:02d}"
                if stem in completed or (legacy != folder.name and legacy in completed):
                    existing += 1
                    continue
                with TemporaryDirectory(dir=root) as temp:
                    result = download(options, Path(temp), check, log)
                    check()
                    if result is None:
                        failed += 1
                        continue
                    path, ext = result
                    folder.mkdir(exist_ok=True)
                    dest = folder / f"{stem}{ext}"
                    if dest.is_symlink() or dest.exists():
                        log("Destination already exists. Skipping.")
                        existing += 1
                        continue
                    path.rename(dest)
                    saved += 1
    finally:
        db.close()
    log(f"Finished. {saved} new files, {existing} existing, {failed} failed, "
        f"{skipped} posts without supported media.")
