"""Upload fallback, tool manager and their panel wiring. Everything online is mocked."""
import json
import os
import tempfile
import unittest
from unittest import mock

import requests

import auto
import panel
from app.config import config
from studio import health, toolhub, uploaders, ytauth

META = {"title": "t", "caption": "c", "description": "d", "privacy": "public", "tags": [], "thumbnail": "",
        "long": False}
BOTH = ["youtube", "instagram"]


class StateCase(unittest.TestCase):
    """Keeps the tool manager state in a temp folder and never writes the real config.toml."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        for patcher in (mock.patch.object(toolhub, "STATE_FILE", os.path.join(tmp.name, "state", "toolhub.json")),
                        mock.patch.object(config, "save_config"),
                        mock.patch.dict(config.app, clear=True),
                        mock.patch.dict(config.azure, clear=True),
                        mock.patch.dict(config.elevenlabs, clear=True)):
            patcher.start()
            self.addCleanup(patcher.stop)


class ChainTest(StateCase):
    app = {"zernio_api_key": "z", "bundle_social_api_key": "b"}

    def run_chain(self, first, second, app=None, platforms=BOTH, meta=META):
        calls = []

        def method(name, behaviour):
            def call(app_, video, meta_, targets):
                calls.append((name, list(targets)))
                return behaviour(targets)
            return call

        methods = {"zernio": method("zernio", first), "bundle-social": method("bundle-social", second)}
        with mock.patch.dict(uploaders.METHODS, methods), mock.patch.object(uploaders, "RETRY_WAITS", [0, 0]):
            result = uploaders.run(app or self.app, "v.mp4", meta, platforms)
        return result, calls

    @staticmethod
    def ok(targets):
        return {p: ("done", f"https://x/{p}") for p in targets}

    @staticmethod
    def quota(targets):
        raise uploaders.NotSent("monthly limit reached", "quota")

    def test_next_method_is_used_when_the_first_hits_its_limit_and_it_then_goes_last(self):
        result, calls = self.run_chain(self.quota, self.ok)
        self.assertTrue(result["success"])
        self.assertEqual([c[0] for c in calls], ["zernio", "bundle-social"])
        self.assertEqual(sorted(result["done"]), ["instagram", "youtube"])
        _, calls = self.run_chain(self.quota, self.ok)
        self.assertEqual([c[0] for c in calls], ["bundle-social"])  # zernio is resting

    def test_an_unclear_result_is_never_sent_again_through_another_method(self):
        def unclear(targets):
            raise uploaders.Unclear("timeout after sending")

        for behaviour in (unclear, lambda targets: (_ for _ in ()).throw(KeyError("odd answer"))):
            result, calls = self.run_chain(behaviour, self.ok)
            self.assertEqual([c[0] for c in calls], ["zernio"])
            self.assertFalse(result["success"])
            self.assertTrue(result["unclear"])
            self.assertIn("unclear: youtube, instagram", result["error"])

    def test_only_the_platform_that_failed_moves_on(self):
        def half(targets):
            return {"youtube": ("done", ""), "instagram": ("failed", "account not connected")}

        result, calls = self.run_chain(half, self.ok)
        self.assertEqual(calls, [("zernio", BOTH), ("bundle-social", ["instagram"])])
        self.assertTrue(result["success"])

    def test_temporary_errors_are_retried_before_switching(self):
        attempts = []

        def busy(targets):
            attempts.append(1)
            raise uploaders.NotSent("HTTP 503", "busy")

        result, calls = self.run_chain(busy, self.ok)
        self.assertEqual(len(attempts), 3)
        self.assertTrue(result["success"])

    def test_one_request_for_two_platforms_counts_as_one_use(self):
        self.run_chain(self.ok, self.ok)
        self.assertEqual(toolhub.load()["upload:zernio"]["month_count"], 1)

    def test_nothing_configured_says_so(self):
        result = uploaders.run({}, "v.mp4", META, ["youtube"])
        self.assertFalse(result["success"])
        self.assertIn("failed or skipped platforms: youtube", result["error"])

    def test_youtube_api_is_skipped_for_public_videos_until_the_project_is_audited(self):
        app = {"youtube_client_id": "a", "youtube_client_secret": "b", "youtube_refresh_token": "c",
               "zernio_api_key": "z"}
        direct = mock.Mock(side_effect=AssertionError("must not be called"))
        with mock.patch.dict(uploaders.METHODS, {"youtube-api": direct, "zernio": lambda *a: self.ok(a[3])}):
            self.assertTrue(uploaders.run(app, "v.mp4", META, ["youtube"])["success"])
        direct.assert_not_called()
        self.assertEqual(uploaders.youtube_blocker({"youtube_api_audited": True}, META), "")


class ToolHubTest(StateCase):
    def test_error_texts_are_classified(self):
        for text, kind in (("quota exceeded", "quota"), ("HTTP 429", "rate"), ("invalid api key", "auth"),
                           ("read timed out", "busy"), ("strange", "other")):
            self.assertEqual(toolhub.classify(text), kind, text)

    def test_stored_errors_never_keep_keys(self):
        toolhub.record("llm:groq", False, 'HTTP 401 {"api_key":"sk-secret123"} Bearer abc.def ?key=AIzaXYZ')
        stored = json.dumps(toolhub.load())
        for secret in ("sk-secret123", "abc.def", "AIzaXYZ"):
            self.assertNotIn(secret, stored)

    def test_report_statuses(self):
        app = {"groq_api_key": "g", "openrouter_api_key": "o", "ofox_api_key": "x"}
        toolhub.record("llm:groq", False, "429 rate limit")
        toolhub.record("llm:openrouter", True)
        rows = {r["id"]: r for chain in toolhub.report(app) for r in chain["rows"]}
        self.assertEqual(rows["llm:groq"]["status"], "Rate Limited")
        self.assertEqual(rows["llm:openrouter"]["status"], "Active")
        self.assertIn("yahan se use: 1", rows["llm:openrouter"]["quota"])
        self.assertEqual(rows["llm:gemini-3.5-flash"]["status"], "Key nahi hai")
        self.assertEqual(rows["videogen:ofox"]["status"], "Paid: apne aap nahi")
        toolhub.clear(["llm:groq"])
        self.assertEqual(toolhub.resting("llm:groq"), "")

    def test_check_all_measures_without_counting_a_use_or_leaking_the_key(self):
        app = {"upload_post_api_key": "SECRETKEY", "upload_post_username": "default", "pixabay_api_keys": ["PIXKEY"]}

        def fake(method, url, **kwargs):
            if "pixabay" in url:
                raise requests.ConnectionError(f"{url}?key=PIXKEY")
            resp = mock.Mock(status_code=200, headers={})
            resp.json.return_value = {"api_usage": {"remaining": 7}}
            return resp

        with mock.patch.object(health.requests, "request", side_effect=fake):
            results = {r["name"]: r for r in health.run_checks(app, {})}
        self.assertEqual(set(results), {"Upload-Post", "Pixabay"})
        self.assertEqual(results["Upload-Post"]["remaining"], "7 uploads")
        self.assertFalse(results["Pixabay"]["ok"])
        state = toolhub.load()
        self.assertEqual(state["upload:upload-post"].get("month_count"), 0)
        self.assertNotIn("PIXKEY", json.dumps(state) + json.dumps(results))


class DoublePostTest(StateCase):
    """guarded_upload / upload_existing / reupload must never post the same video twice."""

    def test_unclear_result_stays_pending(self):
        job = mock.Mock(**{"get.return_value": {}})
        with mock.patch.object(auto, "job_mod", return_value=job), mock.patch.object(auto, "jobs_event"), \
                mock.patch.object(auto, "jobs_update") as update, mock.patch.object(auto, "upload") as send:
            send.return_value = {"success": False, "unclear": True, "error": "unclear: youtube", "done": []}
            auto.guarded_upload("j1", "v.mp4", "topic", "script")
        states = [c.kwargs.get("upload_state") for c in update.call_args_list]
        self.assertNotIn("failed", states)
        self.assertIn("needs_check", [c.kwargs.get("status") for c in update.call_args_list])

    def retry(self, error, row):
        video = os.path.join(self.tmp, "upload.mp4")
        open(video, "wb").close()
        rows = [["2026-01-01 10:00", f"UPLOAD_FAILED: {error}", video.replace("\\", "/"), "topic"]]
        rows[0][2] = os.path.join(self.tmp, "upload.mp4")
        job = mock.Mock(**{"by_video.return_value": row, "by_final.return_value": row})
        with mock.patch.object(auto, "read_lines", return_value=["\t".join(rows[0])]), \
                mock.patch.object(auto, "history_rows", return_value=[[rows[0][0], rows[0][1], self.tmp, "topic"]]), \
                mock.patch.object(auto, "task_path", return_value=video), \
                mock.patch.object(auto, "preflight", return_value=True), \
                mock.patch.object(auto, "job_mod", return_value=job), mock.patch.object(auto, "jobs_update"), \
                mock.patch.object(auto, "finish_upload", return_value="UPLOADED"), \
                mock.patch.object(auto, "guarded_upload", return_value={"success": True}) as send:
            codes = (auto.reupload(), auto.upload_existing(os.path.basename(self.tmp)))
        return codes, send

    def test_only_the_missing_platform_is_retried(self):
        codes, send = self.retry("Upload failed or skipped platforms: instagram | instagram reason: x",
                                 {"id": "j1", "upload_state": "failed", "topic": "topic", "script": "s"})
        self.assertEqual(codes, (0, 0))
        self.assertEqual([c.args[4] for c in send.call_args_list], [["instagram"], ["instagram"]])

    def test_nothing_is_resent_while_the_result_is_unknown(self):
        codes, send = self.retry("Upload failed or skipped platforms: instagram | unclear: youtube",
                                 {"id": "j1", "upload_state": "started", "topic": "topic", "script": "s"})
        self.assertEqual(codes, (1, 1))
        send.assert_not_called()


class PanelTest(StateCase):
    def test_settings_are_stored_in_the_right_places_and_keys_are_never_sent_back(self):
        self.assertEqual(panel.save_settings({"zernio_api_key": " zk-SECRET ", "pexels": "a, b",
                                              "azure_speech_key": "az-SECRET", "azure_speech_region": "centralindia",
                                              "upload_post_api_key": "up-SECRET"}), "")
        self.assertEqual(config.app["zernio_api_key"], "zk-SECRET")
        self.assertEqual(config.app["pexels_api_keys"], ["a", "b"])
        self.assertEqual(config.azure["speech_region"], "centralindia")
        self.assertTrue(config.app["upload_post_enabled"])
        sent = panel.get_settings()
        self.assertNotIn("SECRET", json.dumps(sent))
        self.assertEqual(sent["keys"]["pexels"], 2)
        self.assertEqual(sent["ready"], {"llm": False, "clips": True, "upload": True})

    def test_bad_values_are_rejected_and_nothing_is_saved(self):
        for data in ({"postiz_url": "http://evil.example"}, {"cloudflare_account_id": "../x"},
                     {"postiz_url": "http://localhost.evil.example"}):
            self.assertTrue(panel.save_settings({**data, "gemini_api_key": "g"}), data)
            self.assertNotIn("gemini_api_key", config.app)

    def test_saving_a_new_key_ends_that_tools_rest(self):
        toolhub.record("llm:groq", False, "401 invalid api key")
        toolhub.record("llm:openrouter", False, "429")
        panel.save_settings({"groq_api_key": "new"})
        self.assertEqual(toolhub.resting("llm:groq"), "")
        self.assertEqual(toolhub.resting("llm:openrouter"), "rate")

    def test_links_from_two_attempts_are_merged(self):
        lines = "\n".join(json.dumps({"video": "v", "links": links}) for links in ({"youtube": "y"}, {"instagram": "i"}))
        with mock.patch.object(panel, "read", return_value=lines):
            self.assertEqual(panel.upload_links(), {"v": {"youtube": "y", "instagram": "i"}})


class YouTubeConnectTest(StateCase):
    def test_connect_then_callback_saves_the_token_once(self):
        config.app.update(youtube_client_id="cid", youtube_client_secret="sec")
        with mock.patch.object(ytauth.webbrowser, "open", return_value=False):
            started = ytauth.connect({})
        self.assertIn("code_challenge_method=S256", started["url"])
        self.assertNotIn("sec", started["url"].split("?")[1].split("&")[0])
        state = started["url"].split("state=")[1].split("&")[0]
        reply = mock.Mock(status_code=200)
        reply.json.return_value = {"refresh_token": "REFRESH"}
        with mock.patch.object(ytauth.requests, "post", return_value=reply) as post:
            page, _ = ytauth.callback({"state": state, "code": "c"})
            self.assertNotIn(b"REFRESH", page)
            ytauth.callback({"state": state, "code": "c"})  # the same link cannot be used again
        self.assertEqual(post.call_count, 1)
        self.assertEqual(config.app["youtube_refresh_token"], "REFRESH")

    def test_unknown_state_is_refused_and_client_details_are_required(self):
        with mock.patch.object(ytauth.requests, "post") as post:
            ytauth.callback({"state": "made-up", "code": "c"})
        post.assert_not_called()
        self.assertFalse(ytauth.connect({})["ok"])


if __name__ == "__main__":
    unittest.main()
