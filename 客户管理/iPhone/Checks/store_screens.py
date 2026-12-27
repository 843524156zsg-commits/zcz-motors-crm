"""Capture only a disposable Xcode simulator running the local fictional workspace."""
from pathlib import Path
import datetime, argparse, subprocess, json, time, shutil, struct, hashlib, tempfile, uuid, plistlib, os
base=Path(__file__).resolve().parents[1]
root=base.parents[1]
work=root/"tmp/crm-check"
app=work/"ios-sim23/Build/Products/Debug-iphonesimulator/ZCZCRM.app"
out=root/"outputs/ZCZ-CRM-AppStore"
sim_type='com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro-Max'
bundle='invalid.example.ZCZCRM'
simulator=None

def call(*cmd,timeout=100):
    return subprocess.run(['/usr/bin/xcrun','simctl',*cmd],check=True,capture_output=True,timeout=timeout,text=True).stdout

def runtime():
    choices=[x for x in json.loads(call("list","runtimes","-j"))['runtimes']
             if x.get('isAvailable') and x['identifier'].startswith("com.apple.CoreSimulator.SimRuntime.iOS-")
             and int(x["version"].split('.')[0])>=18
             and any(d.get('identifier')==sim_type for d in x.get('supportedDeviceTypes',[]))]
    return max(choices,key=lambda x:tuple(map(int,x["version"].split('.'))))['identifier'] if choices else None

def main():
    global simulator
    parser=argparse.ArgumentParser()
    parser.add_argument('--wait', action='store_true')
    parser.add_argument('--check', action='store_true')
    args=parser.parse_args()
    info=plistlib.loads((app/'Info.plist').read_bytes())
    assert info["CFBundleIdentifier"]==bundle and info['CFBundleSupportedPlatforms']==['iPhoneSimulator']
    assert info['CFBundleShortVersionString']=='1.0.22' and str(info['CFBundleVersion'])=='23'
    assert any(b'-ZCZLocalPreview' in f.read_bytes() for f in app.glob("ZCZCRM*") if f.is_file())
    assert any(x["identifier"]==sim_type for x in json.loads(call("list","devicetypes","-j"))['devicetypes'])
    log=work/'runtime-release.log'
    rt=runtime()
    if args.check:
        print('OK simulator package, demo argument, device type; runtime available', bool(rt))
        return
    end=time.monotonic()+3*3600
    while args.wait and not rt and time.monotonic()<end:
        if log.exists():
            tail=log.read_bytes()[-1200:].lower()
            if any(x in tail for x in (b'download was cancelled',b'download failed',b'error:')):
                raise RuntimeError('iOS runtime download stopped; no simulator changes')
        if shutil.disk_usage(root).free<9*1024**3:raise RuntimeError('Not enough working space')
        time.sleep(45)
        rt=runtime()
    if not rt: raise RuntimeError("Install iOS Simulator in Xcode and retry")
    run_id=str(uuid.uuid4())[:8]
    print('Starting disposable simulator',run_id,flush=True)
    target=out/("商店截图待复核-"+run_id)
    simulator=str(uuid.UUID(call('create','ZCZ-Demo-'+run_id,sim_type,rt).strip())).upper()
    try:
        call('bootstatus',simulator,'-b',timeout=400)
        call('install',simulator,str(app))
        with tempfile.TemporaryDirectory(dir=work) as td:
            tmp=Path(td)
            hashes=set()
            for idx,name in enumerate(['消息','客户','跟进','交办','同步']):
                call('launch','--terminate-running-process',simulator,bundle,'-ZCZLocalPreview',str(idx),'-AppleLanguages','(zh-Hans)','-AppleLocale','zh_CN')
                f=tmp/(f'{idx+1:02}-{name}.png')
                # 首次加载字体和导航栏可能停留在白屏，等页面显示后再记录。
                for attempt in range(7):
                    time.sleep(6 if attempt==0 else 2)
                    call('io',simulator,'screenshot','--type=png',str(f))
                    data=f.read_bytes()
                    if len(data)>125000:break
                else:
                    raise RuntimeError(f'{name} 页面尚未显示，未保存空白截图')
                width,height=struct.unpack('>II',data[16:24])
                if (width,height)!=(1320,2868) or len(data)<30000:raise RuntimeError('Inspect simulator resolution or rendering before submitting')
                hashes.add(hashlib.sha256(data).digest())
            if len(hashes)!=5:raise RuntimeError('Duplicate captures')
            shutil.copytree(tmp,target)
            print('5 demo screenshots saved for manual visual verification at',target,flush=True)
    finally:
        for command in ['shutdown','delete']:
            try:call(command,simulator,timeout=60)
            except Exception: print('Temporary simulator cleanup pending',command,run_id,flush=True)

if __name__=='__main__':
    main()
