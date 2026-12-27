"""Mac 本机验收用。只接收 WAV 字节，绝不打开麦克风、保存传入音频或提交消息。"""
import base64
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import unicodedata

if __package__:
    from .销售助手 import local_voice
else:
    from 销售助手 import local_voice


_PROMPT = '请问您需要什么颜色？'
_BAD_WAV = '请提供 0.2 至 60 秒的 16 kHz 单声道 16 位 PCM WAV。'
_MAX_AUDIO = 16000 * 2 * 60
_RETRY = '听写结果不完整或有歧义，请重说或直接输入中文。'

# The general recognizer checks price figures and a few actions. A change
# in a seat count, axle layout or payload matters even without a price.
_FACT = re.compile(
    r'[+−-]?\d+(?:\.\d+)?%?|[零〇一二两三四五六七八九十百千万亿点]+|[A-Za-z]+|[×*]'
    r'|左舵|右舵|左驾|右驾|左侧|右侧|座|司机|驾驶员|乘客|自卸|翻斗|牵引|载重|总重'
    r'|里程|公里|英里|吨|公斤|立方|驱|事故|泡水|漆|清关|通关|交付|过境|关税'
    r'|不|没|无|未|别|勿|如果|除非|需要另付|包含|含|拒绝')


def _facts(text):
    text = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text))
    text = re.sub(r'(?<=\d),(?=\d{3}(?!\d))', '', text)
    return _FACT.findall(text)


def _conflicting_facts(report):
    expected = _facts(report['text'])
    if report.get('alternatives') and not report.get('segments'):
        return True
    for key in ('segments', 'comparison'):
        segments = report.get(key)
        if not segments:
            continue
        top = ''.join(segment[0] for segment in segments)
        if not top.strip() or len(top) > 3000 or _facts(top) != expected:
            return True
        # Lower-ranked guesses from the comparison recognizer often mix
        # Chinese and Arabic numerals. Only compare its best full reading.
        if key == 'comparison':
            continue
        offset = 0
        for segment in segments:
            end = offset + len(segment[0])
            for option in segment[1:]:
                if _facts(top[:offset] + option + top[end:]) != expected:
                    return True
            offset = end
    return False


def _audio(wav_bytes):
    """Reject truncated, concatenated or mislabelled data before invoking the recognizer."""
    if (not isinstance(wav_bytes, bytes) or not 44 <= len(wav_bytes) <= _MAX_AUDIO + 65536
            or wav_bytes[:4] != b'RIFF' or wav_bytes[8:12] != b'WAVE'
            or struct.unpack_from('<I', wav_bytes, 4)[0] + 8 != len(wav_bytes)):
        raise ValueError(_BAD_WAV)
    fmt = False
    data = None
    pos = 12
    # macOS say writes a FLLR padding chunk. Web Audio usually writes 44-byte headers.
    for _ in range(64):
        if pos == len(wav_bytes):
            break
        if pos + 8 > len(wav_bytes):
            raise ValueError(_BAD_WAV)
        tag, length = struct.unpack_from('<4sI', wav_bytes, pos)
        start = pos + 8
        end = start + length
        pos = end + (length & 1)
        if pos > len(wav_bytes):
            raise ValueError(_BAD_WAV)
        if tag == b'fmt ':
            if (fmt or length < 16 or struct.unpack_from('<HHIIHH', wav_bytes, start)
                    != (1, 1, 16000, 32000, 2, 16)):
                raise ValueError(_BAD_WAV)
            fmt = True
        elif tag == b'data':
            if not fmt or data is not None or length % 2 or not 6400 <= length <= _MAX_AUDIO:
                raise ValueError(_BAD_WAV)
            data = wav_bytes[start:end]
    if pos != len(wav_bytes) or data is None:
        raise ValueError(_BAD_WAV)
    return data


def _normalize(text):
    if not isinstance(text, str) or len(text) > 2400:
        raise ValueError(_RETRY)
    if any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') and c not in '\n\r\t' for c in text):
        raise ValueError(_RETRY)
    text = ' '.join(text.split())
    if not re.search(r'[\u3400-\u9fff]', text):
        raise ValueError(_RETRY)
    # Only normalize punctuation and incidental spacing. Never substitute words.
    text = re.sub(r'(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])', '', text)
    text = re.sub(r' +(?=[？?！!。，、])', '', text)
    text = text.translate(str.maketrans('?!', '？！'))
    if text.endswith('.'):
        text = text[:-1] + '。'
    return text


def transcribe(wav_bytes):
    """Transcribe one upload with the installed Apple recognizer. Return Chinese text only."""
    pcm = _audio(wav_bytes)
    # The local worker accepts PCM over stdin only and checks installed language
    # packs. No shell, microphone, network client, or chat database is involved.
    local_voice._pcm(base64.b64encode(pcm).decode('ascii'))
    if not local_voice._BUSY.acquire(blocking=False):
        raise ValueError('正在听写上一段语音，请稍后重试。')
    try:
        result = local_voice._recognize(pcm)
        if not isinstance(result, dict) or result.get('error') != '' or result.get('unclear') is not False:
            raise ValueError(_RETRY)
        text = _normalize(result.get('text'))
        # Compare structured alternatives, not localized UI warning strings.
        if (re.search('(?:看|开)车(?!门|况|窗|架|身|型|牌|灯)', text)
                or _conflicting_facts(result)
                or any(local_voice._conflicts(result))):
            raise ValueError(_RETRY)
        return text
    except Exception:
        raise ValueError(_RETRY) from None
    finally:
        local_voice._BUSY.release()


def demo():
    """Synthesize one fixed, non-customer fixture, then verify actual recognized words."""
    try:
        with tempfile.TemporaryDirectory(prefix='zcz-voice-fixture-') as directory:
            path = Path(directory) / 'sample.wav'
            subprocess.run(['/usr/bin/say', '-v', 'Tingting', '-o', str(path),
                            '--file-format=WAVE', '--data-format=LEI16@16000', _PROMPT],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=True, timeout=20)
            audio = path.read_bytes()
    except (OSError, subprocess.SubprocessError):
        raise ValueError('本机未能合成普通话测试音频。') from None
    result = transcribe(audio)
    words = re.sub(r'[ ，、,。？！.!?]', '', result)
    if words != _PROMPT[:-1]:
        raise ValueError('本机听写与测试句不一致，验收未通过。')
    return words + '？'


if __name__ == '__main__':
    print(demo())
