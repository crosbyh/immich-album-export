"""The export directory: unique, stable names and nothing lost."""

import io
import json

import pytest
from PIL import Image

from export_directory import ExportDirectory

A, B, C = "aaaaaaaa-1", "bbbbbbbb-2", "cccccccc-3"


def export(path, album, convert_to=None):
    """Export {asset_id: (filename, content)}; return the asset IDs fetched."""
    directory = ExportDirectory(path, convert_to)
    planned = directory.plan([{"id": i, "originalFileName": n} for i, (n, _) in album.items()])
    fetched = [p for p in planned if not p.exported]
    for p in fetched:
        directory.store(p, [album[p.asset_id][1]])
    return [p.asset_id for p in fetched]


def files(path):
    return {p.name: p.read_bytes() for p in path.iterdir() if p.name != ".export-manifest.json"}


def old_export(path, names, contents):
    """Lay out a directory as versions before unique names left it."""
    for name, content in contents.items():
        (path / name).write_bytes(content)
    (path / ".export-manifest.json").write_text(json.dumps({"version": 1, "assets": names}))


def png(colour):
    buf = io.BytesIO()
    Image.new("RGB", (2, 2), colour).save(buf, "PNG")
    return buf.getvalue()


def test_names_differing_only_by_case_are_kept_apart(tmp_path):
    export(tmp_path, {A: ("IMG_1.jpg", b"a"), B: ("img_1.JPG", b"b")})
    assert files(tmp_path) == {"IMG_1.jpg": b"a", "img_1-bbbbbbbb.JPG": b"b"}


def test_names_clashing_only_after_conversion_are_kept_apart(tmp_path):
    album = {A: ("IMG_1.heic", png("red")), B: ("IMG_1.jpg", png("blue"))}
    export(tmp_path, album, convert_to="png")

    assert sorted(files(tmp_path)) == ["IMG_1-bbbbbbbb.png", "IMG_1.png"]
    assert Image.open(tmp_path / "IMG_1.png").getpixel((0, 0)) == (255, 0, 0)
    assert Image.open(tmp_path / "IMG_1-bbbbbbbb.png").getpixel((0, 0)) == (0, 0, 255)
    assert export(tmp_path, album, convert_to="png") == []


def test_added_id_never_collides_with_a_real_filename(tmp_path):
    album = {A: ("x-bbbbbbbb.jpg", b"a"), B: ("x.jpg", b"b"), C: ("x.jpg", b"c")}
    export(tmp_path, {**album, "bbbbbbbb-9": ("x.jpg", b"d")})
    assert sorted(files(tmp_path).values()) == [b"a", b"b", b"c", b"d"]


def test_names_stay_the_same_when_the_album_changes(tmp_path):
    export(tmp_path, {B: ("x.jpg", b"b")})
    assert export(tmp_path, {A: ("x.jpg", b"a"), B: ("x.jpg", b"b")}) == [A]
    assert files(tmp_path) == {"x.jpg": b"b", "x-aaaaaaaa.jpg": b"a"}


def test_albums_sharing_a_directory_do_not_overwrite_each_other(tmp_path):
    export(tmp_path, {A: ("x.jpg", b"a")})
    export(tmp_path, {B: ("x.jpg", b"b")})
    assert files(tmp_path) == {"x.jpg": b"a", "x-bbbbbbbb.jpg": b"b"}


def test_deleted_file_is_fetched_again_under_the_same_name(tmp_path):
    album = {A: ("x.jpg", b"a"), B: ("x.jpg", b"b")}
    export(tmp_path, album)
    (tmp_path / "x-bbbbbbbb.jpg").unlink()
    assert export(tmp_path, album) == [B]
    assert files(tmp_path) == {"x.jpg": b"a", "x-bbbbbbbb.jpg": b"b"}


def test_recovers_photos_overwritten_by_an_older_version(tmp_path):
    old_export(tmp_path, {A: "x.jpg", B: "x.jpg", C: "y.jpg"}, {"x.jpg": b"b", "y.jpg": b"c"})
    album = {A: ("x.jpg", b"a"), B: ("x.jpg", b"b"), C: ("y.jpg", b"c")}

    assert export(tmp_path, album) == [A, B]
    assert files(tmp_path) == {"x.jpg": b"a", "x-bbbbbbbb.jpg": b"b", "y.jpg": b"c"}
    assert export(tmp_path, album) == []


@pytest.mark.parametrize("on_disk", [b"a", b"b"])
def test_recovers_overwritten_photos_from_two_albums(tmp_path, on_disk):
    old_export(tmp_path, {A: "x.jpg", B: "x.jpg"}, {"x.jpg": on_disk})

    export(tmp_path, {B: ("x.jpg", b"b")})
    assert on_disk in files(tmp_path).values()  # may be A's only copy, so it is kept
    export(tmp_path, {A: ("x.jpg", b"a")})
    assert files(tmp_path) == {"x.jpg": b"a", "x-bbbbbbbb.jpg": b"b"}


def test_older_export_without_clashes_is_not_fetched_again(tmp_path):
    old_export(tmp_path, {A: "x.jpg", B: "y.jpg"}, {"x.jpg": b"a", "y.jpg": b"b"})
    assert export(tmp_path, {A: ("x.jpg", b"a"), B: ("y.jpg", b"b")}) == []


def test_recovery_resumes_after_an_interruption(tmp_path):
    old_export(tmp_path, {A: "x.jpg", B: "x.jpg"}, {"x.jpg": b"b"})
    assets = [{"id": A, "originalFileName": "x.jpg"}, {"id": B, "originalFileName": "x.jpg"}]
    directory = ExportDirectory(tmp_path)
    directory.store(directory.plan(assets)[0], [b"a"])

    assert export(tmp_path, {A: ("x.jpg", b"a"), B: ("x.jpg", b"b")}) == [B]
    assert files(tmp_path) == {"x.jpg": b"a", "x-bbbbbbbb.jpg": b"b"}


@pytest.mark.parametrize(
    "name", ["../evil.jpg", "/evil.jpg", "a/b.jpg", "..\\evil.jpg", "..", ".", "", "a\0b.jpg"]
)
def test_server_filename_cannot_leave_the_directory(tmp_path, name):
    out = tmp_path / "out"
    export(out, {A: (name, b"a")})
    assert list(files(out).values()) == [b"a"]
    assert [p.name for p in tmp_path.iterdir()] == ["out"]


def test_asset_named_like_the_manifest_does_not_replace_it(tmp_path):
    album = {A: (".export-manifest.json", b"a")}
    export(tmp_path, album)
    assert export(tmp_path, album) == []


@pytest.mark.parametrize("content", ["not json", "[]", '{"assets": []}', '{"assets": {"a": 1}}'])
def test_corrupt_manifest_means_everything_is_fetched(tmp_path, content):
    (tmp_path / ".export-manifest.json").write_text(content)
    assert export(tmp_path, {A: ("x.jpg", b"a")}) == [A]


def test_exported_files_get_normal_permissions(tmp_path):
    (tmp_path / "plain").write_bytes(b"")
    export(tmp_path, {A: ("x.jpg", b"a")})
    assert (tmp_path / "x.jpg").stat().st_mode == (tmp_path / "plain").stat().st_mode


def test_originals_and_converted_files_are_both_kept(tmp_path):
    album = {A: ("x.png", png("red"))}
    assert export(tmp_path, album) == [A]
    assert export(tmp_path, album, convert_to="jpeg") == [A]
    assert sorted(files(tmp_path)) == ["x.jpeg", "x.png"]
    assert export(tmp_path, album) == []
    assert export(tmp_path, album, convert_to="jpeg") == []


def test_converted_files_do_not_stop_originals_being_exported(tmp_path):
    album = {A: ("x.png", png("red"))}
    export(tmp_path, album, convert_to="jpeg")
    assert export(tmp_path, album) == [A]
    assert files(tmp_path)["x.png"] == png("red")


def test_deleting_one_format_fetches_only_that_format(tmp_path):
    album = {A: ("x.png", png("red")), B: ("y.png", png("blue"))}
    export(tmp_path, album)
    export(tmp_path, album, convert_to="jpeg")
    (tmp_path / "x.jpeg").unlink()

    assert export(tmp_path, album) == []
    assert export(tmp_path, album, convert_to="jpeg") == [A]
    assert sorted(files(tmp_path)) == ["x.jpeg", "x.png", "y.jpeg", "y.png"]


def test_converting_to_the_same_extension_keeps_the_original(tmp_path):
    album = {A: ("x.png", png("red") + b"trailing")}
    export(tmp_path, album)
    export(tmp_path, album, convert_to="png")
    assert sorted(files(tmp_path)) == ["x-aaaaaaaa.png", "x.png"]
    assert files(tmp_path)["x.png"] == png("red") + b"trailing"


@pytest.mark.parametrize("old_format, new_format", [(None, "jpeg"), ("jpeg", None)])
def test_older_export_counts_only_for_its_own_format(tmp_path, old_format, new_format):
    name = "x.jpeg" if old_format else "x.png"
    old_export(tmp_path, {A: name}, {name: b"old"})
    album = {A: ("x.png", png("red"))}

    assert export(tmp_path, album, convert_to=old_format) == []
    assert export(tmp_path, album, convert_to=new_format) == [A]
    assert export(tmp_path, album, convert_to=old_format) == []
    assert files(tmp_path)[name] == b"old"


def test_recovers_overwritten_conversions_after_exporting_originals(tmp_path):
    old_export(tmp_path, {A: "x.jpeg", B: "x.jpeg"}, {"x.jpeg": b"one of them"})
    album = {A: ("x.png", png("red")), B: ("x.webp", png("blue"))}

    assert export(tmp_path, album) == [A, B]
    assert export(tmp_path, album, convert_to="jpeg") == [A, B]
    assert sorted(files(tmp_path)) == ["x-bbbbbbbb.jpeg", "x.jpeg", "x.png", "x.webp"]
