"""YouTube Video Downloader — Flask + yt-dlp.

Only download videos you own, have rights to, or that are Creative Commons.
Files are downloaded to a temp folder, streamed to the user, then deleted.
"""
import os
import re
import shutil
import tempfile
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from flask import Flask, jsonify, render_template, request, send_file, after_this_request
import yt_dlp

app = Flask(__name__)

MAX_DURATION = int(os.getenv("MAX_DURATION_SECONDS", "7200"))       # 2 hours
MAX_FILESIZE_MB = int(os.getenv("MAX_FILESIZE_MB", "500"))
RATE_LIMIT = int(os.getenv("RATE_LIMIT_PER_MINUTE", "10"))
ALLOWED_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtu.be", "www.youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com",
}

_hits = defaultdict(deque)
_lock = threading.Lock()


def rate_limited(ip: str) -> bool:
    now = time.time()
    with _lock:
        q = _hits[ip]
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return True
        q.append(now)
        return False


def valid_youtube_url(url: str) -> bool:
    try:
        p = urlparse(url.strip())
    except Exception:
        return False
    if p.scheme not in ("http", "https"):
        return False
    host = (p.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        return False
    # must look like a video link, not a bare homepage
    if host.endswith("youtu.be"):
        return len(p.path.strip("/")) >= 6
    return bool(re.search(r"(watch\?|/shorts/|/live/|/embed/)", url))


def ydl_opts(extra=None):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 3,
        "extractor_args": {"youtubepot-bgutilhttp": {"base_url": [os.getenv("POT_PROVIDER_URL", "http://host.docker.internal:4416")]}},
        "proxy": os.getenv("YT_PROXY", "socks5://host.docker.internal:1080"),
    }
    if extra:
        opts.update(extra)
    return opts


def human_size(n):
    if not n:
        return None
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/healthz")
def healthz():
    return jsonify(ok=True)


@app.route("/api/info", methods=["POST"])
def api_info():
    if rate_limited(request.remote_addr or "unknown"):
        return jsonify(error="Bohat zyada requests — 1 minute ruk kar dobara try karein."), 429
    url = (request.get_json(silent=True) or {}).get("url", "")
    if not valid_youtube_url(url):
        return jsonify(error="Sahi YouTube video link paste karein (youtube.com/watch ya youtu.be)."), 400
    try:
        with yt_dlp.YoutubeDL(ydl_opts()) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        return jsonify(error=f"Video info nahi mili: {str(e)[:200]}"), 502

    duration = info.get("duration") or 0
    if duration > MAX_DURATION:
        return jsonify(error=f"Video bohat lambi hai (max {MAX_DURATION // 60} minute allowed)."), 400

    heights = {}
    for f in info.get("formats", []):
        h = f.get("height")
        if h and f.get("vcodec") not in (None, "none"):
            size = f.get("filesize") or f.get("filesize_approx")
            if h not in heights or (size and size > (heights[h] or 0)):
                heights[h] = size
    qualities = [
        {"height": h, "label": f"{h}p MP4", "size": human_size(heights[h])}
        for h in sorted(heights, reverse=True)
    ]
    return jsonify(
        title=info.get("title"),
        thumbnail=info.get("thumbnail"),
        duration=duration,
        uploader=info.get("uploader"),
        view_count=info.get("view_count"),
        qualities=qualities,
    )


@app.route("/api/download", methods=["POST"])
def api_download():
    if rate_limited(request.remote_addr or "unknown"):
        return jsonify(error="Bohat zyada requests — 1 minute ruk kar dobara try karein."), 429
    data = request.get_json(silent=True) or {}
    url = data.get("url", "")
    kind = data.get("kind", "mp4")          # mp4 | mp3
    height = data.get("height")             # e.g. 720
    if not valid_youtube_url(url):
        return jsonify(error="Sahi YouTube video link paste karein."), 400
    if kind not in ("mp4", "mp3"):
        return jsonify(error="Format ghalat hai."), 400
    try:
        height = int(height) if height else 720
    except (TypeError, ValueError):
        return jsonify(error="Quality ghalat hai."), 400
    if height < 144 or height > 4320:
        return jsonify(error="Quality ghalat hai."), 400

    tmpdir = tempfile.mkdtemp(prefix="ytdl-")

    @after_this_request
    def cleanup(response):
        shutil.rmtree(tmpdir, ignore_errors=True)
        return response

    if kind == "mp3":
        fmt = "bestaudio/best"
        extra = {
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        }
        ext = "mp3"
    else:
        fmt = (f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]"
               f"/bestvideo[height<={height}]+bestaudio/best[height<={height}]/best")
        extra = {"merge_output_format": "mp4"}
        ext = "mp4"

    last_err = None
    path = None
    for client in (None, "android_vr", "ios", "tv", "mweb"):
        opts = ydl_opts({
            "format": fmt,
            "outtmpl": os.path.join(tmpdir, "%(title).80s.%(ext)s"),
            "max_filesize": MAX_FILESIZE_MB * 1024 * 1024,
            "fragment_retries": 5,
            **extra,
        })
        if client:
            opts["extractor_args"] = {
                **opts.get("extractor_args", {}),
                "youtube": {"player_client": [client]},
            }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                path = ydl.prepare_filename(info)
            break
        except Exception as e:
            last_err = e
            path = None
            for f in os.listdir(tmpdir):
                os.remove(os.path.join(tmpdir, f))
    try:
        if path is None:
            raise last_err or RuntimeError("download failed")
        if kind == "mp3":
            path = os.path.splitext(path)[0] + ".mp3"
        elif not path.endswith(".mp4"):
            cand = os.path.splitext(path)[0] + ".mp4"
            if os.path.exists(cand):
                path = cand
        if not os.path.exists(path):
            files = os.listdir(tmpdir)
            if not files:
                return jsonify(error="Download fail ho gaya, dobara try karein."), 502
            path = os.path.join(tmpdir, files[0])
    except Exception as e:
        return jsonify(error=f"Download fail: {str(e)[:200]}"), 502

    return send_file(path, as_attachment=True,
                     download_name=os.path.basename(path),
                     mimetype="audio/mpeg" if ext == "mp3" else "video/mp4")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
