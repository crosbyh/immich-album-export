"""The directory an album is exported to: what is in it, and adding to it."""

import json
import os
import re
import unicodedata
import uuid
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

MANIFEST_NAME = ".export-manifest.json"


@dataclass(frozen=True)
class PlannedFile:
    asset_id: str
    name: str
    exported: bool  # already on disk, so there is nothing to fetch


class ExportDirectory:
    """Tracks which assets have been exported to a directory, and in which format.

    Every asset gets its own filename per format, which stays the same across
    exports.
    Call plan() with the whole album, then store() each file not yet exported.
    """

    def __init__(self, path, convert_to=None):
        self._path = Path(path)
        self._path.mkdir(parents=True, exist_ok=True)
        self._convert_to = convert_to
        self._load_manifest()

    def plan(self, assets):
        """Return a PlannedFile per asset, in album order."""
        self._separate_old_conversions(assets)
        wanted = {
            self._key(a["id"]): (a["id"], self._wanted_name(a["originalFileName"])) for a in assets
        }
        planned = {key: self._keep_recorded(key, i) for key, (i, _) in wanted.items()}

        # Names held by files we keep, including other formats and other albums.
        taken = {_name_key(MANIFEST_NAME)}
        taken.update(_name_key(p.name) for p in planned.values() if p)
        taken.update(_name_key(n) for key, n in self._names.items() if key not in wanted)

        for key, (asset_id, name) in wanted.items():
            if planned[key] is None:
                name = _unique_name(name, asset_id, taken)
                taken.add(_name_key(name))
                planned[key] = PlannedFile(asset_id, name, exported=False)
        return list(planned.values())

    def store(self, planned, chunks):
        """Write a planned file from its original's bytes, converting if needed.

        The file only appears under its final name once it is complete.
        """
        download = self._temp_path()
        converted = self._temp_path(f".{self._convert_to}")
        try:
            with open(download, "wb") as f:
                for chunk in chunks:
                    f.write(chunk)
            if self._convert_to:
                _convert_image(download, converted)
                os.replace(converted, self._path / planned.name)
            else:
                os.replace(download, self._path / planned.name)
        finally:
            download.unlink(missing_ok=True)
            converted.unlink(missing_ok=True)

        key = self._key(planned.asset_id)
        self._names[key] = planned.name
        self._unverified.discard(key)
        self._save_manifest()

    def _key(self, asset_id):
        """The manifest key for an asset in the format being exported."""
        return _manifest_key(asset_id, self._convert_to)

    def _wanted_name(self, original_name):
        name = _safe_name(original_name)
        return f"{Path(name).stem}.{self._convert_to}" if self._convert_to else name

    def _separate_old_conversions(self, assets):
        """Give converted files their own keys: earlier versions recorded them
        as if they were originals. A changed extension gives them away."""
        for asset in assets:
            asset_id = asset["id"]
            suffix = Path(self._names.get(asset_id, "")).suffix
            if asset_id in self._names and suffix != Path(_safe_name(asset["originalFileName"])).suffix:
                key = _manifest_key(asset_id, suffix[1:])
                self._names.setdefault(key, self._names.pop(asset_id))
                if asset_id in self._unverified:
                    self._unverified.remove(asset_id)
                    self._unverified.add(key)

    def _keep_recorded(self, key, asset_id):
        """Plan a file under its recorded name, or None if it needs a new one."""
        recorded = self._names.get(key)
        if recorded is None or key in self._unverified:
            return None
        return PlannedFile(asset_id, recorded, exported=(self._path / recorded).exists())

    def _temp_path(self, suffix=""):
        return self._path / f".tmp-{uuid.uuid4().hex}{suffix}"

    def _load_manifest(self):
        """Load the manifest, treating a missing or corrupt one as empty."""
        try:
            manifest = json.loads((self._path / MANIFEST_NAME).read_text())
        except (OSError, ValueError):
            manifest = {}
        if not isinstance(manifest, dict):
            manifest = {}
        names, unverified = manifest.get("assets"), manifest.get("unverified")
        self._names = {
            key: n
            for key, n in (names if isinstance(names, dict) else {}).items()
            if isinstance(n, str) and n == _safe_name(n)
        }
        # Keys whose recorded file may hold a different asset's photo.
        self._unverified = set(unverified if isinstance(unverified, list) else [])
        self._distrust_shared_files()

    def _distrust_shared_files(self):
        """Mark assets recorded under one file: earlier versions let assets
        overwrite each other, so at most one of them is really there."""
        by_file = defaultdict(list)
        for key, name in self._names.items():
            if key not in self._unverified:
                try:
                    inode = (self._path / name).stat().st_ino
                except OSError:
                    inode = None
                # The inode tells IMG.jpg and img.jpg apart where they are two files.
                by_file[_name_key(name), inode].append(key)
        for keys in by_file.values():
            if len(keys) > 1:
                self._unverified.update(keys)

    def _save_manifest(self):
        manifest = {"version": 1, "assets": self._names}
        if self._unverified:
            manifest["unverified"] = sorted(self._unverified)
        temp = self._temp_path()
        try:
            temp.write_text(json.dumps(manifest, indent=2))
            os.replace(temp, self._path / MANIFEST_NAME)
        finally:
            temp.unlink(missing_ok=True)


def _manifest_key(asset_id, converted_to):
    # Originals use the bare ID, as in manifests from before formats were tracked.
    return f"{asset_id}:{converted_to}" if converted_to else asset_id


def _safe_name(name):
    """Turn a server-supplied filename into one that stays in the directory."""
    name = re.sub(r"[/\\\0]", "_", name)
    return "_" if name in ("", ".", "..") else name


def _name_key(name):
    """Names with equal keys are the same file on some filesystems."""
    return unicodedata.normalize("NFC", name).casefold()


def _unique_name(name, asset_id, taken):
    path = Path(name)
    asset_id = _safe_name(asset_id)
    candidate, length = name, 8
    while _name_key(candidate) in taken:
        # Lengthen the ID until it is unique, then pad for the pathological case.
        candidate = f"{path.stem}-{asset_id[:length].ljust(length, '_')}{path.suffix}"
        length += 4
    return candidate


def _convert_image(src_path, dest_path):
    from PIL import Image

    with Image.open(src_path) as img:
        img.convert("RGB").save(dest_path)
