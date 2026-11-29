"""Media and schedule input validation through the panel routes."""
import io
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import pytest
from werkzeug.datastructures import FileStorage

import database as db
from routes import media_routes
from web_panel import app


def signed_in():
    client = app.test_client()
    with client.session_transaction() as session:
        session["logged_in"] = True
    return client


@pytest.fixture
def library(tmp_path, temp_db, monkeypatch):
    root = tmp_path / "media"
    (root / "music").mkdir(parents=True)
    monkeypatch.setattr(media_routes, "MEDIA_FOLDER", str(root))
    monkeypatch.setattr(media_routes, "_recent_uploads", {})
    monkeypatch.setattr(media_routes, "has_audio_stream", lambda _: True)
    monkeypatch.setattr(media_routes, "get_primary_audio_codec", lambda _: "mp3")
    monkeypatch.setattr(media_routes, "get_audio_duration", lambda _: 12)
    return root


def upload(name="sample.mp3", content=b"audio"):
    return signed_in().post("/api/media/upload", data={"file": (io.BytesIO(content), name)},
                            headers={"X-Requested-With": "XMLHttpRequest"})


def test_upload_limit_returns_413_before_probe(library, monkeypatch):
    assert app.config["MAX_CONTENT_LENGTH"] == 200 * 1024**2
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 512)
    probe = Mock()
    monkeypatch.setattr(media_routes, "has_audio_stream", probe)
    assert upload(content=b"x" * 513).status_code == 413
    probe.assert_not_called()
    assert not list((library / "music").iterdir())


@pytest.mark.parametrize("extension", ["mp3", "wav"])
def test_db_failure_removes_uploaded_file(library, monkeypatch, extension):
    monkeypatch.setattr(db, "add_media_file", Mock(side_effect=sqlite3.OperationalError("write failed")))
    monkeypatch.setattr(media_routes, "convert_to_mp3", lambda src, dst: Path(dst).write_bytes(b"converted"))
    assert upload("sample." + extension).status_code == 500
    assert not list((library / "music").iterdir())


def test_partial_input_save_is_cleaned(library, tmp_path, monkeypatch):
    staging = tmp_path / "staging"
    staging.mkdir()
    monkeypatch.setattr(media_routes.tempfile, "tempdir", str(staging))

    def interrupted(file, destination):
        Path(destination).write_bytes(b"partial")
        raise OSError("staging write failed")

    monkeypatch.setitem(app.config, "TESTING", True)
    monkeypatch.setattr(FileStorage, "save", interrupted)
    with pytest.raises(OSError, match="staging write failed"):
        upload()
    assert list(staging.iterdir()) == []


def test_concurrent_conversions_get_distinct_paths(library, monkeypatch):
    both_allocated = threading.Barrier(2)

    def convert(src, dst):
        both_allocated.wait(timeout=5)
        Path(dst).write_bytes(Path(src).read_bytes())
        return True

    monkeypatch.setattr(media_routes, "convert_to_mp3", convert)
    contents = [b"first", b"second"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda body: upload("sample.wav", body), contents))
    assert [r.status_code for r in results] == [200, 200]
    records = db.get_all_media_files("music")
    assert {row["filename"] for row in records} == {"sample.mp3", "sample_1.mp3"}
    assert {Path(row["filepath"]).read_bytes() for row in records} == set(contents)


@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize("symlink", [False, True])
def test_delete_refuses_path_outside_library(library, tmp_path, batch, symlink):
    outside = tmp_path / "external"
    outside.mkdir()
    original = outside / "sample.mp3"
    original.touch()
    stored = original
    if symlink:
        (library / "link").symlink_to(outside, target_is_directory=True)
        stored = library / "link" / "sample.mp3"
    media_id = db.add_media_file("sample.mp3", str(stored), "music")
    client = signed_in()
    if batch:
        response = client.post("/api/media/delete-batch", json={"ids": [media_id]})
    else:
        response = client.delete(f"/api/media/{media_id}/delete")
    assert response.status_code == 400
    assert original.exists()
    assert db.get_media_file(media_id)


def test_delete_refuses_external_link_pointing_into_library(library, tmp_path):
    track = library / "music" / "sample.mp3"
    track.touch()
    external_link = tmp_path / "external.mp3"
    external_link.symlink_to(track)
    media_id = db.add_media_file("sample.mp3", str(external_link), "music")
    assert signed_in().delete(f"/api/media/{media_id}/delete").status_code == 400
    assert external_link.is_symlink()
    assert db.get_media_file(media_id)


@pytest.mark.parametrize("endpoint", [
    "/api/play", "/api/stop-preview", "/api/volume", "/api/playlist/set",
    "/api/playlist/start-all", "/api/stream/start", "/api/stream/stop", "/api/media/delete-batch",
    "/api/schedules/one-time/delete-batch", "/api/schedules/recurring/delete-batch",
])
@pytest.mark.parametrize("body", ["[]", "null", '"text"', "{"])
def test_json_routes_require_objects(endpoint, body):
    response = signed_in().post(endpoint, data=body, content_type="application/json")
    assert response.status_code == 400
    assert response.is_json


@pytest.mark.parametrize("days", [{"day": 3}, "1", [True], [7], [-1], ["2"], [1.5]])
def test_invalid_recurring_weekdays_never_reach_storage(days, temp_db, monkeypatch):
    from routes import schedule_routes

    add = Mock()
    monkeypatch.setattr(db, "add_recurring_schedule", add)
    monkeypatch.setattr(schedule_routes, "find_conflict_for_recurring", lambda _: None)
    signed_in().post("/api/schedules/recurring", data={
        "media_id": "1", "days_of_week": json.dumps(days), "specific_times": "12:00",
    })
    add.assert_not_called()


def test_upload_decoders_allow_only_file_protocol(monkeypatch):
    run = Mock(return_value=Mock(returncode=0, stdout="1"))
    monkeypatch.setattr(media_routes.subprocess, "run", run)
    media_routes.has_audio_stream("sample")
    media_routes.get_audio_duration("sample")
    media_routes.get_primary_audio_codec("sample")
    media_routes.convert_to_mp3("sample", "sample.mp3")
    for call in run.call_args_list:
        cmd = call.args[0]
        index = cmd.index("-protocol_whitelist")
        assert cmd[index + 1] == "file"
        assert index < cmd.index("sample")
