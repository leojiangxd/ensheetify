"""HTTP API: accounts, job submission, job status and result downloads."""
import re
import shutil
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

from api import auth, db

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
TOO_LARGE_MESSAGE = f"Files can be at most {MAX_UPLOAD_BYTES // 1024 // 1024} MB."
UPLOAD_CHUNK_BYTES = 1024 * 1024
FORM_OVERHEAD_BYTES = 64 * 1024  # room for the other form fields around an upload of the largest size
MAX_TITLE_LENGTH = 200  # same as MAX_TITLE_LENGTH in web/src/uploads.ts


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init()
    yield


app = FastAPI(title="Ensheetify", lifespan=lifespan)
router = APIRouter(prefix="/api")


class UploadRoute(APIRoute):
    """Checks the login and the size before the body is read: FastAPI stores a whole upload before it runs a route's
    dependencies."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def check_then_handle(request: Request) -> Response:
            await run_in_threadpool(auth.current_user, request.cookies.get(auth.COOKIE_NAME))
            content_length = request.headers.get("content-length", "")
            if not content_length.isdecimal():
                raise HTTPException(status_code=411, detail="The upload's size is missing.")
            if int(content_length) > MAX_UPLOAD_BYTES + FORM_OVERHEAD_BYTES:
                raise HTTPException(status_code=413, detail=TOO_LARGE_MESSAGE)
            return await handle(request)

        return check_then_handle


upload_router = APIRouter(prefix="/api", route_class=UploadRoute)
CurrentUser = Annotated[dict, Depends(auth.current_user)]


class Registration(BaseModel):
    name: str
    email: str
    password: str


class Credentials(BaseModel):
    email: str
    password: str


class NewTitle(BaseModel):
    title: str


class NewLevel(BaseModel):
    level: int


def _check_level(level: int) -> None:
    if not 1 <= level <= 5:
        raise HTTPException(status_code=400, detail="Pick a difficulty from 1 to 5.")


def _clean_title(title: str) -> str:
    title = " ".join(title.split())
    if not title:
        raise HTTPException(status_code=400, detail="Enter a name for this song.")
    if len(title) > MAX_TITLE_LENGTH:
        return title[: MAX_TITLE_LENGTH - 3].rstrip() + "..."
    return title


def _set_session_cookie(response: Response, user_id: str) -> None:
    # shortcut: secure=False so the cookie works on http://localhost, set secure=True once served over HTTPS
    response.set_cookie(
        auth.COOKIE_NAME, auth.create_session(user_id), max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax"
    )


@router.post("/auth/register", status_code=201)
def register(body: Registration, response: Response) -> dict:
    email = body.email.strip().lower()
    problem = auth.validate_registration(body.name, email, body.password)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    try:
        user = db.create_user(body.name.strip(), email, auth.hash_password(body.password))
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="An account with this email already exists. Log in instead.")
    _set_session_cookie(response, user["id"])
    return user


@router.post("/auth/login")
def login(body: Credentials, response: Response) -> dict:
    user = db.user_by_email(body.email.strip().lower())
    if user is None or not auth.verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Email or password is wrong.")
    _set_session_cookie(response, user["id"])
    return {"id": user["id"], "name": user["name"], "email": user["email"]}


@router.post("/auth/logout", status_code=204)
def logout(response: Response, session_token: auth.SessionCookie = None) -> None:
    if session_token:
        auth.delete_session(session_token)
    response.delete_cookie(auth.COOKIE_NAME)


@router.get("/auth/me")
def me(user: CurrentUser) -> dict:
    return user


def is_youtube_url(value: str) -> bool:
    """Same rule as isYouTubeUrl in web/src/components/SubmitForm.tsx."""
    parsed = urlparse(value)
    host = re.sub(r"^(www|m|music)\.", "", parsed.hostname or "")
    return parsed.scheme in ("http", "https") and host in ("youtube.com", "youtu.be")


def _save_upload(file: UploadFile, job_folder: Path) -> None:
    suffix = Path(file.filename or "").suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix) or suffix in db.RESULT_SUFFIXES.values():
        suffix = ""  # never let the client's filename shape the path or pass for a result; ffmpeg sniffs the format anyway
    bytes_written = 0
    with open(job_folder / f"source{suffix}", "wb") as target:
        while chunk := file.file.read(UPLOAD_CHUNK_BYTES):
            bytes_written += len(chunk)
            if bytes_written > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail=TOO_LARGE_MESSAGE)
            target.write(chunk)
    if bytes_written == 0:
        raise HTTPException(status_code=400, detail="That file is empty.")


@upload_router.post("/jobs", status_code=201)
def create_job(
    user: CurrentUser,
    level: Annotated[int, Form()],  # difficulty, 1 (easiest) to 5
    title: Annotated[str | None, Form()] = None,
    url: Annotated[str | None, Form()] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> dict:
    url = (url or "").strip() or None
    if file is None and url is None:
        raise HTTPException(status_code=400, detail="Choose an audio file or paste a YouTube link first.")
    if file is not None and url is not None:
        raise HTTPException(status_code=400, detail="Choose an audio file or paste a YouTube link, not both.")
    _check_level(level)
    if url and not is_youtube_url(url):
        raise HTTPException(status_code=400, detail="That is not a YouTube link. Paste one like https://www.youtube.com/watch?v=...")
    title = _clean_title(title) if title and title.strip() else None

    job_id = db.new_id()
    job_folder = db.job_dir(job_id)
    job_folder.mkdir(parents=True)
    if file is not None:
        try:
            _save_upload(file, job_folder)
        except BaseException:
            shutil.rmtree(job_folder, ignore_errors=True)
            raise
        title, source_kind = title or _clean_title(Path(file.filename or "").stem or "Untitled"), "file"
    else:
        # the url stands in as the title until the worker learns the video's real title
        title, source_kind = title or url, "youtube"
    return db.create_job(job_id, user["id"], title, source_kind, url, level)


@router.get("/jobs")
def list_jobs(user: CurrentUser) -> list[dict]:
    return db.list_jobs(user["id"])


def _own_job_or_404(job_id: str, user: dict) -> dict:
    job = db.get_job(job_id, user["id"])
    if job is None:
        raise HTTPException(status_code=404, detail="Song not found.")
    return job


@router.get("/jobs/{job_id}")
def get_job(job_id: str, user: CurrentUser) -> dict:
    return _own_job_or_404(job_id, user)


@router.patch("/jobs/{job_id}")
def rename_job(job_id: str, body: NewTitle, user: CurrentUser) -> dict:
    title = _clean_title(body.title)
    if _own_job_or_404(job_id, user)["status"] != "ready":
        db.update_job(job_id, title=title)  # the worker prints the title the job has when it finishes
    if _own_job_or_404(job_id, user)["status"] == "ready":  # it may have finished just before the update
        from ensheet import render

        render.retitle(db.job_dir(job_id), "source", title)
        db.update_job(job_id, title=title)
    return _own_job_or_404(job_id, user)


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, user: CurrentUser) -> None:
    # the pipeline recreates its output folder, so a running job can't be removed from under it
    _own_job_or_404(job_id, user)
    if not db.delete_job(job_id):
        raise HTTPException(status_code=409, detail="This song is being arranged. Delete it once it finishes.")
    shutil.rmtree(db.job_dir(job_id), ignore_errors=True)


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: str, user: CurrentUser) -> dict:
    _own_job_or_404(job_id, user)
    if not db.retry_job(job_id):
        raise HTTPException(status_code=409, detail="Only failed songs can be tried again.")
    return _own_job_or_404(job_id, user)


@router.post("/jobs/{job_id}/level")
def change_level(job_id: str, body: NewLevel, user: CurrentUser) -> dict:
    """Arrange the song again at another level, replacing its files."""
    _own_job_or_404(job_id, user)
    _check_level(body.level)
    if not db.change_level(job_id, body.level):
        raise HTTPException(status_code=409, detail="This song is being arranged. Change its level once it finishes.")
    return _own_job_or_404(job_id, user)


@router.get("/jobs/{job_id}/files/{kind}")
def download(job_id: str, kind: str, user: CurrentUser) -> FileResponse:
    job = _own_job_or_404(job_id, user)
    suffix = db.RESULT_SUFFIXES.get(kind, "")
    path = db.job_dir(job_id) / f"source{suffix}"
    if not suffix or job["status"] != "ready" or not path.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    # inline so the PDF can be embedded on the song page; <a download> still saves it with this name
    # no-cache: renaming changes the files, and a browser would otherwise reuse the old ones
    return FileResponse(path, filename=f"{job['title']}{suffix}", content_disposition_type="inline",
                        headers={"Cache-Control": "no-cache"})


app.include_router(upload_router)
app.include_router(router)
