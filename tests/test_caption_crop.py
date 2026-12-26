import unittest

from PIL import Image, ImageDraw

from lora_studio.core import studio_core as core


class CaptionCropTests(unittest.TestCase):
    def test_caption_image_uses_the_actual_training_crop(self):
        im = Image.new('RGB', (4608, 6144), 'black')
        ImageDraw.Draw(im).rectangle((0, 6050, 4607, 6143), fill='white')
        item = dict(ratio='自动', x=0.5, y=0.0, z=1.0)
        box, expected_train_size = core.geometry(im.size, item, 768)
        train = core.render(im, item, 768)
        visual = core.render(im, item, 768, output_res=1024)
        self.assertEqual(train.size, expected_train_size)
        self.assertGreater(visual.width * visual.height, train.width * train.height)
        self.assertEqual(visual.tobytes(), im.resize(visual.size, Image.Resampling.LANCZOS, box=box).tobytes())
        self.assertIsNone(visual.getbbox(), 'caption image picked up a stripe outside training pixels')

    def test_unchanged_output_size_remains_byte_identical(self):
        im = Image.new('RGB', (601, 915), 'steelblue')
        item = dict(ratio='原比例', x=0.31, y=0.47, z=1.19)
        train = core.render(im, item, 1024)
        visual = core.render(im, item, 1024, output_res=1024)
        self.assertEqual(visual.size, train.size)
        self.assertEqual(visual.tobytes(), train.tobytes())


if __name__ == '__main__':
    unittest.main()
