"""Preview geometry remains bounded when its viewport shrinks or grows."""

import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image

from video_audio_translator.visual_review_preview import ImagePreview


class ImagePreviewTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_resize_fits_whole_frame_and_preserves_layout_request(self):
        preview = ImagePreview(self.root, width=600, height=300, text="No frame")
        preview.set_image(Image.new("RGB", (1920, 1080)))
        for width, height in ((600, 90), (120, 300), (600, 300), (1, 1)):
            with self.subTest(viewport=(width, height)):
                # A withdrawn root has no window-manager resize events. Supply
                # the allocated dimensions while exercising real Tk/PIL rendering.
                with patch.object(preview, "winfo_width", return_value=width), \
                        patch.object(preview, "winfo_height", return_value=height):
                    preview._redraw()
                self.assertLessEqual(preview._photo.width(), width)
                self.assertLessEqual(preview._photo.height(), height)
                if min(width, height) > 1:
                    self.assertAlmostEqual(preview._photo.width() / preview._photo.height(),
                                           1920 / 1080, delta=0.03)
                self.assertEqual((preview.winfo_reqwidth(), preview.winfo_reqheight()),
                                 (600, 300))

    def test_message_clears_image_across_resize(self):
        preview = ImagePreview(self.root, width=600, height=300, text="No frame")
        preview.set_image(Image.new("RGB", (1920, 1080)))
        preview.set_message("Image unavailable")
        preview.place(x=0, y=0, width=100, height=50)
        self.root.update_idletasks()
        self.assertIsNone(preview._photo)
        self.assertEqual(preview.itemcget(preview._image_item, "image"), "")
        self.assertEqual(preview.itemcget(preview._text_item, "text"), "Image unavailable")


if __name__ == "__main__":
    unittest.main()
