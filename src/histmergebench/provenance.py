"""Explicit allowlist plus pinned-byte verification for optional exploratory inputs."""

from dataclasses import dataclass
from pathlib import Path
import hashlib
import re

from .model import ValidationError, ident

EXPLORATORY_IDS = frozenset(f"{i:03d}" for i in range(12))


def authorize_train_ticket(file_id: str, role: str) -> None:
    if type(file_id) is not str or re.fullmatch(r"\d{3}", file_id) is None:
        raise ValidationError("ambiguous Train-Ticket file ID")
    if role != "exploratory":
        raise ValidationError("Train-Ticket role is not authorized")
    if file_id not in EXPLORATORY_IDS:
        raise ValidationError("Train-Ticket file is not explicitly allowlisted")


@dataclass(frozen=True)
class PinnedFile:
    file_id: str
    size_bytes: int
    git_blob_sha1: str

    def __post_init__(self):
        authorize_train_ticket(self.file_id, "exploratory")
        if type(self.size_bytes) is not int or self.size_bytes < 0:
            raise ValidationError("invalid pinned byte size")
        if type(self.git_blob_sha1) is not str or re.fullmatch(r"[0-9a-f]{40}", self.git_blob_sha1) is None:
            raise ValidationError("invalid pinned Git blob SHA-1")


@dataclass(frozen=True)
class TrustedExploratoryRoot:
    root: Path
    manifest_id: str
    files: tuple[PinnedFile, ...]

    def __post_init__(self):
        ident(self.manifest_id, "manifest_id")
        if not isinstance(self.root, Path) or not self.root.is_absolute() or self.root.resolve() != self.root or not self.root.is_dir():
            raise ValidationError("trusted exploratory root must be an existing canonical absolute directory")
        if any(part.is_symlink() for part in (self.root, *self.root.parents)):
            raise ValidationError("trusted exploratory root contains a symbolic link")
        if type(self.files) is not tuple or any(type(f) is not PinnedFile for f in self.files):
            raise ValidationError("trusted manifest requires PinnedFile tuple")
        ids = [f.file_id for f in self.files]
        if len(ids) != len(set(ids)):
            raise ValidationError("duplicate pinned file ID")


def git_blob_sha1(data: bytes) -> str:
    if type(data) is not bytes:
        raise ValidationError("Git blob input must be bytes")
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def open_exploratory(path: str | Path, file_id: str, role: str, trusted: TrustedExploratoryRoot, opener=open) -> bytes:
    """Return verified bytes only; caller may parse after this function succeeds."""
    authorize_train_ticket(file_id, role)  # happens before all filesystem access
    if type(trusted) is not TrustedExploratoryRoot:
        raise ValidationError("trusted exploratory root and pinned manifest required")
    pinned = {f.file_id: f for f in trusted.files}.get(file_id)
    if pinned is None:
        raise ValidationError("file ID absent from pinned manifest")
    try:
        candidate = Path(path)
    except TypeError as exc:
        raise ValidationError("invalid exploratory path") from exc
    expected = trusted.root / f"{file_id}.csv"
    if not candidate.is_absolute() or candidate != expected or candidate.name != f"{file_id}.csv":
        raise ValidationError("exploratory path is not the canonical path under trusted root")
    if candidate.is_symlink() or candidate.resolve() != candidate or not candidate.is_file():
        raise ValidationError("exploratory file is missing or aliases another path")
    with opener(candidate, "rb") as handle:
        data = handle.read()
    if type(data) is not bytes:
        raise ValidationError("exploratory opener did not return bytes")
    if len(data) != pinned.size_bytes or git_blob_sha1(data) != pinned.git_blob_sha1:
        raise ValidationError("exploratory bytes disagree with pinned source manifest")
    return data
