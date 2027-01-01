"""Coordinate helpers for OCR layouts calibrated on a reference image size."""

from __future__ import annotations

from typing import Optional, Sequence, Tuple


REFERENCE_SIZE = (1600, 900)


def normalized_box_center(box: Sequence[Sequence[float]],
                         image_size: Optional[Tuple[int, int]] = None,
                         reference_size: Tuple[int, int] = REFERENCE_SIZE) -> Tuple[int, int]:
    """Return a box center in the reference coordinate space.

    OCR layouts are calibrated against a 1600x900 analysis image. Scaling
    coordinates by the actual OCR image dimensions lets the same layout
    positions work at other capture resolutions.
    """
    x = sum(float(point[0]) for point in box) / len(box)
    y = sum(float(point[1]) for point in box) / len(box)
    if image_size is not None:
        width, height = image_size
        if width <= 0 or height <= 0:
            raise ValueError("OCR image dimensions must be positive.")
        x *= reference_size[0] / width
        y *= reference_size[1] / height
    return int(round(x)), int(round(y))


def prepare_ocr_image(image, max_size: Tuple[int, int] = REFERENCE_SIZE):
    """Scale an OCR image up or down to the reference resolution without distortion."""
    from PIL import Image

    width, height = image.size
    if width <= 0 or height <= 0:
        raise ValueError("OCR image dimensions must be positive.")
    scale = min(max_size[0] / width, max_size[1] / height)
    target_size = (max(1, round(width * scale)), max(1, round(height * scale)))
    if target_size != image.size:
        image = image.resize(target_size, Image.Resampling.LANCZOS)
    return image

