"""PNG, JPG and PDF become one clean picture. Anything else is refused with a reason."""

import io
import sys
import unittest

from PIL import Image, ImageDraw

from server import scan
from server.scan import BadScan, picture_of
from tests.inspection_samples import png


def corner_picture():
    """White, with a black block in the top left corner, so that a turn can be seen."""
    picture = Image.new("RGB", (600, 400), "white")
    ImageDraw.Draw(picture).rectangle([0, 0, 150, 100], fill="black")
    return picture


def saved(picture, kind, **more):
    out = io.BytesIO()
    picture.save(out, kind, **more)
    return out.getvalue()


def dark_corner(found):
    picture = Image.open(io.BytesIO(found["png"])).convert("L")
    w, h = picture.size
    spots = {"top left": (w // 20, h // 20), "top right": (w - w // 20, h // 20),
             "bottom left": (w // 20, h - h // 20), "bottom right": (w - w // 20, h - h // 20)}
    return [name for name, spot in spots.items() if picture.getpixel(spot) < 60]


class ScanTests(unittest.TestCase):
    def test_kind_comes_from_the_contents(self):
        for kind, wanted in [("PNG", "png"), ("JPEG", "jpg")]:
            found = picture_of(saved(corner_picture(), kind))
            self.assertEqual((wanted, ["top left"]), (found["kind"], dark_corner(found)))

    def test_phone_rotation_is_followed_and_hidden_details_are_dropped(self):
        exif = Image.Exif()
        exif[0x0112], exif[0x010F] = 6, "SecretCamera"
        data = saved(corner_picture(), "JPEG", exif=exif)
        found = picture_of(data)
        self.assertEqual(((400, 600), ["top right"]), ((found["width"], found["height"]), dark_corner(found)))
        self.assertIn(b"SecretCamera", data)
        self.assertNotIn(b"SecretCamera", found["png"])

    @unittest.skipUnless(sys.platform == "darwin", "PDF needs macOS")
    def test_pdf_page_is_drawn_the_right_way_round(self):
        data = saved(corner_picture(), "PDF")
        found = picture_of(data)
        self.assertEqual(("pdf", ["top left"], 2000), (found["kind"], dark_corner(found), found["width"]))
        for turn, corner in [(90, "top right"), (180, "bottom right"), (270, "bottom left")]:
            turned = data.replace(b"/Type /Page\n", b"/Type /Page /Rotate %d\n" % turn)
            self.assertNotEqual(data, turned)
            self.assertEqual([corner], dark_corner(picture_of(turned)), turn)

    @unittest.skipUnless(sys.platform == "darwin", "PDF needs macOS")
    def test_pdf_with_two_pages_is_refused(self):
        with self.assertRaisesRegex(BadScan, "2 pages"):
            picture_of(saved(corner_picture(), "PDF", save_all=True, append_images=[corner_picture()]))

    def test_bad_files_are_refused_with_a_reason(self):
        good = png()
        for data, reason in [(b"", "empty"), (b"GIF89a....", "not a PNG"), (b"<svg></svg>", "not a PNG"), (good[:60], "damaged"),
                             (b"\xff\xd8\xff rubbish", "damaged"), (b"%PDF-1.4 rubbish", "PDF"), (png((50, 50)), "too small"),
                             (good + b"0" * scan.MAX_BYTES, "larger than")]:
            with self.subTest(reason), self.assertRaisesRegex(BadScan, reason):
                picture_of(data)

    def test_png_with_several_pictures_is_refused(self):
        with self.assertRaisesRegex(BadScan, "more than one picture"):
            picture_of(saved(corner_picture(), "PNG", save_all=True, append_images=[Image.new("RGB", (600, 400), "red")]))

    def test_huge_picture_is_refused_before_it_is_opened(self):
        data = saved(Image.new("1", (9000, 9000)), "PNG")
        with self.assertRaisesRegex(BadScan, "million dots"):
            picture_of(data)


if __name__ == "__main__":
    unittest.main()
