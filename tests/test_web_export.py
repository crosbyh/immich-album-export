"""Web exports must stay inside EXPORT_DIR."""

import time

import pytest

import app as web


@pytest.fixture
def export_dir(tmp_path, monkeypatch):
    path = tmp_path / "export"
    path.mkdir()
    monkeypatch.setattr(web, "EXPORT_DIR", str(path))
    monkeypatch.setattr(web, "IMMICH_URL", "http://immich.invalid")
    monkeypatch.setattr(web, "API_KEY", "test-key")
    return path


@pytest.fixture
def exported_to(monkeypatch):
    """Record where exports are sent instead of contacting Immich."""
    calls = []

    def fake_export(album_id, output_dir, **kwargs):
        calls.append(output_dir)
        return {"exported": 0, "skipped": 0}

    monkeypatch.setattr(web, "export_album", fake_export)
    return calls


def post_export(subfolder):
    return web.app.test_client().post(
        "/export", json={"album_id": "album", "subfolder": subfolder}
    )


def wait_for_job(job_id):
    client = web.app.test_client()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = client.get(f"/status/{job_id}").get_json()
        if job["state"] != "running":
            return job
        time.sleep(0.01)
    pytest.fail("export job did not finish")


@pytest.mark.parametrize(
    "subfolder", ["..", "../escaped", "trip/../../escaped", "../export-sibling", "/etc", "bad\0name"]
)
def test_rejects_subfolder_outside_export_dir(export_dir, exported_to, subfolder):
    resp = post_export(subfolder)

    assert resp.status_code == 400
    assert "inside the export directory" in resp.get_json()["error"]
    assert exported_to == []


def test_rejects_symlink_out_of_export_dir(export_dir, exported_to, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (export_dir / "link").symlink_to(outside)

    assert post_export("link").status_code == 400
    assert exported_to == []


@pytest.mark.parametrize(
    "subfolder, expected",
    [("", "."), ("vacation-2024", "vacation-2024"), ("2024/trip", "2024/trip"), ("a/../b", "b")],
)
def test_accepts_subfolder_inside_export_dir(export_dir, exported_to, subfolder, expected):
    resp = post_export(subfolder)

    assert resp.status_code == 200
    assert wait_for_job(resp.get_json()["job_id"])["state"] == "done"
    assert exported_to == [str(export_dir / expected)]
