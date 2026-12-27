"""Fictitious Chinese messages only. No queue, database, credentials or network."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import os
import unittest
from unittest.mock import patch

if __package__:
    from . import direct_language as dl
else:
    import direct_language as dl


TEST = (
    ('这是消息同步测试，请不用回复。', 'This is a message sync test. No reply is needed.'),
    ('这是车辆的照片。', 'This is a photo of the vehicle.'),
    ('这是车辆的视频。', 'This is a video of the vehicle.'),
    ('请问您需要什么颜色？', 'What color do you need?'),
)
SOURCE = '这辆车是什么颜色？'
LANGUAGES = ('en', 'ru', 'mn', 'tg', 'fa', 'ps')


class DirectLanguage(unittest.TestCase):
    def test_exact_pairs_and_no_engine(self):
        with patch.object(dl, '_model') as engine:
            for zh, expected in TEST:
                self.assertEqual(dl.translate(zh, 'en'), expected)
            for lang in LANGUAGES:
                for zh in dl._FIXED:
                    text = dl.translate(zh, lang)
                    self.assertIs(type(text), str)
                    self.assertFalse(dl._HAN.search(text))
                    self.assertEqual(len(dl._ASK.findall(text)), len(dl._ASK.findall(zh)))
                for digits in ('456', '00123', '1,230.50', '+12345678'):
                    self.assertEqual(dl.translate(digits, lang), digits)
                self.assertIn('12,345.67', dl.translate('这辆车的价格是 12,345.67 美元。', lang))
            engine.assert_not_called()

    def test_macos_both_passes(self):
        with patch.object(dl.local_translate, 'translate',
                          return_value={'status':'ready', 'text':'What color is this car?'}) as first, \
             patch.object(dl.local_translate, 'to_chinese',
                          return_value={'status':'ready', 'text':'这辆车是什么颜色的？'}) as second:
            self.assertEqual(dl.translate(SOURCE, 'en'), 'What color is this car?')
            first.assert_called_once_with(SOURCE, 'en')
            second.assert_called_once_with('What color is this car?', 'en')

    def test_seat_confirmation_typing_variants(self):
        with patch.object(dl, '_model') as engine:
            for lang in LANGUAGES:
                for zh in ('14座，含司机。', '14 座, 包括司机', '14座含驾驶员'):
                    self.assertTrue(dl.motor_language.seat_check(dl.translate(zh,lang), lang))
                for zh in ('14座，不含司机。', '14座，含司机吗？', '14座，含司机。另收运费。'):
                    self.assertIsNone(dl._literal(zh,lang))
            engine.assert_not_called()

    def test_motor_terms_checked_even_when_backtranslation_agrees(self):
        for zh, lang, incorrect in (
                ('这辆车是14座。','en','14 passengers in this car.'),
                ('这辆车14座，含司机。','en','This car has 14 seats excluding the driver.'),
                ('这辆车14座，含司机。','en','This car has 14 seats.'),
                ('这是6×4卡车。','en','A 6 seat truck with 4 wheels.'),
                ('这是自卸车。','en','This is a tractor unit.'),
                ('载重12吨。','en','The gross vehicle weight is 12 tons.'),
                ('载重12吨。','en','The payload is 12.'),
                ('这是左舵车。','en','It is right-hand drive.'),
                ('这是左舵车。','ru','Это машина с правым рулём.'),
                ('这是左舵车。','mn','Энэ бол буруу хүрдтэй машин.'),
                ('这是左舵车。','tg','Ин мошин чанбаракаш аз рост аст.'),
                ('这是左舵车。','fa','این موتر فرمان راست است.'),
                ('这是左舵车。','ps','دا ښي لاس موټر دی.'),
                (SOURCE,'en','De que color es este coche?'),
                (SOURCE,'fa','دا موټر څه رنګ دی؟')):
            with self.subTest(lang=lang,foreign=incorrect), patch.object(dl,'_model',return_value=(incorrect,zh)), \
                 self.assertRaises(ValueError):
                dl.translate(zh,lang)

    def test_good_automotive_meanings_are_preserved(self):
        for zh,lang,expected in (
                ('这台6×4自卸车载重12吨。','en','This 6x4 dump truck has a payload of 12 tonnes.'),
                ('这是左舵车。','en','This is a left-hand drive car.'),
                ('这是左舵车。','mn','Энэ бол зөв хүрдтэй машин.'),
                ('这是左舵车。','tg','Ин мошин чанбаракаш аз чап аст.'),
                ('这是左舵车。','ps','دا چپ لاس موټر دی.'),
                ('这是左舵车。','fa','این موتر فرمان چپ است.'),
                ('这是左舵车。','ru','Это машина с левым рулём.'),
                ('这是6x4自卸车。','ru','Это самосвал 6×4.')):
            with self.subTest(lang=lang,foreign=expected), patch.object(dl,'_model',return_value=(expected,zh)):
                self.assertEqual(dl.translate(zh,lang), expected)

    def test_madlad_omissions_and_shared_alphabets(self):
        for lang, foreign, back in (
                ('ps','کومه لوبه غواړﺉ؟','你想玩什么游戏？'),
                ('tg','Какой цвет этой машины?',SOURCE),
                ('ru','Ин мошин кадом ранг аст?',SOURCE),
                ('mn','Ин мошин кадом ранг аст?',SOURCE),
                ('fa','دا موټر څه رنګ دی؟',SOURCE),
                ('ps','چه رنگی نیاز دارید؟',SOURCE),
                ('en','What color is this car?','这辆车是什么牌子？')):
            with self.subTest(lang=lang), patch.object(dl, '_model', return_value=(foreign,back)), \
                 self.assertRaises(ValueError):
                dl.translate(SOURCE, lang)

    def test_targets_fail_closed_even_if_model_backtranslation_matches(self):
        for zh, foreign in (
                ('价格为 123 美元。', 'The price is USD 321.'),
                ('价格为 123 美元。', 'The price is NZD 123.'),
                ('如果合适，请告诉我。', 'Please let me know.'),
                ('这辆车不含运费。', 'Shipping is included.'),
                ('现在不要付款。', 'Please pay now.'),
                ('车价是 0012 美元。', 'It is USD 12.'),
                ('车价是 12 美元。', 'It is USD -12.'),
                ('车价是 12 美元。', 'It is USD 12. I can offer 2 more.'),
                ('行驶了 12 公里。', 'It has travelled 12 miles.'),
                ('送到扎门乌德。', 'We can deliver it to Ulaanbaatar.'),
                ('不含清关。', 'Shipping is not included.'),
                ('包含运费，不含清关。', 'Customs is included, not shipping.'),
                ('可以看车吗？', 'You can see the car.'),
                ('您需要 RAV4 吗？', 'Do you need a TANK4?'),
                ('谢谢您。', 'Thank you. I am your AI assistant.'),
                ('谢谢您。', '谢谢您。'),
                (SOURCE, 'What color is this car?\u202e'),
                (SOURCE, 'What color is this car? Would you like a quote?')):
            with self.subTest(zh=zh), patch.object(dl, '_model', return_value=(foreign,zh)), \
                 self.assertRaises(ValueError):
                dl.translate(zh, 'en')

    def test_exact_number_and_negation(self):
        zh='这辆车的价格为 12345 美元，不含运费。'
        foreign='The price of this vehicle is USD 12345, not including shipping.'
        with patch.object(dl, '_model', return_value=(foreign,zh)):
            self.assertEqual(dl.translate(zh, 'en'), foreign)

    def test_invalid_input_and_no_fallback(self):
        with patch.object(dl, '_model') as engine:
            for zh, lang in (('', 'en'), (' ', 'en'), (None, 'en'), ('Test', 'en'),
                             ('中文', 'zh'), ('中文', 'und'), ('中文', None), ('中文', 'ar'),
                             ('中' * 2401,'en'), ('中文\x00', 'en'), ('中文<2en>', 'en')):
                with self.assertRaises(ValueError):
                    dl.translate(zh, lang)
            engine.assert_not_called()
        with patch.object(dl.local_extra, 'translate', return_value={'status':'disabled','text':'x'}), \
             self.assertRaises(ValueError):
            dl.translate(SOURCE,'ps')

    def test_no_private_content_in_failure(self):
        stream = StringIO()
        with redirect_stdout(stream), redirect_stderr(stream), \
             patch.object(dl, '_model', side_effect=RuntimeError('private-text')), \
             self.assertRaises(ValueError) as error:
            dl.translate('中文 private-text', 'en')
        self.assertIsNone(error.exception.__context__)
        self.assertNotIn('private-text',str(error.exception))
        self.assertEqual(stream.getvalue(),'')

    @unittest.skipUnless(os.environ.get('ZCZ_VERIFY_LOCAL_DIRECT')=='1',
                         'optional test with already installed local engines')
    def test_installed_models(self):
        self.assertNotIn(SOURCE, dl._FIXED)
        for lang in LANGUAGES:
            with self.subTest(lang=lang):
                self.assertTrue(dl.translate(SOURCE,lang))


if __name__=='__main__':
    unittest.main()
