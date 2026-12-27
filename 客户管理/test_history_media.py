"""只处理临时 SQLite 档案和合成附件。模拟 HTTP Handler，不启动服务或修改客户资料。"""
from contextlib import closing
import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
import uuid

import archive
import assistant_queue as aq
import crm
import history_media as hm
import mobile_actions
import inbound_assets
from test_ycloud_crm import NOW, OWN, SECRET, fixture, signed, crm_in, wa
from test_ycloud_media import inbound, JPEG, SIGNED

KEY,OTHER='976-0001B','976-0001'
PHONE='+97600010001'
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
MP4=b'\0\0\0\x18ftypmp42'+b'\0'*(hm.UNIT+5)
def msg(minute,side,orig,zh,kind='对照译文'):
    return dict(at='2026-12-27T16:'+minute, side=side,original=orig,zh=zh,
                state='已送达' if side=='out' else '',source='合成资料',kind=kind)
LINES=[msg('01','in','Hi','您好'), msg('02','out','Here','请看'),
       msg('03','in','[照片]','客户照片'),msg('04','in','Film','视频配文','平台来信视频配文原文待译'),
       msg('05','out','','【图片组 · 1 张照片】','附件译文')]


class SyntheticCase(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for ctx in [patch.multiple(crm,DB=self.root/'tmp.sqlite3',DATA=self.root),
                    patch.object(archive.history_sources,'collect',return_value={}),
                    patch.object(aq.first_ad,'reviewed_ads',return_value={})]:
            ctx.start()
            self.addCleanup(ctx.stop)
        with closing(crm.connect()) as con,con:
            for stmt in aq.SCHEMA:
                con.execute(stmt)
            crm.put_phone(con,KEY,PHONE)
            crm.put_phone(con,OTHER,'+97600020001')
        self.row=dict(key=KEY,waLinked=True,phone=PHONE,dialog=copy.deepcopy(LINES),revision='abc',acts=[])
        for key in (KEY,OTHER):
            archive.sync(self.root,dict(key=key),copy.deepcopy(LINES))
        self.path=self.root/'photo.png'
        self.path.write_bytes(PNG)
        self.clip=self.root/'clip.mp4'
        self.clip.write_bytes(MP4)

    def body(self,i=2):
        m=LINES[i]
        path=self.clip if i==3 else self.path
        return dict(key=KEY,phone=PHONE,at=m['at'],side=m['side'],original=m['original'],zh=m['zh'],
                    files=[dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())])

    def get(self,query,**headers):
        handler=object.__new__(crm.Handler)
        handler.path='/history-media?'+query
        handler.headers={'Host':crm.ADDR,**headers}
        handler.wfile=io.BytesIO()
        handler.send_response=lambda s:setattr(handler,'code',s)
        handler.end_headers=lambda:None
        out={}
        handler.send_header=lambda k,v:out.update({k:v})
        handler.do_GET()
        return handler.code,out,handler.wfile.getvalue()

    def test_history(self):
        hm.annotate([self.row])
        self.assertEqual([m.get('mediaMissing') for m in self.row['dialog']],[None,None,'image','video','image'])
        self.assertFalse(hm._path().exists())
        for i,data in [(2,PNG),(3,MP4),(4,PNG)]:
            entry=hm.ingest(self.body(i),verified=True,final=i==4)['media'][0]
            self.assertEqual(set(entry),{'id','mime','size','kind'})
            hm.annotate([self.row])
            self.assertEqual(self.row['dialog'][i]['media'],[entry])
            self.assertNotIn('mediaMissing',self.row['dialog'][i])
            q={'key':KEY,'id':entry['id'],'part':0}
            loaded=b''
            for n in range((len(data)+hm.UNIT-1)//hm.UNIT):
                q['part']=n
                status,headers,raw=self.get(urlencode(q))
                self.assertEqual(status,200)
                self.assertEqual(len(raw),min(hm.UNIT,len(data)-len(loaded)))
                self.assertEqual(headers['X-Zcz-Digest'],hashlib.sha256(raw).hexdigest())
                self.assertEqual(headers['Content-Type'],'application/octet-stream')
                self.assertEqual(headers['Cache-Control'],'no-store')
                with patch('sys.stdin',io.StringIO(json.dumps(q))):
                    payload=hm.main(['part'])
                self.assertEqual({k:v for k,v in payload.items() if k!='data'},dict(entry,key=KEY,part=n,total=1+(len(data)-1)//hm.UNIT))
                self.assertEqual(base64.b64decode(payload['data'],validate=True),raw)
                loaded+=raw
            self.assertEqual(loaded,data)
            for bad in [dict(q,key=OTHER),dict(q,key='../../'),dict(q,id='F'*64),dict(q,part=-1),dict(q,part=2),
                        dict(q,part=True),dict(q,part=0.1),dict(q,unknown='x')]:
                self.assertEqual(self.get(urlencode(bad))[0],404)
            self.assertEqual(self.get(urlencode(q)+'&key='+KEY)[0],404)
            self.assertEqual(self.get(urlencode(q),Origin='https://example.invalid')[0],403)
            self.assertEqual(self.get(urlencode(q),**{'Sec-Fetch-Site':'cross-site'})[0],403)
        self.assertEqual(hm.ingest(self.body(),verified=True)['media'],self.row['dialog'][2]['media'])
        with closing(sqlite3.connect(hm._path())) as c,c:
            c.execute('UPDATE chunk SET raw=?',(b'X'*len(PNG),))
        self.assertEqual(self.get(urlencode(q))[0],404)

    def test_binding(self):
        body=self.body()
        with self.assertRaises(ValueError):
            hm.ingest(body)
        with self.assertRaises(ValueError):
            hm.ingest(self.body(4),verified=True)
        for b in [dict(body,key=OTHER),dict(body,phone='+97600020001'),dict(body,at=LINES[0]['at']),
                  dict(body,side='out'),dict(body,original='[图片]'),dict(body,files=[]),
                  dict(body,files=self.body(3)['files']),dict(body,files=[dict(body['files'][0],sha256='a'*64)])]:
            with self.assertRaises(ValueError):
                hm.ingest(b,verified=True,final=True)
        id=hm.ingest(body,verified=True)['media'][0]['id']
        for change in [dict(waLinked=False),dict(phone='+97600030001'),
                       dict(dialog=LINES+[dict(LINES[2])]),dict(dialog=[dict(LINES[2],kind='沟通摘要')])]:
            row=copy.deepcopy(dict(self.row,**change))
            hm.annotate([row])
            self.assertFalse(any(m.get('media') for m in row['dialog']))
        with closing(crm.connect()) as c,c:
            crm.put_phone(c,KEY,'+97600030001')
        with self.assertRaises(ValueError):
            hm.read_part(dict(key=KEY,id=id,part=0))

    def test_receipt_not_upload(self):
        job='aq_'+'2'*20
        upload=str(uuid.uuid4())
        payload=dict(key=KEY,id=job,mode='reply',mediaIds=[upload],_binding=aq._binding(self.row,job),
                     _attachments=[dict(id=upload,sha256='e'*64,mime='image/jpeg',size=102)])
        with closing(crm.connect()) as c,c:
            c.execute('INSERT INTO aq_jobs VALUES(?,?,?,?)',(job,KEY,'reply',json.dumps(payload)))
        for state,at in [('claimed','16:01'),('uncertain','16:01'),('sent','16:02'),('read','16:04')]:
            with closing(crm.connect()) as c,c:
                c.execute('INSERT INTO aq_events(job,state,updated,answer,foreign_text) VALUES(?,?,?,?,?)',
                          (job,state,'2026-12-27T'+at+':45+13:00','','Here'))
            hm.annotate([self.row])
            self.assertNotIn('media',self.row['dialog'][1])
            self.assertEqual('mediaMissing' in self.row['dialog'][1],state in {'sent','read'})
        self.assertFalse(hm._path().exists())
        with self.assertRaises(ValueError):
            hm.ingest(self.body(1),verified=True,final=True)
        with self.assertRaises(ValueError):
            hm.ingest(dict(self.body(1),job='aq_'+'1'*20),verified=True,final=True)
        expected=hm.ingest(dict(self.body(1),job=job),verified=True,final=True)['media']
        hm.annotate([self.row])
        self.assertEqual(self.row['dialog'][1]['media'],expected)
        self.assertNotEqual(expected[0]['id'],'e'*64)

    def test_rows(self):
        hm.ingest(self.body(),verified=True)
        db=self.root/'客户档案'/(KEY+'.sqlite3')
        before=db.read_bytes()
        with patch.object(archive,'sources',return_value={KEY:copy.deepcopy(LINES)}),patch('sales.annotate_all',side_effect=lambda rows:rows),patch('last_turn.annotate',side_effect=lambda rows:rows):
            r=mobile_actions._rows({'rows':[copy.deepcopy(self.row)]})[0]
            self.assertEqual(r['dialog'][2]['media'][0]['kind'],'image')
            with patch.object(crm,'snapshot',return_value={'rows':[copy.deepcopy(self.row)]}),patch.object(archive,'enrich',side_effect=lambda m,db:m):
                row=crm.full_snapshot()['rows'][0]
                self.assertEqual(row['dialog'][2]['media'],r['dialog'][2]['media'])
                self.assertEqual(row['phone'],'')
        self.assertEqual(before,db.read_bytes())

    def _post(self,mid,sec,**payload):
        event=fixture(peer=PHONE,mid=mid,at=NOW+sec,**payload)
        return crm_in.receive(*signed(event),root=self.root,secret=SECRET,own=OWN,
                              waba_id='101',phone_number_id='202',now=NOW)

    def _fetch(self,*items):
        with patch('inbound_assets.time.time',return_value=NOW),patch(
                'inbound_assets.ycloud_media.download',side_effect=items):
            for _ in items:
                self.assertTrue(inbound_assets.process_one(self.root))

    def _render(self,custom=None):
        row=copy.deepcopy(self.row)
        row['acts']=wa.journal([row],self.root)[KEY]
        row['dialog']=archive.merge(custom or [],wa.grouped([row],self.root)[KEY])
        hm.annotate([row])
        self.assertNotIn(SIGNED,str(row))
        return row

    def test_signed_platform_repeated_photos_and_clip(self):
        # 到达顺序与原始时间相反，先下载第二张。无配文视频和图片各自计数。
        self._post('second',2,**inbound(caption=''))
        self._post('video',3,**inbound(MP4,'video/mp4',caption=''))
        self._post('first',1,**inbound(PNG,'image/png',caption=''))
        self._fetch(JPEG)
        messages=self._render()['dialog']
        self.assertEqual([m.get('mediaMissing') for m in messages],['image',None,'video'])
        self.assertEqual(messages[1]['media'][0]['id'],hashlib.sha256(JPEG).hexdigest())
        self._fetch(MP4,PNG)
        self.assertEqual(self._post('second',2,**inbound(caption=''))['duplicates'],1)
        row=self._render()
        self.assertEqual(len(row['dialog']),3)
        for m,data in zip(row['dialog'],[PNG,JPEG,MP4]):
            self.assertNotIn('mediaMissing',m)
            asset=m['media'][0]
            self.assertEqual(asset['id'],hashlib.sha256(data).hexdigest())
            q=dict(key=KEY,id=asset['id'],part=0)
            self.assertEqual(self.get(urlencode(dict(q,key=OTHER)))[0],404)
            parts=[hm.read_part(dict(q,part=n))[1] for n in range((len(data)+hm.UNIT-1)//hm.UNIT)]
            self.assertEqual(b''.join(parts),data)
            self.assertEqual(self.get(urlencode(dict(q,part=len(parts))))[0],404)
        self.assertFalse(hm._path().exists())
        for wrong in [dict(phone='+97600020001'),dict(waLinked=False),dict(firstInquiryStatus='excluded')]:
            invalid=copy.deepcopy(dict(row,**wrong))
            hm.annotate([invalid])
            self.assertFalse(any('media' in m for m in invalid['dialog']))
        with closing(wa._database(self.root,create=True)) as c,c:
            c.execute('UPDATE inbound_assets SET raw=? WHERE sha256=?',(b'X'*len(MP4),q['id']))
        self.assertEqual(self.get(urlencode(q))[0],404)

    def test_matching_captions_and_source(self):
        self._post('text',0,text={'body':'same'})
        self._post('image',1,**inbound(caption='same'))
        self._post('clip',2,**inbound(MP4,'video/mp4',caption='same'))
        self._fetch(JPEG,MP4)
        row=self._render()
        self.assertEqual([m.get('media',[{}])[0].get('kind') for m in row['dialog']],[None,'image','video'])
        row['dialog'][1],row['dialog'][2]=row['dialog'][2],row['dialog'][1]
        hm.annotate([row])
        self.assertFalse(any('media' in m for m in row['dialog']))
        self._post('translated',3,**inbound(caption='Caption'))
        self._fetch(JPEG)
        translated=dict(self._render()['dialog'][-1],source='复核',kind='对照译文',zh='配文')
        row=self._render([translated])
        self.assertEqual(row['dialog'][0]['media'][0]['kind'],'image')
        row['acts']=[]
        hm.annotate([row])
        self.assertNotIn('media',row['dialog'][0])

    def test_mobile_read_before_first_local_archive(self):
        self._post('first',0,**inbound(caption=''))
        self._fetch(JPEG)
        path=self.root/'客户档案'/(KEY+'.sqlite3')
        path.rename(self.root/'holding.sqlite3')
        q=dict(key=KEY,id=hashlib.sha256(JPEG).hexdigest(),part=0)
        with patch.object(crm,'snapshot',return_value={'rows':[self.row]}):
            self.assertEqual(self.get(urlencode(q))[0],404)
            self.row['salesVisible']=True
            self.assertEqual(hm.read_part(q)[1],JPEG)
            self.row['firstInquiryStatus']='excluded'
            self.assertEqual(self.get(urlencode(q))[0],404)
        self.assertFalse(path.exists())

    def test_legacy_photo_hint_requires_media_context(self):
        self.assertEqual(hm._hint({'original':'照片','zh':'客户发来照片，图片内容待核。'}),'image')
        self.assertFalse(hm._hint({'original':'photo','zh':'照片'}))


if __name__=='__main__':
    unittest.main()
