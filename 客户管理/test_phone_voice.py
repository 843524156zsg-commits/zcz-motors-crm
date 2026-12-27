"""本机生成测试音，不开麦、不调用真实识别服务、不发消息。"""
import base64
from io import BytesIO
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import direct_voice
import phone_voice as voice


def fixture(rate=16000, channels=1, frames=None):
    out = BytesIO()
    cycle = b''.join(struct.pack('<h', int(6500 * math.sin(i * .17))) * channels for i in range(400))
    count = rate if frames is None else frames
    with wave.open(out, 'wb') as writer:
        writer.setparams((channels, 2, rate, 0, 'NONE', 'NONE'))
        writer.writeframes((cycle * (count // 400 + 1))[:count * 2 * channels])
    return out.getvalue()


def encode(wav):
    with tempfile.TemporaryDirectory() as td:
        src, dest = Path(td) / 'source.wav', Path(td) / 'voice.m4a'
        src.write_bytes(wav)
        subprocess.run(['/usr/bin/afconvert', '-f', 'm4af', '-d', 'aac', '--soundcheck-generate',
                        '--media-kind', 'Voice Memo', str(src), str(dest)],
                       stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=15)
        return dest.read_bytes()


class LocalRecording(unittest.TestCase):
    def assert_recording(self, wav):
        pcm = direct_voice._audio(wav)
        self.assertLessEqual(abs(len(pcm) - 32000), 128)
        self.assertEqual(len(wav), 44 + len(pcm))
        self.assertEqual(direct_voice.local_voice._pcm(base64.b64encode(pcm).decode('ascii')), pcm)

    def test_wav_without_converter_boundaries_and_no_metadata(self):
        src = fixture()
        marker = b'LOCAL METADATA'
        chunk = b'LIST' + struct.pack('<I', len(marker)) + marker
        with patch.object(voice, '_convert', side_effect=AssertionError('no converter needed')):
            for frames in [3200, 16000, 60 * 16000]:
                raw = fixture(frames=frames)
                self.assertEqual(voice.normalize(raw), raw)
            padded = src[:4] + struct.pack('<I', len(src) + len(chunk) - 8) + src[8:] + chunk
            self.assertEqual(voice.normalize(padded), src)

    def test_bad_files_rejected_before_conversion(self):
        src = fixture()
        with patch.object(voice, '_convert', side_effect=AssertionError('untrusted input')):
            for bad in [None, b'', bytearray(src), '/private/example.wav', b'file:///private/a.m4a',
                        b'https://example.invalid/clip.wav', b'not a recording' * 10, src + src, src[:-1],
                        b'\x00\x00\x00\x10ftypM4A ' + bytes(72), bytes(voice.MAX_BYTES + 1),
                        src[:20] + b'\x03\x00' + src[22:], fixture(channels=3), fixture(rate=7999),
                        fixture(frames=3199), fixture(frames=960001), fixture(rate=44100, frames=44100*61)]:
                with self.assertRaises(ValueError):
                    voice.normalize(bad)

    def test_private_workspace_and_timeout_cleanup(self):
        used = []
        def timeout(args, **kw):
            root = kw['cwd']
            used.append(root)
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)
            self.assertEqual((root/'recording.wav').stat().st_mode & 0o777, 0o600)
            self.assertIn('/usr/bin/sandbox-exec', args)
            self.assertIn('(deny network*)', args[args.index('-p') + 1])
            self.assertEqual(set(kw['env']), {'HOME', 'TMPDIR'})
            (root/'converted.wav').write_bytes(b'partial')
            raise subprocess.TimeoutExpired('private-audio', 12)
        with patch.object(voice.subprocess, 'run', side_effect=timeout):
            for _ in range(3):
                with self.assertRaises(ValueError) as error:
                    voice.normalize(fixture(rate=44100))
                self.assertNotIn('private-audio', str(error.exception))
        self.assertEqual(len(used), 3)
        self.assertTrue(all(not d.exists() for d in used))

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac Core Audio only')
    def test_real_m4a_aac_and_wav_mono_stereo(self):
        for channels, rate in [(1, 48000), (2, 44100)]:
            with self.subTest(channels=channels, rate=rate):
                src = fixture(rate, channels)
                clip = encode(src)
                self.assertEqual(clip[4:12], b'ftypM4A ')
                self.assertIn(b'mp4a', clip)
                with tempfile.TemporaryDirectory() as tmp, patch.object(tempfile, 'tempdir', tmp):
                    self.assert_recording(voice.normalize(clip))
                    self.assert_recording(voice.normalize(src))
                    self.assertEqual(list(Path(tmp).iterdir()), [])

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac Core Audio only')
    def test_no_external_references_video_or_non_aac(self):
        clip = encode(fixture(48000))
        substitutions = [(b'url \0\0\0\1', b'url \0\0\0\0'), (b'url ', b'alis'),
                         (b'soun', b'vide'), (b'mp4a', b'alac'), (b'esds', b'frma'),
                         (b'mdat', b'moof')]
        with patch.object(voice, '_convert', side_effect=AssertionError('unsafe input')):
            for old, new in substitutions:
                self.assertIn(old, clip)
                with self.assertRaises(ValueError):
                    voice.normalize(clip.replace(old, new, 1))
            for bad in (clip[:-1], clip + clip, clip + b'https://example.invalid/'):
                with self.assertRaises(ValueError):
                    voice.normalize(bad)

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac Core Audio only')
    def test_real_overlong_and_short_aac_not_truncated(self):
        for frames in [2200, 60*16000+3000, 62*16000]:
            clip = encode(fixture(frames=frames))
            with self.assertRaises(ValueError):
                voice.normalize(clip)


if __name__ == '__main__':
    unittest.main()
