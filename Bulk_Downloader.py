"""Bulk download media from local Reddit Saved and X Bookmarks exports."""
import json
from pathlib import Path
from queue import Empty, Queue
import re
import sqlite3
import sys
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import requests

from archive import Cancelled, archive
from posts import read_file

TITLE = "Reddit and X Bulk Downloader"
VERSION = "2.0.0"
EXPORT_HELP = (
    "1. Open your Reddit Saved page or X Bookmarks in your browser.\n\n"
    "2. In Chrome or Edge, press F12 and select Network. In Firefox, press Ctrl+Shift+E. "
    "Reload the page, then scroll through the posts you want. Wait for each batch to load.\n\n"
    "3. In Chrome or Edge, choose Export HAR (sanitized) in the Network toolbar. "
    "In Firefox, right-click a network request and choose Save All As HAR.\n\n"
    "4. Choose the .har file here, set an output folder and click Download media. "
    "A limit of 0 includes every recognized post in the file.\n\n"
    "Keep HAR files private. They can contain account details and temporary links."
)


def collect(path, limit, check):
    unique = {}
    for post in read_file(path):
        check()
        previous = unique.get(post.key)
        if not previous or sum(map(bool, post.media)) > sum(map(bool, previous.media)):
            unique[post.key] = post
        if limit and len(unique) >= limit:
            break
    return list(unique.values())


def run_job(path, limit, output, check, log, progress):
    try:
        log("Reading local export…")
        items = collect(path, limit, check)
        if not items:
            log("No posts recognized. For a browser export, reload Saved or Bookmarks while recording "
                "and check that response bodies are included.")
            return
        log(f"Found {len(items)} posts, {sum(bool(p.media) for p in items)} with media.")
        archive(items, output, check, log, progress)
    except Cancelled:
        log("Stopped. Completed files are still in the output folder.")
    except requests.RequestException as exc:
        log(f"Network error ({type(exc).__name__}). Check your connection and retry.")
    except (OSError, sqlite3.Error) as exc:
        log(f"File error ({type(exc).__name__}). Check folder permissions, free space and path length.")
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError, KeyError, IndexError):
        log("Could not read this format. Try a fresh export with full response bodies.")
    except Exception as exc:
        log(f"Stopped after an unexpected error ({type(exc).__name__}).")


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"{TITLE} v{VERSION}")
        root.geometry("780x590")
        root.minsize(660, 500)
        bg, panel, fg, muted, accent = "#17191e", "#252930", "#f6f7fa", "#bbc3ce", "#ff895b"
        root.configure(bg=bg)
        root.option_add("*Font", "{Segoe UI} 10")
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TButton", background=panel, foreground=fg, padding=(12, 7),
                        borderwidth=0, font=("Segoe UI", 10))
        style.map("TButton", background=[("active", "#39404a")], foreground=[("disabled", "#848a95")])
        style.configure("Start.TButton", background=accent, foreground=bg, font=("Segoe UI", 10, "bold"))
        style.map("Start.TButton", background=[("active", "#ffab89")])
        style.configure("TEntry", fieldbackground=panel, foreground=fg, insertcolor=fg, padding=7,
                        bordercolor=panel, lightcolor=panel, darkcolor=panel)
        style.configure("Horizontal.TProgressbar", background=accent, troughcolor=panel,
                        borderwidth=0, thickness=5)
        body = tk.Frame(root, bg=bg, padx=24, pady=18)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(8, weight=1)
        self.path = tk.StringVar()
        self.folder = tk.StringVar(value=str(Path.home() / "Downloads" / "Saved Media"))
        self.limit = tk.StringVar(value="0")
        self.events = Queue()
        self.paused, self.stopped = Event(), Event()
        self.running = self.closing = False
        self.controls = []

        def label(parent, text, **kw):
            return tk.Label(parent, text=text, bg=bg, fg=muted, anchor="w", **kw)

        def row(number):
            frame = tk.Frame(body, bg=bg)
            frame.grid(row=number, column=0, sticky="ew", pady=(0, 12))
            return frame

        header = row(0)
        tk.Label(header, text=TITLE, font=("Segoe UI", 19, "bold"), bg=bg, fg=fg).pack(side="left")
        ttk.Button(header, text="How to export", command=lambda: messagebox.showinfo(
            "Export a HAR file", EXPORT_HELP, parent=root)).pack(side="right")
        label(body, "Save media from Reddit saved posts and X bookmarks, one folder per post.").grid(
            row=1, column=0, sticky="w", pady=(0, 16))

        inputs = row(2)
        inputs.columnconfigure(0, weight=1)
        label(inputs, "Local export (HAR, JSON, MHTML or HTML)").grid(row=0, column=0, sticky="w")
        entry = ttk.Entry(inputs, textvariable=self.path)
        entry.grid(row=1, column=0, sticky="ew")
        choose = ttk.Button(inputs, text="Choose file", command=self.choose_file)
        choose.grid(row=1, column=1, padx=(8, 0))
        self.controls += [entry, choose]
        label(body, "Keep exports private. The app reads the file locally and downloads media online.").grid(
            row=3, column=0, sticky="w", pady=(0, 16))
        dest = row(4)
        dest.columnconfigure(0, weight=1)
        label(dest, "Output folder").grid(row=0, column=0, sticky="w")
        folder = ttk.Entry(dest, textvariable=self.folder)
        folder.grid(row=1, column=0, sticky="ew")
        browse = ttk.Button(dest, text="Browse", command=self.choose_folder)
        browse.grid(row=1, column=1, padx=(8, 16))
        label(dest, "Post limit (0 = all)").grid(row=0, column=2, sticky="w")
        limit = ttk.Entry(dest, textvariable=self.limit, width=9)
        limit.grid(row=1, column=2)
        self.controls += [folder, browse, limit]
        buttons = row(5)
        self.start = ttk.Button(buttons, text="Download media", style="Start.TButton", command=self.begin)
        self.start.pack(side="left")
        self.pause = ttk.Button(buttons, text="Pause", command=self.toggle_pause)
        self.stop = ttk.Button(buttons, text="Stop", command=self.cancel)
        self.status = label(buttons, "Ready")
        self.status.pack(side="right")
        self.bar = ttk.Progressbar(body)
        self.bar.grid(row=6, column=0, sticky="ew")
        label(body, "Activity").grid(row=7, column=0, sticky="w", pady=(12, 5))
        area = tk.Frame(body, bg=panel)
        area.grid(row=8, column=0, sticky="nsew")
        self.log = tk.Text(area, bg=panel, fg=fg, bd=0, padx=12, pady=8, wrap="word",
                           width=1, height=5, state="disabled")
        scroll = ttk.Scrollbar(area, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(80, self.poll)

    def choose_file(self):
        path = filedialog.askopenfilename(filetypes=[("Saved posts", "*.har *.json *.mhtml *.mht *.html *.htm")])
        if path:
            self.path.set(path)

    def choose_folder(self):
        path = filedialog.askdirectory()
        if path:
            self.folder.set(path)

    def begin(self):
        path = self.path.get().strip()
        output = self.folder.get().strip()
        limit = self.limit.get().strip() or "0"
        if not Path(path).is_file():
            return messagebox.showwarning("Choose file", "Choose your exported file first.")
        if not output or not re.fullmatch(r"[0-9]{1,7}", limit):
            return messagebox.showwarning("Settings", "Choose an output folder and a whole number (0 for all).")
        self.stopped.clear()
        self.paused.clear()
        self.running = True
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.status.configure(text="Reading posts…")
        self.bar.configure(value=0)
        for widget in self.controls:
            widget.configure(state="disabled")
        self.start.pack_forget()
        self.pause.configure(text="Pause", state="normal")
        self.stop.configure(state="normal")
        self.pause.pack(side="left", padx=(0, 8))
        self.stop.pack(side="left")

        def check():
            while self.paused.is_set() and not self.stopped.wait(0.15):
                pass
            if self.stopped.is_set():
                raise Cancelled()

        def work():
            try:
                run_job(path, int(limit), output, check, self.events.put,
                        lambda n, total: self.events.put((n, total)))
            finally:
                self.events.put(None)

        Thread(target=work, daemon=True).start()

    def toggle_pause(self):
        if self.paused.is_set():
            self.paused.clear()
            self.pause.configure(text="Pause")
        else:
            self.paused.set()
            self.pause.configure(text="Resume")

    def cancel(self):
        self.stopped.set()
        self.paused.clear()
        self.pause.configure(state="disabled")
        self.stop.configure(state="disabled")
        self.status.configure(text="Stopping…")

    def close(self):
        if self.running:
            self.closing = True
            self.cancel()
        else:
            self.root.destroy()

    def poll(self):
        for _ in range(200):
            try:
                event = self.events.get_nowait()
            except Empty:
                break
            if event is None:
                self.running = False
                if self.closing:
                    self.root.destroy()
                    return
                for widget in self.controls:
                    widget.configure(state="normal")
                self.status.configure(text="Ready")
                self.pause.pack_forget()
                self.stop.pack_forget()
                self.start.pack(side="left")
            elif isinstance(event, tuple):
                n, total = event
                self.bar.configure(value=n, maximum=total)
                if not self.stopped.is_set():
                    self.status.configure(text=f"Post {n} of {total}")
            else:
                self.log.configure(state="normal")
                self.log.insert("end", event + "\n")
                self.log.see("end")
                self.log.configure(state="disabled")
        self.root.after(80, self.poll)


if __name__ == "__main__":
    window = tk.Tk()
    if sys.argv[1:] == ["--self-test"]:
        # A packaging check that requires neither an account nor network access.
        from archive import ffmpeg_path
        window.withdraw()
        app = App(window)
        window.update()
        window.destroy()
        from io import BytesIO
        import ijson
        from archive import combine
        from posts import html_posts
        example = '<shreddit-post id="t3_demo" content-href="https://i.redd.it/test.jpg"/>'
        if (list(ijson.items(BytesIO(b'{"x":[1]}'), "x.item")) != [1]
                or not list(html_posts(example)) or not ffmpeg_path()):
            sys.exit(1)
        if getattr(sys, "frozen", False):
            # Synthetic video and audio are only supplied during packaging checks.
            fixtures = Path(sys.executable).resolve().parent / "self-test"
            if fixtures.is_dir() and not (fixtures / "result.mp4").exists():
                combine(fixtures / "video.mp4", fixtures / "audio.mp4", fixtures / "result.mp4")
        sys.exit(0)
    else:
        App(window)
        window.mainloop()
