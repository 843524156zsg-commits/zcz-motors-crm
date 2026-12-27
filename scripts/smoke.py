"""构建并启动独立的临时回环服务。只用合成数据，关闭后丢弃演示库。"""
import os, sys, tempfile, shutil, subprocess, threading, json, http.client
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp) / '客户管理'
    folder.mkdir()
    for path in (root / '客户管理').glob('*.py'):
        shutil.copyfile(path, folder/path.name)
    shutil.copytree(root/'客户管理/界面', folder/'界面')
    data = folder/'资料'
    data.mkdir()
    for name in ['逐客复核', '核查基线','video']:
        (data/(name+'.json')).write_text('[]' if name=='video' else '{}')
    jobs = Path(tmp)/'WhatsApp翻译/三国值班'
    jobs.mkdir(parents=True)
    (jobs.parent/'跟进表.md').write_text('')
    for path in (root/'WhatsApp翻译/三国值班').glob('*.py'):
        shutil.copyfile(path,jobs/path.name)
    os.chdir(folder)
    subprocess.run([sys.executable,'-B','界面/build.py'],check=True)
    sys.path.insert(0,str(folder))
    import crm, test_handoff
    with crm.ThreadingHTTPServer(('127.0.0.1',0),crm.Handler) as server:
        port=server.server_port
        crm.ADDR=f'127.0.0.1:{port}'
        crm.BASE='http://'+crm.ADDR
        t=threading.Thread(target=server.serve_forever,daemon=True)
        t.start()
        def get(path):
            con=http.client.HTTPConnection('127.0.0.1',port,timeout=8)
            try:
                con.request('GET',path)
                resp=con.getresponse()
                content=resp.read()
                assert resp.status==200,(path,resp.status)
                return json.loads(content) if path!='/' else content
            finally:
                con.close()
        try:
            assert get('/check')['app']=='zcz-motors-crm-1'
            assert b'<html' in get('/')
            assert get('/list')['rows']==[]
            key='976-0008'
            crm.save(dict(key=key,create=True,model='五菱扬光 440 EV 14座、中兴1949 四驱',category='progress',
                          owner='Frank',need='演示',next='核实',priority='B',note='合成样例'))
            test_handoff.seed_dialog(folder,key)
            rows=get('/list')['rows']
            assert len(rows)==1 and rows[0]['key']==key
            assert len(rows[0]['dialog'])>=3
            subprocess.run(['node','界面/test-desk.cjs','1'],check=True,
                           env=dict(os.environ,CRM_SMOKE_PORT=str(port)))
            print('OK · 本机页面、空库、合成对话、接手与筛选')
        finally:
            server.shutdown()
            t.join()
