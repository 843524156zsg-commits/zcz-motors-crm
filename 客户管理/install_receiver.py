"""Install the Mac-only WhatsApp receiver, keeping all account keys in Keychain."""
import os,subprocess,plistlib,tempfile,time
from pathlib import Path

def install():
    raise SystemExit("交付副本禁止注册常驻服务。")
    os.umask(0o077)
    src=Path(__file__).resolve().parent
    library=Path.home()/'Library'
    dst=library/'Application Support/ZCZ Example/WhatsApp Receiver'
    if (src/'私有推送'/'收件.sqlite3').exists():
        raise RuntimeError('原收件库已存在，需先核实。')
    dst.mkdir(mode=0o700,parents=True,exist_ok=True)
    if dst.resolve()!=dst or dst.stat().st_uid!=os.getuid() or dst.stat().st_mode & 0o077:
        raise RuntimeError('请核对私有收件目录权限')
    label='invalid.example.handoff.crm.receive'
    service=library/'LaunchAgents'/(label+'.plist')
    domain='gui/'+str(os.getuid())
    args=['/usr/bin/python3','-B',str(dst/'ycloud_live.py')]
    def replace(file,content,mode=0o600):
        if file.resolve()!=file or file.is_symlink():raise ValueError('安装路径已改变')
        with tempfile.NamedTemporaryFile(dir=file.parent,delete=False) as f:
            f.write(content)
            os.fchmod(f.fileno(),mode)
        os.replace(f.name,file)
    if service.exists():
        prev=plistlib.loads(service.read_bytes())
        if prev['Label']!=label or prev['ProgramArguments'] not in (args,args[:-1]+[str(src/'ycloud_live.py')]):
            raise RuntimeError('本机已有其他服务，请先核实')
    for path in ['ycloud_live.py','ycloud_crm.py','ycloud_account.py','ycloud_vault.py','ycloud_tunnel.py',
        'whatsapp_events.py','inbound_assets.py','ycloud_media.py','ycloud_unseal.mjs','界面/接收.html','销售助手/ycloud_in.py','销售助手/whatsapp_events.py',
        '销售助手/var/pilot/expected-waba','销售助手/var/pilot-tools/cloudflared']:
        file=dst/path
        file.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        replace(file,(src/path).read_bytes(),0o700 if file.name=='cloudflared' else 0o600)
    replace(dst/'销售助手/__init__.py',b'')
    conf=dict(Label=label,ProgramArguments=args,WorkingDirectory=str(dst),RunAtLoad=True,KeepAlive=True,
              ThrottleInterval=30,ProcessType='Background',LimitLoadToSessionType='Aqua',Umask=0o077)
    if service.exists():
        subprocess.run(['launchctl','bootout',domain+'/'+label],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(60):
            if subprocess.run(['launchctl','print',domain+'/'+label],stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode:break
            time.sleep(.25)
        else:raise RuntimeError('原收件进程仍在退出，未重复启动')
    replace(service,plistlib.dumps(conf))
    replace(src/'.正式收件',str(src).encode())
    subprocess.run(['launchctl','bootstrap',domain,str(service)],check=True)

if __name__=='__main__':install()
