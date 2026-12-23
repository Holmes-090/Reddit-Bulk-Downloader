"""Build the Windows ZIP and exercise the extracted application offline."""
from importlib.metadata import distribution
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
APP = "Reddit and X Bulk Downloader"
ASSET = "Reddit-and-X-Bulk-Downloader-2.0.0-Windows-x64.zip"
THIRD_PARTY = ("requests", "beautifulsoup4", "soupsieve", "certifi", "idna",
               "urllib3", "charset-normalizer", "typing_extensions", "ijson", "pyinstaller")


def notices(dest):
    dest.mkdir()
    versions = []
    for name in THIRD_PARTY:
        dist = distribution(name)
        versions.append(f"{name} {dist.version} https://pypi.org/project/{name}/{dist.version}/")
        files = [f for f in dist.files if ".dist-info/" in str(f) and
                 f.name.upper().startswith(("LICENSE", "COPYING", "NOTICE"))]
        if not files:
            raise RuntimeError(f"No license metadata for {name}")
        for f in files:
            shutil.copyfile(dist.locate_file(f), dest / (name + "-" + f.name + ".txt"))
    import certifi
    shutil.copyfile(certifi.where(), dest / "certifi-cacert.pem.txt")
    (dest / "Components.txt").write_text(
        "The application is distributed under the MIT license. See LICENSE.txt.\n"
        "Third-party components retain their own terms. Python includes Tcl/Tk.\n"
        "FFmpeg 9.1 is a separate, replaceable command-line program (LGPL 2.1 or later).\n"
        "Its matching source and build script are in FFmpeg-9.1-source.tar.gz.\n"
        "Extract that archive and run bash ffmpeg.sh on Ubuntu 24.04 with the listed tools.\n"
        "The unmodified certifi CA data is also supplied here in source form.\n"
        f"CPython {sys.version.split()[0]} https://www.python.org/\n" +
        "\n".join(versions) + "\n", encoding="utf-8")


def package(exe, helper, out):
    with tempfile.TemporaryDirectory() as staging:
        folder = Path(staging)
        shutil.copyfile(exe, folder / (APP + ".exe"))
        (folder / "tools").mkdir()
        shutil.copyfile(helper / "ffmpeg.exe", folder / "tools/ffmpeg.exe")
        shutil.copyfile(helper / "FFmpeg-9.1-source.tar.gz", folder / "FFmpeg-9.1-source.tar.gz")
        shutil.copyfile(ROOT / "LICENSE", folder / "LICENSE.txt")
        shutil.copyfile(ROOT / "packaging-tools/Start.txt", folder / "Start.txt")
        licenses = folder / "licenses"
        notices(licenses)
        shutil.copyfile(helper / "FFmpeg-LGPL-2.1.txt", licenses / "FFmpeg-LGPL-2.1.txt")
        base = Path(sys.base_prefix)
        shutil.copyfile(base / "LICENSE.txt", licenses / "Python.txt")
        for component in ("tk", "tcl"):
            terms = next((base / "tcl").glob(component + "8.*/license.terms"), None)
            if terms:
                shutil.copyfile(terms, licenses / (component + ".txt"))
        with ZipFile(out, "w", ZIP_DEFLATED) as z:
            for f in sorted(folder.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(folder).as_posix())


def verification_environment(source):
    # os.environ on Windows normalizes keys, but a plain dict is case sensitive.
    env = {key.upper(): value for key, value in source.items()
           if not key.upper().startswith(("PYTHON", "IMAGEIO_", "VIRTUAL_ENV", "TCL_", "TK_"))}
    root = env.get("SYSTEMROOT") or env.get("WINDIR")
    if not root:
        raise RuntimeError("Windows verification requires SystemRoot or windir")
    env["SYSTEMROOT"] = root
    env["PATH"] = str(Path(root) / "System32")
    return env


def verify(out):
    import imageio_ffmpeg
    full_ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    with tempfile.TemporaryDirectory(prefix="Windows ZIP test ") as trial:
        folder = Path(trial)
        with ZipFile(out) as z:
            if z.testzip() or sorted(n for n in z.namelist() if n.endswith(".exe")) != [
                    APP + ".exe", "tools/ffmpeg.exe"]:
                raise RuntimeError("Invalid release archive")
            z.extractall(folder)
        fixtures = folder / "self-test"
        fixtures.mkdir()
        for source, file in [("color=red:s=64x64", "video.mp4"), ("sine=frequency=330", "audio.mp4")]:
            subprocess.run([full_ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", source,
                            "-t", "0.25", str(fixtures / file)], check=True, timeout=30)
        env = verification_environment(os.environ)
        subprocess.run([str(folder / (APP + ".exe")), "--self-test"], env=env, cwd=folder,
                       check=True, timeout=120)
        subprocess.run([full_ffmpeg, "-loglevel", "error", "-i", str(fixtures / "result.mp4"),
                        "-map", "0:v", "-map", "0:a", "-f", "null", "-"], check=True, timeout=30)


if __name__ == "__main__":
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise SystemExit("Use 64-bit Windows Python.")
    os.chdir(ROOT)
    from PyInstaller.archive.readers import CArchiveReader
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
                    "--windowed", "--noupx", "--name", APP, "--exclude-module", "imageio_ffmpeg",
                    "--hidden-import", "ijson.backends.yajl2_c", "--hidden-import", "ijson.backends.python",
                    "--collect-data", "certifi", "Bulk_Downloader.py"], check=True)
    exe = ROOT / "dist" / (APP + ".exe")
    for name in CArchiveReader(str(exe)).toc:
        if "imageio_ffmpeg" in name.lower() or name.lower().endswith(
                (".har", ".sqlite3", ".mhtml", ".env", ".mp4", ".log", "ffmpeg.exe")):
            raise RuntimeError("Unexpected file in PyInstaller archive")
    out = ROOT / "dist" / ASSET
    package(exe, ROOT / "media-tool", out)
    verify(out)
    out.with_suffix(".zip.sha256").write_text(
        hashlib.sha256(out.read_bytes()).hexdigest() + "  " + ASSET + "\n", encoding="ascii", newline="\n")
    print("Verified ZIP, Tk startup, HAR and HTML parsers, and merged audio and video.")
