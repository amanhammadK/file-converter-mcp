"""Strict canonical path-jail enforcement for sandboxed file access."""

from __future__ import annotations

import os
from pathlib import Path

from fileconv_mcp.models import SandboxViolationError, ValidationError


class PathSandbox:
    """Restricts all file reads and writes to a canonical root directory."""

    def __init__(self, root: str | Path) -> None:
        raw = Path(root)
        if not raw.exists():
            raise ValidationError(f"Sandbox root does not exist: {raw}")
        if not raw.is_dir():
            raise ValidationError(f"Sandbox root is not a directory: {raw}")
        self._root = Path(os.path.realpath(str(raw)))

    @property
    def root(self) -> Path:
        """Return the canonical root directory path."""
        return self._root

    def _assert_within_root(self, resolved: Path, original: str | Path) -> None:
        try:
            resolved.relative_to(self._root)
        except ValueError as exc:
            raise SandboxViolationError(
                f"Path '{original}' resolves outside sandbox root '{self._root}'"
            ) from exc

    def resolve_path(
        self,
        raw_path: str | Path,
        *,
        must_exist: bool = False,
        expect_dir: bool = False,
        expect_file: bool = False,
    ) -> Path:
        """Resolve a user-supplied path and verify it stays strictly within root.

        Relative paths are anchored to the sandbox root. Absolute paths are
        permitted only if their canonical real path lies within the sandbox root.
        Symlinks anywhere along the path are resolved with ``os.path.realpath``
        so symlink escapes are rejected before any I/O occurs.
        """
        path_str = str(raw_path)
        if not path_str or not path_str.strip():
            raise ValidationError("Path must be a non-empty string.")
        if "\x00" in path_str:
            raise SandboxViolationError("Path contains NUL byte.")

        candidate = Path(path_str)
        joined = candidate if candidate.is_absolute() else self._root / candidate

        # Resolve symlinks on the full path (realpath resolves existing prefixes
        # and normalizes '..' components even when the leaf does not yet exist).
        resolved = Path(os.path.realpath(str(joined)))
        self._assert_within_root(resolved, raw_path)

        # Also validate every existing ancestor in case of dangling symlinks.
        current = joined
        while not current.exists() and current != current.parent:
            if current.is_symlink():
                target = Path(os.path.realpath(str(current)))
                self._assert_within_root(target, raw_path)
            current = current.parent

        if must_exist and not resolved.exists():
            raise FileNotFoundError(f"Path not found inside sandbox: {self.display_path(resolved)}")
        if expect_dir and resolved.exists() and not resolved.is_dir():
            raise ValidationError(f"Expected a directory: {self.display_path(resolved)}")
        if expect_file and resolved.exists() and not resolved.is_file():
            raise ValidationError(f"Expected a file: {self.display_path(resolved)}")

        return resolved

    def display_path(self, resolved: Path) -> str:
        """Format a resolved sandbox path relative to root using POSIX separators."""
        try:
            rel = resolved.relative_to(self._root)
            text = rel.as_posix()
            return "." if text == "." else text
        except ValueError:
            return str(resolved)
