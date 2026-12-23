"""The Studio editor must work on the video's real size: a 16:9 long video is not a Short."""
import os
import shutil
import subprocess
import tempfile
import unittest

from studio import editor


def _ass(dims, **opts):
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "e.ass")
        editor.make_ass([{"start": 0, "end": 2, "text": "namaste"}], opts, out, dims) if dims else \
            editor.make_ass([{"start": 0, "end": 2, "text": "namaste"}], opts, out)
        return open(out, encoding="utf-8").read()


class AssSizeTest(unittest.TestCase):
    def test_short_default_is_unchanged(self):
        text = _ass(None, cap_size=87, title={"text": "T", "anim": "slide"})
        self.assertIn("PlayResX: 1080", text)
        self.assertIn("PlayResY: 1920", text)
        self.assertIn("Style: Default,Noto Sans Devanagari,87,", text)
        self.assertIn(",2,40,40,400,1", text)  # bottom captions keep their old margin
        self.assertIn("Title,Noto Sans Devanagari,100,", text)
        self.assertIn(",8,40,40,260,1", text)
        self.assertIn(r"{\move(540,330,540,260,0,350)", text)

    def test_long_video_uses_landscape_play_resolution(self):
        text = _ass((1920, 1080), cap_size=87, title={"text": "T", "anim": "slide"})
        self.assertIn("PlayResX: 1920", text)
        self.assertIn("PlayResY: 1080", text)
        self.assertNotIn("PlayResY: 1920", text)
        # the 87 slider is defined for a 1920-high Short: scaled to 49 on a 1080-high video
        self.assertIn("Style: Default,Noto Sans Devanagari,49,", text)
        self.assertIn(",2,40,40,70,1", text)
        self.assertIn(",8,40,40,60,1", text)
        self.assertIn(r"{\move(960,130,960,60,0,350)", text)

    def test_caption_position_top_and_middle_on_landscape(self):
        def default_style(text):
            return next(x for x in text.splitlines() if x.startswith("Style: Default"))
        self.assertTrue(default_style(_ass((1920, 1080), cap_pos="top")).endswith(",8,40,40,60,1"))
        self.assertTrue(default_style(_ass((1920, 1080), cap_pos="middle")).endswith(",5,40,40,0,1"))
        self.assertTrue(default_style(_ass((1920, 1080), cap_pos="bottom")).endswith(",2,40,40,70,1"))

    def test_other_sizes_keep_captions_in_the_same_place(self):
        # a 720x1280 Short must keep bottom captions 400/1920 from the bottom, not 400 px
        text = _ass((720, 1280), cap_size=87)
        self.assertIn("Style: Default,Noto Sans Devanagari,58,", text)
        self.assertIn(",1,4,0,2,27,27,267,1", text)


class BuildCommandTest(unittest.TestCase):
    def graph(self, dims):
        cmd = editor.build_command(".", "x.mp4", {}, 4.0, [(0, 4.0)], "o.mp4", dims) if dims else \
            editor.build_command(".", "x.mp4", {}, 4.0, [(0, 4.0)], "o.mp4")
        return cmd[cmd.index("-filter_complex") + 1]

    def test_short_default_scales_to_portrait(self):
        self.assertIn("scale=1080:1920:", self.graph(None))
        self.assertIn("pad=1080:1920:", self.graph(None))

    def test_long_video_keeps_landscape(self):
        graph = self.graph((1920, 1080))
        self.assertIn("scale=1920:1080:", graph)
        self.assertIn("pad=1920:1080:", graph)
        self.assertNotIn("1080:1920", graph)


class VideoSizeTest(unittest.TestCase):
    def test_reads_real_size_and_falls_back(self):
        exe = editor.ffmpeg()
        if not (shutil.which(exe) or os.path.isfile(exe)):
            self.skipTest("ffmpeg not available")
        with tempfile.TemporaryDirectory() as tmp:
            for w, h in ((320, 180), (180, 320)):
                out = os.path.join(tmp, f"{w}x{h}.mp4")
                r = subprocess.run([exe, "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=blue:s={w}x{h}:d=0.5",
                                    "-pix_fmt", "yuv420p", out], capture_output=True)
                if r.returncode:
                    self.skipTest("ffmpeg cannot encode here")
                self.assertEqual(editor.video_size(out), (w, h))
            self.assertEqual(editor.video_size(os.path.join(tmp, "missing.mp4")), (1080, 1920))


if __name__ == "__main__":
    unittest.main()
