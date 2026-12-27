"""图像匹配、区域裁剪与多显示器坐标换算测试（纯合成图，不依赖桌面）。"""

import numpy as np
import pytest
from PIL import Image

from app import vision
from tests.helpers import make_screen_with_patches, make_template_array, write_png


@pytest.fixture(autouse=True)
def origin_zero(monkeypatch):
    monkeypatch.setattr(vision, "screen_origin", lambda: (0, 0))


def test_parse_region_variants():
    assert vision.parse_region("") is None
    assert vision.parse_region(None) is None
    assert vision.parse_region("1,2,3") is None
    assert vision.parse_region("10，20，30，40") == (10, 20, 30, 40)
    assert vision.parse_region("30,20,10,40") is None
    assert vision.parse_region("a,1,2,3") is None


def test_to_gray_rgb_and_gray():
    rgb = np.array([[[255, 0, 0], [0, 255, 0]]], dtype=np.uint8)
    gray = vision.to_gray(rgb)
    assert gray.shape == (1, 2)
    assert gray[0, 0] == pytest.approx(255 * 0.299, rel=1e-4)
    assert gray[0, 1] == pytest.approx(255 * 0.587, rel=1e-4)
    plain = np.array([[1, 2], [3, 4]], dtype=np.float32)
    assert np.array_equal(vision.to_gray(plain), plain)


def test_load_template_returns_rgb(tmp_path):
    path = write_png(tmp_path / "tpl.png")
    arr = vision.load_template(path)
    assert arr.shape == (6, 8, 3)
    assert arr.dtype == np.uint8


def test_match_exact_hit_and_center():
    template = make_template_array()
    screen = make_screen_with_patches([(template, (23, 17))])
    hit = vision.match_template(screen, template, threshold=0.99)
    assert hit is not None
    x, y, score = hit
    assert (x, y) == (23, 17)
    assert score == pytest.approx(1.0, abs=1e-3)
    center = vision.match_center(screen, template, threshold=0.99)
    assert center[:2] == (23 + 4, 17 + 3)


def test_match_threshold_boundary_and_none_threshold():
    template = make_template_array()
    screen = make_screen_with_patches([(template, (10, 12))])
    hit = vision.match_template(screen, template, threshold=None)
    assert hit is not None
    score = hit[2]
    assert vision.match_template(screen, template, threshold=score + 0.01) is None
    assert vision.match_template(screen, template, threshold=score) is not None


def test_match_region_crops_and_returns_absolute_coordinates():
    template = make_template_array()
    screen = make_screen_with_patches([(template, (40, 30))])
    # 限定区域外的相同图案不应被命中
    assert vision.match_template(screen, template, threshold=0.99,
                                 region=(0, 0, 35, 25)) is None
    hit = vision.match_template(screen, template, threshold=0.99,
                                region=(35, 25, 60, 45))
    assert hit is not None and hit[:2] == (40, 30)


def test_match_multi_monitor_negative_origin(monkeypatch):
    template = make_template_array()
    screen = make_screen_with_patches([(template, (35, 20))], size=(60, 90))
    monkeypatch.setattr(vision, "screen_origin", lambda: (-1920, 0))
    hit = vision.match_template(screen, template, threshold=0.99)
    assert hit is not None
    assert hit[:2] == (35 - 1920, 20)
    hit_region = vision.match_template(
        screen, template, threshold=0.99, region=(-1900, 10, -1850, 40))
    assert hit_region is not None
    assert hit_region[:2] == (35 - 1920, 20)


def test_match_region_outside_screen_returns_none():
    template = make_template_array()
    screen = make_screen_with_patches([(template, (5, 5))])
    assert vision.match_template(screen, template, region=(100, 100, 150, 150)) is None
    assert vision.match_template(screen, template, region=(-50, -50, -10, -10)) is None


@pytest.mark.parametrize("screen,template", [
    (None, make_template_array()),
    (make_screen_with_patches([]), None),
])
def test_match_none_inputs(screen, template):
    assert vision.match_template(screen, template) is None


def test_match_rejects_flat_or_bad_size_templates():
    screen = make_screen_with_patches([])
    flat = np.full((6, 8, 3), 128, dtype=np.uint8)
    assert vision.match_template(screen, flat, threshold=None) is None
    tiny = np.zeros((1, 3, 3), dtype=np.uint8)
    assert vision.match_template(screen, tiny, threshold=None) is None
    huge = np.zeros((100, 120, 3), dtype=np.uint8)
    assert vision.match_template(screen, huge, threshold=None) is None


def test_grab_screen_delegates_to_pil(monkeypatch):
    class FakeImageGrab:
        @staticmethod
        def grab(bbox=None, all_screens=True):
            assert all_screens is True
            return Image.new("RGB", (4, 3), (10, 20, 30))

    monkeypatch.setattr(vision, "ImageGrab", FakeImageGrab)
    arr = vision.grab_screen()
    assert arr.shape == (3, 4, 3)
    assert tuple(arr[0, 0]) == (10, 20, 30)


def test_screen_origin_returns_tuple():
    origin = vision.screen_origin()
    assert isinstance(origin, tuple) and len(origin) == 2
    assert all(isinstance(v, int) for v in origin)