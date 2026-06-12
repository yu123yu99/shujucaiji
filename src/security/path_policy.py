import os
from pathlib import Path
from typing import Iterable, Optional


def safe_filename(filename: str) -> str:
    if not filename:
        raise ValueError("Invalid filename.")

    normalized = str(filename).replace("\\", "/")
    safe_name = normalized.rsplit("/", 1)[-1]
    if safe_name != filename or safe_name in {"", ".", ".."}:
        raise ValueError("Invalid filename.")
    return safe_name


def resolve_path_inside(
    path: os.PathLike | str,
    allowed_roots: Iterable[os.PathLike | str],
    *,
    must_exist: bool = False,
    allowed_extensions: Optional[Iterable[str]] = None,
) -> Path:
    candidate = Path(path).expanduser().resolve()
    roots = [Path(root).expanduser().resolve() for root in allowed_roots if root]
    if not roots:
        raise ValueError("No allowed filesystem roots are configured.")

    if not any(os.path.commonpath([str(root), str(candidate)]) == str(root) for root in roots):
        raise ValueError("Path is outside the configured storage roots.")

    if must_exist and not candidate.is_file():
        raise ValueError("Path does not reference an existing file.")

    if allowed_extensions is not None:
        normalized_extensions = {str(ext).lower() for ext in allowed_extensions}
        if candidate.suffix.lower() not in normalized_extensions:
            raise ValueError("Path has an unsupported file extension.")

    return candidate
