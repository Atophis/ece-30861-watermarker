"""Standalone blind Haar-detail watermark; lossless PNG output is recommended.

This fixed signature is independent of the existing survey/API watermark.
It is not a proof of ownership and is not designed to survive resizing/JPEG.
"""
from io import BytesIO

import numpy as np
from PIL import Image

_SIGNATURE = np.unpackbits(np.frombuffer(bytes.fromhex('a6d35c9e71b48f02'), dtype=np.uint8))
_REPEATS = 3
_STEP = 8.0


def _load(width, height, source):
    """Accept a Pillow image, path, encoded bytes, or readable binary stream."""
    if any(type(value) is not int or value <= 0 for value in (width, height)):
        raise ValueError('width and height must be positive integers')
    if isinstance(source, Image.Image):
        image = source.copy()
    else:
        if isinstance(source, (bytes, bytearray)):
            source = BytesIO(source)
        with Image.open(source) as opened:
            opened.load()
            image = opened.copy()
    if image.size != (width, height):
        raise ValueError('width and height must match the source image; no resizing is performed')
    return image.convert('RGBA' if 'A' in image.getbands() or 'transparency' in image.info else 'RGB')


def _locations(array):
    """Select reproducible blocks across the image, excluding transparency."""
    h, w = array.shape[:2]
    locations = [(y, x) for y in range(0, h - 1, 2) for x in range(0, w - 1, 2)
                 if array.shape[2] == 3 or np.all(array[y:y+2, x:x+2, 3] == 255)]
    count = len(_SIGNATURE) * _REPEATS
    if len(locations) < count:
        raise ValueError(f'image needs at least {count} opaque 2-by-2 blocks')
    indexes = np.linspace(0, len(locations) - 1, count, dtype=int)
    return [locations[i] for i in indexes]


def _detail(block):
    # Orthonormal 2-D Haar vertical-detail coefficient of the blue channel.
    a, b, c, d = block.astype(float).ravel()
    return (a + b - c - d) / 2


def apply_wavelet_watermark(width, height, image_source):
    """Return a new Pillow image with a fixed 64-bit Haar-detail watermark.

    Modifies selected blue-channel 2x2 blocks, preserving dimensions and alpha.
    Raises ValueError if clipping prevents reliable embedding. The input is
    unchanged. Save the returned image as PNG to preserve the coefficient bits.
    """
    image = _load(width, height, image_source)
    array = np.array(image)
    for (y, x), bit in zip(_locations(array), np.tile(_SIGNATURE, _REPEATS)):
        block = array[y:y+2, x:x+2, 2].astype(float)
        coefficient = _detail(block)
        # Quantization index parity stores one bit. Try nearby valid targets
        # and select the smallest pixel change that survives integer clipping.
        nearest = int(round(coefficient / _STEP))
        candidates = []
        for index in range(nearest - 4, nearest + 5):
            if index % 2 != int(bit):
                continue
            # Small offsets handle saturated pixels where clipping halves
            # the intended detail change (for example, a black image).
            for offset in (0, -0.25, 0.25):
                change = ((index + offset) * _STEP - coefficient) / 2
                reconstructed = np.clip(np.rint(block + [[change, change], [-change, -change]]), 0, 255).astype(np.uint8)
                if int(round(_detail(reconstructed) / _STEP)) % 2 == int(bit):
                    candidates.append((np.sum((reconstructed.astype(float) - block) ** 2), reconstructed))
        if not candidates:
            raise ValueError('image has insufficient tonal headroom for this watermark')
        array[y:y+2, x:x+2, 2] = min(candidates, key=lambda item: item[0])[1]
    result = Image.fromarray(array)
    if not detect_wavelet_watermark(width, height, result)['detected']:
        raise ValueError('watermark verification failed')
    return result


def detect_wavelet_watermark(width, height, image_source):
    """Blind signature check; agreement is a bit-match score, not a probability.

    Requires the same dimensions and alignment. The 95% threshold is an
    engineering default, not a calibrated false-positive or security guarantee.
    """
    array = np.array(_load(width, height, image_source))
    bits = [int(round(_detail(array[y:y+2, x:x+2, 2]) / _STEP)) % 2
            for y, x in _locations(array)]
    votes = np.array(bits).reshape(_REPEATS, len(_SIGNATURE)).sum(axis=0)
    recovered = votes > _REPEATS // 2
    agreement = float(np.mean(recovered == _SIGNATURE))
    return {'detected': agreement >= 0.95, 'agreement': agreement}
