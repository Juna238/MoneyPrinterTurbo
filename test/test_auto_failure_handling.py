"""Offline regression tests for auto.py: the real cause of a failed run must reach the fallback logic.

Bug: only the last ERROR line (the generic "failed to generate video script") was kept, so a Gemini quota
or "model busy" error never triggered the model/provider switch, and a daily quota was retried in vain.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auto  # noqa: E402

QUOTA = ("2026-12-20 14:13:43 | ERROR | \"./app/services/llm.py:457\": generate_script - failed to generate script: "
         "Error: 429 RESOURCE_EXHAUSTED. {'error': {'message': 'You exceeded your current quota. * Quota exceeded for "
         "metric: generate_content_free_tier_requests, limit: 20. Generate content requests per day limit exceeded "
         "on Free Tier.', 'status': 'RESOURCE_EXHAUSTED'}}\n")
BUSY = ("2026-12-20 14:12:36 | ERROR | \"./app/services/llm.py:457\": generate_script - failed to generate script: "
        "Error: 503 UNAVAILABLE. {'error': {'message': 'This model is currently experiencing high demand.'}}\n")
SUMMARY = ("2026-12-20 14:13:43 | ERROR | \"./cli.py:1917\": run_cli - CLI task failed: task_id=abc, stage=script, "
           "error=failed to generate video script\n")


class FailureReasonTest(unittest.TestCase):
    def test_cause_beats_generic_summary(self):
        reason = auto.failure_reason(["INFO start\n", QUOTA, SUMMARY])
        self.assertIn("RESOURCE_EXHAUSTED", reason)
        self.assertNotIn("CLI task failed", reason)

    def test_daily_quota_is_marked(self):
        self.assertIn("[DAILY LIMIT]", auto.failure_reason([QUOTA, SUMMARY]))

    def test_busy_server_is_not_marked_daily(self):
        reason = auto.failure_reason([BUSY, SUMMARY])
        self.assertIn("UNAVAILABLE", reason)
        self.assertNotIn("[DAILY LIMIT]", reason)

    def test_without_hints_the_last_error_is_used(self):
        self.assertIn("CLI task failed", auto.failure_reason(["INFO x\n", SUMMARY]))

    def test_no_output(self):
        self.assertEqual(auto.failure_reason([]), "no output")


class RetryBehaviourTest(unittest.TestCase):
    def setUp(self):
        from app.config import config
        self.config = config
        self.app_before = dict(config.app)
        patches = [mock.patch.object(config, "save_config"), mock.patch.object(auto, "tool_event"),
                   mock.patch("time.sleep")]
        self.sleep = patches[2].start()
        patches[0].start()
        patches[1].start()
        self.addCleanup(mock.patch.stopall)
        config.app["llm_provider"] = "gemini"
        config.app["gemini_model_name"] = auto.GEMINI_MODELS[0]
        config.app["groq_api_key"] = ""
        config.app["openrouter_api_key"] = ""

    def tearDown(self):
        self.config.app.clear()
        self.config.app.update(self.app_before)

    def test_daily_quota_without_backup_stops_at_once(self):
        calls = []
        err = auto.failure_reason([QUOTA, SUMMARY])

        def fake(topic, job=None, script=None):
            calls.append(1)
            raise RuntimeError(f"Video step fail: {err}")

        with mock.patch.object(auto, "make_video", fake), mock.patch.object(auto, "reset_to_primary"):
            # both Gemini models are tried (their quotas are separate), then it must stop: no 60 s waits
            with self.assertRaises(RuntimeError) as ctx:
                auto.with_retries("topic")
        self.assertEqual(len(calls), len(auto.GEMINI_MODELS))
        self.sleep.assert_not_called()
        self.assertIn("GROQ_API_KEY", str(ctx.exception))

    def test_daily_quota_switches_to_groq_when_key_exists(self):
        self.config.app["groq_api_key"] = "x" * 12
        state = {"n": 0}
        err = auto.failure_reason([QUOTA, SUMMARY])

        def fake(topic, job=None, script=None):
            state["n"] += 1
            if self.config.app["llm_provider"] == "gemini":
                raise RuntimeError(f"Video step fail: {err}")
            return ("video.mp4", "script")

        with mock.patch.object(auto, "make_video", fake):
            result = auto.with_retries("topic")
        self.assertEqual(result, ("video.mp4", "script"))
        self.assertEqual(self.config.app["llm_provider"], "groq")
        self.sleep.assert_not_called()

    def test_busy_model_switches_to_the_next_gemini_model(self):
        err = auto.failure_reason([BUSY, SUMMARY])

        def fake(topic, job=None, script=None):
            if self.config.app["gemini_model_name"] == auto.GEMINI_MODELS[0]:
                raise RuntimeError(f"Video step fail: {err}")
            return ("video.mp4", "script")

        with mock.patch.object(auto, "make_video", fake):
            auto.with_retries("topic")
        self.assertEqual(self.config.app["gemini_model_name"], auto.GEMINI_MODELS[1])
        self.sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class MusicChoiceTest(unittest.TestCase):
    """Background music: what the app picked becomes the right cli flags."""

    def setUp(self):
        from app.config import config
        self.app = config.app
        self.saved = {k: self.app.get(k) for k in ("auto_music", "auto_music_volume")}
        self.addCleanup(self._restore)

    def _restore(self):
        for key, value in self.saved.items():
            if value is None:
                self.app.pop(key, None)
            else:
                self.app[key] = value

    def pick(self, music=None, volume=None):
        for key, value in (("auto_music", music), ("auto_music_volume", volume)):
            if value is None:
                self.app.pop(key, None)
            else:
                self.app[key] = value
        return auto.music_args()

    def test_default_is_quiet_random_music(self):
        self.assertEqual(self.pick(), ["--bgm-type", "random", "--bgm-volume", "0.15"])

    def test_none_and_zero_volume_mean_no_music(self):
        self.assertEqual(self.pick("none"), ["--bgm-type", "none"])
        self.assertEqual(self.pick("random", 0), ["--bgm-type", "none"])

    def test_known_song_is_passed_as_custom_file(self):
        first = auto.music_files()[0]
        self.assertEqual(self.pick(first, 0.3), ["--bgm-type", "custom", "--bgm-file", first, "--bgm-volume", "0.3"])

    def test_unknown_song_falls_back_to_random_and_never_reaches_the_command(self):
        args = self.pick("../../etc/passwd", 0.2)
        self.assertEqual(args, ["--bgm-type", "random", "--bgm-volume", "0.2"])

    def test_volume_is_clamped_and_garbage_uses_default(self):
        self.assertEqual(self.pick("random", 7)[-1], "1.0")
        self.assertEqual(self.pick("random", "abc")[-1], "0.15")

    def test_cloud_env_sets_choice(self):
        with mock.patch.dict(os.environ, {"AUTO_MUSIC": "output005.mp3", "AUTO_MUSIC_VOLUME": "0.25"}), \
                mock.patch("app.config.config.save_config"):
            auto.setup_from_env()
        self.assertEqual(self.app["auto_music"], "output005.mp3")
        self.assertEqual(self.app["auto_music_volume"], 0.25)
        with mock.patch.dict(os.environ, {"AUTO_MUSIC": "bad/name;rm", "AUTO_MUSIC_VOLUME": "9"}), \
                mock.patch("app.config.config.save_config"):
            self.app["auto_music"] = "random"
            auto.setup_from_env()
        self.assertEqual(self.app["auto_music"], "random")
        self.assertEqual(self.app["auto_music_volume"], 0.25)
