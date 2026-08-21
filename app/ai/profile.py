"""
Candidate profile loading.

The profile is the context every AI prompt is built around: who the candidate
is, what they are looking for, and what to weight when scoring a listing. It
lives in a markdown file you own rather than in code, so it can be edited — or
swapped per run via PROFILE_PATH — without touching the repo.

Resolution order:
  1. an explicit path passed to load_profile()
  2. $PROFILE_PATH
  3. ./profile.md relative to the working directory, then profile.md at the repo root

An explicitly chosen path (1 or 2) is authoritative: if it doesn't exist, that
is an error rather than a reason to fall back. Silently scoring against a
different profile because a path was mistyped is worse than failing.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

DEFAULT_FILENAME = "profile.md"
EXAMPLE_FILENAME = "profile.example.md"

REPO_ROOT = Path(__file__).resolve().parents[2]


class ProfileNotFound(FileNotFoundError):
    """No usable candidate profile file could be located."""


def candidate_paths(path: Optional[str] = None) -> List[Path]:
    """Paths that are checked, in order, for a profile file."""
    if path:
        return [Path(path).expanduser()]

    env_path = os.getenv("PROFILE_PATH")
    if env_path:
        # Deliberately chosen — don't quietly fall back to a different profile.
        return [Path(env_path).expanduser()]

    paths = [Path.cwd() / DEFAULT_FILENAME, REPO_ROOT / DEFAULT_FILENAME]

    # Preserve order while dropping duplicates (cwd is often the repo root).
    seen = set()
    unique = []
    for candidate in paths:
        resolved = candidate.expanduser()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def load_profile(path: Optional[str] = None) -> str:
    """Read the candidate profile. Raises ProfileNotFound if there isn't one."""
    checked = candidate_paths(path)

    for candidate in checked:
        if not candidate.is_file():
            continue
        text = candidate.read_text(encoding="utf-8").strip()
        if not text:
            raise ProfileNotFound(
                f"Candidate profile {candidate} is empty. Fill it in — the AI analysis "
                "has nothing to score listings against without it."
            )
        logger.debug("Loaded candidate profile from %s", candidate)
        return text

    locations = "\n  ".join(str(p) for p in checked)
    raise ProfileNotFound(
        f"No candidate profile found. Looked in:\n  {locations}\n\n"
        f"Copy {EXAMPLE_FILENAME} to {DEFAULT_FILENAME} and fill in your background, "
        "or point PROFILE_PATH at your own file."
    )
