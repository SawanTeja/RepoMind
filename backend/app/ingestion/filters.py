"""Repository file discovery, filtering, binary detection, and SHA-256 hashing."""

import hashlib
import logging
import os
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        "dist",
        "build",
        "out",
        ".next",
        ".nuxt",
        ".svelte-kit",
        ".turbo",
        "target",
        "vendor",
        "coverage",
        ".coverage",
        ".gradle",
        ".idea",
        ".vscode",
        ".terraform",
        ".cache",
        ".eggs",
        "eggs",
        "site-packages",
    }
)

IGNORED_FILENAMES: frozenset[str] = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "uv.lock",
        "poetry.lock",
        "cargo.lock",
        "composer.lock",
        "gemfile.lock",
        "go.sum",
        "flake.lock",
        ".ds_store",
        "thumbs.db",
    }
)

IGNORED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".ico",
        ".webp",
        ".bmp",
        ".tiff",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".a",
        ".o",
        ".obj",
        ".pyc",
        ".pyo",
        ".pyd",
        ".class",
        ".jar",
        ".war",
        ".ear",
        ".wasm",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".otf",
        ".mp3",
        ".mp4",
        ".wav",
        ".ogg",
        ".flac",
        ".avi",
        ".mov",
        ".mkv",
        ".sqlite",
        ".sqlite3",
        ".db",
        ".parquet",
        ".feather",
        ".npy",
        ".npz",
        ".pt",
        ".pth",
        ".onnx",
        ".safetensors",
        ".bin",
        ".dat",
        ".map",
        ".lock",
    }
)

EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
    ".swift": "swift",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".scala": "scala",
    ".sh": "bash",
    ".bash": "bash",
    ".zsh": "bash",
    ".sql": "sql",
    ".md": "markdown",
    ".mdx": "markdown",
    ".rst": "rst",
    ".txt": "text",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".ini": "ini",
    ".cfg": "ini",
    ".xml": "xml",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "scss",
    ".graphql": "graphql",
    ".gql": "graphql",
    ".proto": "protobuf",
    ".tf": "hcl",
    ".hcl": "hcl",
}

FILENAME_TO_LANGUAGE: dict[str, str] = {
    "dockerfile": "dockerfile",
    "makefile": "makefile",
    "cmakelists.txt": "cmake",
    "jenkinsfile": "groovy",
    "justfile": "makefile",
    "procfile": "text",
}


@dataclass(frozen=True)
class DiscoveredFile:
    """A filtered, readable source/documentation file ready for parsing."""

    relative_path: str
    absolute_path: Path
    language: str
    content_hash: str
    size_bytes: int
    line_count: int
    content: str


def detect_language(path: Path) -> str | None:
    """Detect programming or config language from filename or extension."""
    lower_name = path.name.lower()
    if lower_name in FILENAME_TO_LANGUAGE:
        return FILENAME_TO_LANGUAGE[lower_name]
    if lower_name.startswith("dockerfile."):
        return "dockerfile"
    if lower_name.endswith(".env.example"):
        return "ini"
    return EXTENSION_TO_LANGUAGE.get(path.suffix.lower())


def is_binary_bytes(sample: bytes) -> bool:
    """Heuristic binary detector checking for NUL bytes and high control-byte ratio."""
    if not sample:
        return False
    if b"\x00" in sample:
        return True
    non_text = sum(1 for byte in sample if byte < 9 or (13 < byte < 32))
    return (non_text / len(sample)) > 0.30


def should_skip_filename(path: Path) -> bool:
    """Return True if the filename or extension should be excluded from indexing."""
    lower_name = path.name.lower()
    if lower_name in IGNORED_FILENAMES:
        return True
    if lower_name.endswith((".min.js", ".min.css", ".bundle.js", ".d.ts.map")):
        return True
    if path.suffix.lower() in IGNORED_EXTENSIONS:
        return True
    return False


def discover_repository_files(
    repo_root: Path,
    *,
    max_file_size_bytes: int = 524_288,
    max_repo_files: int = 5000,
) -> list[DiscoveredFile]:
    """Walk repo_root safely and return filtered, hashed source files."""
    root_resolved = repo_root.resolve()
    discovered: list[DiscoveredFile] = []

    for current_dir, dirnames, filenames in os.walk(root_resolved, followlinks=False):
        current_path = Path(current_dir)
        # Prune ignored directories and symlinked directories in-place.
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in IGNORED_DIRS
            and not d.endswith(".egg-info")
            and not (current_path / d).is_symlink()
        )

        for filename in sorted(filenames):
            if len(discovered) >= max_repo_files:
                logger.warning(
                    "Reached max_repo_files limit (%d) in %s; remaining files skipped.",
                    max_repo_files,
                    root_resolved,
                )
                return discovered

            file_path = current_path / filename
            if file_path.is_symlink() or should_skip_filename(file_path):
                continue

            language = detect_language(file_path)
            if language is None:
                continue

            try:
                stat = file_path.stat()
            except OSError:
                continue

            if stat.st_size == 0 or stat.st_size > max_file_size_bytes:
                continue

            try:
                raw_bytes = file_path.read_bytes()
            except OSError:
                continue

            if is_binary_bytes(raw_bytes[:8192]):
                continue

            try:
                content = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                continue

            if not content.strip():
                continue

            relative_posix = file_path.relative_to(root_resolved).as_posix()
            content_hash = hashlib.sha256(raw_bytes).hexdigest()
            line_count = content.count("\n") + (0 if content.endswith("\n") else 1)

            discovered.append(
                DiscoveredFile(
                    relative_path=relative_posix,
                    absolute_path=file_path,
                    language=language,
                    content_hash=content_hash,
                    size_bytes=stat.st_size,
                    line_count=line_count,
                    content=content,
                )
            )

    return discovered
