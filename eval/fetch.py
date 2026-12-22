"""Download step shared by the eval.fetch_* scripts. Each dataset archive is downloaded once into DOWNLOADS and
unpacked there; both stay in a git-ignored private/ folder, so rerunning a script only redoes the copying."""
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from eval.truth import TRUTH

DOWNLOADS = TRUTH / "real" / "private" / "_downloads"


def download(url: str, file_name: str, size: str) -> Path:
    """The archive at DOWNLOADS/file_name, downloaded first if it isn't there; size is only printed."""
    archive = DOWNLOADS / file_name
    if not archive.is_file():
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        print(f"downloading {url} ({size})")
        partial = archive.with_name(f"{file_name}.part")  # an interrupted download must not pass for the archive
        urllib.request.urlretrieve(url, partial)
        partial.replace(archive)
    return archive


def extract(archive: Path, into: Path, done_marker: Path) -> None:
    """Unpack a .zip or .tar.gz archive into a folder, unless done_marker, a path it contains, shows it already was."""
    if done_marker.exists():
        return
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as zip_file:
            zip_file.extractall(into)
    else:
        with tarfile.open(archive) as tar_file:
            tar_file.extractall(into, filter="data")
