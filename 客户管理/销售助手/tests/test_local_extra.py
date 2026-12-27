"""Synthetic offline translation tests. No model downloads or customer data."""
import json
import os
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import local_extra as extra
import local_translate as apple


ZH = "车有几把钥匙？"
FOREIGN = {"mn": "Машин хэдэн түлхүүртэй вэ?", "tg": "Мошин чанд калид дорад?",
           "fa": "ماشین چند کلید دارد؟", "ps": "موټر څو کیلي لري؟"}


def response(target, text, back=ZH):
    payload = {"target": target, "text": text, "status": "ready", "back": back}
    return SimpleNamespace(stdout=json.dumps(payload).encode())


class AppleReverseTest(unittest.TestCase):
    def test_translation_direction_and_no_source_echo(self):
        sample = "How many keys does the car have?"
        good = {"status": "ready", "engine": "Apple Translation · 高保真", "text": ZH}
        with patch.object(apple, "_invoke", return_value={"en": good}) as invoke:
            self.assertEqual(apple.to_chinese(sample, "en")["text"], ZH)
            invoke.assert_called_once_with(["en"], sample, reverse=True)
        for text in (sample, "中文 " + sample, "", "Hello"):
            with patch.object(apple, "_invoke", return_value={"en": dict(good, text=text)}):
                self.assertEqual(apple.to_chinese(sample, "en")["text"], "")
        with patch.object(apple, "_invoke") as invoke:
            for lang, phrase in (("zh", ZH), ("en", ""), ("?", sample), ("en", sample * 500)):
                self.assertFalse(apple.to_chinese(phrase, lang)["text"])
            invoke.assert_not_called()

    @unittest.skipUnless(os.environ.get("ZCZ_VERIFY_LOCAL_TRANSLATION") == "1",
                         "opt-in installed Apple translation test")
    def test_synthetic_reverse_installed(self):
        pairs = apple.diagnose()
        for lang, phrase in {"en": "Is the spare key in the blue box?",
                             "es": "¿Cuántas llaves tiene el coche?",
                             "ru": "Сколько ключей у машины?"}.items():
            if pairs[lang]["status"] == "ready":
                with self.subTest(lang=lang):
                    row = apple.to_chinese(phrase, lang)
                    self.assertIn("钥匙", row["text"], row["reason"])
                    self.assertNotIn(phrase, row["text"])


class OfflineExtensionTest(unittest.TestCase):
    def test_disabled_and_missing_never_start_any_process(self):
        with patch.object(extra.subprocess, "run") as run:
            with patch.dict(os.environ, {"ZCZ_LOCAL_MADLAD": "0"}):
                self.assertEqual(extra.translate(ZH, "mn")["status"], "disabled")
                self.assertEqual(extra.diagnose()["tg"]["status"], "disabled")
            with patch.dict(os.environ, {"ZCZ_LOCAL_MADLAD": "1"}), \
                 patch.object(extra, "_present", return_value=False):
                self.assertEqual(extra.to_chinese(FOREIGN["ps"], "ps")["status"], "missing")
            run.assert_not_called()

    def test_wrong_or_unsafe_input_never_reaches_child(self):
        with patch.object(extra, "_run") as invoke:
            for zh in ("", None, "car", ZH * 1000, ZH + "<2es>", ZH + "\x00", ZH + "</s>"):
                self.assertFalse(extra.translate(zh, "ps")["text"])
            self.assertFalse(extra.translate(ZH, "../mn")["text"])
            self.assertFalse(extra.to_chinese(FOREIGN["mn"], "fa")["text"])
            invoke.assert_not_called()

    def test_stdin_only_for_all_pairs_and_directions(self):
        with patch.dict(os.environ, {"ZCZ_LOCAL_MADLAD": "1", "TEST_FAKE_SECRET": "fixture"}), \
             patch.object(extra, "_present", return_value=True), patch.object(extra.subprocess, "run") as run:
            for code, foreign in FOREIGN.items():
                for fn, raw, target, expected in ((extra.translate, ZH, code, foreign),
                                                   (extra.to_chinese, foreign, "zh", ZH)):
                    run.return_value = response(target, expected)
                    row = fn(raw, code)
                    self.assertEqual(row["text"], expected)
                    self.assertEqual(row["back"], "" if target == "zh" else ZH)
                    argv, kw = run.call_args
                    self.assertNotIn(raw, str(argv))
                    self.assertNotIn("TEST_FAKE_SECRET", kw["env"])
                    self.assertNotIn("shell", kw)
                    self.assertIn("-I", argv[0])
                    self.assertEqual(kw["env"]["HF_HUB_OFFLINE"], "1")
                    self.assertIs(kw["stderr"], subprocess.DEVNULL)
                    self.assertEqual(json.loads(kw["input"])["text"], raw)
                    self.assertEqual(json.loads(kw["input"])["target"], target)

    def test_failures_contain_no_text_or_engine_exceptions(self):
        with patch.dict(os.environ, {"ZCZ_LOCAL_MADLAD": "1"}), \
             patch.object(extra, "_present", return_value=True), patch.object(extra.subprocess, "run") as run:
            run.side_effect = [response("mn", ZH), response("mn", FOREIGN["ps"]),
                               response("tg", FOREIGN["mn"]), SimpleNamespace(stdout=b"bad"),
                               subprocess.TimeoutExpired([ZH], 45), OSError(ZH)]
            for _ in range(6):
                row = extra.translate(ZH, "mn")
                self.assertEqual(row["status"], "unavailable")
                self.assertNotIn(ZH, str(row))

    def test_roundtrip_rejects_omissions_seen_in_synthetic_trials(self):
        with patch.dict(os.environ, {"ZCZ_LOCAL_MADLAD": "1"}), \
             patch.object(extra, "_present", return_value=True), patch.object(extra.subprocess, "run") as run:
            for zh, back in (("价格不含运费。", "无需付费。"),
                             ("现在不要付款。", "现在不行。"),
                             ("如果明天下雨，请不要过来。", "明天下雨了，请你来。"),
                             ("这辆车有几把钥匙？", "你有多少钥匙？"),
                             ("有 23 台。", "有 32 台。"),
                             (ZH, None), (ZH, "无效回译 English")):
                run.return_value = response("mn", FOREIGN["mn"], back)
                row = extra.translate(zh, "mn")
                self.assertFalse(row["text"])
                self.assertFalse(row["back"])
                self.assertIn("回译", row["reason"])

    def test_madlad_prefix_termination_and_token_limit(self):
        tokenizer, translator = Mock(), Mock()
        tokenizer.encode.return_value.tokens = ["▁", "<2mn>", "车"]
        tokenizer.decode.return_value = FOREIGN["mn"]
        request = {"source": "zh", "target": "mn", "text": ZH}
        translator.translate_batch.return_value = [SimpleNamespace(hypotheses=[["▁Машин", "</s>"]])]
        self.assertEqual(extra._infer(request, tokenizer, translator)["text"], FOREIGN["mn"])
        tokenizer.encode.assert_called_once_with("<2mn> " + ZH, add_special_tokens=False)
        self.assertEqual(translator.translate_batch.call_args[0][0][0][-1], "</s>")
        self.assertEqual(translator.translate_batch.call_args[1]["max_input_length"], 0)
        translator.translate_batch.return_value = [SimpleNamespace(hypotheses=[["▁Машин"]])]
        self.assertEqual(extra._infer(request, tokenizer, translator)["status"], "long")
        tokenizer.encode.return_value.tokens = ["车"] * 512
        self.assertEqual(extra._infer(request, tokenizer, translator)["status"], "long")
        self.assertEqual(translator.translate_batch.call_count, 2)

    @unittest.skipUnless(os.environ.get("ZCZ_VERIFY_MADLAD") == "1",
                         "opt-in local MADLAD model test")
    def test_real_optional_model_in_both_directions(self):
        for code, foreign in FOREIGN.items():
            with self.subTest(language=code):
                outgoing = extra.translate("请问这辆车是什么颜色？", code)
                self.assertTrue(outgoing["text"], outgoing["reason"])
                self.assertIn("颜色", outgoing["back"])
                self.assertIn("钥匙", extra.to_chinese(foreign, code)["text"])
