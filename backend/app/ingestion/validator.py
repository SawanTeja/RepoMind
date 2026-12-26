"""Strict GitHub repository URL validation and filesystem path-safety helpers."""

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from app.core.exceptions import ValidationError

_ALLOWED_HOSTS = {"github.com", "www.github.com"}
_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_CONTROL_OR_SPACE_RE = re.compile(r"[\s\x00-\x1f\x7f]")


@dataclass(frozen=True)
class ParsedGitHubRepo:
    """Validated and canonicalized GitHub repository identifier."""

    owner: str
    repo: str
    canonical_url: str

    @property
    def full_name(self) -> str:
        return f"{self.owner}/{self.repo}"


def validate_github_url(raw_url: str) -> ParsedGitHubRepo:
    """Validate and canonicalize a public GitHub HTTPS repository URL.

    Rejects non-HTTPS schemes, non-GitHub hosts, credentials, query/fragment
    parameters, shell/control characters, and flag-like repository names.
    """
    if not raw_url or not isinstance(raw_url, str):
        raise ValidationError("Repository URL is required.")

    cleaned = raw_url.strip()
    if len(cleaned) > 300:
        raise ValidationError("Repository URL is too long.")
    if _CONTROL_OR_SPACE_RE.search(cleaned):
        raise ValidationError("Repository URL must not contain whitespace or control characters.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise ValidationError("Only HTTPS GitHub repository URLs are supported.")
    if parsed.username or parsed.password or parsed.port:
        raise ValidationError("Repository URL must not include credentials or custom ports.")
    if (parsed.hostname or "").lower() not in _ALLOWED_HOSTS:
        raise ValidationError("Only public github.com repositories are supported.")
    if parsed.query or parsed.fragment or parsed.params:
        raise ValidationError("Repository URL must not contain query parameters or fragments.")

    segments = [seg for seg in parsed.path.split("/") if seg]
    if len(segments) != 2:
        raise ValidationError(
            "Repository URL must follow the format https://github.com/<owner>/<repo>."
        )

    owner, repo = segments
    if repo.endswith(".git"):
        repo = repo[:-4]

    if not _OWNER_RE.match(owner):
        raise ValidationError(f"Invalid GitHub owner name: '{owner}'.")
    if repo in {".", ".."} or not _REPO_RE.match(repo):
        raise ValidationError(f"Invalid GitHub repository name: '{repo}'.")

    canonical_url = f"https://github.com/{owner}/{repo}"
    return ParsedGitHubRepo(owner=owner, repo=repo, canonical_url=canonical_url)


def ensure_safe_subpath(root: Path, relative_path: str) -> Path:
    """Resolve a repo-relative path and guarantee it remains strictly inside root."""
    if not relative_path or "\x00" in relative_path:
        raise ValidationError("Invalid file path.")

    rel = Path(relative_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValidationError("Path traversal is not permitted.")

    root_resolved = root.resolve()
    candidate = root_resolved / rel

    # Reject symlinks anywhere along the path within the repository.
    current = root_resolved
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise ValidationError("Symlink paths are not permitted.")

    resolved = candidate.resolve()
    if not resolved.is_relative_to(root_resolved):
        raise ValidationError("Resolved path escapes repository root.")
    return resolved
