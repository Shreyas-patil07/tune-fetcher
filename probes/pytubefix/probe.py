"""One-time, fixed-input smoke test. No downloader endpoint or media serving."""
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path

from pytubefix import YouTube

# Big Buck Bunny (c) 2008 Blender Foundation / www.bigbuckbunny.org
# CC BY 3.0: https://peach.blender.org/about/
URL = "https://www.youtube.com/watch?v=YE7VzlLtp-4"
LIMIT = 30 * 1024 * 1024
result = {"status": "pending", "pytubefix": version("pytubefix")}


def check():
    stage = "resolve"
    try:
        yt = YouTube(URL)
        stream = yt.streams.filter(only_audio=True).order_by("abr").first()
        if stream is None:
            raise ValueError("no audio stream")
        stage = "download"
        expected_size = stream.filesize
        if not 0 < expected_size <= LIMIT:
            raise ValueError("input size out of bounds")
        def check_progress(stream, chunk, bytes_remaining):
            if bytes_remaining < 0 or expected_size - bytes_remaining > LIMIT:
                raise ValueError("input exceeds limit")
        yt.register_on_progress_callback(check_progress)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(stream.download(output_path=directory, filename="source", timeout=20,
                                        max_retries=0))
            size = path.stat().st_size
            if size != expected_size:
                raise ValueError("incomplete audio download")
            stage = "inspect"
            raw = subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-show_format",
                 "-of", "json", str(path)], timeout=20,
            )
            inspected = json.loads(raw)
            duration = float(inspected["format"]["duration"])
            if not any(s["codec_type"] == "audio" for s in inspected["streams"]):
                raise ValueError("no audio in downloaded file")
            if not 0.95 * yt.length <= duration <= yt.length + 5:
                raise ValueError("unexpected duration")
            stage = "convert"
            target = Path(directory) / "sample.mp3"
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-t", "5",
                            "-vn", "-c:a", "libmp3lame", "-y", str(target)],
                           check=True, timeout=30)
            sample = json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-show_format",
                 "-of", "json", str(target)], timeout=15))
            if (not any(s.get("codec_name") == "mp3" for s in sample["streams"])
                    or float(sample["format"]["duration"]) < 4.5):
                raise ValueError("invalid MP3")
            return {"status": "passed", "pytubefix": version("pytubefix"),
                    "download_bytes": size, "audio_duration_seconds": round(duration, 2),
                    "mp3_sample_bytes": target.stat().st_size}
    except Exception as exc:
        # Do not expose URLs or tokens; distinguish HTTP status and exception types.
        return {"status": "failed", "pytubefix": version("pytubefix"),
                "stage": stage, "error_type": type(exc).__name__,
                "http_status": getattr(exc, "code", None)}


def run_once():
    global result
    try:
        run = subprocess.run([sys.executable, __file__, "--check"], capture_output=True,
                             text=True, timeout=150, check=True)
        result = json.loads(run.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        result = {"status": "failed", "stage": "timeout", "error_type": "TimeoutExpired"}
    except Exception as exc:
        result = {"status": "failed", "stage": "probe", "error_type": type(exc).__name__}
    print("PYTUBEFIX_PROBE " + json.dumps(result), flush=True)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ("/", "/healthz"):
            self.send_error(404)
            return
        response = json.dumps({"status": "healthy"} if self.path == "/healthz" else result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


if __name__ == "__main__":
    if "--check" in sys.argv:
        print(json.dumps(check()), flush=True)
    else:
        threading.Thread(target=run_once, daemon=True).start()
        ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Handler).serve_forever()
