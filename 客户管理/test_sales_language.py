"""Synthetic messages, no CRM access, network, keys or real clients."""
from contextlib import redirect_stdout,redirect_stderr
from io import StringIO
import json
import subprocess
import unittest
from unittest.mock import patch

if __package__:
    from . import sales_language as s
else:
    import sales_language as s


def incoming(text,**kw):
    return dict(side='in',original=text,**kw)


def row(*messages):
    return dict(language='俄语',country='蒙古',phone='+97600001111',dialog=list(messages))


class Language(unittest.TestCase):
    def test_latest_customer_original_in_six_languages(self):
        for text,want in [
                ('Хямд машиныг 21сая төгрөгөөр авмаар байна','mn'),
                ('Сайн байна уу? 4x4 Toyota RAV4 байна уу?', 'mn'),
                ('Une ni hed ve?', 'mn'),('Тийм','mn'),
                ('Цена на HOWO?', 'ru'), ('Сколько машин есть?', 'ru'),
                ('Нархи мошин чанд аст?', 'tg'),('How much is it?', 'en'),
                ('قیمت موتر چند است؟','fa'),('د موټر بیه څومره ده؟','ps')]:
            with self.subTest(text=text):
                self.assertEqual(s.detect(row(incoming(text))),want)

    def test_language_switch_not_phone_or_our_text(self):
        self.assertEqual(s.detect(row(incoming('Сайн байна уу?'),incoming('Please send a photo.'),
            dict(side='out',original='Сколько?'),incoming('Цена',kind='广告正文'))),'en')
        self.assertEqual(s.detect(row(incoming('Здравствуйте'),incoming('Toyota RAV4'),
            incoming('18 000 USD'),incoming('ok'),incoming('照片'))),'ru')
        self.assertEqual(s.detect(row(incoming('Thank you!'),incoming('Тийм'))),'mn')
        self.assertEqual(s.detect(row(incoming('How much?'),incoming('Привет!'))),'ru')

    def test_untrusted_or_unclear_latest_real_message_fails_closed(self):
        for messages in [
            (), (incoming('👍'),),(incoming('سلام'),),(incoming('Toyota RAV4'),),
            (dict(side='out',original='Hello!'),),
            (incoming('12500',zh='How much?'),),
            (incoming('Сайн байна уу'),incoming('¿Cuánto cuesta?')),
            (incoming('Сколько стоит?'), incoming('Сайн байна уу, how much?')),
            (incoming('Hello'), incoming('机器翻译')),
            (incoming('How much?'), incoming('未翻译',kind='来信')),
            (incoming('How much?'),incoming('',zh='中文')),
            (incoming('Салом, цена сколько?'),), (incoming('машин'),),
        ]:
            with self.subTest(messages=messages),self.assertRaises(ValueError):
                s.detect(row(*messages))

    def test_greeting_price_and_photo_keep_exact_what_human_asked(self):
        cases=[
           ('您的预算是2200万吗？','Таны төсөв 22 сая мөн үү?'),
           ('您的预算是2225万蒙图吗？','Таны төсөв 22250000 төгрөг мөн үү?'),
           ('您的预算是1,245美元吗？','Таны төсөв 1,245 ам.доллар мөн үү?'),
           ('请问你可以发一张照片给我吗？','Надад нэг зураг явуулж болох уу?'),
           ('可以给我发照片吗','Надад зураг явуулж болох уу?'),
           ('你需要照片吗？','Танд зураг хэрэгтэй юу?'),
           ('好的，我帮你找找。','За. Би танд хайж өгье.'),
           ('你好，你想找什么车型？','Сайн байна уу. Та ямар загварын машин хайж байна вэ?'),
           ('我给你发一下照片','Би танд зураг явуулъя.'),
           ('这辆车的价格是 12,340.60 美元。','Энэ машины үнэ 12,340.60 ам.доллар.'),
           ('运费是123美元。','Тээврийн зардал 123 ам.доллар.'),
           ('到扎门乌德的运费是 400 USD','Замын-Үүд хүртэлх тээврийн зардал 400 ам.доллар.'),
           ('我帮你找找便宜一点的车。你喜欢轿车还是SUV？','Би танд арай хямд машин хайж өгье. Танд седан эсвэл SUV хоёрын аль нь илүү таалагддаг вэ?'),
           ('好的。\n我按你的预算帮你找车。','За. Би таны төсөвт тааруулж машин хайж өгье.'),
        ]
        with patch.object(s,'_bounded_model',side_effect=AssertionError):
            for src,want in cases:
                with self.subTest(src=src):self.assertEqual(s.translate(src,'mn'),want)
            for lang in s.dl._LANGS:
                for text in ('你好','好的','我明白了','请稍等','14 座，含司机。','您想找什么车型？','请问您的预算是多少？'):
                    self.assertTrue(s.translate(text,lang))

    def test_partial_templates_do_not_drop_conditions_or_add_currency(self):
        with patch.object(s,'_bounded_model',side_effect=ValueError):
            for text in ('车价是 12345。','这辆车的价格是 123 美元吗？','这辆车的价格是1,22美元。',
                         '价格是123美元，不含其他费用。','你不需要照片吗？','你需要照片吗？只接受黑色。',
                         '请稍等。请先退款。','我给你发一下照片吗？','1,2 万元','要不要 14 座，含司机。'):
                with self.subTest(text=text),self.assertRaises(ValueError):
                    s.translate(text,'mn')

    def test_bounded_local_engine_timeout_cleans_every_child_and_env(self):
        with patch.object(s.subprocess,'Popen') as popen, patch.object(s.os,'killpg') as kill, \
             patch.dict(s.os.environ,{'PRIVATE_TOKEN':'do not forward','ZCZ_LOCAL_MADLAD':'1'}):
            child=popen.return_value
            child.pid=8888
            child.poll.return_value=None
            child.communicate.side_effect=subprocess.TimeoutExpired('redact',25)
            with self.assertRaises(ValueError):s.translate('虚构车型','mn')
            kill.assert_called_once_with(8888,s.signal.SIGKILL)
            child.wait.assert_called_once_with()
            args,kwargs=popen.call_args
            self.assertTrue(kwargs['start_new_session'])
            self.assertNotIn('PRIVATE_TOKEN',kwargs['env'])
            self.assertEqual(kwargs['env']['ZCZ_LOCAL_MADLAD'],'1')
            self.assertNotIn('虚构车型',str(args))
            self.assertEqual(child.communicate.call_args.kwargs['timeout'],25)
            child.communicate.side_effect=None
            child.returncode=0
            child.communicate.return_value=(json.dumps('Машин').encode(),None)
            self.assertEqual(s.translate('汽车','mn'),'Машин')

    def test_invalid_or_busy_does_not_leak_or_queue(self):
        stream=StringIO()
        with patch.object(s.subprocess,'Popen') as child,redirect_stdout(stream),redirect_stderr(stream):
            with s._MODEL_SLOT:
                for text,lang in [('账户密码','en'),('内部备注','mn'), ('\0','mn'), ('<2en>','mn'),
                                 ('你好','unknown'), ('hi','en'), ('文字'*1400,'fa'),('未验证的句子','en')]:
                    with self.assertRaises(ValueError) as e:s.translate(text,lang)
                    self.assertNotIn(text,str(e.exception))
                self.assertEqual(s.translate('我明白了','mn'),'Ойлголоо.')
            child.assert_not_called()
        self.assertEqual(stream.getvalue(),'')


if __name__=='__main__':
    unittest.main()
