"""Unit tests for app.ai.profile — candidate profile file resolution."""

from pathlib import Path

import pytest

from app.ai.profile import (
    DEFAULT_FILENAME,
    EXAMPLE_FILENAME,
    ProfileNotFound,
    candidate_paths,
    load_profile,
)


@pytest.fixture(autouse=True)
def no_profile_env(monkeypatch):
    monkeypatch.delenv("PROFILE_PATH", raising=False)


class TestLoadProfile:
    def test_explicit_path_wins(self, tmp_path, monkeypatch):
        chosen = tmp_path / "chosen.md"
        chosen.write_text("# Chosen profile", encoding="utf-8")
        monkeypatch.setenv("PROFILE_PATH", str(tmp_path / "ignored.md"))
        assert load_profile(str(chosen)) == "# Chosen profile"

    def test_env_path_is_used(self, tmp_path, monkeypatch):
        target = tmp_path / "from-env.md"
        target.write_text("# From env", encoding="utf-8")
        monkeypatch.setenv("PROFILE_PATH", str(target))
        assert load_profile() == "# From env"

    def test_falls_back_to_cwd(self, tmp_path, monkeypatch):
        (tmp_path / DEFAULT_FILENAME).write_text("# From cwd", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        assert load_profile() == "# From cwd"

    def test_content_is_stripped(self, tmp_path):
        target = tmp_path / "p.md"
        target.write_text("\n\n  # Profile  \n\n", encoding="utf-8")
        assert load_profile(str(target)) == "# Profile"

    def test_missing_file_points_at_the_example(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        with pytest.raises(ProfileNotFound) as exc:
            load_profile(str(tmp_path / "nope.md"))
        assert EXAMPLE_FILENAME in str(exc.value)

    def test_broken_env_path_does_not_fall_back(self, tmp_path, monkeypatch):
        """A mistyped PROFILE_PATH must fail, not silently score against ./profile.md."""
        (tmp_path / DEFAULT_FILENAME).write_text("# Wrong profile", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("PROFILE_PATH", str(tmp_path / "typo.md"))
        with pytest.raises(ProfileNotFound):
            load_profile()

    def test_empty_file_is_an_error(self, tmp_path):
        target = tmp_path / "empty.md"
        target.write_text("   \n\n", encoding="utf-8")
        with pytest.raises(ProfileNotFound, match="empty"):
            load_profile(str(target))


class TestCandidatePaths:
    def test_explicit_path_is_the_only_candidate(self):
        assert candidate_paths("/tmp/x.md") == [Path("/tmp/x.md")]

    def test_env_path_is_checked_first(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROFILE_PATH", str(tmp_path / "env.md"))
        paths = candidate_paths()
        assert paths[0] == tmp_path / "env.md"

    def test_no_duplicate_candidates(self, monkeypatch, tmp_path):
        """cwd and the repo root are frequently the same directory."""
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("PROFILE_PATH", str(tmp_path / DEFAULT_FILENAME))
        paths = candidate_paths()
        assert len(paths) == len(set(paths))
