"""cloud_state keeps the Shorts and the long-video topic lists apart, and survives a fresh machine."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import cloud_state


def write(root, name, text):
    with open(os.path.join(root, name), "w", encoding="utf-8") as f:
        f.write(text)


def read(root, name):
    with open(os.path.join(root, name), encoding="utf-8") as f:
        return f.read().split()


class LongStateTest(unittest.TestCase):
    def test_save_then_restore_on_a_fresh_machine(self):
        with tempfile.TemporaryDirectory() as base:
            remote = os.path.join(base, "remote.git")
            subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
            first, second = os.path.join(base, "a"), os.path.join(base, "b")
            os.makedirs(first)
            os.makedirs(second)
            with mock.patch.dict(os.environ, {"STATE_REMOTE": remote}):
                # run 1: one Short topic left, one long topic left, one long topic already used
                write(first, "topics.txt", "short-2\n")
                write(first, "topics_long.txt", "long-2\n")
                write(first, "history_long.txt", "2026-12-21 10:00\tUPLOADED\tvideo.mp4\tlong-1\n")
                with mock.patch.object(cloud_state, "ROOT", first):
                    self.assertEqual(cloud_state.save(), 0)
                # run 2: a new machine whose repo copy still has the old full lists plus a new long topic
                write(second, "topics.txt", "short-1\nshort-2\n")
                write(second, "topics_long.txt", "long-1\nlong-2\nlong-new\n")
                with mock.patch.object(cloud_state, "ROOT", second):
                    self.assertEqual(cloud_state.restore(), 0)
            self.assertEqual(read(second, "topics_long.txt"), ["long-2", "long-new"])  # long-1 was used
            self.assertEqual(read(second, "topics.txt"), ["short-2", "short-1"])
            self.assertIn("UPLOADED", read(second, "history_long.txt"))

    def test_first_run_without_saved_state_changes_nothing(self):
        with tempfile.TemporaryDirectory() as base:
            remote = os.path.join(base, "remote.git")
            subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
            root = os.path.join(base, "r")
            os.makedirs(root)
            write(root, "topics_long.txt", "only\n")
            with mock.patch.dict(os.environ, {"STATE_REMOTE": remote}), mock.patch.object(cloud_state, "ROOT", root):
                self.assertEqual(cloud_state.restore(), 0)
            self.assertEqual(read(root, "topics_long.txt"), ["only"])
            self.assertFalse(os.path.exists(os.path.join(root, "topics.txt")))


if __name__ == "__main__":
    unittest.main()
