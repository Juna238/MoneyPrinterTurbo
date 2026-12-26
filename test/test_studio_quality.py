"""Sound mix, quality check, upload block and topic picking. No network: ffmpeg makes the test clips."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import imageio_ffmpeg

import auto
from app.config import config
from studio import audio, common, dashboard, qc, topicplan, trending

FFMPEG = os.environ.get("IMAGEIO_FFMPEG_EXE") or imageio_ffmpeg.get_ffmpeg_exe()
SCRIPT = "अंतरिक्ष में आठ बड़े ग्रह सूरज के चारों ओर घूमते हैं"
SIZE = (320, 576)


class TempRoot(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(common, "ROOT", self.root).start()
        mock.patch.object(config, "save_config").start()
        saved = dict(config.app)
        self.addCleanup(lambda: (config.app.clear(), config.app.update(saved)))

    def path(self, name):
        return os.path.join(self.root, name)

    def video(self, name="upload.mp4", color="red", sound="sine=frequency=300", size=SIZE, seconds=4):
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"color=c={color}:s={size[0]}x{size[1]}:d={seconds}:r=25", "-f", "lavfi", "-i",
                        f"{sound}:d={seconds}" if sound.startswith("sine=") else sound, "-t", str(seconds),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", self.path(name)], check=True)
        return self.path(name)

    def srt(self, text=SCRIPT, end="03,500"):
        with open(self.path("captions.srt"), "w", encoding="utf-8") as f:
            f.write(f"1\n00:00:00,000 --> 00:00:{end}\n{text}\n")
        return self.path("captions.srt")


class QualityCheckTest(TempRoot):
    def check(self, video=None, srt=None, **kwargs):
        video = video or self.video()
        return qc.check(FFMPEG, video, video, srt or self.srt(), SCRIPT, SIZE, **kwargs)

    def test_a_good_video_passes(self):
        report = self.check(picks=[{"id": "a"}, {"id": "b"}])
        self.assertEqual(report["problems"], [])
        self.assertTrue(report["ok"])

    def test_wrong_size_black_screen_and_silence_fail(self):
        video = self.video(color="black", sound="anullsrc=r=44100:cl=mono", size=(576, 320))
        found = " | ".join(self.check(video)["problems"])
        for expected in ("Resolution", "Black screen", "Voice"):
            self.assertIn(expected, found)

    def test_broken_file_fails(self):
        with open(self.path("upload.mp4"), "wb") as f:
            f.write(os.urandom(50_000))
        self.assertFalse(self.check(self.path("upload.mp4"))["ok"])

    def test_bad_subtitles_short_video_repeats_and_missing_captions_fail(self):
        video = self.video()
        self.assertIn("match", self.check(video, self.srt("कुछ और ही बात"))["problems"][0])
        self.assertIn("chhoti", self.check(video, self.srt(end="09,000"))["problems"][0])
        self.assertIn("dobara", self.check(video, picks=[{"id": "a"}, {"id": "a"}])["problems"][0])
        self.assertIn("Captions", self.check(video, captions_ok=False)["problems"][0])
        self.assertIn("music", self.check(video, music_ok=False)["problems"][0])

    def test_a_failed_report_blocks_the_upload(self):
        qc.save(self.root, {"ok": False, "problems": ["Black screen mili"]})
        send = mock.patch.object(auto, "upload").start()
        result = auto.guarded_upload(None, self.path("upload.mp4"), "topic", "script")
        send.assert_not_called()
        self.assertFalse(result["success"])
        self.assertIn("Black screen", result["error"])

    def test_a_video_without_a_report_still_uploads(self):
        send = mock.patch.object(auto, "upload", return_value={"success": True}).start()
        auto.guarded_upload(None, self.path("upload.mp4"), "topic", "script")
        send.assert_called_once()


class RetryTest(TempRoot):
    def test_a_failed_check_renders_once_more_and_no_further(self):
        renders = []

        def cli(task_id, args):
            folder = self.path(os.path.join("storage", "tasks", task_id))
            os.makedirs(folder, exist_ok=True)
            if "--stop-at" in args:
                with open(os.path.join(folder, "script.json"), "w", encoding="utf-8") as f:
                    json.dump({"script": SCRIPT}, f)
                shutil.copy(self.srt(), os.path.join(folder, "subtitle.srt"))
            else:
                renders.append(task_id)
                open(os.path.join(folder, "final-1.mp4"), "w").close()

        mock.patch.object(auto, "ROOT", self.root).start()
        mock.patch.object(auto, "run_cli", cli).start()
        for name in ("burn_captions", "make_thumbnail", "write_pack", "tool_event", "scene_footage"):
            mock.patch.object(auto, name, return_value=[]).start()
        mock.patch.object(auto, "add_sound", side_effect=lambda folder, video, *a: (video, True, "")).start()
        mock.patch.object(auto, "current_voice", return_value="hi-IN-MadhurNeural-Male").start()
        mock.patch.object(auto, "clip_picks", return_value=([], {})).start()
        check = mock.patch.object(auto, "quality_check", return_value={"ok": False, "problems": ["x"]}).start()
        auto.make_video("विषय", script=SCRIPT)
        self.assertEqual((len(renders), check.call_count), (2, 2))


class SoundTest(TempRoot):
    def test_music_and_scene_sounds_are_mixed_under_the_voice(self):
        self.video("voice.mp4")
        music, label = audio.choose_music(self.root, "random", "", 1)
        self.assertTrue(label.startswith("app-music-"))
        effects = audio.make_whooshes(self.path("fx.wav"), [2.0], 4)
        audio.mix(FFMPEG, self.root, "voice.mp4", "mixed.mp4", 4.0, music, 0.15, effects)
        width, height, seconds, has_audio = qc.probe(FFMPEG, self.path("mixed.mp4"))
        self.assertEqual((width, height, has_audio), (*SIZE, True))
        self.assertAlmostEqual(seconds, 4.0, delta=0.2)

    def test_music_changes_between_videos_and_own_songs_come_first(self):
        first = audio.choose_music(self.root, "random", "", 0)[1]
        audio.remember(first)
        self.assertNotEqual(audio.choose_music(self.root, "random", "", 0)[1], first)
        os.makedirs(self.path(os.path.join("storage", "bgm")))
        open(self.path(os.path.join("storage", "bgm", "mine.mp3")), "w").close()
        self.assertEqual(audio.choose_music(self.root, "random", "", 0)[1], "mine.mp3")
        self.assertEqual(audio.choose_music(self.root, "none", "", 0), ("", ""))

    def test_voice_changes_by_topic_unless_the_user_saved_one(self):
        self.addCleanup(auto.STATE.pop, "topic_voice", None)
        config.app["auto_voice"] = ""
        voices = set()
        for topic in ("a", "b", "c", "d", "e", "f"):
            auto.pick_voice(topic)
            voices.add(auto.voice_choice()[0])
        self.assertEqual(len(voices), 2)
        config.app["auto_voice"] = "hi-IN-MadhurNeural-Male"
        self.assertEqual(auto.voice_choice()[0], "hi-IN-MadhurNeural-Male")


class PipelineTest(TempRoot):
    def plan(self, lines):
        return {"title": "t", "tags": ["#AI tools", "AI tools", "फ़ोन"],
                "scenes": [{"line": x, "search": ["phone"]} for x in lines]}

    def test_script_check_drops_repeats_and_symbols_and_keeps_tags(self):
        lines = [f"यह वाक्य नंबर {i} है जिसमें काफी सारे हिंदी शब्द लिखे गए हैं ताकि गिनती पूरी हो 😀" for i in range(6)]
        plan = topicplan.build("x", False, self.plan(lines + lines[:1]))
        self.assertEqual(len(plan["scenes"]), 6)
        self.assertNotIn("😀", plan["script"])
        self.assertEqual(plan["tags"], ["AI tools", "फ़ोन"])
        with self.assertRaises(ValueError):
            topicplan.build("x", False, self.plan([f"{i} " + "शब्द " * 60 for i in range(6)]))

    def trends(self):
        item = {"title": "New AI phone feature", "score": {"sensitive": False, "misinfo_risk": "Lower",
                                                           "suitability": 80, "total": 70}}
        mock.patch.object(trending, "get_trending", return_value={"items": [item]}).start()

    def test_best_trend_goes_to_the_top_of_the_list(self):
        self.trends()
        with open(self.path("topics.txt"), "w", encoding="utf-8") as f:
            f.write("पुराना विषय\n")
        mock.patch.object(auto, "used_topics", return_value=[]).start()
        mock.patch.object(auto, "llm_text", return_value='{"index": 1, "topic": "फ़ोन में AI कैसे काम करता है"}').start()
        self.assertTrue(trending.pick_best()["ok"])
        with open(self.path("topics.txt"), encoding="utf-8") as f:
            self.assertEqual(f.readline().strip(), "फ़ोन में AI कैसे काम करता है")

    def test_no_suitable_trend_changes_nothing(self):
        self.trends()
        mock.patch.object(auto, "used_topics", return_value=[]).start()
        mock.patch.object(auto, "llm_text", return_value='{"index": 0}').start()
        self.assertFalse(trending.pick_best()["ok"])
        self.assertFalse(os.path.exists(self.path("topics.txt")))

    def test_dashboard_counts_come_from_the_records(self):
        with open(self.path("history.txt"), "w", encoding="utf-8") as f:
            f.write("2026-01-01 10:00\tUPLOADED\tv.mp4\tविषय\n")
        with open(self.path("topics.txt"), "w", encoding="utf-8") as f:
            f.write("एक\nदो\n")
        data = dashboard.overview()
        self.assertEqual((data["numbers"]["queued"], data["numbers"]["uploaded"]), (2, 1))
        self.assertEqual(data["next"]["short"], "एक")


if __name__ == "__main__":
    unittest.main()
