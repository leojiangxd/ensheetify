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
from ensheet import ingest, pipeline, render

logger = logging.getLogger(__name__)

# The grid is the shortest note length notes get snapped to, as notes per bar of 4/4: 4 quarter notes, 8 eighths,
# 16 sixteenths. Finer grids keep more rhythmic detail but are harder to read (README difficulty table).
GRID_FOR_LEVEL = {1: 4, 2: 8, 3: 8, 4: 16, 5: 16}
# Tuplets fit an odd count of notes into a beat (triplets: 3 in the time of 2); README allows them at level 5 only.
TUPLET_LEVELS = {5}
POLL_SECONDS = 1.0
HEARTBEAT_SECONDS = 30  # how often a running job's heartbeat_at is refreshed to show its worker is alive
STALE_AFTER = timedelta(minutes=3)  # several missed heartbeats: the worker died, so the job is queued again
TOO_LONG_MESSAGE = f"Songs can be at most {ingest.MAX_DURATION_SECONDS // 60} minutes long."


class JobError(Exception):
    """A failure whose message is safe and meant to be shown to the user."""


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db.init()
    logger.info("worker ready")
    while True:
        try:
            db.requeue_stale((datetime.now(timezone.utc) - STALE_AFTER).isoformat(timespec="seconds"))
            job_id = db.next_queued()
            if job_id is not None:
                process(job_id)
                continue
        except Exception:  # e.g. "database is locked" while the API and other workers write: retry, don't exit
            logger.exception("worker loop failed")
        time.sleep(POLL_SECONDS)


def process(job_id: str) -> None:
    if not db.claim(job_id):  # another worker took it, or it is no longer queued
        return
    job = db.get_job(job_id)
    job_done = threading.Event()
    threading.Thread(target=_keep_heartbeat, args=(job_id, job_done), daemon=True).start()
    job_folder = db.job_dir(job_id)
    try:
        title = job["title"]
        audio_path = saved_audio(job_folder)
        # still titled with its url: the video's title was never learned
        if job["source_kind"] == "youtube" and (audio_path is None or title == job["source_url"]):
            audio_path, video_title = download_youtube(job["source_url"], job_folder)
            if title == job["source_url"]:
                title = video_title
                db.set_video_title(job_id, title)
        pipeline.run(audio_path, job_folder, GRID_FOR_LEVEL[job["level"]], job["level"] in TUPLET_LEVELS,
                     title=title, cache_dir=db.DATA_DIR / "cache")
        while not db.mark_ready(job_id, title):  # renamed while it was being arranged
            title = db.get_job(job_id)["title"]
            render.retitle(job_folder, "source", title)
    except Exception as error:  # any failure must end the job, never kill the worker
        logger.exception("job %s failed", job_id)
        db.update_job(job_id, status="failed", error=user_message(error))
    finally:
        job_done.set()


def _keep_heartbeat(job_id: str, job_done: threading.Event) -> None:
    while not job_done.wait(HEARTBEAT_SECONDS):
        try:
            db.record_heartbeat(job_id)
        except Exception:  # a dead heartbeat gets a running job requeued and run twice: keep beating
            logger.exception("heartbeat for job %s failed", job_id)


def saved_audio(job_folder: Path) -> Path | None:
    """The song's upload or finished download, None before a YouTube song is downloaded. Results of an earlier run may
    lie next to it, and so may an interrupted download, which yt-dlp names source.webm.part or source.temp.m4a."""
    return next((path for path in job_folder.glob("source*")
                 if path.stem == "source" and path.suffix not in db.RESULT_SUFFIXES.values()), None)


def download_youtube(url: str, job_folder: Path) -> tuple[Path, str]:
    import yt_dlp

    options = {
        "format": "bestaudio/best",
        "noplaylist": True,
        # noplaylist only covers a video link that also names a playlist; list no more than one entry of a playlist
        # or channel link, enough to recognize and refuse it
        "extract_flat": "in_playlist",
        "playlist_items": "1",
        "outtmpl": str(job_folder / "source.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(options) as downloader:
        video = downloader.extract_info(url, download=False)
        if video.get("_type") == "playlist":
            raise JobError("Paste a link to one video, not to a playlist or channel.")
        if video.get("is_live"):
            raise JobError("Live streams can't be arranged.")
        if (video.get("duration") or 0) > ingest.MAX_DURATION_SECONDS:
            raise JobError(TOO_LONG_MESSAGE)
        video = downloader.process_ie_result(video, download=True)
        return Path(downloader.prepare_filename(video)), video.get("title") or url


def user_message(error: Exception) -> str:
    """Short, user-facing reason a job failed."""
    if isinstance(error, subprocess.CalledProcessError):
        return "This file couldn't be read as audio."
    if isinstance(error, JobError):
        return str(error)
    if isinstance(error, ingest.AudioTooLongError):
        return TOO_LONG_MESSAGE
    if type(error).__name__ == "DownloadError":  # yt_dlp.utils.DownloadError, without importing yt_dlp here
        return "This YouTube video couldn't be downloaded."
    return "Something went wrong while arranging this song."


if __name__ == "__main__":
    main()
