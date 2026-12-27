"""手机录音字节 → 本机标准 WAV。没有文件名、路径、网址或上传接口。"""
import os
from pathlib import Path
import stat
import struct
import subprocess
import tempfile
import threading

if __package__:
    from . import direct_voice
else:
    import direct_voice


MAX_BYTES = 12 * 1024 * 1024
_WAVE_LIMIT = 16000 * 2 * 60 + 65536
_INVALID = '请选 0.2 至 60 秒、不超过 12 MB 的 AAC 格式 M4A 或 PCM 格式 WAV 录音。'
_DECODER = threading.BoundedSemaphore(2)


def _require(ok):
    if not ok:
        raise ValueError(_INVALID)


def _wav(pcm, channels=1, rate=16000, bits=16):
    stride = channels * (bits // 8)
    return (struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', 36 + len(pcm), b'WAVE', b'fmt ',
                        16, 1, channels, rate, rate * stride, stride, bits, b'data', len(pcm)) + pcm)


def _pcm(data):
    """Validate frame counts before decoding, and discard all non-audio chunks."""
    _require(data[:4] == b'RIFF' and data[8:12] == b'WAVE'
             and struct.unpack_from('<I', data, 4)[0] == len(data) - 8)
    pos, fmt, pcm = 12, None, None
    for _ in range(64):
        if pos == len(data):
            break
        kind, size = struct.unpack_from('<4sI', data, pos)
        start, end = pos + 8, pos + 8 + size
        pos = end + (size & 1)
        _require(pos <= len(data))
        if kind == b'fmt ':
            _require(fmt is None and size >= 16)
            codec, ch, rate, speed, stride, bits = struct.unpack_from('<HHIIHH', data, start)
            if codec == 0xfffe:  # Core Audio emits WAVE_FORMAT_EXTENSIBLE for mono AAC.
                _require(size == 40 and struct.unpack_from('<HH', data, start + 16) == (22, bits)
                         and data[start+24:end] == bytes.fromhex('0100000000001000800000aa00389b71'))
                codec = 1
            _require(codec == 1 and ch in (1, 2) and 8000 <= rate <= 96000
                     and bits in (16, 24, 32) and stride == ch * (bits // 8) and speed == rate * stride)
            fmt = ch, rate, bits
        elif kind == b'data':
            _require(fmt is not None and pcm is None and size % stride == 0
                     and size * 5 >= speed and size <= 60 * speed)
            pcm = data[start:end]
    _require(pos == len(data) and pcm is not None)
    return _wav(pcm, *fmt), fmt == (1, 16000, 16)


def _boxes(buf):
    """Walk only known ISO BMFF levels, never recurse into user metadata."""
    boxes, pos = {}, 0
    for _ in range(64):
        if pos == len(buf):
            return boxes
        size, kind = struct.unpack_from('>I4s', buf, pos)
        header = 8
        if size == 1:
            size = struct.unpack_from('>Q', buf, pos + 8)[0]
            header = 16
        _require(header <= size <= len(buf) - pos)
        if kind not in (b'free', b'wide', b'skip'):
            _require(kind not in boxes)
            boxes[kind] = buf[pos + header:pos + size]
        pos += size
    raise ValueError(_INVALID)


def _descriptor(data, tag):
    _require(data[0] == tag)
    size = 0
    for pos in range(1, 5):
        size = (size << 7) | (data[pos] & 127)
        if not data[pos] & 128:
            start = pos + 1
            _require(0 < size <= len(data) - start)
            return data[start:start + size]
    raise ValueError(_INVALID)


def _m4a(data):
    # Single audio track, one self-contained data reference. No external aliases,
    # URLs, movie references, separate media fragments, video or encrypted tracks.
    root = _boxes(memoryview(data))
    _require(set(root) == {b'ftyp', b'moov', b'mdat'} and len(root[b'mdat']) > 0
             and root[b'ftyp'][:4] in (b'M4A ', b'isom', b'mp42'))
    movie = _boxes(root[b'moov'])
    _require(not {b'rmra', b'mvex', b'cmov'} & movie.keys())
    track = _boxes(movie[b'trak'])
    media = _boxes(track[b'mdia'])
    _require(media[b'hdlr'][8:12] == b'soun')
    info = _boxes(media[b'minf'])
    dref = _boxes(info[b'dinf'])[b'dref']
    _require(dref == struct.pack('>III4sI', 0, 1, 12, b'url ', 1))
    table = _boxes(info[b'stbl'])
    desc = table[b'stsd']
    _require(desc[:8] == struct.pack('>II', 0, 1))
    streams = _boxes(desc[8:])
    _require(set(streams) == {b'mp4a'})
    audio = streams[b'mp4a']
    _require(struct.unpack_from('>HH', audio, 6) == (1, 0)
             and struct.unpack_from('>H', audio, 16)[0] in (1, 2))
    es = _descriptor(_boxes(audio[28:])[b'esds'][4:], 3)
    _require(not es[2] & 0xe0)  # No URL or other external stream dependencies.
    config = _descriptor(es[3:], 4)
    _require(config[0] == 0x40 and config[1] >> 2 == 5)
    asc = _descriptor(config[13:], 5)
    _require(asc[0] >> 3 in (2, 5, 29))  # AAC-LC / HE-AAC
    mdhd = media[b'mdhd']
    _require(mdhd[0] in (0, 1))
    rate, ticks = (struct.unpack_from('>IQ', mdhd, 20) if mdhd[0] else
                   struct.unpack_from('>II', mdhd, 12))
    # The AAC sample table may include encoder delay and end padding. The
    # decoded PCM must independently meet the exact 0.2 to 60 second limit.
    _require(8000 <= rate <= 96000 and rate <= ticks * 5 and ticks <= 61 * rate)
    stts = table[b'stts']
    n = struct.unpack_from('>I', stts, 4)[0]
    _require(1 <= n <= 8192 and len(stts) == 8 + 8 * n)
    frames = duration = 0
    for count, span in struct.iter_unpack('>II', stts[8:]):
        _require(count > 0 and span > 0)
        frames += count
        duration += count * span
    _require(0 < frames <= 8192 and rate <= duration * 5 and duration <= 61 * rate)
    fixed, samples = struct.unpack_from('>II', table[b'stsz'], 4)
    _require(samples == frames and len(table[b'stsz']) == 12 + (0 if fixed else 4 * samples))


_PROFILE = '''(version 1)
(allow default)
(deny network*)
(deny file-write*)
(deny file-read* (subpath "/Users") (subpath "/Volumes")
                 (subpath "/private/var/folders") (subpath "/private/tmp"))
(allow file-read* file-write* (subpath (param "WORK")))'''

# Run resource limits in a separate process rather than a preexec_fn inside the
# multithreaded server. execv preserves the subprocess timeout across the exec.
_LIMITS = '''
import os, resource, sys
for resource_id, limit in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_CPU, 8),
                           (resource.RLIMIT_FSIZE, int(sys.argv[1]))):
    resource.setrlimit(resource_id, (limit, limit))
os.execv(sys.argv[2], sys.argv[2:])
'''


def _convert(data, filename):
    if not _DECODER.acquire(blocking=False):
        raise ValueError('正在处理其他录音，请稍后再试。')
    try:
        with tempfile.TemporaryDirectory(prefix='zcz-recording-') as folder:
            root = Path(folder).resolve()
            with os.fdopen(os.open(root / filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as f:
                f.write(data)
            subprocess.run([
                '/usr/bin/python3', '-I', '-B', '-c', _LIMITS, str(_WAVE_LIMIT),
                '/usr/bin/sandbox-exec', '-D', 'WORK=' + str(root), '-p', _PROFILE,
                '/usr/bin/afconvert', '-f', 'WAVE', '-d', 'LEI16@16000', '-c', '1',
                '--no-filler', filename, 'converted.wav'
            ], cwd=root, env={'HOME': str(root), 'TMPDIR': str(root)},
               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
               check=True, timeout=12)
            with os.fdopen(os.open(root / 'converted.wav', os.O_RDONLY | os.O_NOFOLLOW), 'rb') as f:
                st = os.fstat(f.fileno())
                _require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= _WAVE_LIMIT)
                wav, ready = _pcm(f.read(_WAVE_LIMIT + 1))
                _require(ready)
                return wav
    finally:
        _DECODER.release()


def normalize(data: bytes) -> bytes:
    """Accept only local recording bytes, return a minimal WAV without metadata."""
    try:
        _require(type(data) is bytes and 44 <= len(data) <= MAX_BYTES)
        if data[:4] == b'RIFF':
            wav, ready = _pcm(data)
            if not ready:
                wav = _convert(wav, 'recording.wav')
        elif data[4:8] == b'ftyp':
            _m4a(data)
            wav = _convert(data, 'recording.m4a')
        else:
            raise ValueError(_INVALID)
        return _wav(direct_voice._audio(wav))
    except (OSError, subprocess.SubprocessError, IndexError, KeyError, struct.error, OverflowError):
        raise ValueError(_INVALID) from None
