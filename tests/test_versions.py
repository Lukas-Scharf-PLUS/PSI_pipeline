"""Tests for the version record (versions.json)."""

from snap_stamps import versions


def test_pipeline_commit_comes_from_git_when_there_is_a_checkout(monkeypatch):
    monkeypatch.setattr(versions, "_git_commit", lambda folder: "abc123")
    monkeypatch.setenv(versions.PIPELINE_COMMIT_ENV, "from-the-image")
    assert versions.pipeline_commit() == "abc123"


def test_pipeline_commit_comes_from_the_image_without_git(monkeypatch):
    monkeypatch.setattr(versions, "_git_commit", lambda folder: None)
    monkeypatch.setenv(versions.PIPELINE_COMMIT_ENV, "def456")
    assert versions.pipeline_commit() == "def456"


def test_pipeline_commit_is_none_without_git_and_variable(monkeypatch):
    monkeypatch.setattr(versions, "_git_commit", lambda folder: None)
    monkeypatch.delenv(versions.PIPELINE_COMMIT_ENV, raising=False)
    assert versions.pipeline_commit() is None


def test_versions_file_records_the_pipeline_commit(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(versions, "_git_commit", lambda folder: None)
    monkeypatch.setenv(versions.PIPELINE_COMMIT_ENV, "def456")
    path = versions.write_versions(tmp_path / "logs", tmp_path / "no_snap" / "bin" / "gpt")
    recorded = json.loads(path.read_text())
    assert recorded["snap_stamps_pipeline"] == "def456"
    assert recorded["snap"] is None  # no SNAP installation there
