import shutil
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "src"))
sys.path.insert(0, str(TESTS))

from package_builder import jpeg, png, verse_device_actor  # noqa: E402

FIXTURE = TESTS / "fixtures" / "sample_island"
PLUGIN = "00000000-0000-4000-8000-000000000001"


class Island:
    """A copy of the sample island in a temporary folder, with helpers to add the binary files the tests need."""

    def __init__(self, root: Path):
        self.root = root

    @property
    def actors(self) -> Path:
        return self.root / "Content" / "__ExternalActors__" / "SampleIsland"

    def actor(self, name="DEVICE", label="SampleDevice", **kwargs) -> Path:
        path = self.actors / "A" / "BC" / ("%s.uasset" % name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(verse_device_actor(PLUGIN, "sample_device", label, level="SampleIsland", **kwargs))
        return path

    def listing(self, landscape=("art", "art_logo"), portrait=("tall", "tall_logo"), logo=True, logo_alpha=True,
                extra=()) -> Path:
        folder = self.root / "Listing"
        folder.mkdir(exist_ok=True)
        for name in landscape:
            (folder / ("%s.png" % name)).write_bytes(png(1920, 1080))
        for name in portrait:
            (folder / ("%s.jpg" % name)).write_bytes(jpeg(1440, 1920))
        if logo:
            (folder / "logo.png").write_bytes(png(1440, 608, alpha=logo_alpha))
        for name, data in extra:
            (folder / name).write_bytes(data)
        return folder

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def edit(self, relative: str, old: str, new: str) -> None:
        path = self.root / relative
        text = path.read_text(encoding="utf-8")
        assert old in text
        path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture
def island(tmp_path) -> Island:
    root = tmp_path / "SampleIsland"
    shutil.copytree(FIXTURE, root)
    return Island(root)
