"""No network, live recordings, CRM or customer messages."""
import io
import platform
import struct
import unittest
from unittest.mock import patch
import wave

if __package__:
    from . import direct_voice as voice
else:
    import direct_voice as voice


def fixture(frames=6400, rate=16000, channels=1, width=2):
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b'\0' * (frames * channels * width))
    return out.getvalue()


class VoiceTest(unittest.TestCase):
    def test_reject_malformed_before_speech(self):
        good = fixture()
        duplicate = good + good[36:]
        duplicate = duplicate[:4] + struct.pack('<I', len(duplicate) - 8) + duplicate[8:]
        with patch.object(voice.local_voice, '_recognize') as worker:
            for bad in (None, '', b'', good[:-2], good+good, fixture(3199), fixture(960001),
                        fixture(rate=48000), fixture(channels=2), fixture(width=1), duplicate,
                        good[:20]+b'\x03\0'+good[22:], good[:28]+b'\0'*4+good[32:]):
                with self.assertRaises(ValueError):
                    voice.transcribe(bad)
            worker.assert_not_called()

    def test_silence_rejected_locally(self):
        with patch.object(voice.local_voice, '_recognize') as worker:
            with self.assertRaises(ValueError):
                voice.transcribe(fixture())
            worker.assert_not_called()

    def test_original_words_amount_and_punctuation(self):
        for text, expected in [('请 问您需要什么颜色 ?', '请问您需要什么颜色？'),
                               ('不含运费。USD 12,300.55', '不含运费。USD 12,300.55')]:
            with patch.object(voice.local_voice, '_pcm'), patch.object(voice.local_voice, '_recognize',
                    return_value={'text':text, 'error':'', 'unclear':False}):
                self.assertEqual(voice.transcribe(fixture()), expected)

    def test_uncertain_does_not_pass(self):
        for text in ('', '   ', '\0中文', 'English only', '明天可以开车吗？', '明天可以看车吗？'):
            with patch.object(voice.local_voice, '_pcm'), patch.object(voice.local_voice, '_recognize',
                    return_value={'text':text, 'error':'', 'unclear':False}):
                with self.assertRaises(ValueError):
                    voice.transcribe(fixture())

    def test_alternative_terms_and_unclear(self):
        for uncertain, alt in ((True,'不含运费'),(False,'含运费')):
            result={'text':'不含运费','error':'','unclear':uncertain,'segments':[['不含运费',alt]]}
            with patch.object(voice.local_voice,'_pcm'), patch.object(voice.local_voice,'_recognize',return_value=result):
                with self.assertRaises(ValueError):
                    voice.transcribe(fixture())

    def test_vehicle_facts_must_agree_across_recognitions(self):
        for text, fields in (
                ('14座', {'segments':[['1','4'],['4座']]}),
                ('这台子卸车的载重是12吨', {'comparison':[['这台'],['自','子'],['卸车的再重是 12吨。']]}),
                ('左舵', {'segments':[['左','右'],['舵']]}),
                ('有事故', {'comparison':[['无事故']]}),
                ('续航300公里', {'segments':[['续航300公里','续航300英里']]}),
                ('载重12吨', {'comparison':[['载重'],['2吨']]}),
                ('运费是1000美元，不包含清关费用', {'comparison':[['运费是1000美元，不包含清官费用']]}),
                ('只要2万', {'segments':[['只要2万','只要2千']]}),
                ('需要4×4', {'alternatives':True})):
            report = dict(text=text, error='', unclear=False, **fields)
            with self.subTest(text=text), patch.object(voice.local_voice, '_pcm'), \
                 patch.object(voice.local_voice, '_recognize', return_value=report), self.assertRaises(ValueError):
                voice.transcribe(fixture())

    def test_harmless_spacing_punctuation_and_secondary_low_rank(self):
        report = dict(text='14座，含司机。', error='', unclear=False,
                      segments=[['14座', '14 座'], ['，含司机。']], comparison=[['14 座', '十4座'], ['含司机']])
        with patch.object(voice.local_voice, '_pcm'), patch.object(voice.local_voice, '_recognize', return_value=report):
            self.assertEqual(voice.transcribe(fixture()), '14座，含司机。')

    @unittest.skipUnless(platform.system() == 'Darwin', 'needs macOS local speech')
    def test_demo_fails_on_wrong_word(self):
        with patch.object(voice, 'transcribe', return_value='请问您需要什么车型？'):
            with self.assertRaisesRegex(ValueError, '不一致'):
                voice.demo()

    @unittest.skipUnless(platform.system() == 'Darwin', 'needs macOS local speech')
    def test_real_synthesis_and_recognition(self):
        self.assertEqual(voice.demo(), '请问您需要什么颜色？')


if __name__ == '__main__':
    unittest.main()
