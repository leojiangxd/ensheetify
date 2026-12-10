"""The worker process: takes queued jobs from the database and runs them through the ensheet pipeline.

    uv run python -m api.worker

Run one or more next to the API; each claims jobs atomically, so they never run the same job twice.
"""
import logging
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from api import db
from ensheet import pipeline

log = logging.getLogger(__name__)

# README difficulty table: level 1 quarter notes, 2-3 eighths, 4-5 sixteenths
GRID_FOR_LEVEL = {1: 4, 2: 8, 3: 8, 4: 16, 5: 16}
TUPLET_LEVELS = {5}  # README: only level 5 adds triplets
POLL_SECONDS = 1.0
HEARTBEAT_SECONDS = 30
STALE_AFTER = timedelta(minutes=3)  # several missed heartbeats: the worker died, so the job is queued again


class JobError(Exception):
    """A failure whose message is safe and meant to be shown to the user."""


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db.init()
    log.info("worker ready")
    while True:
        try:
            db.requeue_stale((datetime.now(timezone.utc) - STALE_AFTER).isoformat(timespec="seconds"))
            job_id = db.next_queued()
            if job_id is not None:
                process(job_id)
                continue
        except Exception:  # e.g. "database is locked" while the API and other workers write: retry, don't exit
            log.exception("worker loop failed")
        time.sleep(POLL_SECONDS)


def process(job_id: str) -> None:
    if not db.claim(job_id):  # another worker took it, or it is no longer queued
        return
    job = db.get_job(job_id)
    stopped = threading.Event()
    threading.Thread(target=_heartbeat, args=(job_id, stopped), daemon=True).start()
    out_dir = db.job_dir(job_id)
    try:
        title = job["title"]
        if job["source_kind"] == "youtube":
            source, video_title = download_youtube(job["source_url"], out_dir)
            if title == job["source_url"]:
                title = video_title
                db.set_video_title(job_id, title)
        else:
            source = next(out_dir.glob("source*"))
        pipeline.run(source, out_dir, GRID_FOR_LEVEL[job["level"]], job["level"] in TUPLET_LEVELS, title=title,
                     cache_dir=db.DATA_DIR / "cache")
    except Exception as error:  # any failure must end the job, never kill the worker
        log.exception("job %s failed", job_id)
        db.update_job(job_id, status="failed", error=user_message(error))
    else:
        db.update_job(job_id, status="ready")
    finally:
        stopped.set()


def _heartbeat(job_id: str, stopped: threading.Event) -> None:
    while not stopped.wait(HEARTBEAT_SECONDS):
        try:
            db.heartbeat(job_id)
        except Exception:  # a dead heartbeat gets a running job requeued and run twice: keep beating
            log.exception("heartbeat for job %s failed", job_id)


def download_youtube(url: str, out_dir: Path) -> tuple[Path, str]:
    import yt_dlp

    options = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "outtmpl": str(out_dir / "source.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(options) as downloader:
        info = downloader.extract_info(url, download=False)
        if info.get("is_live"):
            raise JobError("Live streams can't be arranged.")
        if (info.get("duration") or 0) > pipeline.MAX_DURATION_SECONDS:
            raise JobError(f"Songs can be at most {pipeline.MAX_DURATION_SECONDS // 60} minutes long.")
        info = downloader.process_ie_result(info, download=True)
        return Path(downloader.prepare_filename(info)), info.get("title") or url


def user_message(error: Exception) -> str:
    """Short, user-facing reason a job failed."""
    if isinstance(error, subprocess.CalledProcessError):
        return "This file couldn't be read as audio."
    if isinstance(error, JobError):
        return str(error)
    if isinstance(error, ValueError) and str(error).startswith("audio longer than"):  # raised by pipeline.decode
        return f"Songs can be at most {pipeline.MAX_DURATION_SECONDS // 60} minutes long."
    if type(error).__name__ == "DownloadError":  # yt_dlp.utils.DownloadError, without importing yt_dlp here
        return "This YouTube video couldn't be downloaded."
    return "Something went wrong while arranging this song."


if __name__ == "__main__":
    main()
