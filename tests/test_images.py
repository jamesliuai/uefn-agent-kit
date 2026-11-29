import pytest

from package_builder import jpeg, png
from uefn_agent_kit.preflight.images import ImageError, read_image_info


def test_png_size_and_alpha(tmp_path):
    for name, data, alpha in (("rgb.png", png(1920, 1080), False), ("rgba.png", png(1440, 608, alpha=True), True),
                              ("trns.png", png(1440, 608, trns=True), True)):
        path = tmp_path / name
        path.write_bytes(data)
        info = read_image_info(path)
        assert (info.format, info.has_alpha, info.bytes) == ("PNG", alpha, len(data))
    assert (read_image_info(tmp_path / "rgb.png").width, read_image_info(tmp_path / "rgb.png").height) == (1920, 1080)


def test_jpeg_size(tmp_path):
    path = tmp_path / "tall.jpg"
    path.write_bytes(jpeg(1440, 1920))
    info = read_image_info(path)
    assert (info.format, info.width, info.height, info.has_alpha) == ("JPEG", 1440, 1920, False)


@pytest.mark.parametrize("data", [b"GIF89a....", b"\xff\xd8\xff\xd9", b""])
def test_other_files_are_rejected(tmp_path, data):
    path = tmp_path / "x.png"
    path.write_bytes(data)
    with pytest.raises(ImageError):
        read_image_info(path)
