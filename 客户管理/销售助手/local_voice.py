"""In-memory Mandarin dictation for the offline demo. Never routes or sends replies.

transcribe takes standard base64 of headerless mono PCM, 16 kHz, signed 16-bit
little endian. It returns the raw final text and review hints, never the audio.
An empty list of hints is not proof the transcript matches what was said.
"""
import base64
import binascii
import json
import os
import platform
from pathlib import Path
import re
import subprocess
import sys
import threading
import unicodedata

_SWIFT = Path(__file__).resolve().with_suffix('.swift')
_BUSY = threading.Lock()
_MAX_BYTES = 60 * 16000 * 2
_FORMAT = '请使用 0.2 至 60 秒的单声道 16 kHz PCM 录音。'
_UNAVAILABLE = '这台 Mac 暂时无法本机听写普通话，请直接输入中文。'
_FAILED = '未收到完整的普通话识别结果，请重说或直接输入中文。'


def _pcm(encoded):
    if not isinstance(encoded, str) or not 0 < len(encoded) <= 4 * (_MAX_BYTES // 3):
        raise ValueError(_FORMAT)
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError(_FORMAT) from None
    if (not 6400 <= len(data) <= _MAX_BYTES or len(data) % 2 or
            data.startswith((b'RIFF', b'FORM', b'OggS', b'ID3', b'fLaC', b'\x1aE\xdf\xa3')) or
            data[4:8] == b'ftyp' or base64.b64encode(data).decode('ascii') != encoded):
        raise ValueError(_FORMAT)
    # As in the phone, require at least 80 ms of audible samples. Check
    # variation within 20 ms windows to exclude silence and DC offset.
    samples = memoryview(data).cast('h')
    audible = 0
    for start in range(0, len(samples) - 319, 320):
        section = samples[start:start+320]
        if 320 * sum(v*v for v in section) - sum(section)**2 > (320 * 33)**2:
            audible += 1
            if audible >= 4:
                return data
    raise ValueError('没有检测到清晰语音，请重说或直接输入中文。')


def _recognize(data):
    if sys.platform != 'darwin' or int(platform.mac_ver()[0].split('.')[0] or '0') < 26:
        raise ValueError(_UNAVAILABLE)
    try:
        env = {'PATH':'/usr/bin:/bin', 'LANG':'en_US.UTF-8', 'HOME':str(Path.home())}
        if 'TMPDIR' in os.environ:
            env['TMPDIR'] = os.environ['TMPDIR']
        # Query existing tools only. Do not prompt to install missing tools.
        tools = subprocess.run(['/usr/bin/xcode-select', '-p'], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=3, env=env)
        if tools.returncode:
            raise ValueError(_UNAVAILABLE)
        result = subprocess.run(['/usr/bin/swift', str(_SWIFT)], input=data, timeout=30,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        raise ValueError('本机听写超时，未提交。请分段说或直接输入中文。') from None
    except OSError:
        raise ValueError(_UNAVAILABLE) from None
    if result.returncode:
        raise ValueError(_UNAVAILABLE)
    try:
        return json.loads(result.stdout)
    except (ValueError, UnicodeError):
        raise ValueError(_FAILED) from None


# Only compare meanings for review. Never output a competing amount, replace a
# word, merge recognizer results, or treat agreement as proof of correctness.
_ACTION = re.compile(r'看车|开车|试车|提车|验车|试驾|提货|交车|订车|退车|接车|发车|安装|装车|卸车')
_MONEY = re.compile(r'美元|美金|人民币|日元|欧元|港元|新西兰元|元|美刀|USD|CNY|NZD|JPY|EUR|[¥$€₮]')
_TERMS = re.compile(r'不包含|未包含|不含|未含|包含|另付|含|运费|定金|订金|余款|首付|利息|税|报价|价格|尾款|买家承担|卖家承担')
_FIGURES = re.compile(r'\d+(?:\.\d+)?')


def _fingerprint(text):
    words = re.sub(r'\s', '', unicodedata.normalize('NFKC', text))
    words = re.sub(r'(?<=\d),(?=\d{3}(?!\d))', '', words)
    actions = tuple(_ACTION.findall(words))
    prices = list(_FIGURES.finditer(words))
    # Include each term's position among numbers. "含" can move from one
    # amount to the next without changing the words or figures themselves.
    def keyed(pattern):
        return tuple((m[0], sum(p.end() <= m.start() for p in prices)) for m in pattern.finditer(words))
    scope = keyed(_TERMS)
    currencies = keyed(_MONEY)
    numbers = tuple(n[0] for n in prices) if scope or currencies else ()
    return actions, (numbers, currencies), scope


def _conflicts(report):
    primary = _fingerprint(report['text'])
    action = amount = scope = False
    for key in ('segments', 'comparison'):
        segments = report.get(key) or []
        if not segments:
            continue
        top = ''.join(s[0] for s in segments)
        if not top.strip() or len(top) > 3000:
            continue
        # Examine one changed segment at a time in context. E.g. a one-word
        # alternative "看" immediately followed by "车" changes the action.
        a, b, c = _fingerprint(top)
        action |= a != primary[0]
        amount |= b != primary[1]
        scope |= c != primary[2]
        offset = 0
        for segment in segments:
            end = offset + len(segment[0])
            for choice in segment[1:]:
                changed = top[:offset] + choice + top[end:]
                if key == 'comparison':
                    # The second model offers many nonstandard numeric formats.
                    # Its lower-ranked candidates inform action ambiguity only.
                    action |= tuple(_ACTION.findall(re.sub(r'\s', '', changed))) != primary[0]
                else:
                    a, b, c = _fingerprint(changed)
                    action |= a != primary[0]
                    amount |= b != primary[1]
                    scope |= c != primary[2]
            offset = end
    return action, amount, scope


def transcribe(audio_b64):
    """Return {'text': str, 'warnings': [str], 'seconds': float} or raise ValueError."""
    if not _BUSY.acquire(blocking=False):
        raise ValueError('本机正在听写另一段语音，请稍后再试。')
    try:
        data = _pcm(audio_b64)
        report = _recognize(data)
    finally:
        _BUSY.release()
    if isinstance(report, dict) and report.get('error') == 'resource':
        raise ValueError(_UNAVAILABLE)
    if (not isinstance(report, dict) or report.get('error') != '' or
            not isinstance(report.get('text'), str) or
            not isinstance(report.get('unclear'), bool) or
            not isinstance(report.get('alternatives'), bool)):
        raise ValueError(_FAILED)
    text = report['text']
    if not any(c.isalnum() for c in text) or len(text) > 2400:
        raise ValueError(_FAILED)
    warnings = []
    if report['unclear'] or report['alternatives']:
        warnings.append('部分发音不清或有多种听写结果，请核对原意。')
    action, amount, scope = _conflicts(report)
    if action:
        warnings.append('动作有多种听写结果，请核对具体动作，尤其是「看车」和「开车」。')
    elif re.search('看车|开车', text):
        warnings.append('请确认说的是「看车」还是「开车」。')
    if amount:
        warnings.append('金额或币种有多种听写结果，请逐笔核对原数、单位和小数点。')
    elif re.search(r'\d|[零〇一二两三四五六七八九十百千万亿]|元|币|报价|运费|定金|余款|税|价', text):
        warnings.append('请逐项核对数字、单位、币种和费用范围。')
    if scope:
        warnings.append('费用条件有多种听写结果，请核对否定词、每笔款项用途和运费税费是否另付。')
    elif re.search('不|没|别|无|勿|免|除|另付|包含|仅限', text):
        warnings.append('请核对否定词和附带条件。')
    return {'text': text, 'warnings': warnings, 'seconds': round(len(data) / 32000, 3)}
