"""Long videos (16:9, about 7 minutes, YouTube only) must not change how Shorts are made."""
import json
import os
import tempfile
import unittest
from unittest import mock

import auto
from studio import common, jobs


class ProfileTestCase(unittest.TestCase):
    def setUp(self):
        self._saved = (auto.TOPICS, auto.HISTORY, dict(auto.PROFILE), os.environ.get("MPT_MAX_OUTPUT_TOKENS"))
        self.addCleanup(self._restore)

    def _restore(self):
        auto.TOPICS, auto.HISTORY = self._saved[0], self._saved[1]
        auto.PROFILE = self._saved[2]
        if self._saved[3] is None:
            os.environ.pop("MPT_MAX_OUTPUT_TOKENS", None)
        else:
            os.environ["MPT_MAX_OUTPUT_TOKENS"] = self._saved[3]


class ProfileSwitchTest(ProfileTestCase):
    def test_long_uses_its_own_files_size_and_longer_scripts(self):
        auto.apply_profile("long")
        self.assertTrue(auto.is_long())
        self.assertTrue(auto.TOPICS.endswith("topics_long.txt"))
        self.assertTrue(auto.HISTORY.endswith("history_long.txt"))
        self.assertEqual(auto.PROFILE["aspect"], "16:9")
        self.assertEqual(auto.PROFILE["size"], (1920, 1080))
        self.assertGreaterEqual(int(os.environ["MPT_MAX_OUTPUT_TOKENS"]), 16000)
        with mock.patch.object(auto, "current_voice", return_value="hi-IN-MadhurNeural-Male"):
            rules = auto.script_rules()
        self.assertIn("900 to 1100 words", rules)
        self.assertLess(len(rules), 2000)  # the script prompt is limited to 2000 characters
        with mock.patch.object(auto, "current_voice", return_value="en-IN-NeerjaNeural-Female"):
            self.assertNotIn("Devanagari", auto.script_rules())

    def test_shorts_stay_exactly_as_before(self):
        self.assertFalse(auto.is_long())
        self.assertTrue(auto.TOPICS.endswith("topics.txt"))
        self.assertEqual(auto.PROFILE["aspect"], "9:16")
        self.assertEqual(auto.PROFILE["size"], (1080, 1920))
        self.assertEqual(auto.PROFILE["platforms"], ["youtube", "instagram"])
        with mock.patch.object(auto, "current_voice", return_value="hi-IN-MadhurNeural-Male"):
            self.assertEqual(auto.script_rules(), auto.SCRIPT_RULES)

    def test_texts(self):
        script = "पहला वाक्य यहाँ है। " * 80
        auto.apply_profile("long")
        title, caption, description = auto.texts("Free AI tools कैसे चुनें " * 6, script)
        self.assertLessEqual(len(title), 100)
        self.assertNotIn("#Shorts", title + description)
        self.assertLess(len(description), 1200)
        self.assertTrue(description.endswith("#TechSamjho #Hindi #Tech"))
        auto.apply_profile("short")
        title, _, description = auto.texts("topic", "script")
        self.assertTrue(title.endswith("#Shorts"))
        self.assertTrue(description.endswith("#Shorts"))

    def test_summary_cuts_at_a_sentence_end(self):
        text = "यह एक वाक्य है। " * 100
        out = auto.summary_of(text, 100)
        self.assertTrue(out.endswith("।"))
        self.assertLessEqual(len(out), 100)
        self.assertEqual(auto.summary_of("छोटा", 100), "छोटा")


class UploadTest(ProfileTestCase):
    def upload(self, profile, app=None):
        auto.apply_profile(profile)
        from app.config import config
        with tempfile.TemporaryDirectory() as folder:
            video = os.path.join(folder, "upload.mp4")
            open(video, "wb").close()
            keys = {"upload_post_api_key": "k" * 12, "upload_post_username": "default",
                    "upload_post_enabled": True}
            with mock.patch.dict(config.app, {**keys, **(app or {})}), mock.patch.object(auto, "tool_event"), \
                    mock.patch("studio.toolhub.record"), mock.patch("studio.toolhub.resting", return_value=""), \
                    mock.patch("app.services.upload_post.upload_post_service.upload_video",
                               return_value={"success": True}) as sent:
                auto.upload(video, "विषय", "यह पूरी script है।")
        return sent.call_args

    def test_long_goes_to_youtube_only_without_the_shorts_tag(self):
        call = self.upload("long")
        self.assertEqual(call.kwargs["platforms"], ["youtube"])
        extra = call.kwargs["youtube_extra"]
        self.assertNotIn("Shorts", extra["tags"])
        self.assertNotIn("#Shorts", extra["youtube_title"])
        self.assertIn(extra["privacyStatus"], ("private", "unlisted", "public"))

    def test_long_platforms_can_be_changed_in_the_config(self):
        call = self.upload("long", {"auto_long_platforms": ["youtube", "instagram"]})
        self.assertEqual(call.kwargs["platforms"], ["youtube", "instagram"])

    def test_shorts_still_go_to_both_with_the_shorts_tag(self):
        call = self.upload("short", {"auto_platforms": ["youtube", "instagram"]})
        self.assertEqual(call.kwargs["platforms"], ["youtube", "instagram"])
        self.assertIn("Shorts", call.kwargs["youtube_extra"]["tags"])


class MakeVideoArgsTest(ProfileTestCase):
    def run_make(self, profile, picks=False):
        auto.apply_profile(profile)
        calls = []
        with tempfile.TemporaryDirectory() as root:
            def fake_cli(task_id, args):
                calls.append(list(args))
                folder = auto.task_path(task_id)
                os.makedirs(folder, exist_ok=True)
                if "--stop-at" in args:
                    with open(os.path.join(folder, "script.json"), "w", encoding="utf-8") as f:
                        json.dump({"script": "पूरी script"}, f)
                    with open(os.path.join(folder, "subtitle.srt"), "w", encoding="utf-8") as f:
                        f.write("1\n00:00:00,000 --> 00:00:01,000\nहै\n")
                else:
                    open(os.path.join(folder, "final-1.mp4"), "wb").close()

            if picks:
                clip = os.path.join(root, "clip.mp4")
                open(clip, "wb").close()
                with open(os.path.join(root, "clip_picks.json"), "w") as f:
                    json.dump({"files": [clip], "enabled": True}, f)
            with mock.patch.object(auto, "ROOT", root), mock.patch.object(auto, "run_cli", fake_cli), \
                    mock.patch.object(auto, "burn_captions"), mock.patch.object(auto, "make_thumbnail") as thumb, \
                    mock.patch.object(auto, "current_voice", return_value="hi-IN-MadhurNeural-Male"), \
                    mock.patch.object(auto, "add_sound", side_effect=lambda folder, video, *a: (video, True, "")), \
                    mock.patch.object(auto, "quality_check", return_value={"ok": True, "problems": []}):
                auto.make_video("विषय")
        return calls, thumb

    def test_long_asks_for_a_long_landscape_video(self):
        script_args, video_args = self.run_make("long", picks=True)[0]
        self.assertEqual(script_args[script_args.index("--paragraph-number") + 1], "7")
        self.assertIn("900 to 1100 words", script_args[script_args.index("--video-script-prompt") + 1])
        self.assertEqual(video_args[video_args.index("--video-aspect") + 1], "16:9")
        self.assertEqual(video_args[video_args.index("--video-clip-duration") + 1], "8")
        # Clip Finder picks are for Shorts: a long video chooses its own clips.
        self.assertNotIn("local", video_args)
        self.assertNotIn("--video-materials", video_args)

    def test_long_cover_comes_from_the_clip_without_captions(self):
        _, thumb = self.run_make("long")
        self.assertTrue(thumb.call_args.args[1].startswith("final-"))

    def test_shorts_request_is_unchanged(self):
        (script_args, video_args), thumb = self.run_make("short")
        self.assertNotIn("--paragraph-number", script_args)
        self.assertEqual(video_args[video_args.index("--video-aspect") + 1], "9:16")
        self.assertNotIn("--video-clip-duration", video_args)
        self.assertEqual(thumb.call_args.args[1], "upload.mp4")


class JobSeparationTest(unittest.TestCase):
    def test_resume_never_mixes_shorts_and_long_jobs(self):
        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(common, "ROOT", root):
                short = jobs.create("short topic")
                long_ = jobs.create("long topic", source="long")
                for job in (short, long_):
                    jobs.update(job, status="failed")
                self.assertEqual(jobs.find_resumable()["id"], short)
                self.assertEqual(jobs.find_resumable(source="long")["id"], long_)
                self.assertIsNone(jobs.find_resumable("long topic"))
                self.assertEqual(jobs.find_resumable("long topic", source="long")["id"], long_)


class GeminiTokenLimitTest(unittest.TestCase):
    def test_default_and_override(self):
        from app.providers.llm.adapters.gemini import _max_output_tokens
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MPT_MAX_OUTPUT_TOKENS", None)
            self.assertEqual(_max_output_tokens(), 8192)
        for raw, expected in (("32000", 32000), ("999999", 60000), ("10", 1024), ("abc", 8192), ("", 8192)):
            with self.subTest(raw=raw), mock.patch.dict(os.environ, {"MPT_MAX_OUTPUT_TOKENS": raw}):
                self.assertEqual(_max_output_tokens(), expected)


if __name__ == "__main__":
    unittest.main()
