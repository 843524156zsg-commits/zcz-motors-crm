"""Anonymous Chinese draft translation on the Mac, independent of the CRM.

translate(zh, lang) and to_chinese(text, lang) take plain text and a language code. A non-empty text
is a machine draft only. The caller still checks it against the source and
applies the usual sales restrictions. diagnose() tests the same installed
language pairs without supplying any text. Neither function stores messages.
"""
import json
import os
from pathlib import Path
import platform
import re
import subprocess


_NAMES = {"en": "英语", "es": "西班牙语", "ru": "俄语", "mn": "蒙古语",
          "tg": "塔吉克语", "fa": "波斯语", "ps": "普什图语"}
_SOURCE = re.compile(r"[\u3400-\u9fff\U00020000-\U000323af]")
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]")
_HELPER = Path(__file__).resolve().with_suffix(".swift")


def _result(status, reason="", text="", engine=""):
    return {"status": status, "reason": reason, "text": text, "engine": engine}


def _invoke(languages, text=None, *, reverse=False):
    """Only the JSON pipe contains the text. Never put it in argv or stderr."""
    try:
        if platform.system() != "Darwin" or tuple(map(int, platform.mac_ver()[0].split(".")[:2])) < (26, 4):
            return {}
        env = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"}
        for key in ("HOME", "TMPDIR"):
            if key in os.environ:
                env[key] = os.environ[key]
        # Check the active tools first to avoid the macOS install prompt.
        subprocess.run(["/usr/bin/xcode-select", "-p"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=3, env=env)
        data = {"languages": list(languages), "text": text}
        if reverse:
            data["reverse"] = True
        payload = json.dumps(data).encode()
        proc = subprocess.run(["/usr/bin/swift", str(_HELPER)], input=payload, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=25, check=True)
        result = json.loads(proc.stdout)
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def _entry(code, row, *, diagnostic=False, original=None):
    name = _NAMES[code]
    unavailable = _result("unavailable", "本机翻译暂时不可用，请人工核对译文。需 macOS 26.4 或以上、Swift 和已安装的语言包。")
    if not isinstance(row, dict):
        return unavailable
    status = row.get("status")
    if status == "unsupported":
        pair = f"{name}译为中文" if original is not None else f"中文译为{name}"
        return _result(status, f"此 Mac 的系统翻译不支持{pair}，请人工填写并核对译文。")
    if status == "missing":
        return _result(status, f"此 Mac 缺少中文或{name}离线语言包，请在系统设置中安装，或人工填写译文。")
    engine = row.get("engine")
    if status != "ready" or engine not in ("Apple Translation · 高保真", "Apple Translation · 低延迟"):
        return unavailable
    if diagnostic:
        return _result("ready", engine=engine)
    text = row.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 3000 or _INVALID.search(text):
        return _result("unavailable", "未得到可用的完整译文，请核对原文或分段翻译。")
    if original is not None:
        if not _SOURCE.search(text) or original.strip().casefold() in text.casefold():
            return _result("unavailable", "未得到可靠的中文译文，请人工核对。")
    elif _SOURCE.search(text):
        return _result("unavailable", "译文仍含中文，请人工核对，避免漏译。")
    return _result("ready", text=text.strip(), engine=engine)


def translate(zh, lang):
    """Return {status, reason, text, engine}. A failed translation always has empty text."""
    if (not isinstance(zh, str) or len(zh) > 3000 or _INVALID.search(zh)
            or not _SOURCE.search(zh)):
        return _result("invalid", "请输入不超过 3000 字的中文原话。")
    if lang == "zh":
        return _result("ready", text=zh, engine="中文原文")
    if not isinstance(lang, str) or lang not in _NAMES:
        return _result("invalid", "请先核实客户使用的语言。")
    return _entry(lang, _invoke([lang], zh).get(lang))


def to_chinese(text, lang):
    """Translate one explicit foreign language to Chinese. No source echo on failure."""
    if (not isinstance(text, str) or len(text) > 3000 or _INVALID.search(text) or not text.strip()
            or not isinstance(lang, str) or lang not in _NAMES):
        return _result("invalid", "请先核实外语原话和客户使用的语言，每次最多 3000 字。")
    row = _invoke([lang], text, reverse=True).get(lang)
    return _entry(lang, row, original=text)


def diagnose():
    """Report installed, missing or unsupported pairs without attempting any downloads."""
    results = _invoke(_NAMES)
    return {"zh": _result("ready", engine="中文原文"),
            **{code: _entry(code, results.get(code), diagnostic=True) for code in _NAMES}}


if __name__ == "__main__":
    print(json.dumps(diagnose(), ensure_ascii=False, indent=2))
