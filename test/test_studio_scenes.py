"""Topic scripts and scene footage: offline tests (the AI, stock searches and downloads are faked)."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import auto
import cloud_state
import panel
from app.config import config
from studio import clips, common, footage, topicplan

SRT = """1
00:00:00,000 --> 00:00:06,000
अंतरिक्ष में बहुत सारे ग्रह हैं

2
00:00:06,000 --> 00:00:12,000
अपना पैसा सोच समझ कर बचाओ
"""


def answer(lines=8, hindi=True):
    text = "यह एक बहुत आसान और काम की बात है जो आज आप सीखेंगे" if hindi else "this is a simple useful thing you learn today"
    return json.dumps({"title": "नया <title> #Shorts", "description": "छोटा विवरण", "audience": "students",
                       "category": "Tech", "voice_style": "friendly", "music": "halka",
                       "scenes": [{"line": f"{text} {i}", "visual": "phone", "search": ["smartphone hand", "app!"]}
                                  for i in range(lines)]}, ensure_ascii=False)


class TempRoot(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(common, "ROOT", self.root).start()
        mock.patch.object(config, "save_config").start()


class TopicPlanTest(TempRoot):
    def test_plan_has_every_field_and_the_script_is_its_scenes(self):
        plan = topicplan.make("विषय", False, lambda prompt: "```json\n" + answer() + "\n```", "rules", False)
        for name in ("title", "description", "audience", "category", "voice_style", "music", "script", "seconds"):
            self.assertTrue(plan[name], name)
        self.assertEqual(plan["script"], " ".join(s["line"] for s in plan["scenes"]))
        self.assertEqual(plan["title"], "नया title")
        self.assertEqual(plan["scenes"][0]["search"], ["smartphone hand", "app"])
        self.assertEqual(topicplan.get("विषय", False), plan)
        self.assertIsNone(topicplan.get("विषय", True))

    def test_a_bad_answer_is_asked_again_once_and_never_saved(self):
        replies = iter(["sorry", answer()])
        self.assertTrue(topicplan.make("a", False, lambda p: next(replies), "r", False))
        for bad in ("no json", answer(lines=1), answer(hindi=False)):
            calls = []
            with self.assertRaises(ValueError):
                topicplan.make("b", False, lambda p: calls.append(p) or bad, "r", False)
            self.assertEqual(len(calls), 2)
        self.assertIsNone(topicplan.get("b", False))

    def test_saved_plan_is_reused_without_calling_the_ai(self):
        topicplan.make("विषय", False, lambda p: answer(), "r", False)
        with mock.patch.object(auto, "llm_text") as ai, \
                mock.patch.object(auto, "current_voice", return_value="hi-IN-MadhurNeural-Male"):
            auto.topic_plan("विषय", long=False)
            ai.assert_not_called()

    def test_upload_texts_come_from_the_plan(self):
        topicplan.make("विषय", False, lambda p: answer(), "r", False)
        title, caption, description = auto.texts("विषय", "पूरी script")
        self.assertEqual(title, "नया title #Shorts")
        self.assertIn("नया title", caption)
        self.assertIn("छोटा विवरण", description)
        self.assertEqual(auto.texts("दूसरा", "s")[0], "दूसरा #Shorts")

    def test_new_files_are_updated_and_cloud_state_keeps_the_records(self):
        for name in ("studio/topicplan.py", "studio/footage.py"):
            self.assertIn(name, panel.UPDATE_FILES)
        self.assertIn(os.path.join("state", "topic_plans.json"), cloud_state.FILES)
        self.assertIn(os.path.join("state", "used_footage.json"), cloud_state.FILES)

    def test_panel_view_never_calls_the_ai(self):
        with mock.patch.object(auto, "llm_text") as ai:
            result = topicplan.view({"topic": "x", "long": "0"})
        ai.assert_not_called()
        self.assertIsNone(result["plan"])


class FootageTest(TempRoot):
    scenes = [{"line": "अंतरिक्ष में बहुत सारे ग्रह हैं", "search": ["planets space"]},
              {"line": "अपना पैसा सोच समझ कर बचाओ", "search": ["saving money"]}]

    def setUp(self):
        super().setUp()
        path = os.path.join(self.root, "s.srt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(SRT)
        self.rows = footage.subtitle_rows(path)

    def stock(self, count=30, photos=0, down=()):
        def videos(term, portrait, seconds):
            return [{"id": f"v:{term}:{i}", "url": "u", "kind": "video", "tall": True, "match": 1} for i in range(count)]

        def stills(term, portrait, seconds):
            return [{"id": f"p:{term}:{i}", "url": "u", "kind": "image", "tall": True, "match": 1} for i in range(photos)]

        mock.patch.object(footage, "sources", return_value=([videos], [stills])).start()
        mock.patch.object(footage, "clean_old").start()
        mock.patch.object(footage, "download",
                          side_effect=lambda c: "" if c["id"] in down else "/clips/" + c["id"]).start()

    def collect(self):
        return footage.collect(self.scenes, ["technology"], self.rows, 4, True, log=lambda text: None)

    def test_clips_follow_the_words_being_spoken(self):
        slots = footage.scene_slots(self.scenes, self.rows, 4)
        self.assertEqual(slots[0], 0)
        self.assertEqual(slots[-1], 1)
        self.assertEqual(slots, sorted(slots))
        self.assertGreaterEqual(len(slots) * 4, 12)
        self.stock()
        picks = self.collect()
        self.assertIn("planets space", picks[0]["file"])
        self.assertIn("saving money", picks[-1]["file"])

    def test_no_clip_is_repeated_in_a_video_or_in_the_next_one(self):
        self.stock()
        first = self.collect()
        self.assertEqual(len({p["id"] for p in first}), len(first))
        footage.mark_used(first, "one")
        second = self.collect()
        self.assertFalse({p["id"] for p in first if p["shown"]} & {p["id"] for p in second})
        self.assertFalse(any(p["reused"] for p in second))

    def test_a_new_photo_comes_before_an_old_video_and_reuse_is_last(self):
        self.stock(count=1, photos=2)
        first = self.collect()
        self.assertEqual([p["kind"] for p in first].count("video"), 3)  # two scenes and the general words
        for pick in first:
            pick["shown"] = True
        footage.mark_used(first, "one")
        second = self.collect()
        self.assertTrue(second)
        self.assertEqual(len({p["id"] for p in second}), len(second))
        self.assertTrue(all(p["kind"] == "image" for p in second if not p["reused"]))
        self.assertTrue(any(p["reused"] for p in second))

    def test_spare_clips_that_never_show_are_not_used_up(self):
        self.stock()
        picks = self.collect()
        shown = [p["id"] for p in picks if p["shown"]]
        self.assertLess(len(shown), len(picks))
        footage.mark_used(picks, "one")
        self.assertEqual(set(footage.used()), set(shown))

    def test_too_few_clips_means_the_old_way(self):
        self.stock(count=0)
        self.assertEqual(self.collect(), [])

    def test_a_clip_that_fails_to_download_is_replaced(self):
        self.stock(down={"v:planets space:0"})
        picks = self.collect()
        self.assertNotIn("v:planets space:0", [p["id"] for p in picks])
        self.assertEqual(picks[0]["id"], "v:planets space:1")

    def test_rendition_is_sharp_but_never_huge(self):
        files = {name: {"url": name, "width": w, "height": h, "size": mb * 1048576} for name, w, h, mb in
                 (("large", 3840, 2160, 90), ("medium", 2560, 1440, 30), ("small", 1920, 1080, 12),
                  ("tiny", 960, 540, 2))}
        self.assertEqual(footage.rendition(files, True, False)["url"], "medium")
        self.assertEqual(footage.rendition(files, False, False)["url"], "small")
        self.assertIsNone(footage.rendition({"tiny": files["tiny"]}, True, False))

    def test_photo_search_has_its_own_cache_entry(self):
        urls = []
        mock.patch.object(clips, "keys", return_value=["k"]).start()
        mock.patch.object(common, "http_get", side_effect=lambda url, **kw: urls.append(url) or b'{"hits": []}').start()
        clips.raw_search("phone", 1, 30)
        clips.raw_search("phone", 1, 30, api=footage.PHOTO_API, extra={"image_type": "photo"})
        self.assertEqual(len(urls), 2)
        self.assertIn("video_type=film", urls[0])
        self.assertIn("image_type=photo", urls[1])
        self.assertNotIn("video_type", urls[1])


class MakeVideoTest(TempRoot):
    def run_video(self, fail=False):
        calls, tasks = [], os.path.join(self.root, "storage", "tasks")

        def cli(task_id, args):
            calls.append(args)
            folder = os.path.join(tasks, task_id)
            os.makedirs(folder, exist_ok=True)
            if "subtitle" in args:
                with open(os.path.join(folder, "script.json"), "w", encoding="utf-8") as f:
                    json.dump({"script": args[args.index("--video-script") + 1]}, f)
                with open(os.path.join(folder, "subtitle.srt"), "w", encoding="utf-8") as f:
                    f.write(SRT)
            elif fail:
                raise RuntimeError("render failed")
            else:
                open(os.path.join(folder, "final-1.mp4"), "w").close()

        picks = [{"id": "pixabay:1", "file": "/clips/a.mp4"}, {"id": "pixabay:2", "file": "/clips/b.mp4"}]
        mock.patch.object(auto, "ROOT", self.root).start()
        mock.patch.object(auto, "run_cli", cli).start()
        for name in ("burn_captions", "make_thumbnail", "write_pack", "tool_event"):
            mock.patch.object(auto, name).start()
        mock.patch.object(auto, "add_sound", side_effect=lambda folder, video, *a: (video, True, "")).start()
        mock.patch.object(auto, "quality_check", return_value={"ok": True, "problems": []}).start()
        mock.patch.object(auto, "current_voice", return_value="hi-IN-MadhurNeural-Male").start()
        mock.patch.object(auto, "llm_configured", return_value=True).start()
        mock.patch.object(auto, "llm_text", return_value=answer()).start()
        self.collect = mock.patch.object(footage, "collect", return_value=picks).start()
        auto.make_video("विषय")
        return calls

    def test_video_uses_the_saved_script_and_the_scene_clips_in_order(self):
        script_call, video_call = self.run_video()
        script = topicplan.get("विषय", False)["script"]
        self.assertEqual(script_call[script_call.index("--video-script") + 1], script)
        self.assertEqual(video_call[video_call.index("--video-materials") + 1], "/clips/a.mp4,/clips/b.mp4")
        self.assertEqual(video_call[video_call.index("--video-concat-mode") + 1], "sequential")
        self.assertEqual(video_call[video_call.index("--video-clip-duration") + 1], str(auto.SCENE_CLIP_SECONDS))
        self.assertEqual(self.collect.call_args.args[0], topicplan.get("विषय", False)["scenes"])
        self.assertEqual(set(footage.used()), {"pixabay:1", "pixabay:2"})

    def test_a_failed_render_does_not_use_up_clips(self):
        with self.assertRaises(RuntimeError):
            self.run_video(fail=True)
        self.assertEqual(footage.used(), {})


if __name__ == "__main__":
    unittest.main()
