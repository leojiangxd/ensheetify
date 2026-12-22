import subprocess

import numpy as np
import pytest
from fastapi.testclient import TestClient

from api import db, worker
from api.app import app
from ensheet import analyze, ingest, pipeline, render

USER = {"name": "Ada", "email": "ada@example.com", "password": "correct horse"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    db.init()
    return TestClient(app)


def register(client, **overrides):
    return client.post("/api/auth/register", json={**USER, **overrides})


def submit(client, data=None, files=None):
    return client.post("/api/jobs", data={"level": "3", **(data or {})}, files=files)


def test_register_login_logout(client):
    response = register(client)
    assert response.status_code == 201 and response.json()["email"] == USER["email"]
    assert client.get("/api/auth/me").json()["name"] == "Ada"

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401

    assert client.post("/api/auth/login", json={"email": "ADA@example.com ", "password": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "ADA@example.com ", "password": USER["password"]}).status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_register_rejects_bad_input_and_duplicates(client):
    assert register(client, name=" ").json()["detail"] == "Enter your name."
    assert register(client, email="not-an-email").status_code == 400
    assert register(client, password="short").json()["detail"] == "Use at least 8 characters."
    assert register(client).status_code == 201
    assert register(client, email="Ada@Example.com").status_code == 409


def test_jobs_require_login(client):
    assert client.get("/api/jobs").status_code == 401
    assert submit(client, {"url": "https://youtu.be/abc"}).status_code == 401


def test_job_validation(client):
    register(client)
    audio = {"file": ("song.mp3", b"ID3data", "audio/mpeg")}
    assert submit(client).json()["detail"].startswith("Choose an audio file")
    assert "not both" in submit(client, {"url": "https://youtu.be/abc"}, audio).json()["detail"]
    assert submit(client, {"level": "6", "url": "https://youtu.be/abc"}).status_code == 400
    assert submit(client, {"url": "https://example.com/watch?v=abc"}).status_code == 400
    assert submit(client, files={"file": ("empty.mp3", b"", "audio/mpeg")}).json()["detail"] == "That file is empty."
    assert db.next_queued() is None


def test_upload_is_stored_safely_and_queued(client):
    register(client)
    response = submit(client, files={"file": ("../../evil name.MP3", b"ID3data", "audio/mpeg")})
    assert response.status_code == 201
    job = response.json()
    assert (job["title"], job["status"], job["source_kind"], job["level"]) == ("evil name", "queued", "file", 3)
    assert [p.name for p in db.job_dir(job["id"]).iterdir()] == ["source.mp3"]
    assert db.next_queued() == job["id"]
    assert [j["id"] for j in client.get("/api/jobs").json()] == [job["id"]]


def test_other_users_cannot_see_jobs(client):
    register(client)
    job_id = submit(client, {"url": "https://www.youtube.com/watch?v=abc"}).json()["id"]
    client.post("/api/auth/logout")
    register(client, email="eve@example.com")
    assert client.get(f"/api/jobs/{job_id}").status_code == 404
    assert client.get(f"/api/jobs/{job_id}/files/pdf").status_code == 404
    assert client.get("/api/jobs").json() == []


def test_worker_success_then_download(client, monkeypatch):
    def fake_run(source, out_dir, grid, tuplets, title, cache_dir):
        assert (source.name, grid, tuplets, title) == ("source.wav", 8, False, "My Song")
        for ext in (".mid", ".musicxml", ".pdf"):
            (out_dir / f"source{ext}").write_bytes(b"%PDF" if ext == ".pdf" else b"x")

    monkeypatch.setattr(pipeline, "run", fake_run)
    register(client)
    job_id = submit(client, files={"file": ("My Song.wav", b"RIFF", "audio/wav")}).json()["id"]
    assert client.get(f"/api/jobs/{job_id}/files/pdf").status_code == 404  # not ready yet

    worker.process(job_id)
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "ready"
    response = client.get(f"/api/jobs/{job_id}/files/pdf")
    assert response.status_code == 200 and response.content == b"%PDF"
    assert response.headers["content-disposition"] == "inline; filename*=utf-8''My%20Song.pdf"
    assert client.get(f"/api/jobs/{job_id}/files/exe").status_code == 404


def test_worker_failure_is_reported_and_retryable(client, monkeypatch):
    def broken_run(source, out_dir, grid, tuplets, title, cache_dir):
        raise subprocess.CalledProcessError(1, ["ffmpeg"])

    monkeypatch.setattr(pipeline, "run", broken_run)
    register(client)
    job_id = submit(client, files={"file": ("notes.txt", b"hello", "text/plain")}).json()["id"]
    worker.process(job_id)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert (job["status"], job["error"]) == ("failed", "This file couldn't be read as audio.")

    assert client.post(f"/api/jobs/{job_id}/retry").json()["status"] == "queued"
    assert db.next_queued() == job_id
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 409  # only failed jobs


def test_unexpected_errors_stay_generic():
    assert worker.user_message(ValueError("internal detail")) == "Something went wrong while arranging this song."
    assert worker.user_message(ingest.AudioTooLongError("audio longer than 10 minutes")) == "Songs can be at most 10 minutes long."


def test_name_rename_and_delete(client, monkeypatch):
    register(client)
    job = submit(client, {"title": "  Moonlight   Sonata ", "url": "https://youtu.be/abc"}).json()
    assert job["title"] == "Moonlight Sonata"
    assert submit(client, {"title": "x" * 201, "url": "https://youtu.be/abc"}).json()["title"] == "x" * 197 + "..."

    # a name the user chose survives the worker learning the video title
    monkeypatch.setattr(worker, "download_youtube", lambda url, job_folder: (job_folder / "source.webm", "Video Title"))
    monkeypatch.setattr(pipeline, "run", lambda source, out_dir, grid, tuplets, title, cache_dir: None)
    worker.process(job["id"])
    assert client.get(f"/api/jobs/{job['id']}").json()["title"] == "Moonlight Sonata"
    unnamed = submit(client, {"url": "https://youtu.be/def"}).json()
    worker.process(unnamed["id"])
    assert client.get(f"/api/jobs/{unnamed['id']}").json()["title"] == "Video Title"

    retitled = []
    monkeypatch.setattr(render, "retitle", lambda out_dir, output_name, title: retitled.append((out_dir, title)))
    assert client.patch(f"/api/jobs/{job['id']}", json={"title": "Op. 27 No. 2"}).json()["title"] == "Op. 27 No. 2"
    assert client.patch(f"/api/jobs/{job['id']}", json={"title": "  "}).status_code == 400
    assert retitled == [(db.job_dir(job["id"]), "Op. 27 No. 2")]  # the printed title follows

    db.update_job(unnamed["id"], status="arranging")
    assert client.delete(f"/api/jobs/{unnamed['id']}").status_code == 409

    client.post("/api/auth/logout")
    register(client, email="eve@example.com")
    assert client.patch(f"/api/jobs/{job['id']}", json={"title": "mine"}).status_code == 404
    assert client.delete(f"/api/jobs/{job['id']}").status_code == 404
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": USER["email"], "password": USER["password"]})

    assert client.delete(f"/api/jobs/{job['id']}").status_code == 204
    assert client.get(f"/api/jobs/{job['id']}").status_code == 404
    assert not db.job_dir(job["id"]).exists()


def test_job_is_claimed_once_and_requeued_when_its_worker_dies(client):
    register(client)
    job_id = submit(client, {"url": "https://youtu.be/abc"}).json()["id"]
    assert db.claim(job_id) and not db.claim(job_id)  # a second worker can't take it
    assert db.next_queued() is None

    db.requeue_stale("2000-01-01T00:00:00+00:00")  # heartbeat is recent: still running
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "arranging"
    db.requeue_stale("2999-01-01T00:00:00+00:00")  # no heartbeat since: the worker died
    assert db.next_queued() == job_id


def test_job_arranging_from_before_heartbeats_is_requeued(client):
    register(client)
    job_id = submit(client, {"url": "https://youtu.be/abc"}).json()["id"]
    with db.connect() as connection:
        connection.execute("UPDATE jobs SET status = 'arranging', heartbeat_at = NULL WHERE id = ?", (job_id,))
    db.requeue_stale("2000-01-01T00:00:00+00:00")
    assert db.next_queued() == job_id


def test_same_audio_at_another_level_skips_analysis(client, monkeypatch, tmp_path):
    wav = tmp_path / "decoded.wav"
    wav.write_bytes(b"same audio")
    transcribed = []
    monkeypatch.setattr(ingest, "decode", lambda source, out_dir: wav)
    monkeypatch.setattr(analyze, "transcribe", lambda wav_path: transcribed.append(wav_path) or [(0.0, 0.5, 60, 0.8)])
    monkeypatch.setattr(analyze, "estimate_beats", lambda wav_path: (np.arange(0.0, 4.0), np.array([0.0])))
    monkeypatch.setattr(render, "render", lambda analysis, *args: [])
    register(client)
    for level in ("2", "4"):
        worker.process(submit(client, {"level": level}, {"file": ("song.mp3", b"ID3", "audio/mpeg")}).json()["id"])
    assert len(transcribed) == 1
    assert [job["status"] for job in client.get("/api/jobs").json()] == ["ready", "ready"]


def test_retry_reads_the_upload_not_results_of_an_interrupted_run(client, monkeypatch):
    decoded = []
    monkeypatch.setattr(pipeline, "run", lambda source, *args, **kwargs: decoded.append(source.name))
    register(client)
    job_id = submit(client, files={"file": ("song.wav", b"RIFF", "audio/wav")}).json()["id"]
    for suffix in db.RESULT_SUFFIXES.values():
        (db.job_dir(job_id) / f"source{suffix}").write_bytes(b"left over")
    worker.process(job_id)
    assert decoded == ["source.wav"]


def test_changing_the_level_arranges_the_song_again(client, monkeypatch):
    grids = []
    monkeypatch.setattr(pipeline, "run", lambda source, out_dir, grid, tuplets, **kwargs: grids.append((grid, tuplets)))
    register(client)
    job_id = submit(client, {"level": "2"}, {"file": ("song.wav", b"RIFF", "audio/wav")}).json()["id"]
    worker.process(job_id)

    changed = client.post(f"/api/jobs/{job_id}/level", json={"level": 5}).json()
    assert (changed["level"], changed["status"]) == (5, "queued")
    worker.process(job_id)
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "ready"
    assert grids == [(8, False), (16, True)]


def test_level_change_is_refused_when_invalid_running_or_not_yours(client):
    register(client)
    job_id = submit(client, {"url": "https://youtu.be/abc"}).json()["id"]
    assert client.post(f"/api/jobs/{job_id}/level", json={"level": 6}).status_code == 400
    db.claim(job_id)
    assert client.post(f"/api/jobs/{job_id}/level", json={"level": 4}).status_code == 409
    job = client.get(f"/api/jobs/{job_id}").json()
    assert (job["level"], job["status"]) == (3, "arranging")

    db.update_job(job_id, status="ready")
    client.post("/api/auth/logout")
    assert client.post(f"/api/jobs/{job_id}/level", json={"level": 4}).status_code == 401
    register(client, email="eve@example.com")
    assert client.post(f"/api/jobs/{job_id}/level", json={"level": 4}).status_code == 404
    assert db.get_job(job_id)["level"] == 3


def test_youtube_audio_is_downloaded_once_but_an_interrupted_download_is_not_used(client, monkeypatch):
    downloads, decoded = [], []

    def fake_download(url, job_folder):
        downloads.append(url)
        (job_folder / "source.webm").write_bytes(b"audio")
        return job_folder / "source.webm", "Video Title"

    monkeypatch.setattr(worker, "download_youtube", fake_download)
    monkeypatch.setattr(pipeline, "run", lambda source, *args, **kwargs: decoded.append(source.name))
    register(client)
    job_id = submit(client, {"title": "Mine", "url": "https://youtu.be/abc"}).json()["id"]
    db.job_dir(job_id).mkdir(parents=True, exist_ok=True)
    for leftover in ("source.webm.part", "source.temp.m4a", "source.pdf"):
        (db.job_dir(job_id) / leftover).write_bytes(b"half")
    worker.process(job_id)
    client.post(f"/api/jobs/{job_id}/level", json={"level": 1})
    worker.process(job_id)
    assert len(downloads) == 1 and decoded == ["source.webm", "source.webm"]


def test_upload_named_like_a_result_is_not_taken_for_one(client):
    register(client)
    job_id = submit(client, files={"file": ("song.mid", b"MThd", "audio/midi")}).json()["id"]
    assert [path.name for path in db.job_dir(job_id).iterdir()] == ["source"]


def test_song_renamed_while_arranging_is_printed_with_its_new_name(client, monkeypatch):
    register(client)
    job_id = submit(client, files={"file": ("Old.wav", b"RIFF", "audio/wav")}).json()["id"]
    retitled = []
    monkeypatch.setattr(pipeline, "run", lambda *args, **kwargs: client.patch(f"/api/jobs/{job_id}", json={"title": "New"}))
    monkeypatch.setattr(render, "retitle", lambda out_dir, output_name, title: retitled.append(title))
    worker.process(job_id)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert (job["status"], job["title"], retitled) == ("ready", "New", ["New"])


def test_running_job_can_be_neither_deleted_nor_queued_again(client):
    register(client)
    job_id = submit(client, {"url": "https://youtu.be/abc"}).json()["id"]
    db.claim(job_id)
    assert not db.delete_job(job_id) and not db.retry_job(job_id)
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "arranging"


def test_upload_is_refused_before_it_is_stored(client, monkeypatch):
    stored = []
    monkeypatch.setattr("starlette.requests.Request.form", lambda *args, **kwargs: stored.append(args))
    monkeypatch.setattr("api.app.MAX_UPLOAD_BYTES", 10)
    song = {"file": ("song.mp3", b"x" * 100_000, "audio/mpeg")}
    assert submit(client, files=song).status_code == 401
    register(client)
    assert submit(client, files=song).status_code == 413
    assert not stored


@pytest.mark.parametrize("entries, message", [
    ({"_type": "playlist", "entries": [{"id": "a", "duration": 60}]}, "not to a playlist"),
    ({"id": "a", "is_live": True}, "Live streams"),
    ({"id": "a", "duration": 601}, "at most 10 minutes"),
])
def test_youtube_link_that_is_not_one_short_video_is_never_downloaded(tmp_path, monkeypatch, entries, message):
    import yt_dlp

    downloaded = []
    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", lambda self, url, download: entries)
    monkeypatch.setattr(yt_dlp.YoutubeDL, "process_ie_result", lambda self, video, download: downloaded.append(video))
    with pytest.raises(worker.JobError, match=message):
        worker.download_youtube("https://www.youtube.com/playlist?list=PL1", tmp_path)
    assert not downloaded
