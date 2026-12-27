"""Upgrade policy for simulated devices only. Both device adapters fail closed."""
from datetime import datetime, timezone
import subprocess
from device_update import CACHE, PRODUCT, BUNDLE, NZ, Stop, require, device
APP = CACHE / PRODUCT
EXPECTED = {"DemoA":"Demo A","DemoB":"Demo B"}

def authorized(*args, **kwargs):
    raise Stop("No device authorization in source distribution.")

def candidates(devices, models, *, connected_only=False):
    for dev in devices:
        h,cp,dp = (dev.get(k,{}) for k in ('hardwareProperties','connectionProperties','deviceProperties'))
        uid = h.get('udid')
        if connected_only and (cp.get('tunnelState')!='connected' or
                               str(cp.get('transportType','')).lower() not in ('usb','wired','localnetwork')):
            continue
        if (uid in models and EXPECTED.get(h.get('productType'))==models[uid]
                and cp.get('pairingState')=='paired' and dp.get('developerModeStatus')=='enabled'
                and cp.get('tunnelState') in ('connected','connecting','disconnected')):
            yield uid


def version(uid):
    apps = device('device','info','apps','--device',uid,'--bundle-id',BUNDLE)['apps']
    require(len(apps)==1 and apps[0]['bundleIdentifier']==BUNDLE,'未能核实原机的 ZCZ CRM，未执行新安装。')
    return apps[0]['version'],int(apps[0]['bundleVersion'])


def main(check=False, *, connected_only=False, app=APP, expected=('1.0.10',11), label='优先处理',
         previous=(('1.0.8',9), ('1.0.9',10))):
    models,build = authorized(app,expected)
    print(f'ZCZ CRM  {build.version}  {label}    签名有效至 {build.expires.astimezone(NZ):%Y-%m-%d %H:%M} 奥克兰时间')
    selected = list(candidates(device('list','devices')['devices'],models,connected_only=connected_only))
    if connected_only:
        absent=[model for uid,model in models.items() if uid not in selected]
        if absent:
            print('未连接，已跳过 '+ '、'.join(absent)+'。请用数据线连接、解锁并信任这台 Mac 后重试。')
    if not selected:
        if not connected_only:
            print('请将模拟设备 接上这台 Mac，解锁后再打开本工具。')
        return
    for uid in selected:
        attempted=False
        try:
            old = version(uid)
            print(models[uid], '当前', old[0])
            if old == build[:2]:
                print('已核实当前版本，无需重复更新。')
                continue
            if check:
                continue
            if old not in previous:
                print('真机版本与预期不同，已跳过。')
                continue
            validated,current = authorized(app,expected)
            require(validated==models and current==build,'安装包状态有变化，已停止。')
            require(uid in list(candidates(device('list','devices')['devices'],models,connected_only=connected_only)) and
                    datetime.now(timezone.utc)<build.expires,'设备连接或签名状态已变化，请重新检查。')
            require(version(uid)==old,'设备上的版本刚刚发生变化，请重新检查。')
            print('正在覆盖更新，保留原应用数据，请保持连接。')
            attempted=True
            device('device','install','app','--device',uid,str(app))
            require(version(uid)==build[:2],'未核实到新版本，请在手机上检查版本后再操作。')
            print(models[uid], '已核实安装',build.version)
        except (Stop,OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:
            if not connected_only:
                raise
            if attempted:
                print(models[uid],'更新结果待核。请先在手机上查看版本，避免重复安装。')
            else:
                print(models[uid],str(exc) if isinstance(exc,Stop) else '当前不可用。请解锁手机，用数据线连接并信任本机后重试。')


if __name__ == "__main__":
    raise SystemExit("Device access is disabled. See docs/APPLE.md.")
