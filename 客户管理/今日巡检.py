"""12月27日仅测试，不向客户发消息，不安装，不修改正式档案或部署文件。"""
import os, sys, time, json, subprocess as sp, tempfile, fcntl, shutil, signal, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parent
DIR=ROOT.parent/'tmp/crm-check/evening'
DIR.mkdir(mode=0o700,parents=True,exist_ok=True)
NZ=ZoneInfo('Pacific/Auckland')
END=dt.datetime(2026,12,27,20,tzinfo=NZ).timestamp()
os.umask(0o077)
os.environ['PATH']=str(Path.home()/'.local/bin')+':/usr/bin:/bin:/usr/sbin:/sbin'
def local():return dt.datetime.now(NZ).isoformat(timespec='seconds')
def run(label,cmd,cwd,results):
    if time.time()>=END:raise TimeoutError
    tm=time.monotonic()
    with tempfile.TemporaryFile() as out:
        p=sp.Popen(cmd,cwd=cwd,stdout=out,stderr=sp.STDOUT,start_new_session=True,stdin=sp.DEVNULL)
        try: p.wait(timeout=min(max(END-time.time(),0),170))
        except sp.TimeoutExpired:
            try:os.killpg(p.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            p.wait(timeout=5)
            if time.time()>=END:raise TimeoutError
        out.seek(0)
        data=out.read()
    results[label]=dict(ok=p.returncode==0,seconds=round(time.monotonic()-tm,2))
    if p.returncode:
        # 报告只写检查名称。仅模拟检查保留短错误，真实本机只读测试不保留内容。
        if label!='test-desk': (DIR/(label+'.last-error')).write_bytes(data[-2800:])
def once():
    started=local()
    checks={}
    def test(label,cmd,cwd=ROOT):run(label,cmd,cwd,checks)
    test('crm',['/usr/bin/python3','-B','-m','unittest','discover'])
    for m in sorted(ROOT.glob('test_*.mjs')):test(m.stem,['node',m.name])
    for p in sorted((ROOT/'界面').glob('test-*.cjs')):test(p.stem,['node',p.name],p.parent)
    test('mac',['/usr/bin/swiftc','-typecheck','-swift-version','5','Mac/main.swift'])
    with tempfile.TemporaryDirectory(prefix='zcz-offline-') as d:
        work=Path(d)/'team'
        shutil.copytree(ROOT/'手机私有版',work,ignore=shutil.ignore_patterns('dist','.git','node_modules','.DS_Store','.env*'))
        test('team-build',['/bin/bash','scripts/build.sh'],work)
        for p in sorted((work/'scripts').glob('check*.*js')):test(p.stem,['node',str(p)],work)
        test('team-package',['node','scripts/validate-artifact.mjs'],work)
    test('iPhone',['/usr/bin/python3','-B','iPhone/Checks/run_offline.py'])
    failed=[k for k,v in checks.items() if not v['ok']]
    row=dict(start=started,finish=local(),status='fail' if failed else 'pass',failed=failed,groups=checks)
    with (DIR/'rounds.jsonl').open('a') as fp:fp.write(json.dumps(row)+'\n')
    (DIR/'current.tmp').write_text(json.dumps(row))
    os.replace(DIR/'current.tmp',DIR/'current.json')
if __name__=='__main__':
    lock=(DIR/'loop.lock').open('a')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:sys.exit()
    (DIR/'pid').write_text(str(os.getpid()))
    while time.time()<END and not (DIR/'stop').exists():
        start=time.time()
        try:once()
        except TimeoutError:break
        except Exception as exc:
            with (DIR/'loop-faults').open('a') as f:f.write(local()+' '+type(exc).__name__+'\n')
        if '--once' in sys.argv:break
        time.sleep(max(0,min(END-time.time(),60-(time.time()-start))))
    (DIR/'stopped').write_text(local())
