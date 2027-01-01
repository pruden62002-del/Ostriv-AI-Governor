import unittest

import app
from ocr_geometry import normalized_box_center, prepare_ocr_image
from town_state import parse_hud_fields
from PIL import Image


def box_at(x, y, half_size=2):
    return [
        [x - half_size, y - half_size],
        [x + half_size, y - half_size],
        [x + half_size, y + half_size],
        [x - half_size, y + half_size],
    ]


class PositionedOCRResult:
    def __init__(self, items):
        self.txts = [item[0] for item in items]
        self.boxes = [box_at(item[1], item[2]) for item in items]
        self.scores = [0.99 for _ in items]


class OCRGeometryTests(unittest.TestCase):
    def test_reference_sized_boxes_keep_their_positions(self):
        self.assertEqual(normalized_box_center(box_at(778, 7), (1600, 900)), (778, 7))

    def test_smaller_hud_coordinates_are_scaled_before_parsing(self):
        items = [
            ("October", 622, 6),
            ("1740", 623, 19),
            ("322", 692, 13),
            ("13967.02", 749, 13),
        ]
        result = PositionedOCRResult(items)
        hud = app.OCRWorker.extract_ostriv_hud(result, (1280, 720))
        self.assertEqual(parse_hud_fields(hud), {
            "game_date": "October 1740",
            "population": 322,
            "treasury": 13967.02,
        })

    def test_nonpositive_dimensions_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "positive"):
            normalized_box_center(box_at(10, 10), (0, 720))

    def test_ocr_image_is_scaled_to_reference_height_without_distortion(self):
        image = prepare_ocr_image(Image.new("RGB", (1280, 720)))
        self.assertEqual(image.size, (1600, 900))
        image = prepare_ocr_image(Image.new("RGB", (1280, 800)))
        self.assertEqual(image.size, (1440, 900))


if __name__ == "__main__":
    unittest.main()

