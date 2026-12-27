"""Offline PCM validation, mock failures and opt-in Mac dictation of synthetic audio."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

import local_voice as voice


def encoded(data):
    return base64.b64encode(data).decode('ascii')


SAMPLE = b'\x00\x20\x00\xe0' * 1600
GOOD = dict(error='', text='请问您的预算是多少？', unclear=False, alternatives=False)


class VoiceTest(unittest.TestCase):
    def test_pcm_validation_before_launch(self):
        with patch.object(voice, '_recognize') as process:
            for value in [None, 1, {}, b'', '', '中文', 'b' * 1023 + '?', encoded(SAMPLE) + '\n',
                          encoded(b'RIFF' + SAMPLE), encoded(b'\0\0\0\x20ftyp' + SAMPLE),
                          encoded(SAMPLE[:-2]), encoded(SAMPLE + b'\x01'),
                          encoded(SAMPLE * 300 + b'\x00\x00')]:
                with self.subTest(length=len(str(value))):
                    with self.assertRaisesRegex(ValueError, '16 kHz'):
                        voice.transcribe(value)
            process.assert_not_called()

    def test_silence_offset_and_brief_click(self):
        with patch.object(voice, '_recognize') as process:
            for value in [bytes(6400), b'\x00\x20' * 3200, SAMPLE[:1920] + bytes(4480)]:
                with self.assertRaisesRegex(ValueError, '清晰语音'):
                    voice.transcribe(encoded(value))
            process.assert_not_called()

    def test_no_rewriting_or_warning_free_inference(self):
        text = '可以开车吗？运费另付350美元，不含税。'
        with patch.object(voice, '_recognize', return_value={**GOOD, 'text': text, 'unclear': True}) as run:
            output = voice.transcribe(encoded(SAMPLE))
        run.assert_called_once_with(SAMPLE)
        self.assertEqual({'seconds', 'warnings', 'text'}, set(output))
        self.assertEqual(0.2, output['seconds'])
        self.assertEqual(text, output['text'])
        self.assertEqual(4, len(output['warnings']))
        self.assertIn('看车', ''.join(output['warnings']))
        self.assertIn('币种', ''.join(output['warnings']))
        self.assertIn('否定', ''.join(output['warnings']))
        with patch.object(voice, '_recognize', return_value=GOOD):
            output = voice.transcribe(encoded(SAMPLE * 300))
            self.assertEqual(output, {'seconds':60.0, 'warnings':[], 'text':GOOD['text']})

    def test_reject_partial_malformed_and_uninstalled(self):
        for error in [None, {}, [], dict(GOOD, error='resource'), dict(GOOD, error='incomplete'),
                      dict(GOOD, text='。 ？！'), dict(GOOD, text='一' * 2401), dict(GOOD, alternatives='yes')]:
            with patch.object(voice, '_recognize', return_value=error), self.assertRaises(ValueError):
                voice.transcribe(encoded(SAMPLE))

    def test_concurrent_request_is_not_queued(self):
        with voice._BUSY, patch.object(voice, '_recognize') as process:
            with self.assertRaisesRegex(ValueError, '另一段'):
                voice.transcribe(encoded(SAMPLE))
            process.assert_not_called()

    def test_split_action_alternatives_warn_without_rewriting(self):
        report = dict(GOOD, text='周末方便开车吗？', segments=[['周末方便开车吗？']],
                      comparison=[['周末方便'], ['开', '看'], ['车吗？']])
        with patch.object(voice, '_recognize', return_value=report):
            result = voice.transcribe(encoded(SAMPLE))
        self.assertEqual(result['text'], report['text'])
        self.assertIn('动作有多种', ''.join(result['warnings']))
        self.assertNotIn('comparison', result)
        self.assertNotIn('segments', result)

    def test_conflicting_amounts_and_costs_do_not_leave_the_helper(self):
        report = dict(GOOD, text='定金1500美元，余款9800美元。',
                      segments=[['定金1500美元，'], ['余款9800美元。', '余款6800美元。']],
                      comparison=[['订金1500美元，余款9800美元。']])
        with patch.object(voice, '_recognize', return_value=report):
            result = voice.transcribe(encoded(SAMPLE))
        self.assertEqual(result['text'], report['text'])
        self.assertNotIn('6800', str(result))
        self.assertIn('币种有多种', ''.join(result['warnings']))
        self.assertIn('费用条件有多种', ''.join(result['warnings']))

    def test_compares_scope_and_currency_positions_not_layout(self):
        report = dict(GOOD, text='运费另付10,060美元，不含税。',
                      comparison=[['运费另付 10060 美元不含税']])
        self.assertEqual(voice._conflicts(report), (False, False, False))
        report['comparison'] = [['运费另付 10060 日元含税']]
        self.assertEqual(voice._conflicts(report), (False, True, True))
        report['comparison'] = [['运费10,060美元另付，不含税。']]
        self.assertEqual(voice._conflicts(report), (False, False, True))

    def test_missing_second_recognizer_preserves_first_result(self):
        report = dict(GOOD, text='我需要先核实库存。', segments=[['我需要先核实库存。']], comparison=[])
        with patch.object(voice, '_recognize', return_value=report):
            result = voice.transcribe(encoded(SAMPLE))
        self.assertEqual(result['text'], report['text'])
        self.assertEqual(result['warnings'], [])

    @patch.object(voice.sys, 'platform', 'darwin')
    @patch.object(voice.platform, 'mac_ver', return_value=('27.2', (), ''))
    def test_timeout_releases_and_does_not_replay(self, _):
        done = subprocess.CompletedProcess([], 0, stdout=json.dumps(GOOD).encode())
        with patch.object(subprocess, 'run', side_effect=[done, subprocess.TimeoutExpired('swift', 30)]) as run:
            with self.assertRaisesRegex(ValueError, '超时'):
                voice.transcribe(encoded(SAMPLE))
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.kwargs['input'], SAMPLE)
            self.assertNotIn(encoded(SAMPLE), str(run.call_args.args))
        self.assertFalse(voice._BUSY.locked())

    @unittest.skipUnless(os.getenv('ZCZ_TEST_LOCAL_VOICE') == '1', 'requires installed Mac Mandarin voice + dictation')
    def test_installed_dictation_with_computer_generated_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'synthetic.wav'
            subprocess.run(['/usr/bin/say', '-v', 'Tingting', '--data-format=LEI16@16000',
                            '-o', str(file), GOOD['text']], check=True, timeout=15)
            with wave.open(str(file), 'rb') as audio:
                self.assertEqual((1, 16000, 2), (audio.getnchannels(), audio.getframerate(), audio.getsampwidth()))
                output = voice.transcribe(encoded(audio.readframes(audio.getnframes())))
        self.assertEqual(output['text'].rstrip('。?？'), GOOD['text'].rstrip('？'))
        self.assertGreater(output['seconds'], 0.2)


if __name__ == '__main__':
    unittest.main()
