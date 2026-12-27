"""只使用临时目录与合成资料，不接触真实消息、客户或服务。"""
import io
import json
import sqlite3
from datetime import timedelta
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from unittest.mock import patch

import assistant_queue as aq
import archive
import crm
import first_ad
import test_crm


class DiagnosticsTest(unittest.TestCase):
    """仅在临时目录预置合成事件，不执行认领、发前检查或回填。"""
    def setUp(self):
        test_crm.CRMTest.setUp(self)
        self.rows=[]
        self.calls=[]
        self.sensitive='不应输出的私人内容'
        for method in ('claim','check','finish','_writer','_acquire','agenda','pending'):
            p=patch.object(aq,method,side_effect=AssertionError('诊断越权'))
            self.calls.append(p.start())
            self.addCleanup(p.stop)

    def tearDown(self):
        for call in self.calls:
            call.assert_not_called()

    def add_event(self,age=0,state='queued',mode='reply',ad=True):
        num=len(self.rows)+1
        key='976-%04dB'%num
        job='aq_%020x'%num
        row=dict(key=key,phone='+9760001%04d'%num,waLinked=True,revision='a'*18,ver=1,
                 firstAdModel='HOWO',firstAdVerified=ad,firstAdSource=self.sensitive,
                 category='waiting',guard='',dialog=[],acts=[])
        self.rows.append(row)
        stamp=(self.clock-timedelta(seconds=age)).isoformat()
        fields={k:row[k] for k in ('firstAdModel','firstAdVerified','firstAdSource')}
        request=dict(id=job,key=key,mode=mode,created=stamp,text=self.sensitive,revision=row['revision'],
                     ver=1,_dialog=aq._dialog_revision(row),_binding=aq._binding(row,job,fields))
        with closing(crm.connect()) as c,c:
            for stmt in aq.SCHEMA:
                c.execute(stmt)
            c.execute('INSERT INTO aq_jobs VALUES(?,?,?,?)',(job,key,mode,json.dumps(request)))
            for event in (['queued'] if state=='queued' else ['queued',state]):
                c.execute('INSERT INTO aq_events(job,state,updated,answer,foreign_text) VALUES(?,?,?,?,?)',
                          (job,event,stamp,self.sensitive,row['phone']))
        return row

    def read(self,error=None):
        old=crm.DB.read_bytes()
        files=set(self.root.rglob('*'))
        out=io.StringIO()
        def snapshot(con, *, receipt_keys=()):
            self.assertEqual(con.execute('PRAGMA query_only').fetchone()[0],1)
            return {'rows':self.rows}
        with patch('sys.argv',['assistant_queue.py','diagnostics']),redirect_stdout(out), \
                patch.object(crm,'snapshot',side_effect=snapshot), \
                patch('mobile_actions._rows',return_value=self.rows,side_effect=error):
            status=aq.main()
        self.assertEqual(old,crm.DB.read_bytes())
        self.assertEqual(files,set(self.root.rglob('*')))
        obj=json.loads(out.getvalue())
        self.assertEqual(status,0 if obj['ok'] else 1)
        self.assertNotIn(self.sensitive,out.getvalue())
        for r in self.rows:
            self.assertNotIn(r['phone'].lstrip('+'),out.getvalue())
        return obj

    def test_empty_never_creates_a_database(self):
        self.assertFalse(crm.DB.exists())
        self.assertEqual(aq.diagnostics(),dict(ok=True,items=[],blocked=[]))
        self.assertFalse(crm.DB.exists())

    def test_wait_boundary_and_reasons(self):
        self.add_event(59)
        changed=self.add_event(60,ad=False)
        changed['dialog'].append(dict(side='in',original=self.sensitive))
        changed['revision']='b'*18
        self.add_event(90)['locked']='人工接手'
        self.add_event(91)['phone']='+97600020004'
        self.add_event(92)['waLinked']=False
        self.add_event(-40)
        obj=self.read()
        self.assertTrue(obj['ok'])
        a,b,c,d,e,f=obj['items']
        self.assertEqual(a['key'],'976-0001B')
        self.assertFalse(a['overdue'])
        self.assertEqual(a['codes'],['unclaimed','review_chat'])
        self.assertEqual(b['ageSeconds'],60)
        self.assertTrue(b['overdue'])
        self.assertEqual(set(b['codes']),{'unclaimed','waiting_60s','dialog_changed','record_changed','missing_first_ad'})
        self.assertIn('protected',c['codes'])
        self.assertIn('binding_changed',d['codes'])
        self.assertIn('number_unverified',e['codes'])
        self.assertIn('time_unknown',f['codes'])
        self.assertIsNone(f['ageSeconds'])
        self.assertFalse(f['overdue'])

    def test_only_reply_and_no_retries(self):
        for mode in ('ask','draft'):
            self.add_event(mode=mode)
        for state in ('answered','needs_info','cancelled','read','delivered','sent','claimed','uncertain'):
            self.add_event(90,state)
        obj=self.read()
        self.assertTrue(obj['ok'])
        self.assertEqual(obj['items'],[])
        self.assertEqual([x['state'] for x in obj['blocked']],['claimed','uncertain'])
        self.assertTrue(all('重发' in x['hints'][0] and not x['overdue'] for x in obj['blocked']))

    def test_failure_never_echoes_payload(self):
        self.add_event()
        obj=self.read(ValueError(self.sensitive))
        self.assertFalse(obj['ok'])
        self.assertIn('unavailable',obj['items'][0]['codes'])
        with closing(crm.connect()) as c,c:
            c.execute('UPDATE aq_jobs SET client=?',(self.sensitive,))
        obj=self.read()
        self.assertFalse(obj['ok'])
        self.assertEqual(obj['items'],[])


class QueueTest(unittest.TestCase):
    def setUp(self):
        test_crm.CRMTest.setUp(self)
        sources = patch.object(archive.history_sources, 'collect', return_value={})
        sources.start()
        self.addCleanup(sources.stop)
        ctx = patch.dict(first_ad.VERIFIED, {'992-1234': '豪沃 HOWO 6×4'}, clear=True)
        ctx.start()
        self.addCleanup(ctx.stop)

    row = test_crm.CRMTest.row
    log = test_crm.CRMTest.log

    def make_client(self, **kwargs):
        crm.save(dict(self.new, **kwargs))
        return self.row()

    def request(self, mode='ask', nonce='test', text='帮我看看', **kw):
        row = self.row()
        return dict(dict(key=row['key'], text=text, mode=mode, nonce=nonce,
                         revision=row['revision'], ver=row['ver']), **kw)

    def test_empty_get_does_not_create_db_and_no_phone_in_jobs(self):
        self.assertEqual(aq.agenda(), {'items': []})
        self.assertFalse(crm.DB.exists())
        row = self.make_client()
        self.assertEqual(aq.agenda(), {'items': []})
        req = self.request()
        del req['ver']
        item = aq.submit(req)['item']
        for k in aq.CONTEXT:
            self.assertEqual(item[k], row[k])
        self.assertNotIn(row['phone'], json.dumps(aq.agenda()))
        self.assertEqual(self.row(), row)
        self.assertEqual(item['state'], 'queued')
        self.assertEqual(aq.pending()['items'], [item])
        self.assertEqual(aq.agenda()['items'], [item])

    def test_bad_requests_and_stale_changes(self):
        self.make_client()
        req = self.request()
        for bad in [None, {'mode':'ask'}, dict(req, key='992-7771'),
                    dict(req, text=' '), dict(req, text='x'*4001), dict(req, mode='send'),
                    dict(req, foreign='draft'), dict(req, nonce=''), dict(req, ver=True),
                    dict(req, revision='abc'), dict(req, revision='0'*18)]:
            with self.assertRaises(ValueError):
                aq.submit(bad)
        crm.save(dict(self.row(), note='新进度'))
        with self.assertRaisesRegex(ValueError, '新记录'):
            aq.submit(req)
        self.assertEqual(aq.agenda()['items'], [])

    def test_held_customers_can_only_ask_or_draft(self):
        self.make_client()
        for block in ('人工','停联','暂停','旧价','重号待核'):
            self.index['992-1234'] = dict(crm.plan.row('992-1234'), block=block)
            with self.assertRaisesRegex(ValueError, '不能代回'):
                aq.submit(self.request('reply'))
        for mode in ('ask','draft'):
            job = aq.submit(self.request(mode, mode))['item']['id']
            self.assertTrue(aq.claim(job)['ok'])
            with self.assertRaises(ValueError):
                aq.finish(job, 'sent', '中文', '模拟外语')
            if mode == 'draft':
                with self.assertRaises(ValueError):
                    aq.finish(job, 'answered', '仅有中文')
            self.assertEqual(aq.finish(job, 'answered', '答复', '模拟外语')['item']['state'], 'answered')
            with self.assertRaises(ValueError):
                aq.claim(job)

    def test_duplicate_submission_and_cancel(self):
        self.make_client()
        req = self.request()
        first = aq.submit(req)['item']
        self.assertTrue(aq.submit(req)['duplicate'])
        second = dict(req,nonce='other')
        self.assertEqual(aq.submit(second)['item'], first)
        self.assertEqual(len(aq.agenda()['items']), 1)
        with self.assertRaises(ValueError):
            aq.submit(dict(second,text='不同内容'))
        cmd = dict(key=first['key'], op='cancel', id=first['id'])
        with self.assertRaises(ValueError):
            aq.submit(dict(cmd, key='992-0832'))
        self.assertEqual(aq.submit(cmd)['item']['state'], 'cancelled')
        self.assertTrue(aq.submit(cmd)['duplicate'])
        self.assertEqual(aq.submit(second)['item']['state'], 'cancelled')
        self.assertNotEqual(aq.submit(dict(req,nonce='new'))['item']['id'], first['id'])
        with self.assertRaises(ValueError):
            aq.claim(first['id'])

    def paused_inbound(self):
        self.make_client(category='reply', owner='Frank', need='投诉待核，问喀布尔总价')
        self.index['992-1234'] = dict(crm.plan.row('992-1234'), block='暂停',
                                     latest='2026-12-25T05:25+13:00',state='i')
        self.log('08','05:25+13:00','待决定',incoming=True,detail='问到喀布尔的价格')
        return self.request('reply', text='仅答这一次，确认他要送到哪里', reviewOnce=True)

    def test_one_review_is_local_to_one_job_and_cannot_resume_contact(self):
        req = self.paused_inbound()
        before = self.row()
        self.assertEqual(before['lastIn'], '2026-12-25T05:25')
        with self.assertRaisesRegex(ValueError, '不能代回'):
            aq.submit(self.request('reply'))
        for bad in [dict(req, reviewOnce=x) for x in ('true', 1, None, False)] + [
            dict(req, mode='ask'),dict(req, mode='draft'),{k:v for k,v in req.items() if k!='ver'}]:
            with self.assertRaises(ValueError):
                aq.submit(bad)
        item=aq.submit(req)['item']
        self.assertTrue(item['reviewOnce'])
        self.assertNotIn('_binding', item)
        self.assertTrue(aq.submit(dict(req,nonce='repeat'))['duplicate'])
        self.assertTrue(aq.claim(item['id'])['ok'])
        with self.assertRaisesRegex(ValueError,'reviewed'):
            aq.check(item['id'])
        with self.assertRaisesRegex(ValueError,'check'):
            aq.finish(item['id'],'sent','不能跳过核对','模拟')
        self.assertTrue(aq.check(item['id'],reviewed=True,preview=dict(foreign='Kabul?',attachment='none'))['ok'])
        self.assertTrue(aq.finish(item['id'],'sent','已核实','Kabul?')['ok'])
        self.assertEqual(self.row(),before)
        with self.assertRaisesRegex(ValueError, '不能代回'):
            aq.submit(self.request('reply',nonce='another',text='再问一次'))

    def test_once_does_not_override_protection_or_ambiguous_identity(self):
        req=self.paused_inbound()
        r=self.row()
        cases=[dict(category=c) for c in ('manual','stop','done')]
        cases += [dict(guard=c) for c in ('人工','停联','重号待核','旧价','求职','待核发信')]
        cases += [dict(kind=k) for k in ('核我方发送','正文未同步','已拒绝','拒绝','手机占位','暂缓购车')]
        cases += [dict(locked='明确暂停'),dict(lastIn=''),dict(lastOut=r['lastIn']),
                  dict(waLinked=False,pendingReceipt=True),dict(waLinked=False,latest='2026-12-25T06:10'),
                  dict(lastSide='unknown'),dict(dialog=[dict(side='out',state='已定时',at=r['lastIn'])]),
                  dict(acts=[dict(at=r['lastIn'],state='待发')])]
        for flags in cases:
            with self.subTest(flags=flags), self.assertRaisesRegex(ValueError,'不能代回'):
                aq._verify(dict(r,**flags),req)
        for guard in ('暂停','表内暂停','待核','等资料'):
            aq._verify(dict(r,guard=guard),req)
    def test_operator_can_supplement_own_last_message_without_resuming(self):
        old=self.paused_inbound()
        self.log('09','05:30+13:00','已发送',sent=True,detail='已答')
        with self.assertRaises(ValueError):
            aq.submit(old)
        with self.assertRaisesRegex(ValueError,'不能代回'):
            aq.submit(self.request('reply'))
        req=self.request('reply',reviewOnce=True,text='补充本款车辆的资料')
        item=aq.submit(req)['item']
        self.assertTrue(item['reviewOnce'])
        self.assertTrue(aq.claim(item['id'])['ok'])
        with self.assertRaises(ValueError):
            aq.check(item['id'])
        self.assertFalse(aq.check(item['id'],reviewed=True,preview=dict(foreign='Kabul?',attachment='none'))['ok'])
        self.assertTrue(aq.check(item['id'],reviewed=True,preview=dict(foreign='Additional information about this vehicle.',attachment='none'))['ok'])
        self.assertEqual(self.row()['guard'],'暂停')

    def test_single_tick_and_unknown_last_direction_accept_only_one_human_message(self):
        row=self.make_client(category='waiting',owner='Derek',model='豪沃 6×4')
        req=self.request('reply',reviewOnce=True,text='运费 1,200 美元。')
        sent='2026-12-24T16:37'
        earlier='2026-12-24T05:21'
        row.update(lastSide='unknown',lastCheck='verify',guard='待核',timeState='待核',
                   latest='2026-12-24T16:44',lastAt=sent,lastOut=sent,lastIn=earlier,
                   lastProtected=False,pendingReceipt=True,receipt='已发送',
                   dialog=[dict(at=earlier,side='in',original='Фото?',zh='照片呢？'),
                           dict(at=sent,side='out',original='Пример.',zh='样图。',state='已发送'),
                           dict(at='2026-12-24T16:44',side='note',kind='收发摘要',state='已发送')])
        with patch.object(crm,'snapshot',return_value={'rows':[row]}):
            with self.assertRaises(ValueError):
                aq._reply_guard(row,False)
            aq._reply_guard(row,True)
            job=aq.submit(req)['item']['id']
            self.assertTrue(aq.claim(job)['ok'])
            data=dict(foreign='Доставка 1 200 долларов.',attachment='none')
            with self.assertRaisesRegex(ValueError,'reviewed'):
                aq.check(job,preview=data)
            self.assertTrue(aq.check(job,reviewed=True,preview=data)['ok'])
            self.assertTrue(aq.finish(job,'sent','仅模拟实发',data['foreign'])['ok'])
            self.assertTrue(aq.submit(dict(req,nonce='again'))['duplicate'])
        partial=dict(row,lastIn='',lastOut='',lastAt='',latest='',pendingReceipt=False,
                     receipt='',dialog=[])
        aq._reply_guard(partial,True)
        for change in (dict(locked='明确暂停'),dict(category='stop'),dict(guard='人工'),
                       dict(guard='停联'),dict(lastProtected=True),dict(waLinked=False),
                       dict(receipt='待核发送'),dict(stage='实发不明'),
                       dict(next='未确认有没有发出去'),dict(receipt='是否已发出待确认'),
                       dict(acts=[dict(at=sent,state='发送中')]),
                       dict(dialog=[dict(at=sent,side='out',state='待发送')])):
            with self.subTest(change=change),self.assertRaises(ValueError):
                aq._reply_guard(dict(row,**change),True)

    def _receipt_case(self):
        self.make_client(category='waiting',owner='Derek',model='豪沃 6×4')
        self.log('07','14:06+13:00','已发送',True,False,'之前的回复')
        p=self.root/'日志'/'20261225'/'20261225T0107Z.json'
        data=json.loads(p.read_text())
        data['events'][0]['dialog']=[dict(key='992-1234',at='2026-12-25T14:06+13:00',
                                           side='out',original='Фото',zh='照片',state='已发送')]
        p.write_text(json.dumps(data))
        req=self.request('reply',reviewOnce=True,text='运费 1,200 美元。')
        return req,aq.submit(req)['item']['id']

    def test_receipt_upgrade_during_queue_and_preview(self):
        req,job=self._receipt_case()
        self.log('08','14:06+13:00','已送达',detail='之前的回复已送达')
        self.assertNotEqual(self.row()['revision'],req['revision'])
        self.assertNotIn('record_changed',aq.diagnostics()['items'][0]['codes'])
        with self.assertRaisesRegex(ValueError,'新记录'):
            aq.submit(dict(req,nonce='stale-client'))
        self.assertTrue(aq.claim(job)['ok'])
        self.log('09','14:06+13:00','已读',detail='之前的回复已读')
        data=dict(foreign='Доставка 1 200 долларов.',attachment='none')
        self.assertTrue(aq.check(job,reviewed=True,preview=data)['ok'])
        self.assertNotIn('_receiptRevisions',json.dumps([aq.agenda(),crm.snapshot()]))
        self.assertTrue(aq.finish(job,'sent','仅模拟实发',data['foreign'])['ok'])
        self.assertTrue(aq.submit(self.request('reply',nonce='retry',reviewOnce=True,text=req['text']))['duplicate'])

    def test_receipt_upgrade_does_not_cover_new_message_or_edit(self):
        req,job=self._receipt_case()
        self.log('08','14:06+13:00','已送达',detail='之前的回复已送达')
        self.log('09','14:07+13:00','已发送',True,False,'新发的报价文件')
        self.assertIn('record_changed',aq.diagnostics()['items'][0]['codes'])
        self.assertFalse(aq.claim(job)['ok'])
        with self.assertRaises(ValueError):
            aq._acquire(job,resolve=True)
        job=aq.submit(self.request('reply',nonce='fresh',reviewOnce=True,text=req['text']))['item']['id']
        self.log('10','14:07+13:00','已读',detail='上一条已读')
        crm.save(dict(self.row(),note='另有变更'))
        self.assertFalse(aq.claim(job)['ok'])

    def test_receipt_upgrade_does_not_hide_same_minute_second_outgoing(self):
        _,job=self._receipt_case()
        self.assertTrue(aq.claim(job)['ok'])
        self.log('08','14:06+13:00','已送达',detail='之前的回复已送达')
        crm.transcript(dict(key='992-1234',at='2026-12-25T14:06',side='out',
                            kind='对照译文',original='Другое',zh='另一条'))
        self.assertFalse(aq.check(job,reviewed=True,preview=dict(
            foreign='Доставка 1 200 долларов.',attachment='none'))['ok'])

    def test_receipt_upgrade_requires_unambiguous_order_and_binding(self):
        _,job=self._receipt_case()
        self.log('08','14:06+13:00','已送达',detail='之前的回复已送达')
        with patch.dict(first_ad.VERIFIED,{'992-1234':'其他车型'}):
            self.assertFalse(aq.claim(job)['ok'])
        self.log('09','14:06+13:00','已发送',True,False,'同分钟另一条回复')
        second=aq.submit(self.request('reply',nonce='next',reviewOnce=True,text='稍后联系'))['item']
        self.assertEqual(second['receipt'],'已送达')
        self.log('10','14:06+13:00','已读',detail='回执更新')
        self.assertIn('record_changed',aq.diagnostics()['items'][0]['codes'])
        self.assertFalse(aq.claim(second['id'])['ok'])

    def test_receipt_upgrade_rejects_repeated_original_in_one_event(self):
        _,job=self._receipt_case()
        path=self.root/'日志'/'20261225'/'20261225T0107Z.json'
        data=json.loads(path.read_text())
        data['events'][0]['dialog']*=2
        path.write_text(json.dumps(data))
        self.log('08','14:06+13:00','已送达',detail='之前的回复已送达')
        self.assertIn('record_changed',aq.diagnostics()['items'][0]['codes'])
        self.assertFalse(aq.claim(job)['ok'])

    def test_delivered_to_read_and_no_receipt_downgrade(self):
        _,old=self._receipt_case()
        aq.submit(dict(op='cancel',key='992-1234',id=old))
        self.log('08','14:06+13:00','已送达',detail='已送达')
        job=aq.submit(self.request('reply',nonce='next',reviewOnce=True,text='收到'))['item']['id']
        self.log('09','14:06+13:00','已读',detail='已读')
        self.assertTrue(aq.claim(job)['ok'])
        aq.finish(job,'needs_info','本机测试结束')
        new=aq.submit(self.request('reply',nonce='next2',reviewOnce=True,text='谢谢'))['item']['id']
        (self.root/'日志'/'20261225'/'20261225T0109Z.json').unlink()
        self.assertFalse(aq.claim(new)['ok'])

    def test_manual_resolution_only_before_initial_claim(self):
        job=aq.submit(self.paused_inbound())['item']['id']
        with patch.object(aq,'_reply_guard',side_effect=ValueError(aq._MISSING_ORDER)):
            self.assertFalse(aq.claim(job)['ok'])
            with self.assertRaises(ValueError):
                aq._acquire(job,resolve=True)
        self.assertTrue(aq._acquire(job,resolve=True)['ok'])
        with self.assertRaises(ValueError):
            aq.check(job)
        self.assertTrue(aq.check(job,reviewed=True,preview=dict(foreign='Kabul?',attachment='none'))['ok'])
        aq.finish(job,'needs_info',aq._MISSING_ORDER)
        with self.assertRaises(ValueError):
            aq._acquire(job,resolve=True)

    def test_manual_resolution_rejects_superseded_or_cancelled_job(self):
        req=self.paused_inbound()
        job=aq.submit(req)['item']['id']
        with patch.object(aq,'_reply_guard',side_effect=ValueError(aq._MISSING_ORDER)):
            self.assertFalse(aq.claim(job)['ok'])
        newer=aq.submit(dict(req,nonce='second'))['item']['id']
        with self.assertRaises(ValueError):
            aq._acquire(job,resolve=True)
        aq.submit(dict(op='cancel',key=req['key'],id=newer))
        for old in (newer,job):
            with self.assertRaises(ValueError):
                aq._acquire(old,resolve=True)

    def test_expired_or_changed_resolution_stays_blocked(self):
        from datetime import timedelta
        job=aq.submit(self.paused_inbound())['item']['id']
        with patch.object(aq,'_reply_guard',side_effect=ValueError(aq._MISSING_ORDER)):
            self.assertFalse(aq.claim(job)['ok'])
        with patch.object(crm,'now',return_value=self.clock+timedelta(seconds=901)):
            with self.assertRaises(ValueError):
                aq._acquire(job,resolve=True)
        self.log('08','05:43+13:00','已送达',sent=True,detail='同事已回复')
        with self.assertRaises(ValueError):
            aq._acquire(job,resolve=True)
        self.assertEqual(aq.agenda()['items'][-1]['state'],'needs_info')

    def test_unknown_ad_can_be_investigated_but_not_sent(self):
        self.make_client()
        with patch.dict(first_ad.VERIFIED,{'992-1234B':'豪沃'},clear=True):
            job=aq.submit(self.request('reply'))['item']['id']
            self.assertTrue(aq.claim(job)['ok'])
            result=aq.check(job,reviewed=True)
            self.assertFalse(result['ok'])
            self.assertEqual(result['item']['state'],'needs_info')
            self.assertIn('首次广告',result['error'])
        retry=aq.submit(self.request('reply',nonce='fixed'))
        self.assertFalse(retry['duplicate'])
        self.assertTrue(aq.claim(retry['item']['id'])['ok'])
        self.assertTrue(aq.check(retry['item']['id'],preview=dict(foreign='Kabul?',attachment='none'))['ok'])

    def test_first_ad_can_be_verified_on_original_job(self):
        r=self.make_client()
        with patch.dict(first_ad.VERIFIED,{},clear=True):
            job=aq.submit(self.request('reply',text='确认他要看 HOWO 的车厢照片吗'))['item']['id']
            self.assertTrue(aq.claim(job)['ok'])
            proof=dict(key=r['key'],source='首次广告卡',at='2025-06-01T05:38',
                       model='HOWO 6×4',quote='2018 HOWO 6×4 dump truck')
            with self.assertRaises(ValueError):aq.check(job,proof=proof)
            self.assertFalse(first_ad.fields(r['key'])['firstAdVerified'])
            checked=aq.check(job,reviewed=True,proof=proof,preview=dict(foreign='Would you like a photo?',attachment='none'))
            self.assertTrue(checked['ok'],checked)
            self.assertEqual(first_ad.fields(r['key'])['firstAdModel'],'HOWO 6×4')
            self.assertTrue(aq.check(job,preview=dict(foreign='Would you like a photo?',attachment='none'))['ok'])
            self.assertNotIn(proof['quote'],json.dumps(aq.agenda(),ensure_ascii=False))
            self.assertFalse(first_ad.fields(r['key']+'B')['firstAdVerified'])

    def test_ad_proof_cannot_cross_customers_or_models(self):
        r=self.make_client()
        with patch.dict(first_ad.VERIFIED,{},clear=True):
            proof=dict(key=r['key'],source='首次广告卡',at='2025-06-01T05:38',
                       model='HOWO 6×4',quote='2018 HOWO 6×4 dump truck')
            for i,other in enumerate([dict(proof,key='992-0832'),dict(proof,model='TANK 400'),
                                      dict(proof,source='后续兴趣'),dict(proof,quote='+97699999999 HOWO 6×4')]):
                job=aq.submit(self.request('reply',nonce='ad'+str(i)))['item']['id']
                self.assertTrue(aq.claim(job)['ok'])
                self.assertFalse(aq.check(job,reviewed=True,proof=other)['ok'])
                self.assertFalse(first_ad.fields(r['key'])['firstAdVerified'])

    def test_changed_number_or_ad_requires_new_review(self):
        r=self.make_client()
        first=aq.submit(self.request('reply'))['item']['id']
        with patch.dict(first_ad.VERIFIED,{'992-1234':'中兴1949'}):
            self.assertEqual(aq.claim(first)['item']['state'],'needs_info')
        second=aq.submit(self.request('reply',nonce='fresh'))['item']['id']
        self.assertTrue(aq.claim(second)['ok'])
        crm.bind_phone(dict(key=r['key'],previous=r['phone'],phone=''))
        self.assertEqual(aq.check(second)['item']['state'],'needs_info')
        self.assertNotIn(r['phone'],json.dumps(aq.agenda()))
        self.assertNotIn('_binding',json.dumps(aq.agenda()))

    def test_scope_is_enforced_at_the_server(self):
        self.make_client()
        crm.save(dict(self.new,key='992-1234B',phone=''))
        for txt in ('群发给所有客户','给其他客人报价','回复992-1234B','发给1234B',
                    '顺便推一下别的车','给他推荐其他车型','改推五菱','给他发坦克400报价'):
            with self.subTest(text=txt),self.assertRaises(ValueError):
                aq.submit(self.request('reply',text=txt))
        self.assertTrue(aq.submit(self.request('reply',text='只报豪沃，不要推荐其他车型'))['ok'])

    def test_quoted_destination_must_match_latest_customer_request(self):
        req = self.paused_inbound()
        for asked, wrong in (('卡布尔','赫拉特'),('Kabul','Herat'),('کابل','هرات'),
                             ('Herat','喀布尔'), ('هرات','KABUL'), ('赫拉特','کابل')):
            row=dict(self.row(),original='询价 '+asked)
            for txt in ('报价到'+wrong, wrong+' 25,000 USD', '送到'+wrong+'两万美元',
                        asked+'客人请报'+wrong+'运费',wrong+' ۲۵٬۰۰۰ دالر'):
                with self.subTest(txt=txt),self.assertRaisesRegex(ValueError,'目的地'):
                    aq._verify(row,dict(req,text=txt))
            for txt in ('请问您要送到'+wrong+'吗？','请确认要'+asked+'还是'+wrong+'的报价？',
                        asked+'报价25,000美元，'+wrong+'另核',asked+'门到门 2 万美元'):
                aq._verify(row,dict(req,text=txt))
        row=dict(self.row(),dialog=[dict(at='2026-12-25T05:25',side='in',zh='请送到赫拉特')])
        with self.assertRaisesRegex(ValueError,'赫拉特'):
            aq._verify(row,dict(req,text='喀布尔报价 2.5 万美元'))
        with self.assertRaisesRegex(ValueError,'喀布尔'):
            aq.submit(dict(req,text='到赫拉特报价 25,000 美元'))
        self.assertTrue(aq.submit(dict(req,text='喀布尔报价每台 25,000 至 27,000 美元'))['ok'])

    def test_concurrent_submits_claim_once_and_prevent_multiple_outbound(self):
        self.make_client()
        req = self.request('reply')
        def submit(i):
            return aq.submit(dict(req, nonce='test-'+str(i)))['item']['id']
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = list(pool.map(submit, range(3)))
        self.assertEqual(len(set(jobs)), 1)
        job = jobs[0]
        def claim(_):
            try:
                return aq.claim(job)['ok']
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(sum(pool.map(claim, range(3))), 1)
        self.assertEqual(aq.pending()['items'], [])
        self.assertEqual(aq.pending()['blocked'][0]['state'], 'claimed')
        self.assertTrue(aq.check(job,preview=dict(foreign='Would you like a photo?',attachment='none'))['ok'])
        with self.assertRaises(ValueError):
            aq.submit(dict(req,nonce='another',text='追加一条'))
        with self.assertRaises(ValueError):
            aq.submit(dict(op='cancel', key=req['key'], id=job))

    def test_automatically_hold_on_revision_or_guard_change(self):
        self.make_client()
        first = aq.submit(self.request('reply'))['item']
        crm.save(dict(self.row(), note='新进度'))
        result = aq.claim(first['id'])
        self.assertFalse(result['ok'])
        self.assertEqual(result['item']['state'], 'needs_info')
        next_job = aq.submit(self.request('reply','second'))['item']
        self.assertTrue(aq.claim(next_job['id'])['ok'])
        self.index['992-1234'] = dict(crm.plan.row('992-1234'),block='暂停')
        checked = aq.check(next_job['id'])
        self.assertFalse(checked['ok'])
        self.assertEqual(checked['item']['state'], 'needs_info')
        with self.assertRaises(ValueError):
            aq.finish(next_job['id'], 'sent', '无效', '无效')

    def test_reply_rechecks_manual_conversation_at_claim_and_before_send(self):
        self.make_client()
        def incoming(minute, original, zh):
            crm.transcript(dict(key='992-1234', at='2026-12-25T15:'+minute,
                                side='in', kind='对照译文', original=original, zh=zh))
        first = aq.submit(self.request('reply', text='给他报价到赫拉特 29000 美元'))['item']
        incoming('10', 'Kabul', '改为喀布尔')
        with self.assertRaisesRegex(ValueError, '喀布尔'):
            aq.submit(self.request('reply', nonce='wrong', text=first['text']))
        held = aq.claim(first['id'])
        self.assertFalse(held['ok'])
        self.assertIn('喀布尔', held['error'])
        second = aq.submit(self.request('reply', nonce='current', text='确认交车地'))['item']
        self.assertTrue(aq.claim(second['id'])['ok'])
        incoming('15', 'Wait', '先等等')
        result = aq.check(second['id'])
        self.assertFalse(result['ok'])
        self.assertEqual(result['item']['state'], 'needs_info')
        self.assertNotIn('_dialog', json.dumps(aq.agenda()))
        with self.assertRaises(ValueError):
            aq.finish(second['id'], 'sent', '测试', 'test')

    def test_uncertainty_freezes_follow_up_and_receipts_only_increase(self):
        self.make_client()
        req = self.request('reply')
        job = aq.submit(req)['item']['id']
        with self.assertRaises(ValueError):
            aq.finish(job, 'sent', '未认领', '无效')
        aq.claim(job)
        with self.assertRaises(ValueError):
            aq.finish(job, 'sent', '缺外语')
        aq.finish(job, 'uncertain', '回执待核')
        self.assertEqual(aq.pending()['blocked'][0]['state'], 'uncertain')
        with self.assertRaises(ValueError):
            aq.claim(job)
        with self.assertRaises(ValueError):
            aq.submit(dict(req, nonce='new', text='新指令'))
        aq.finish(job, 'sent', '已核实', '模拟外语')
        aq.finish(job, 'delivered')
        for state, foreign in [('sent',''), ('delivered',''), ('read','错误更新')]:
            with self.assertRaises(ValueError):
                aq.finish(job, state, foreign=foreign)
        item = aq.finish(job, 'read')['item']
        self.assertEqual((item['answer'], item['foreign']), ('已核实', '模拟外语'))
        crm.save(dict(self.row(), note='更新'))
        self.assertTrue(aq.submit(self.request('reply',nonce='latest'))['duplicate'])
        with closing(sqlite3.connect(crm.DB)) as conn:
            history = [row[0] for row in conn.execute('SELECT state FROM aq_events ORDER BY seq')]
        self.assertEqual(history, ['queued','claimed','uncertain','sent','delivered','read'])

    def test_vague_instruction_cannot_reuse_or_invent_prior_price(self):
        self.make_client()
        job=aq.submit(self.request('reply',text='按原价直接发给他，已经确认过'))['item']['id']
        aq.claim(job)
        with self.assertRaisesRegex(ValueError, 'preview'):
            aq.check(job,reviewed=True)
        with self.assertRaisesRegex(ValueError, 'preview'):
            aq.check(job,reviewed=True,preview={'foreign':'OK','attachment':'none','confirmed':True})
        result=aq.check(job,reviewed=True,preview={'foreign':'See attached','attachment':'none'})
        self.assertFalse(result['ok'])
        self.assertEqual(result['item']['state'],'needs_info')
        self.assertIn('不能代拟金额',result['error'])
        with self.assertRaises(ValueError):
            aq.finish(job,'sent','已发','See attached')
        with self.assertRaises(ValueError):
            aq._acquire(job,resolve=True)

    def test_price_or_unchecked_attachment_after_ordinary_preview(self):
        self.make_client()
        for i,(text,attachment) in enumerate([('42.68 сая ₮','none'),('USD 499','none'),
                ('۲۵٬۰۰۰ دالر','none'),('Цена 15 080 долларов','none'),
                ('Нарх 29000','none'),('See attached','quote'),('See attached','unknown')]):
            with self.subTest(text=text,attachment=attachment):
                job=aq.submit(self.request('reply',nonce='p'+str(i),text='请给他回一句'))['item']['id']
                aq.claim(job)
                self.assertTrue(aq.check(job,preview={'foreign':'How many seats?','attachment':'none'})['ok'])
                res=aq.check(job,preview={'foreign':text,'attachment':attachment})
                self.assertFalse(res['ok'])
                self.assertIn(res['item']['state'],('claimed','needs_info'))
                with self.assertRaises(ValueError):
                    aq.finish(job,'delivered','伪造',text)
                if res['item']['state']=='claimed':aq.finish(job,'needs_info','原文无对应金额')

    def test_media_needs_plate_check_and_cannot_reuse_text_clearance(self):
        self.make_client()
        job=aq.submit(self.request('reply',text='把照片发给他'))['item']['id']
        aq.claim(job)
        media=dict(foreign='Here are the photos.',attachment='unpriced')
        self.assertTrue(aq.check(job,preview=dict(foreign='Hello',attachment='none'))['ok'])
        for incomplete in (media,dict(media,plateCheck=True),dict(media,plateCheck='partial'),
                           dict(media,plateCheck='masked',attachment='none')):
            check=aq.check(job,preview=incomplete)
            self.assertFalse(check['ok'])
            self.assertEqual(check['item']['state'],'claimed')
            with self.assertRaisesRegex(ValueError,'尚未通过'):
                aq.finish(job,'sent','模拟','Here are the photos.')
        for status in ('masked','absent'):
            self.assertTrue(aq.check(job,preview=dict(media,plateCheck=status))['ok'])
        blocked=aq.check(job,preview=dict(media,plateCheck='masked',foreign='USD 499'))
        self.assertFalse(blocked['ok'])
        self.assertIn('数字',blocked['error'])

    def test_all_three_staff_literal_quote_translation_without_second_approval(self):
        self.make_client(owner='Frank')
        for index,(name,language,source,target) in enumerate((
            ('Frank','蒙古语','车价 42,680,000 蒙图。','Машины үнэ 42.68 сая төгрөг.'),
            ('Henry','塔吉克语','运费 1,200 美元，不含清关。','Нархи расондан 1 200 доллар аст, гумрук дохил нест.'),
            ('Derek','达里语','到喀布尔的价格 25,000 美元。','قیمت تا کابل ۲۵٬۰۰۰ دالر است.'),
        )):
            with self.subTest(name=name):
                crm.save(dict(self.row(),owner=name,language=language))
                req=self.request('reply','send'+str(index),text=source)
                job=aq.submit(req)['item']
                self.assertEqual(job['owner'],name)
                self.assertTrue(aq.claim(job['id'])['ok'])
                result=aq.check(job['id'],preview=dict(foreign=target,attachment='none'))
                self.assertTrue(result['ok'],result)
                self.assertEqual(result['item']['state'],'claimed')
                self.assertTrue(aq.finish(job['id'],'sent','仅模拟已发',target)['ok'])
                self.assertTrue(aq.finish(job['id'],'delivered')['ok'])
                self.assertEqual(aq.finish(job['id'],'read')['item']['foreign'],target)
                self.assertTrue(aq.submit(dict(req,nonce='retry'+str(index)))['duplicate'])

    def test_local_price_formats_and_negation(self):
        pairs=(
            ('两万美元。','20 000 USD.'),
            ('功率 220 千瓦。','Мощность 220 кВт.'),
            ('运费 2.5 万美元。','Стоимость доставки 25 000 долларов США.'),
            ('价格 15,080.50 美元。','Нарх 15 080,50 доллар.'),
            ('运费为 1200 美元，不含清关。','Доставка 1 200 USD, таможня не включена.'),
            ('含运费，不含清关。','Delivery included, customs excluded.'),
            ('不含清关费。','Гаалийн хураамж ороогүй.'),
            ('报价为 5000 人民币。','Үнэ 5 000 юань.'),
            ('折扣是 5% 吗？','Скидка 5%?'),
            ('价格 23000 索莫尼。','Нарх 23 000 сомонӣ.'),
            ('价格 500 阿富汗尼。','قیمت ۵۰۰ افغانی است.'),
            ('价格 1000 美元。','بیه ۱۰۰۰ ډالر ده.'),
        )
        for source,target in pairs:
            with self.subTest(target=target):
                self.assertFalse(aq._translation_issue(source,target))
        for source,target in (
            ('运费 500 美元','Доставка 500 юаней'),
            ('价格 42.68 百万蒙图','Үнэ 42.68 төгрөг'),
            ('运费 500 美元','Доставка 500'),
            ('价格 12,000 美元','Цена 12.000 долларов'),
            ('车价 5000 美元，运费 500 美元','Price USD 500, delivery USD 5,000'),
            ('不含清关费','Таможня включена'),
            ('含运费，不含清关。','Delivery excluded, customs included.'),
            ('有货。','Нет в наличии.'),
            ('运费 500 美元。','Shipping is $500. Shall we book it?'),
            ('您接受 500 美元吗？','You accept USD 500.'),
            ('下调 5%。','Reduced by 5.'),
        ):
            with self.subTest(target=target):
                self.assertTrue(aq._translation_issue(source,target))

    def test_clock_and_quantity_comparison(self):
        original='内部测试，明天下午三点方便吗？'
        target='Internal test. Would tomorrow at 3 pm work for you?'
        for source,translated in (
            (original,target),
            (original,'Вам удобно завтра в 15:00?'),
            ('明天上午九点半见。','Tomorrow at 9:30 a.m.'),
            ('下午三点一刻。','3:15 PM.'),
            ('晚上七点四十五分。','19:45'),
            ('早上七点零五分。','07:05'),
            ('中午十二点。','12 p.m.'),
            ('中午十一点半。','11:30 AM.'),
            ('中午一点整。','13:00'),
            ('凌晨十二点半。','12:30 AM.'),
            ('下午２：３０。','۱۴:۳۰'),
            ('下午三点见，运费两千美元。','See you at 3 PM, shipping USD 2,000.'),
            ('两辆五菱 440，十四座。','2 Wuling 440 vehicles, 14 seats.'),
            ('下午三点两辆五菱 440。','At 3 pm, 2 Wuling 440 vehicles.'),
            ('五菱 440，14 座。','Wuling 440, 14 seats.'),
            ('功率220千瓦，续航440公里。','Power 220 kW, range 440 km.'),
            ('两小时，三十分钟。','2 hours and 30 minutes.'),
            ('便宜一点可以吗？','Could it cost a little less?'),
        ):
            with self.subTest(target=translated):
                self.assertEqual(aq._translation_issue(source,translated),'')
        for translated in ('Tomorrow at 3 am?', 'Tomorrow at 3:01 pm?', 'Tomorrow at 15?',
                           'Tomorrow at 4 pm?', 'Tomorrow?', 'Today at 3 pm?', 'Tomorrow at 3 pm.'):
            with self.subTest(target=translated):
                self.assertTrue(aq._translation_issue(original,translated))
        for source,translated in (
            ('下午三点运费两千美元。','At 15:00 shipping USD 2,001.'),
            ('下午三点运费两千美元。','At 15:00 shipping CNY 2,000.'),
            ('下午三点运费两千美元。','At 15:00 shipping USD 2.'),
            ('上午九点半。','9:30 pm'),
            ('下午三点两辆五菱 440。','At 3 pm, 2 Wuling 450 vehicles.'),
            ('两辆五菱440。','3 Wuling 440 vehicles.'),
            ('两小时。','2 minutes.'),
            ('续航440公里。','Range 440 miles.'),
            ('电池55千瓦时。','Battery 55 kW.'),
            ('明天三点。','Tomorrow at 3:00 pm.'),
        ):
            with self.subTest(target=translated):
                self.assertTrue(aq._translation_issue(source,translated))
        self.assertTrue(aq._instruction_issue('你给他报价，美元，明天下午三点。','none'))
        self.assertTrue(aq._instruction_issue('你给他报价，美元，两台车。','none'))
        self.make_client(language='英语')
        job=aq.submit(self.request('reply',text=original))['item']['id']
        self.assertTrue(aq.claim(job)['ok'])
        self.assertTrue(aq.check(job,preview=dict(foreign=target,attachment='none'))['ok'])
        self.assertFalse(aq.check(job,preview=dict(foreign=target.replace('pm','am'),attachment='none'))['ok'])

    def test_actual_language_and_explicit_quote(self):
        row=dict(language='俄语',dialog=[dict(side='in',original='Сколько стоит?')])
        self.assertTrue(aq._language_issue(row,'The price is 20,000 USD.'))
        self.assertFalse(aq._language_issue(row,'Цена 20 000 USD.'))
        self.assertFalse(aq._language_issue(row,'20 000 USD.'))
        row['dialog'].append(dict(side='in',original='Please reply in English.'))
        self.assertFalse(aq._language_issue(row,'The price is 20,000 USD.'))
        self.assertFalse(aq._instruction_issue('你给他报价 29000 美元。','none'))
        self.assertTrue(aq._instruction_issue('你给他报价。','none'))

    def test_priced_attachment_needs_explicit_source_and_plate_check(self):
        self.make_client()
        text='请查看这份报价单。'
        job=aq.submit(self.request('reply',text=text))['item']['id']
        aq.claim(job)
        media=dict(foreign='Посмотрите это ценовое предложение.',attachment='quote')
        for status in (None,'partial',True):
            data=dict(media,plateCheck=status)
            res=aq.check(job,preview=data)
            self.assertFalse(res['ok'])
            self.assertIn('车牌',res['error'])
        for status in ('masked','absent'):
            self.assertTrue(aq.check(job,preview=dict(media,plateCheck=status))['ok'])
        self.assertTrue(aq.finish(job,'sent','模拟回执',media['foreign'])['ok'])

    def test_approved_translation_bound_to_same_customer_and_last_preview(self):
        self.make_client()
        job=aq.submit(self.request('reply',text='运费 800 美元。'))['item']['id']
        aq.claim(job)
        p=dict(foreign='Доставка 800 долларов.',attachment='none')
        self.assertTrue(aq.check(job,preview=p)['ok'])
        with self.assertRaisesRegex(ValueError,'不符'):
            aq.finish(job,'sent','模拟','Доставка 900 долларов.')
        with self.assertRaises(ValueError):
            aq.check(job,preview=dict(p,confirmed=True))
        with self.assertRaisesRegex(ValueError,'尚未通过'):
            aq.finish(job,'sent','模拟',p['foreign'])
        self.assertTrue(aq.check(job,preview=p)['ok'])
        wrong=aq.check(job,preview=dict(p,foreign='Доставка 800 юаней.'))
        self.assertFalse(wrong['ok'])
        self.assertIn('币种',wrong['error'])
        with self.assertRaisesRegex(ValueError,'尚未通过'):
            aq.finish(job,'sent','模拟',p['foreign'])
        self.assertTrue(aq.check(job,preview=p)['ok'])
        self.assertTrue(aq.finish(job,'delivered','模拟',p['foreign'])['ok'])

    def test_no_quote_on_first_contact_or_without_operator_supplied_terms(self):
        self.assertTrue(aq._preview_offer('','USD 29000','none'))
        for vague in ('按原价直接发给他','给他报个价','你看着给个优惠','运费你决定','帮我算运费'):
            self.assertTrue(aq._instruction_issue(vague,'none'),vague)
        self.make_client()
        job=aq.submit(self.request('reply',text='请问有几台车？'))['item']['id']
        aq.claim(job)
        res=aq.check(job,preview=dict(foreign='How many vehicles?',attachment='quote',plateCheck='masked'))
        self.assertFalse(res['ok'])
        self.assertEqual(res['item']['state'],'needs_info')

    def test_short_factual_messages_can_continue(self):
        for text in ('Манайх машиныг Замын-Үүд хүртэл хүргэж өгнө. Гаалийн бүрдүүлэлт, татвар, цаашдын тээврээ та өөрөө хариуцна.',
                     'Энэ машин 68,000 км явсан.', '这里是六座的后排实拍。','2020 年首登，表显 61000 公里。'):
            self.assertFalse(aq._preview_offer('请发他这车的资料',text,'unpriced'),text)
        self.make_client()
        job=aq.submit(self.request('reply',text='问他日常里程'))['item']['id']
        aq.claim(job)
        data=json.dumps(dict(foreign='Та өдөрт хэдэн км явдаг вэ?',attachment='none'))
        with patch('sys.argv',['assistant_queue.py','check',job,'--preview']),patch('sys.stdin',io.StringIO(data)),redirect_stdout(io.StringIO()):
            self.assertEqual(aq.main(),0)

    def test_cli_stdin_and_output(self):
        self.make_client()
        job = aq.submit(self.request('draft'))['item']['id']
        def cmd(*args, data=''):
            output = io.StringIO()
            with patch('sys.argv', ['assistant_queue.py', *args]), patch('sys.stdin', io.StringIO(data)), redirect_stdout(output):
                result = aq.main()
            return result, json.loads(output.getvalue())
        self.assertEqual(cmd('pending')[1]['items'][0]['id'], job)
        self.assertEqual(cmd('claim',job)[0], 0)
        self.assertEqual(cmd('claim',job)[0], 1)
        self.assertEqual(cmd('check',job)[0], 0)
        payload = json.dumps({'answer':'中文','foreign':'模拟外语'})
        result, response = cmd('finish',job,'answered','--json',data=payload)
        self.assertEqual((result, response['item']['answer']), (0, '中文'))


if __name__ == '__main__':
    unittest.main()
