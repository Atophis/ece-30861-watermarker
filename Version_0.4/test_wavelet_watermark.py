"""Checks for the standalone Haar watermark functions."""
import unittest
from io import BytesIO
import numpy as np
from PIL import Image
from wavelet_watermark import apply_wavelet_watermark, detect_wavelet_watermark


class WaveletTests(unittest.TestCase):
    def test_round_trip_and_distortion(self):
        rng = np.random.default_rng(42)
        for mode in ('RGB', 'RGBA'):
            array = rng.integers(0, 256, (81, 99, 3), dtype=np.uint8)
            if mode == 'RGBA':
                array = np.dstack((array, np.full((81, 99), 255, dtype=np.uint8)))
                array[:4, :, 3] = 0
            original = Image.fromarray(array)
            marked = apply_wavelet_watermark(99, 81, original)
            output = BytesIO()
            marked.save(output, format='PNG')
            self.assertTrue(detect_wavelet_watermark(99, 81, output.getvalue())['detected'])
            np.testing.assert_array_equal(np.array(original), array)
            np.testing.assert_array_equal(np.array(marked)[:, :, :2], array[:, :, :2])
            if mode == 'RGBA':
                np.testing.assert_array_equal(np.array(marked)[:, :, 3], array[:, :, 3])
            difference = np.array(marked).astype(float) - array.astype(float)
            self.assertLess(np.mean(difference ** 2), 4)

    def test_flat_images(self):
        for color in ('black', 'white', 'gray'):
            source = Image.new('RGB', (64, 64), color)
            self.assertFalse(detect_wavelet_watermark(64, 64, source)['detected'])
            marked = apply_wavelet_watermark(64, 64, source)
            self.assertTrue(detect_wavelet_watermark(64, 64, marked)['detected'])

    def test_media_entry_points(self):
        from watermark import watermark_bytes, has_watermark, WatermarkError
        from detection import detect_watermark_bytes
        for fmt, suffix in (("PNG", ".png"), ("JPEG", ".jpg")):
            original = Image.new("RGB", (64, 64), (120, 140, 160))
            source = BytesIO()
            original.save(source, format=fmt)
            self.assertFalse(detect_watermark_bytes(source.getvalue(), "input" + suffix))
            marked = watermark_bytes(source.getvalue(), "input" + suffix)
            self.assertTrue(detect_watermark_bytes(marked, "input" + suffix))
            self.assertTrue(has_watermark(marked, "input" + suffix))
            with Image.open(BytesIO(marked)) as decoded:
                self.assertEqual(decoded.format, fmt)
                self.assertEqual(decoded.size, original.size)
        with self.assertRaises(WatermarkError):
            detect_watermark_bytes(b"invalid", "bad.png")
        tiny = BytesIO()
        Image.new("RGB", (8, 8)).save(tiny, format="PNG")
        self.assertFalse(detect_watermark_bytes(tiny.getvalue(), "tiny.png"))
        with self.assertRaises(WatermarkError):
            watermark_bytes(tiny.getvalue(), "tiny.png")

    def test_validation(self):
        image = Image.new('RGB', (64, 64))
        with self.assertRaises(ValueError):
            apply_wavelet_watermark(63, 64, image)
        with self.assertRaises(ValueError):
            apply_wavelet_watermark(0, 64, image)
        with self.assertRaises(ValueError):
            apply_wavelet_watermark(8, 8, Image.new('RGB', (8, 8)))


if __name__ == '__main__':
    unittest.main()
