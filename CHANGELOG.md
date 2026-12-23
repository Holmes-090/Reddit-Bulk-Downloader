# Release notes

## v2.0.0

- Download a portable Windows x64 ZIP and run the EXE without installing Python.
- Import Reddit Saved and X Bookmarks from local exports. The existing gallery, retry and pause controls carry over from the alpha.
- Use the bundled file-only FFmpeg helper for separate Reddit audio and video. The portable ZIP includes matching source, notices and a build script.

## v2.0.0-alpha.1

Version 2 replaces the original Reddit download workflow with local browser exports and adds X Bookmarks. The [v1.2 Windows release](https://github.com/Holmes-090/Reddit-Bulk-Downloader/releases/tag/v1.2) remains available.

Save images, GIFs and videos from your own Reddit Saved and X Bookmarks exports. Import a local browser capture, choose an output folder and start with a small post limit. The app creates one folder per post, numbers gallery attachments and skips completed files when you retry.

- Import supported HAR and JSON exports or Reddit HTML and MHTML snapshots.
- Pause, resume or stop a batch. Retry failed attachments in the same output folder.
- Merge separate Reddit video and audio tracks with FFmpeg when available.

This is a source-only alpha for Windows with Python 3.11.5 or newer and Tk. Follow the [Windows setup instructions](https://github.com/Holmes-090/Reddit-Bulk-Downloader/blob/v2.0.0-alpha.1/README.md#1-open-the-app-on-windows). Browser and platform changes may interrupt imports. Missing responses, expired links, external albums and streaming-only X videos can leave gaps.

Only save media you have permission to download. Keep captures, private links and the download index out of bug reports.
