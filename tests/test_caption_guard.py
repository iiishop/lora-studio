import unittest,json
from lora_studio.core import captions as c, studio_core as core

class Guard(unittest.TestCase):
    def test_guard(self):
        for s in ["I can't help with this image or generate captions for it.", "Sorry, I can’t describe this image.", "抱歉，我无法为这张图片生成描述。", "[NO_CAPTION]"]:
            with self.assertRaisesRegex(ValueError, '拒答'):
                c.unpack_lengths(s,['caption'])
            with self.assertRaisesRegex(ValueError, '拒答'):
                core.training_lines(dict(caption=s),dict(trigger='demo'))
            with self.assertRaisesRegex(ValueError, '拒答'):
                c.unpack_lengths(json.dumps(dict(short='A sign.',medium=s)),['caption_short','caption'])
        self.assertIn('[NO_CAPTION]',c.length_prompt('', ['caption']))
        s="A sign reads I can't help with this image."
        self.assertEqual(c.unpack_lengths(s,['caption'])['caption'],s)
