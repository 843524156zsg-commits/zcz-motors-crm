"""号码绑定回归测试。所有客户、数据和备份均隔离到临时目录。"""
import io
import json
import runpy
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import crm
import test_crm


class PhoneTest(unittest.TestCase):
    row = test_crm.CRMTest.row

    def setUp(self):
        test_crm.CRMTest.setUp(self)
        ctx = patch.object(archive.history_sources, 'collect', return_value={})
        ctx.start()
        self.addCleanup(ctx.stop)
        self.key = self.new['key']
        self.number = '+992123451234'
        self.other = '+992123461234'
        self.index[self.key] = dict(crm.plan.row(self.key), block='人工')
        self.index[self.key+'B'] = dict(crm.plan.row(self.key+'B'), block='停联')

    def bind(self, phone, previous='', key=None):
        return crm.bind_phone(dict(key=key or self.key, phone=phone, previous=previous))

    def test_binding_preserves_guards_and_history(self):
        before = self.row()
        self.assertEqual(before['category'], 'manual')
        self.assertEqual(self.bind('+992 (12) 345-1234'),
                         dict(ok=True, key=self.key, phone=self.number, waLinked=True))
        self.assertEqual(self.row(), dict(before, phone=self.number, waLinked=True))
        self.assertEqual(crm.personal(), {})
        second = self.key+'B'
        self.bind(self.other, key=second)
        self.assertEqual(self.row(second)['category'], 'stop')
        self.assertTrue(self.row(second)['locked'])
        self.bind('', self.number)
        self.bind('', self.other, second)
        self.assertEqual(self.row(), before)
        self.assertEqual(crm.personal(), {})

    def test_invalid_number_unknown_identity_and_stale_changes(self):
        for bad in (' ', '992123451234', '+97612341234', '+9921234', '+99212341234',
                    '+9921234561234', '+992123451235', '+992123451234\n', '++992123451234',
                    '+992123451234?text=test', None, 1234):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.bind(bad)
        for bad in [None, {}, dict(key=self.key, phone=self.number),
                    dict(key=self.key, phone=self.number, previous='', owner='值班'),
                    dict(key=self.key+'X', phone=self.number, previous='')]:
            with self.assertRaises(ValueError):
                crm.bind_phone(bad)
        self.assertFalse(self.row()['waLinked'])
        self.bind(self.number)
        with self.assertRaisesRegex(ValueError, '变动'):
            self.bind(self.other)
        with self.assertRaisesRegex(ValueError, '已记录'):
            self.bind(self.number, key=self.key+'B')
        self.bind(self.other, self.number)
        self.assertEqual(self.row()['phone'], self.other)
        self.bind(self.number, key=self.key+'B')

    def test_mobile_length_and_country_code(self):
        for code, digits in [('992', 9), ('976', 8), ('93', 9), ('7', 10),
                             ('971', 9), ('966', 9), ('92', 10)]:
            key = code+'-1234C'
            phone = '+' + code + ('1' * (digits-4)) + '1234'
            self.assertEqual(crm.normalize_phone(key, phone), phone)
            with self.assertRaisesRegex(ValueError, '位手机号'):
                crm.normalize_phone(key, phone[:-4]+'01234')

    def test_concurrent_bind_one_winner(self):
        def write(number):
            try:
                self.bind(number)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(write, (self.number, self.other))), 1)
        self.assertIn(self.row()['phone'], (self.number, self.other))

    def test_unlink_legacy_number_and_save_without_reintroducing(self):
        self.index.clear()
        with closing(crm.connect()) as con, con:
            fields = dict(self.new, phone=self.number)
            fields.pop('key')
            con.execute('INSERT INTO actions(client,saved,stamp,body) VALUES(?,?,?,?)',
                        (self.key, '2026-12-24', crm.signature([['']*10,'',[]]), json.dumps(fields)))
        before = self.row()
        self.assertEqual(before['phone'], self.number)
        self.assertFalse(before['edits'][0]['phone'])
        self.bind('', self.number)
        self.assertEqual(self.row()['ver'], before['ver'])
        old = dict(key=self.key, stamp=before['stamp'], ver=before['ver'], note='旧表单')
        with self.assertRaisesRegex(ValueError, '绑定'):
            crm.save(dict(old, phone=self.number))
        crm.save(old)
        self.assertEqual(self.row()['phone'], '')
        self.bind(self.other)
        changed = self.row()
        crm.save(dict(key=self.key, stamp=changed['stamp'], ver=changed['ver'], note='新表单'))
        self.assertEqual(self.row()['phone'], self.other)
        self.assertEqual(len(self.row()['edits']), 3)
        self.assertNotIn(self.other, json.dumps(crm.personal()))

    def test_only_live_list_exposes_bound_number(self):
        body = json.dumps(dict(key=self.key, phone=self.number, previous='')).encode()
        handler = object.__new__(crm.Handler)
        handler.path = '/phone'
        handler.headers = {'Host':crm.ADDR, 'Origin':'https://invalid.example',
                           'Content-Type':'application/json', 'Content-Length':str(len(body))}
        handler.reply = lambda data, status=200: (data,status)
        handler.rfile = io.BytesIO(body)
        self.assertEqual(handler.do_POST()[1], 403)
        handler.headers['Origin'] = crm.BASE
        self.assertEqual(handler.do_POST()[1], 200)
        handler.rfile = io.BytesIO(body)
        self.assertEqual(handler.do_POST()[1], 409)
        handler.path = '/list'
        self.assertEqual(handler.do_GET()[0]['rows'],[])
        from test_handoff import seed_dialog
        seed_dialog(self.root,self.key)
        live = handler.do_GET()[0]['rows'][0]
        self.assertEqual(live['phone'], self.number)
        self.assertTrue(live['waLinked'])
        self.assertNotIn(self.number, json.dumps(crm.full_snapshot()))
        crm.transcript(dict(key=self.key, side='in', at='2026-12-25T16:25',
                            kind='对照译文', original='Hello', zh='你好'))
        with closing(sqlite3.connect(self.root/'客户档案'/(self.key+'.sqlite3'))) as con:
            self.assertNotIn(self.number, str(con.execute('SELECT body FROM profiles').fetchall()))
        with patch.object(crm, 'ROOT', self.root), patch('builtins.print'):
            (self.root/'看板.html').write_text('/*SNAPSHOT*/null')
            runpy.run_path(str(Path(__file__).with_name('snapshot.py')))
        page = (self.root/'客户跟进清单.html').read_text()
        self.assertNotIn(self.number, page)
        self.assertFalse(json.loads(page)['rows'][0]['phone'])

    def test_backup_failure_does_not_store_phone(self):
        (self.root/'备份').symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.bind(self.number)
        self.assertFalse(self.row()['phone'])


if __name__ == '__main__':
    unittest.main()
