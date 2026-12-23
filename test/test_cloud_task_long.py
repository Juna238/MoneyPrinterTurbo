"""The phone app sees Shorts and long videos separately."""
import os
import tempfile
import unittest
from unittest import mock

import cloud_task


def write(root, name, text):
    with open(os.path.join(root, name), "w", encoding="utf-8") as f:
        f.write(text)


class CloudTaskLongTest(unittest.TestCase):
    def test_history_marks_each_row_as_short_or_long(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(cloud_task, "ROOT", root):
            write(root, "history.txt", "2026-12-21 09:00\tUPLOADED\ta.mp4\tshort topic\n")
            write(root, "history_long.txt", "2026-12-21 10:00\tUPLOAD_FAILED: key=SECRET bad\tb.mp4\tlong topic\n")
            write(root, "topics.txt", "s1\ns2\n")
            write(root, "topics_long.txt", "l1\n")
            history, topics = cloud_task.build_history()
        self.assertEqual([(r["kind"], r["topic"]) for r in history["rows"]], [("long", "long topic"), ("short", "short topic")])
        self.assertNotIn("SECRET", str(history))
        self.assertEqual((topics["count"], topics["long_count"], topics["long_next"]), (2, 1, ["l1"]))

    def test_phone_topic_goes_to_the_long_list_and_clips_are_ignored(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(cloud_task, "ROOT", root):
            write(root, "topics.txt", "short\n")
            write(root, "topics_long.txt", "old long\n")
            env = {"PHONE_TOPIC": "my long topic", "PHONE_LONG": "1", "PHONE_CLIPS": "123,456"}
            with mock.patch.dict(os.environ, env), mock.patch("studio.clips.download") as download:
                self.assertEqual(cloud_task.prepare_make(), 0)
            download.assert_not_called()
            with open(os.path.join(root, "topics_long.txt"), encoding="utf-8") as f:
                self.assertEqual(f.read().splitlines(), ["my long topic", "old long"])
            with open(os.path.join(root, "topics.txt"), encoding="utf-8") as f:
                self.assertEqual(f.read().splitlines(), ["short"])


if __name__ == "__main__":
    unittest.main()
