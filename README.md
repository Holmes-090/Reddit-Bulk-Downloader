# Reddit and X Bulk Downloader

[**Download 2.0.0 for Windows x64 (ZIP)**](https://github.com/Holmes-090/Reddit-Bulk-Downloader/releases/download/v2.0.0/Reddit-and-X-Bulk-Downloader-2.0.0-Windows-x64.zip) · [Release notes](CHANGELOG.md)

Save images, GIFs and videos from **Reddit Saved** or **X Bookmarks**. Each post gets its own folder. The first file takes the folder name, and additional files get a space and a number starting at 2. The app skips text-only posts and saved comments.

You sign in through your usual browser. The app reads a file you export, so it needs no browser extension, developer account, API key or login cookie.

> [!IMPORTANT]
> **Keep your export private.** A HAR file is a log of what your browser loaded. Even a sanitized export can include private posts and temporary links. Save it outside the project folder and never attach it to a GitHub issue.

## 1. Open the app on Windows

1. Download the Windows x64 ZIP above. Choose **Extract All** and open **Reddit and X Bulk Downloader.exe** inside the extracted folder. No Python setup is required.
2. Keep the **tools** folder beside the EXE for Reddit audio merging. The included FFmpeg source archive is for reference.
3. Click **How to export** in the app or follow [step 2](#2-export-your-saved-posts). This portable Windows 10/11 build is unsigned. Download it only from this project's releases.

**Upgrading from 1.x?** Keep your old downloads and use a fresh output folder for your first batch. The [v1.2 release](https://github.com/Holmes-090/Reddit-Bulk-Downloader/releases/tag/v1.2) remains available, although Reddit changes disrupted its download method.

<details>
<summary>Developers: run the Python source instead</summary>

1. Install [Python 3.11.5 or newer](https://www.python.org/downloads/windows/) with Tk support. The Windows build uses Python 3.12.
2. Extract the source archive and open the folder containing `Bulk_Downloader.py` in PowerShell.
3. Run these commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe Bulk_Downloader.py
```

The first two commands are for setup. Next time, run only the last command from the same folder.

The setup installs Beautiful Soup and Soup Sieve for HTML, ijson for streaming HAR files, Requests for HTTPS downloads and imageio-ffmpeg for merging Reddit video and audio. The Windows wheel includes FFmpeg. No separate FFmpeg install is normally needed.

</details>

## 2. Export your saved posts

Sign in to Reddit or X **before** recording. Open your Reddit profile and select **Saved**, or open [X Bookmarks](https://x.com/i/bookmarks). Follow the instructions for your browser.

### Google Chrome

1. Press **F12** and select **Network**. Clear any filters.
2. Look for the red recording circle in the top left. If it is gray, click it to start recording.
3. Press **Ctrl + R** to reload the page. Leave the Network panel open.
4. Scroll through the posts you want. Wait for each batch to load.
5. Click the **Export HAR (sanitized)** download arrow in the Network toolbar. Save the `.har` file. Leave the option to include sensitive data off.

[Chrome’s guide to HAR exports](https://developer.chrome.com/docs/devtools/network/reference#save-as-har)

### Mozilla Firefox

1. Press **Ctrl + Shift + E** to open the Network Monitor. Firefox normally starts recording automatically.
2. Press **Ctrl + R** to reload the page. Look for new rows in the request list. If recording is paused, resume it and reload again.
3. Scroll through the posts you want. Wait for each batch to load.
4. Right-click a request in the list and choose **Save All As HAR**. You can also find this option in the Network toolbar’s settings menu.
5. Save the `.har` file somewhere private. It may include cookies or other account information.

[Firefox’s Network Monitor toolbar guide](https://source.firefox.dev/docs/devtools-user/network_monitor/toolbar/index.html)

## 3. Download the media

1. Click **Choose file** and open your `.har` file. The app recognizes Reddit and X automatically.
2. Choose an **Output folder** outside the project folder.
3. Set **Post limit** to `10` for a trial or `0` for every post in the export. A gallery counts as one post. Text-only posts count toward the limit even when skipped.
4. Click **Download media**. The **Activity** panel shows progress and any failures.

Only posts captured in the file are available. You can pause, resume or stop. To retry, choose the same output folder. The app skips completed files and fills missing gallery positions.

```text
Saved Media/
  Mountain views/
    Mountain views.jpg
    Mountain views 2.png
    Mountain views 3.gif
  Sunrise timelapse/
    Sunrise timelapse.mp4
  .saved-media.sqlite3
```

Keep `.saved-media.sqlite3` with your downloads. It matches post IDs to folders, including posts with identical titles. X posts use their text or post ID as the folder name.

File numbers follow the original gallery order, even if an attachment fails. When you retry an older download, the app keeps existing numbered files such as `01.jpg` and uses the folder name for new files.

## Limits and troubleshooting

Use only exports you created and a trusted output folder. A pasted post URL or a list of links does not contain the media information the importer needs. For Reddit saved-export JSON, a gallery can have up to 1,000 positions. A stop or pause may take effect after the current network request or merge completes.

| Problem | What to try |
| --- | --- |
| Python or Tk is missing | Install the Windows Python distribution with Tcl/Tk, reopen PowerShell and repeat setup. |
| File error | Choose a writable local folder with free space. Keep the index in place for retries. |
| No posts recognized | Open Network **before** reloading Saved or Bookmarks. Wait for requests to appear, then export again. |
| Posts or gallery images are missing | Scroll more slowly and try a smaller batch. Browsers may discard data during long recordings. |
| A download fails with 401 or 403 | Try a fresh export. Links can expire, and some media may be private or deleted. |
| A video has no sound | Keep the extracted tools folder with the app. Some clips are silent. Check Activity for an audio merge warning. FFmpeg combines separate Reddit audio and video tracks when available. |

The app also accepts Reddit HTML and MHTML snapshots with original media links, Reddit listing or saved-export JSON, and X bookmark JSON with media details. Lists of post URLs alone are insufficient. External albums and streaming-only X videos are unsupported.

## Privacy and support

The app reads the export on your computer. It contacts media hosts to download files and resolve supported links. It does not upload the export, replay captured browser requests or send analytics. Media requests reveal your IP address and the requested URL to the host. For supported RedGIFs links, the app requests a temporary API token and looks up the clip ID. Post titles appear in Activity and folder names. The local SQLite index stores post IDs and folder names. Delete the export when you no longer need it.

Open a GitHub issue in this repository. Include your browser, operating system, file type and a short description. Remove post titles, usernames, links and local paths from error messages. Never share your HAR file, cookies, media folder or download index.

## Contributing

Start with an issue describing the change, then open a focused pull request. Include a regression test with synthetic examples and run the checks below. Keep real exports, cookies, logs and downloaded media out of commits. Report sensitive problems privately to the maintainer.

## Development

After installing the dependencies, run the offline tests in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe Bulk_Downloader.py --self-test
```

The self-test needs a graphical desktop. It opens a hidden Tk window and checks FFmpeg discovery. The Windows workflow runs these checks without accessing Reddit or X.

### Reproduce the Windows build

The [Windows release workflow](.github/workflows/publish-2.yml) builds a separate, file-only FFmpeg from a pinned upstream commit. To reproduce locally, run `bash packaging-tools/ffmpeg.sh` on Ubuntu 24.04 with Git, make, gcc-mingw-w64-x86-64 and binutils-mingw-w64-x86-64. Copy the resulting `media-tool` directory into the project root on Windows. From a fresh checkout with 64-bit Python 3.12, run the following commands in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --require-hashes -r packaging-tools/windows.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe packaging-tools/windows.py
```

The build verifies the extracted app with synthetic video and audio before writing the ZIP checksum in `dist`. Local builds do not publish. The one-time publication workflow is restricted to the maintainer's push to `publish/v2.0.0` in the original repository. It checks the expected base and refuses to overwrite the stable tag.

## License

[MIT](LICENSE) for this application. Third-party components retain their own terms. The portable ZIP includes notices, the matching FFmpeg source and build script, and a separate replaceable FFmpeg executable. The imageio-ffmpeg package is used for Python source runs and test generation only. See [FFmpeg licensing](https://ffmpeg.org/legal.html).

Use this independent project only for media you have permission to save and follow the applicable service terms. It is unaffiliated with Reddit and X.
