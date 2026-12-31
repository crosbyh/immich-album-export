"""Exporting an album end to end, with Immich's responses faked."""

import pytest

import export_album as exporter


class FakeDownload:
    def __init__(self, content, fail=False):
        self.content = content
        self.fail = fail

    def iter_content(self, chunk_size):
        yield self.content[:2]
        if self.fail:
            raise ConnectionError("connection dropped")
        yield self.content[2:]


@pytest.fixture
def album(monkeypatch):
    """An album as {asset_id: (filename, content)}; tests fill it in."""
    assets = {}
    monkeypatch.setattr(exporter, "check_server_version", lambda: None)
    monkeypatch.setattr(exporter, "get_album_info", lambda album_id: {})
    monkeypatch.setattr(
        exporter,
        "get_album_assets",
        lambda album_id: [{"id": i, "originalFileName": name} for i, (name, _) in assets.items()],
    )
    monkeypatch.setattr(exporter, "download_asset", lambda i: FakeDownload(assets[i][1]))
    return assets


def visible_files(path):
    return {p.name: p.read_bytes() for p in path.iterdir() if p.name != ".export-manifest.json"}


def test_photos_sharing_a_filename_are_all_exported(album, tmp_path):
    album["aaaaaaaa-1"] = ("IMG_1.jpg", b"first phone")
    album["bbbbbbbb-2"] = ("IMG_1.jpg", b"second phone")

    assert exporter.export_album("album", tmp_path) == {"exported": 2, "skipped": 0}
    assert visible_files(tmp_path) == {
        "IMG_1.jpg": b"first phone",
        "IMG_1-bbbbbbbb.jpg": b"second phone",
    }
    assert exporter.export_album("album", tmp_path) == {"exported": 0, "skipped": 2}


def test_interrupted_download_leaves_no_partial_file(album, tmp_path, monkeypatch):
    album["aaaaaaaa-1"] = ("IMG_1.jpg", b"photo")
    monkeypatch.setattr(exporter, "download_asset", lambda i: FakeDownload(b"photo", fail=True))

    with pytest.raises(ConnectionError):
        exporter.export_album("album", tmp_path)

    assert list(tmp_path.iterdir()) == []
