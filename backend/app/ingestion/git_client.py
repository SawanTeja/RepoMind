"""Safe subprocess Git runner for shallow cloning and updating public repositories."""

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.core.exceptions import ExternalServiceError, ValidationError
from app.ingestion.validator import validate_github_url

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GitSyncResult:
    """Result of cloning or refreshing a repository on local disk."""

    commit_sha: str
    default_branch: str
    local_path: Path
    was_fresh_clone: bool


def _git_env() -> dict[str, str]:
    """Build a hardened environment that prevents interactive auth prompts."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never",
        "LC_ALL": "C",
    }
    return env


def _run_git(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout_seconds: int = 120,
    allow_file_protocol: bool = False,
) -> str:
    """Execute a git command safely without invoking a shell or repo hooks."""
    protocol_policy = "always" if allow_file_protocol else "never"
    cmd = [
        "git",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.symlinks=false",
        "-c",
        f"protocol.file.allow={protocol_policy}",
        "-c",
        "submodule.recurse=false",
        *args,
    ]
    try:
        completed = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=_git_env(),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ExternalServiceError(
            f"Git operation timed out after {timeout_seconds}s."
        ) from exc
    except OSError as exc:
        raise ExternalServiceError(f"Failed to invoke git executable: {exc}") from exc

    if completed.returncode != 0:
        stderr = (completed.stderr or "").strip().splitlines()
        summary = stderr[-1] if stderr else f"exit code {completed.returncode}"
        logger.warning("Git command failed (%s): %s", args[0] if args else "git", summary)
        raise ExternalServiceError(f"Git operation failed: {summary}")

    return (completed.stdout or "").strip()


def clone_or_update_repo(
    repo_url: str,
    target_dir: Path,
    *,
    timeout_seconds: int = 120,
    allow_local_origin: bool = False,
) -> GitSyncResult:
    """Shallow-clone a repository or fetch the latest HEAD if already cloned."""
    if not allow_local_origin:
        parsed = validate_github_url(repo_url)
        safe_url = parsed.canonical_url
    else:
        safe_url = repo_url

    target_dir.parent.mkdir(parents=True, exist_ok=True)
    git_dir = target_dir / ".git"
    was_fresh_clone = False

    if not git_dir.is_dir():
        if target_dir.exists():
            shutil.rmtree(target_dir)
        logger.info("Cloning repository %s into %s", safe_url, target_dir)
        _run_git(
            [
                "clone",
                "--depth",
                "1",
                "--single-branch",
                "--no-tags",
                "--",
                safe_url,
                str(target_dir),
            ],
            timeout_seconds=timeout_seconds,
            allow_file_protocol=allow_local_origin,
        )
        was_fresh_clone = True
    else:
        logger.info("Fetching latest commit for %s in %s", safe_url, target_dir)
        _run_git(
            ["fetch", "--depth", "1", "--no-tags", "origin"],
            cwd=target_dir,
            timeout_seconds=timeout_seconds,
            allow_file_protocol=allow_local_origin,
        )
        _run_git(
            ["reset", "--hard", "FETCH_HEAD"],
            cwd=target_dir,
            timeout_seconds=timeout_seconds,
            allow_file_protocol=allow_local_origin,
        )
        _run_git(
            ["clean", "-fd"],
            cwd=target_dir,
            timeout_seconds=timeout_seconds,
            allow_file_protocol=allow_local_origin,
        )

    commit_sha = _run_git(
        ["rev-parse", "HEAD"],
        cwd=target_dir,
        timeout_seconds=30,
        allow_file_protocol=allow_local_origin,
    )
    try:
        branch = _run_git(
            ["symbolic-ref", "--short", "HEAD"],
            cwd=target_dir,
            timeout_seconds=30,
            allow_file_protocol=allow_local_origin,
        )
    except ExternalServiceError:
        branch = _run_git(
            ["rev-parse", "--abbrev-ref", "HEAD"],
            cwd=target_dir,
            timeout_seconds=30,
            allow_file_protocol=allow_local_origin,
        )

    return GitSyncResult(
        commit_sha=commit_sha,
        default_branch=branch or "main",
        local_path=target_dir,
        was_fresh_clone=was_fresh_clone,
    )


def remove_repo_directory(target_dir: Path, storage_root: Path) -> None:
    """Safely remove a cloned repository directory inside storage_root."""
    root_resolved = storage_root.resolve()
    target_resolved = target_dir.resolve()
    if target_resolved == root_resolved or not target_resolved.is_relative_to(root_resolved):
        raise ValidationError("Refusing to delete directory outside repository storage root.")
    if target_resolved.exists():
        shutil.rmtree(target_resolved)
