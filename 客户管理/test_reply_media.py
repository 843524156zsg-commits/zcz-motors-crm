"""临时目录中的合成附件及回执。直接调用本机处理函数，不监听端口或调用外部服务。"""
import base64
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import runpy
import struct
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
import uuid
import zlib

import assistant_queue as aq
import crm
import mobile_actions
import reply_media as media
import test_assistant_queue
import test_handoff


PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
# 文件头与跨分块边界的合成载荷，只测试传输和校验，不要求视频解码器。
MP4 = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + b'\x00\x04\x00\x08mdat' + b'\0'*media.UNIT


def uid():
    return str(uuid.uuid4())


def tiny_png(level):
    """六张内容不同的 1×1 灰度测试图，避免用重复内容冒充多图。"""
    def chunk(tag,raw):
        return struct.pack('>I',len(raw))+tag+raw+struct.pack('>I',zlib.crc32(tag+raw))
    ihdr=struct.pack('>IIBBBBB',1,1,8,0,0,0,0)
    return PNG[:8]+chunk(b'IHDR',ihdr)+chunk(b'IDAT',zlib.compress(bytes([0,level])))+chunk(b'IEND',b'')


def preview(foreign='',kind='unpriced',plate='absent'):
    return dict(foreign=foreign,attachment=kind,plateCheck=plate)


class ReplyMediaTest(unittest.TestCase):
    row = test_assistant_queue.QueueTest.row
    request = test_assistant_queue.QueueTest.request

    def setUp(self):
        test_assistant_queue.QueueTest.setUp(self)
        self.key=self.new['key']
        test_handoff.seed_dialog(self.root,self.key)
        crm.save(self.new)
        self.assertEqual(crm.DB.parent,self.root)

    def parts(self, data=PNG, mime='image/png', **kw):
        count=(len(data)+media.UNIT-1)//media.UNIT
        base=dict(key=self.key,uploadId=uid(),mime=mime,kind=mime.split('/')[0],
                  size=len(data),total=count)
        base.update(kw)
        return [(dict(base,part=i),data[i*media.UNIT:(i+1)*media.UNIT]) for i in range(count)]

    def stage(self, data=PNG, mime='image/png', channel='desk', **kw):
        parts=self.parts(data,mime,**kw)
        for q,chunk in parts:
            self.assertTrue(media.put(q,chunk,channel)['ok'])
        return parts[0][0]['uploadId']

    def submit(self, ids, text='', **kw):
        return aq.submit(self.request('reply',uid(),text,mediaIds=ids,**kw))['item']['id']

    def post(self, query, chunk, **headers):
        handler=object.__new__(crm.Handler)
        handler.path='/media?'+urlencode(query)
        handler.headers={'Host':crm.ADDR,'Origin':crm.BASE,'X-Zcz-Action':'owner-v1',
                         'Content-Type':'application/octet-stream','Content-Length':str(len(chunk)),**headers}
        handler.rfile=io.BytesIO(chunk)
        handler.reply=lambda body,status=200:(status,body)
        return handler.do_POST()

    def test_desk_media_route_checks_origin_size_and_client(self):
        q,chunk=self.parts()[0]
        for headers in ({'Origin':'https://invalid.example'},{'Host':'invalid.example'},
                        {'X-Zcz-Action':''},{'Content-Type':'text/plain'}):
            with self.subTest(headers=headers):
                self.assertEqual(self.post(q,chunk,**headers)[0],403)
        self.assertEqual(self.post(q,chunk,**{'Content-Length':str(len(chunk)+1)})[0],409)
        self.assertEqual(self.post(dict(q,key='992-1234B'),chunk)[0],409)
        self.assertEqual(self.post(q,chunk)[0],200)
        self.assertEqual(self.post(q,chunk)[1]['mediaId'],q['uploadId'])
        self.assertEqual(aq.agenda()['items'],[])

    def test_split_video_retry_integrity_and_incomplete_upload(self):
        (first,head),(last,tail)=self.parts(MP4,'video/mp4')
        with self.assertRaises(ValueError):
            media.put(last,tail)
        token=media.put(first,head)['mediaId']
        self.assertEqual(media.put(first,head)['mediaId'],token)
        with self.assertRaises(ValueError):
            self.submit([token])
        with self.assertRaises(ValueError):
            media.put(first,head[:-1]+b'x')
        with self.assertRaises(ValueError):
            media.put(last,tail,'team')
        media.put(last,tail)
        self.assertEqual(media.collect(self.key,[token],'desk'),
                         [dict(id=token,mime='video/mp4',size=len(MP4),sha256=hashlib.sha256(MP4).hexdigest())])

    def test_invalid_parts_and_mixed_collections(self):
        q,chunk=self.parts()[0]
        for override in (dict(uploadId='../bad'),dict(mime='text/plain'),dict(kind='video'),
                         dict(mime='image/jpeg'),dict(size=0),dict(size=11*media.MB),dict(total=2),
                         dict(part=-1),dict(part=1),dict(name='file.png')):
            with self.subTest(override=override), self.assertRaises(ValueError):
                media.put(dict(q,**override),chunk)
        photos=[self.stage(tiny_png(i)) for i in range(6)]
        video=self.stage(MP4,'video/mp4')
        self.assertEqual(len(media.collect(self.key,photos,'desk')),6)
        for invalid in ([],[uid()],[photos[0]]*2,photos+[self.stage(tiny_png(7))],[video,photos[0]],
                        [photos[0],video],['../bad'],[None]):
            with self.subTest(ids=invalid),self.assertRaises(ValueError):
                media.collect(self.key,invalid,'desk')
        for mode in ('ask','draft'):
            with self.assertRaises(ValueError):
                aq.submit(self.request(mode,uid(),'请看看',mediaIds=photos))
        for invalid in ([],False,None):
            with self.assertRaises(ValueError):
                self.submit(invalid)
        self.assertEqual(aq.agenda()['items'],[])

    def test_mobile_receive_stream_validates_base64_and_retries_without_duplication(self):
        parts=self.parts(MP4,'video/mp4')
        batch=[dict(params=q,data=base64.b64encode(chunk).decode()) for q,chunk in parts]
        def receive(items):
            stream=io.StringIO(json.dumps(dict(batch=items)))
            output=io.StringIO()
            with patch('sys.argv',[media.__file__,'receive']),patch('sys.stdin',stream),redirect_stdout(output):
                runpy.run_path(media.__file__,run_name='__main__')
            return json.loads(output.getvalue())
        with self.assertRaises(SystemExit):
            receive([dict(batch[0],data='not valid!')])
        response=receive(batch)
        self.assertTrue(response['ok'])
        self.assertEqual(receive(batch),response)
        token=parts[0][0]['uploadId']
        self.assertEqual([p['mediaId'] for p in response['parts']],[token,token])
        self.assertEqual(media.collect(self.key,[token],'team')[0]['sha256'],hashlib.sha256(MP4).hexdigest())
        self.assertFalse(aq.agenda()['items'])

    def test_content_dedup_even_after_reupload_and_order_change(self):
        ids=[self.stage(tiny_png(5)),self.stage(tiny_png(8))]
        with self.assertRaises(ValueError):
            self.submit([ids[0],self.stage(tiny_png(5))])
        job=self.submit(ids)
        self.assertTrue(aq.claim(job)['ok'])
        self.assertTrue(aq.check(job,preview=preview())['ok'])
        aq.finish(job,'sent','模拟回执')
        self.assertEqual(self.submit(ids),job)
        for copies in (ids[::-1],[self.stage(tiny_png(8)),self.stage(tiny_png(5))]):
            with self.assertRaises(ValueError):
                self.submit(copies)
        self.assertEqual(len(aq.agenda()['items']),1)

    def test_customer_suffix_and_desk_team_separation(self):
        other=self.key+'B'
        token=self.stage(channel='team',key=other)
        with self.assertRaises(ValueError):
            media.collect(self.key,[token],'team')
        with self.assertRaises(ValueError):
            media.put(*self.parts(uploadId=token)[0],channel='team')
        team=self.stage(channel='team')
        with self.assertRaises(ValueError):
            self.submit([team])
        desk=self.stage()
        row=mobile_actions.export()['rows'][0]
        def submit(token):
            body=dict(key=self.key,mode='reply',text='',mediaIds=[token],
                      revision=row['revision'],ver=row['ver'])
            return mobile_actions.process(dict(items=[dict(id=uid(),op='assistant',body=body)]))['results'][0]
        self.assertFalse(submit(desk)['ok'])
        self.assertFalse(submit(token)['ok'])
        result=submit(team)
        self.assertTrue(result['ok'],result)
        self.assertEqual(result['item']['mediaIds'],[team])
        self.assertNotIn('_attachments',json.dumps(result))
        self.assertNotIn('_channel',json.dumps(result))
        self.assertNotIn(str(self.root),json.dumps(result))

    def test_photos_with_quoted_caption_order_and_receipts(self):
        ids=[self.stage(),self.stage(b'\xff\xd8\xff\xe0synthetic\xff\xd9','image/jpeg')]
        job=self.submit(ids,'运费 500 美元。')
        with self.assertRaises(ValueError):
            media.originals(job)
        self.assertTrue(aq.claim(job)['ok'])
        detail=media.originals(job)
        self.assertEqual(detail['customer'],self.key)
        paths=list(map(Path,detail['originals']))
        self.assertEqual([p.name for p in paths],['01.png','02.jpg'])
        self.assertEqual(paths[0].read_bytes(),PNG)
        self.assertTrue(all(self.root in p.parents and not p.stat().st_mode & 0o077 for p in paths))
        expected='Доставка 500 долларов.'
        for wrong in ('Доставка 700 долларов.','Доставка 500 юаней.'):
            self.assertFalse(aq.check(job,preview=preview(wrong,'quote'))['ok'])
        with self.assertRaises(ValueError):
            aq.check(job,preview=preview())
        self.assertTrue(aq.check(job,preview=preview(expected,'quote','masked'))['ok'])
        with self.assertRaises(ValueError):
            aq.finish(job,'sent','模拟回执','Доставка 800 долларов.')
        aq.finish(job,'sent','模拟回执',expected)
        with self.assertRaises(ValueError):
            media.originals(job)
        self.assertEqual(aq.finish(job,'delivered')['item']['foreign'],expected)
        with self.assertRaises(ValueError):
            aq.finish(job,'sent','模拟回退',expected)
        self.assertEqual(aq.finish(job,'read')['item']['mediaIds'],ids)
        self.assertEqual(self.submit(ids,'运费 500 美元。'),job)

    def test_empty_caption_video_check_must_bind_current_attachment(self):
        video=self.stage(MP4,'video/mp4')
        job=self.submit([video])
        self.assertTrue(aq.claim(job)['ok'])
        self.assertEqual(Path(media.originals(job)['originals'][0]).read_bytes(),MP4)
        for bad in (dict(foreign='',attachment='none'),dict(foreign='',attachment='unpriced'),
                    preview('Hello'),preview(plate='partial'),preview(plate=True),preview(kind='unknown')):
            with self.subTest(check=bad):
                self.assertFalse(aq.check(job,preview=bad)['ok'])
        self.assertTrue(aq.check(job,preview=preview())['ok'])
        self.assertFalse(aq.check(job,preview=preview('Added caption'))['ok'])
        with self.assertRaises(ValueError):
            aq.finish(job,'sent','旧检查已失效')
        self.assertTrue(aq.check(job,preview=preview(plate='masked'))['ok'])
        with self.assertRaises(ValueError):
            aq.finish(job,'sent','不得加字','Hello')
        aq.finish(job,'sent','仅模拟无配文视频回执')
        self.assertEqual(aq.finish(job,'read')['item']['foreign'],'')

    def test_no_caption_photo_and_uncertain_status_never_retry(self):
        photo=self.stage()
        job=self.submit([photo])
        aq.claim(job)
        self.assertTrue(aq.check(job,preview=preview(kind='quote'))['ok'])
        aq.finish(job,'uncertain','待核')
        self.assertEqual(self.submit([photo]),job)
        with self.assertRaises(ValueError):
            self.submit([self.stage()],'另一条消息')
        with self.assertRaises(ValueError):
            aq.claim(job)
        with self.assertRaises(ValueError):
            aq.finish(job,'sent','不能补配文','Hi')
        self.assertEqual(aq.finish(job,'delivered','模拟确认已送达')['item']['foreign'],'')

    def test_video_caption_check_rejects_attachment_replacement(self):
        video=self.stage(MP4,'video/mp4')
        job=self.submit([video],'这段视频是 2 分钟。')
        self.assertTrue(aq.claim(job)['ok'])
        data=preview('Это видео длится 2 минуты.')
        self.assertTrue(aq.check(job,preview=data)['ok'])
        # 模拟同一个编号下原件被替换，即使单片摘要也一起变了，总清单仍须阻止使用。
        changed=MP4[:media.UNIT-1]+b'x'
        with media.db() as db:
            db.execute('UPDATE piece SET raw=?, digest=? WHERE id=? AND n=0',
                       (changed,hashlib.sha256(changed).hexdigest(),video))
        with self.assertRaises(ValueError):
            media.originals(job)
        res=aq.check(job,preview=data)
        self.assertFalse(res['ok'])
        self.assertEqual(res['item']['state'],'needs_info')
        with self.assertRaises(ValueError):
            aq.finish(job,'sent','模拟',data['foreign'])


if __name__=='__main__':
    unittest.main()
