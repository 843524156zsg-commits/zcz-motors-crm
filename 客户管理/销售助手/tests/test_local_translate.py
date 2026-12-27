"""Synthetic drafts only. Set ZCZ_VERIFY_LOCAL_TRANSLATION=1 to exercise installed pairs."""
import json
import os
import subprocess
import unittest
from unittest.mock import patch

import local_translate as tr


SAMPLE = "请把两把钥匙放在蓝色的盒子里。不要寄给我。"
READY = {"status": "ready", "engine": "Apple Translation · 高保真",
         "text": "Please put the two keys in the blue box. Do not send them to me."}


class LocalTranslationTest(unittest.TestCase):
    def test_invalid_source_and_target_never_invoke_engine(self):
        with patch.object(tr, "_invoke") as invoke:
            for phrase in ("", " ", "No text", "123", "请\x00问", "\ud800明天", "车" * 3001, None, {}):
                self.assertEqual(tr.translate(phrase, "en")["status"], "invalid")
            for language in ("", "unknown", "EN", "fr", ["en"], None):
                self.assertEqual(tr.translate(SAMPLE, language)["status"], "invalid")
            self.assertEqual(tr.translate(SAMPLE, "zh")["text"], SAMPLE)
            invoke.assert_not_called()

    @patch.object(tr.platform, "system", return_value="Darwin")
    @patch.object(tr.platform, "mac_ver", return_value=("27.2", (), "arm64"))
    def test_stdin_only_and_no_inherited_tokens(self, *_):
        sample = SAMPLE + "\n第二行有 $ ' \" 和反斜线 \\。"
        response = subprocess.CompletedProcess([], 0, json.dumps({"en": READY}).encode())
        with patch.dict(os.environ, {"TEST_DEMO_SECRET": "dummy"}), \
             patch.object(tr.subprocess, "run", return_value=response) as run:
            result = tr.translate(sample, "en")
        self.assertEqual(result["text"], READY["text"])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(run.call_count, 2)
        argv, kwargs = run.call_args
        self.assertEqual(argv[0][0], "/usr/bin/swift")
        self.assertNotIn(sample, str(argv))
        self.assertNotIn("TEST_DEMO_SECRET", kwargs["env"])
        self.assertEqual(json.loads(kwargs["input"]), {"languages": ["en"], "text": sample})
        self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
        self.assertNotIn("shell", kwargs)

    def test_language_specific_failures_leave_no_draft(self):
        with patch.object(tr, "_invoke", return_value={
                "es": {"status": "missing"}, "mn": {"status": "unsupported"}, "ru": READY}):
            result = tr.diagnose()
            self.assertEqual(result["mn"]["status"], "unsupported")
            self.assertIn("蒙古语", result["mn"]["reason"])
            self.assertEqual(result["es"]["status"], "missing")
            self.assertIn("语言包", result["es"]["reason"])
            self.assertEqual(result["ru"]["status"], "ready")
            self.assertTrue(all(not row["text"] for row in result.values()))
            for code in ("es", "mn", "en"):
                row = tr.translate(SAMPLE, code)
                self.assertTrue(row["reason"])
                self.assertFalse(row["text"])

    def test_malformed_results_and_untranslated_text_are_not_drafts(self):
        for row in ({}, [], None, dict(READY, engine="unknown"),
                    dict(READY, text=SAMPLE), dict(READY, text="Blue 盒子"),
                    dict(READY, text=" "), dict(READY, text="a" * 3001)):
            with patch.object(tr, "_invoke", return_value={"en": row}):
                self.assertFalse(tr.translate(SAMPLE, "en")["text"])

    @patch.object(tr.platform, "system", return_value="Darwin")
    @patch.object(tr.platform, "mac_ver", return_value=("27.2", (), "arm64"))
    def test_engine_failure_does_not_leak_details_or_retry(self, *_):
        for failure in (FileNotFoundError(SAMPLE), subprocess.TimeoutExpired([SAMPLE], 25),
                        subprocess.CalledProcessError(1, [SAMPLE])):
            with patch.object(tr.subprocess, "run", side_effect=failure) as run:
                result = tr.translate(SAMPLE, "en")
                self.assertEqual(result["status"], "unavailable")
                self.assertNotIn(SAMPLE, str(result))
                self.assertEqual(run.call_count, 1)

    @unittest.skipUnless(os.environ.get("ZCZ_VERIFY_LOCAL_TRANSLATION") == "1",
                         "opt-in Mac integration test")
    def test_installed_pairs_with_novel_synthetic_text(self):
        pairs = tr.diagnose()
        available = [lang for lang, row in pairs.items() if lang != "zh" and row["status"] == "ready"]
        self.assertTrue(available, "No installed offline translation pairs")
        for lang in available:
            with self.subTest(language=lang):
                result = tr.translate(SAMPLE, lang)
                self.assertTrue(result["text"], result["reason"])
                self.assertEqual(result["engine"], pairs[lang]["engine"])
                self.assertNotEqual(result["text"], SAMPLE)
                if lang == "en":
                    self.assertRegex(result["text"].lower(), r"\bkeys\b")
                    self.assertRegex(result["text"].lower(), r"\bnot\b|n['’]t")
