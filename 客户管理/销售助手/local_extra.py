"""Optional Chinese ↔ mn/tg/fa/ps machine drafts, with no service or network.

This module never installs anything. It expects a private, locally provisioned
~/Library/Application Support/ZCZ Example/Translation/ directory containing
venv/bin/python3 (ctranslate2 and tokenizers) and madlad400-3b-mt-ct2-int8_float32/
(the local Nextcloud-AI conversion of google/madlad400-3b-mt, Apache 2.0).
Set ZCZ_LOCAL_MADLAD=1 before starting the app to opt in. No credentials.

The short-lived interpreter receives only the text and the language pair via
stdin. No server, URL, model download, chat history, fallback or auto-send.
Script checks cannot tell e.g. Tajik from Russian. Always review the draft.
The "back" field on an outgoing draft is a second pass through the same
model for the reviewer. It is not independent confirmation of accuracy.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading


_BASE = Path.home() / "Library/Application Support/ZCZ Example/Translation"
_PYTHON = _BASE / "venv/bin/python3"
_MODEL = _BASE / "madlad400-3b-mt-ct2-int8_float32"
_ENGINE = "MADLAD-400 3B · 本机 INT8"
_LANGS = ("mn", "tg", "fa", "ps")
_CYRILLIC = re.compile(r"[А-Яа-яЁё\u0460-\u0481\u048a-\u052f]")
_ARABIC = re.compile(r"[\u0620-\u063f\u0641-\u064a\u066e-\u066f\u0671-\u06d3]")
_SCRIPT = {"zh": re.compile(r"[\u3400-\u9fff\U00020000-\U000323af]"),
           "mn": _CYRILLIC, "tg": _CYRILLIC, "fa": _ARABIC, "ps": _ARABIC}
_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\u202a-\u202e\u2066-\u2069]"
                     r"|<\s*(?:2[\w-]+|/?s|unk|pad|extra_id_\d+)\s*>", re.I)
_SLOT = threading.BoundedSemaphore(1)
_NUMBERS = re.compile(r"\d+(?:[.,]\d+)*")
_REVIEW_TERMS = (
    ("运费", r"运费|运(?:输|送)的?(?:费|成本)|配送费|邮费|送货费|物流费|快递费"),
    ("税费", r"税"),
    ("清关", r"清关|通关|海关|报关"),
    ("订金", r"订金|定金|首款|首付|预付|押金|保证金"),
    ("付款", r"付(?:款|钱|费|清|给)|支付|转账|汇款|打款|交钱|结账|交款|缴费|汇钱|打钱"),
    ("退款", r"退款|退钱|退还|返还|退回款"),
    ("价格", r"价格|售价|报价|价钱|车价|定价|费用"),
    ("否定", r"不|没|无需|无法|无须|无效|无货|未|请勿|切勿|禁止|不要|拒绝|别再"),
    ("条件", r"如果|只要|除非|若|前提|假如|倘若|的话"),
)


def _review(original, back):
    """Block specific high-consequence omissions even in a fluent result."""
    if not _valid(back, "zh") or _CYRILLIC.search(back) or _ARABIC.search(back):
        return "未取得可靠的中文回译，请人工核对。"
    if _NUMBERS.findall(original) != _NUMBERS.findall(back):
        return "中文回译中的数字或顺序有变化，请人工核对。"
    if len(re.findall(r"[?？]", original)) != len(re.findall(r"[?？]", back)):
        return "中文回译的问句有变化，请人工核对。"
    if re.search(r"(?:这|那|一)[辆台部]车|汽车|车辆", original) and "车" not in back:
        return "中文回译遗漏车辆，请人工核对。"
    for term, pattern in _REVIEW_TERMS:
        if bool(re.search(pattern, original)) != bool(re.search(pattern, back)):
            return f"中文回译中的{term}含义有变化，请人工核对。"
    return ""


def enabled():
    return os.environ.get("ZCZ_LOCAL_MADLAD") == "1"


def _result(status, reason="", text="", back=""):
    return {"status": status, "reason": reason, "text": text,
            "engine": _ENGINE if status == "ready" else "", "back": back}


def _valid(text, lang):
    return (isinstance(text, str) and len(text) <= 3000 and not _UNSAFE.search(text)
            and bool(_SCRIPT[lang].search(text)))


def _present():
    try:
        return (_PYTHON.is_file() and os.access(_PYTHON, os.X_OK)
                and all((_MODEL / name).is_file() for name in (
                    "model.bin", "config.json", "shared_vocabulary.json", "tokenizer.json"))
                and (_MODEL / "model.bin").stat().st_size > 1_000_000_000)
    except OSError:
        return False


def _run(request):
    if not enabled():
        return _result("disabled", "本机扩展翻译未开启，请人工核对译文。")
    if not _present():
        return _result("missing", "缺少本机 MADLAD 语言模型或运行环境，请人工核对译文。")
    if not _SLOT.acquire(blocking=False):
        return _result("unavailable", "本机正在翻译另一条消息，请稍后重试。")
    failure = _result("unavailable", "本机扩展无法提供可靠译文，请人工核对。")
    try:
        env = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "HOME": str(Path.home()),
               "ZCZ_LOCAL_MADLAD": "1", "HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
               "TOKENIZERS_PARALLELISM": "false"}
        proc = subprocess.run([str(_PYTHON), "-I", "-B", str(Path(__file__).resolve()), "--worker"],
                              input=json.dumps(request).encode(), cwd=str(_BASE), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=45, check=True)
        response = json.loads(proc.stdout)
        if not isinstance(response, dict) or response.get("target") != request.get("target"):
            return failure
        if response.get("status") == "long":
            return _result("invalid", "内容超过本机模型的处理长度，请分段翻译并逐句核对。")
        if response.get("status") != "ready":
            return failure
        if not request:
            return _result("ready")
        text = response.get("text")
        if (not _valid(text, request["target"]) or _SCRIPT[request["source"]].search(text)
                or request["text"].strip().casefold() in text.casefold()):
            return failure
        back = ""
        if request["source"] == "zh":
            back = response.get("back")
            reason = _review(request["text"], back)
            if reason:
                return _result("unavailable", reason)
            back = back.strip()
        return _result("ready", text=text.strip(), back=back)
    except (ValueError, OSError, subprocess.SubprocessError):
        return failure
    finally:
        _SLOT.release()


def _draft(text, lang, reverse):
    if lang not in _LANGS:
        return _result("unsupported", "本机扩展只处理蒙古语、塔吉克语、波斯语和普什图语与中文的互译。")
    source, target = (lang, "zh") if reverse else ("zh", lang)
    if not _valid(text, source):
        return _result("invalid", "请核对原文及其语言，每次最多 3000 字。")
    return _run({"source": source, "target": target, "text": text})


def translate(zh, lang):
    return _draft(zh, lang, False)


def to_chinese(text, lang):
    return _draft(text, lang, True)


def diagnose():
    """Check actual model loading, once for all four languages. No text supplied."""
    state = _run({})
    return {lang: dict(state) for lang in _LANGS}


def _infer(request, tokenizer, translator):
    """MADLAD's target marker goes in the source string before tokenization."""
    if not request:
        return {"status": "ready"}
    target = request["target"]
    source = request["source"]
    if not ((source == "zh" and target in _LANGS) or (source in _LANGS and target == "zh")):
        raise ValueError()
    if not _valid(request["text"], source):
        raise ValueError()
    tokens = tokenizer.encode("<2" + target + "> " + request["text"], add_special_tokens=False).tokens
    if not tokens or "<unk>" in tokens or "</s>" in tokens:
        raise ValueError()
    if len(tokens) >= 512:
        return {"status": "long", "target": target}
    result = translator.translate_batch([tokens + ["</s>"]], beam_size=2, max_input_length=0,
                                         max_decoding_length=512, return_end_token=True)[0]
    output = result.hypotheses[0]
    if not output or output[-1] != "</s>" or len(output) >= 512:
        return {"status": "long", "target": target}
    if any(t in ("<unk>", "<pad>", "</s>") for t in output[:-1]):
        raise ValueError()
    text = tokenizer.decode([tokenizer.token_to_id(t) for t in output[:-1]], skip_special_tokens=False)
    return {"status": "ready", "text": text, "target": target}


def _worker():
    if not enabled() or not _present():
        return 1
    try:
        import ctranslate2
        from tokenizers import Tokenizer
        request = json.loads(sys.stdin.buffer.read(65536))
        tokenizer = Tokenizer.from_file(str(_MODEL / "tokenizer.json"))
        tokenizer.no_truncation()
        tokenizer.no_padding()
        translator = ctranslate2.Translator(str(_MODEL), device="cpu", compute_type="int8_float32",
                                            intra_threads=4, inter_threads=1)
        result = _infer(request, tokenizer, translator)
        if (request.get("source") == "zh" and result["status"] == "ready"
                and _valid(result["text"], request["target"])):
            reverse = {"source": request["target"], "target": "zh", "text": result["text"]}
            result["back"] = _infer(reverse, tokenizer, translator).get("text", "")
        sys.stdout.write(json.dumps(result))
        return 0
    except Exception:
        # Never return third-party exceptions, which can contain the input.
        return 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        sys.exit(_worker())
    print(json.dumps(diagnose(), ensure_ascii=False, indent=2))
