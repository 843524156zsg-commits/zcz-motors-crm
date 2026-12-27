"""代回原件仅在本机暂存。路径不对外开放，队列按完整编号、提交来源及文件内容校验。"""
import re,sys,os,hashlib,tempfile,sqlite3,json,time
from pathlib import Path
from contextlib import closing,contextmanager
from urllib.parse import parse_qs
import crm

UNIT=256*1024
MB=1024*1024
EXT={'image/jpeg':'jpg','image/png':'png','image/webp':'webp','video/mp4':'mp4','video/quicktime':'mov'}
ID=re.compile('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
def require(test,msg='附件信息不完整，请重新选择。'):
    if not test:raise ValueError(msg)

@contextmanager
def db():
    folder=crm.DB.parent/'私有附件'
    path=folder/'暂存.sqlite3'
    require(not folder.is_symlink() and not path.is_symlink())
    folder.mkdir(mode=0o700,exist_ok=True)
    require(not path.exists() or path.stat().st_nlink==1)
    with closing(sqlite3.connect(path,timeout=10)) as c,c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS upload(id TEXT PRIMARY KEY,client TEXT,channel TEXT,mime TEXT,size INTEGER,parts INTEGER,born INTEGER)')
        c.execute('CREATE TABLE IF NOT EXISTS piece(id TEXT,n INTEGER,digest TEXT,raw BLOB,PRIMARY KEY(id,n))')
        yield c

def valid_header(mime,data):
    return {'image/jpeg':data[:3]==bytes.fromhex('ffd8ff'),
       'image/png':data[:8]==bytes.fromhex('89504e470d0a1a0a'),
       'image/webp':data[:4]==b'RIFF' and data[8:12]==b'WEBP',
       'video/mp4':data[4:8]==b'ftyp','video/quicktime':data[4:8] in (b'ftyp',b'moov',b'wide',b'mdat')}.get(mime,False)

def put(q,raw,channel='desk'):
    require(set(q)=={'key','uploadId','kind','mime','size','part','total'})
    key,uid,kind,mime=(q[k] for k in ('key','uploadId','kind','mime'))
    require(all(isinstance(v,str) for v in [key,uid,mime,kind]) and re.fullmatch(crm.KEY_RE,key) and ID.fullmatch(uid))
    require(channel in ('desk','team') and mime in EXT and mime.split('/')[0]==kind)
    require(all(re.fullmatch('[0-9]{1,9}',str(q[k])) for k in ('size','part','total')))
    size,n,total=(int(q[k]) for k in ('size','part','total'))
    require(0<size<=(10 if kind=='image' else 32)*MB and (size+UNIT-1)//UNIT==total and 0<=n<total)
    require(len(raw)==min(UNIT,size-n*UNIT) and (n or valid_header(mime,raw)),'照片或视频格式不符，请重新选择。')
    if channel=='desk' and not n:crm.ensure_visible(key)
    digest=hashlib.sha256(raw).hexdigest()
    meta=key,channel,mime,size,total
    with db() as c:
        before=c.execute('SELECT client,channel,mime,size,parts FROM upload WHERE id=?',(uid,)).fetchone()
        if before is None:
            require(n==0)
            c.execute('INSERT INTO upload VALUES(?,?,?,?,?,?,?)',(uid,*meta,int(time.time())))
        else:require(before==meta,'附件与客户或原提交不一致，请重新选择。')
        prev=c.execute('SELECT digest FROM piece WHERE id=? AND n=?',(uid,n)).fetchone()
        if prev:require(prev[0]==digest,'附件内容已变化，请重新选择。')
        else:c.execute('INSERT INTO piece VALUES(?,?,?,?)',(uid,n,digest,raw))
    return dict(ok=True,mediaId=uid,part=n,total=total)

def upload(handler,url):
    args=parse_qs(url.query,strict_parsing=True,keep_blank_values=True,max_num_fields=7)
    require(all(len(a)==1 for a in args.values()))
    length=int(handler.headers.get('Content-Length','0'))
    require(0<length<=UNIT)
    raw=handler.rfile.read(length)
    require(len(raw)==length)
    return put({k:v[0] for k,v in args.items()},raw)

def collect(key,ids,channel,folder=None):
    require(isinstance(ids,list) and 1<=len(ids)<=6 and all(isinstance(u,str) and ID.fullmatch(u) for u in ids) and len(set(ids))==len(ids))
    manifest=[]; amount=0
    with db() as c:
        for idx,uid in enumerate(ids):
            meta=c.execute('SELECT client,channel,mime,size,parts FROM upload WHERE id=?',(uid,)).fetchone()
            require(meta and meta[:2]==(key,channel),'附件未收到或与当前客户不符。')
            mime,size,parts=meta[2:]
            amount+=size
            require(amount<=48*MB and (mime.startswith('image/') or len(ids)==1),'请选择最多六张照片或一条视频，合计不超过 48 MB。')
            h=hashlib.sha256();sizeRead=0
            with tempfile.TemporaryFile() as stream:
                for i,(n,digest,raw) in enumerate(c.execute('SELECT n,digest,raw FROM piece WHERE id=? ORDER BY n',(uid,))):
                    require(n==i and n<parts and hashlib.sha256(raw).hexdigest()==digest)
                    h.update(raw);sizeRead+=len(raw)
                    if folder:stream.write(raw)
                require(sizeRead==size,'附件尚未传完，请保留原提交重试。')
                entry=dict(id=uid,sha256=h.hexdigest(),mime=mime,size=size)
                require(not any(t['sha256']==entry['sha256'] for t in manifest),'同一张照片请只选择一次。')
                if folder:
                    target=folder/('%02d.%s'%(idx+1,EXT[mime]))
                    stream.seek(0)
                    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as fh:
                        import shutil
                        shutil.copyfileobj(stream,fh)
                    os.replace(fh.name,target)
                manifest.append(entry)
    return manifest

def originals(job):
    import assistant_queue as aq
    require(re.fullmatch(r'aq_[a-f0-9]{20}',job))
    with closing(crm.readonly()) as conn:
        item=aq._read(conn,job)
        require(item['state']=='claimed' and item.get('mediaIds'),'只有已认领、带附件的原交办可取原件。')
        saved=json.loads(conn.execute('SELECT payload FROM aq_jobs WHERE id=?',(job,)).fetchone()[0])
    channel=saved['_channel']
    verify=collect(item['key'],item['mediaIds'],channel)
    require(verify==saved['_attachments'])
    folder=crm.DB.parent/'私有附件'/job
    require(not folder.is_symlink())
    folder.mkdir(mode=0o700,exist_ok=True)
    require(collect(item['key'],item['mediaIds'],channel,folder)==verify)
    return dict(customer=item['key'],originals=[str(folder/('%02d.%s'%(n+1,EXT[m['mime']]))) for n,m in enumerate(verify)],
                notice='以上为原件，仅供检查。逐张、逐帧确认整牌遮挡和去除元数据后方可上传最终副本。')

if __name__=='__main__':
    try:
        if len(sys.argv)==3 and sys.argv[1]=='review':out=originals(sys.argv[2])
        elif sys.argv[1:]==['receive']:
            import base64
            obj=json.load(sys.stdin)
            out={'ok':True,'parts':[put(t['params'],base64.b64decode(t['data'],validate=True),'team') for t in obj['batch']]}
        else:raise ValueError
        print(json.dumps(out,ensure_ascii=False))
    except Exception:sys.exit('无法核对附件，请保留原提交，不要发送。')
