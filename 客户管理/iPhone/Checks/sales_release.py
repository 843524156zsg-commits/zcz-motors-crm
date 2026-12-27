"""Unsigned simulator build. No device or account access."""
import subprocess
import sys
import tempfile
from pathlib import Path
import install_demands as installer
from device_update import PROJECT, Stop, require

VERSION=('1.0.22',23)
UPDATE_DEFAULT=VERSION
LOCAL=PROJECT/'.local'
DEST=LOCAL/VERSION[0]/'ZCZCRM.app'
PRIOR=(('1.0.8',9),('1.0.9',10),('1.0.10',11),('1.0.11',12),('1.0.12',13),('1.0.13',14),('1.0.14',15),('1.0.15',16),('1.0.16',17),('1.0.17',18),('1.0.18',19),('1.0.19',20),('1.0.20',21),('1.0.21',22))

def prepare_connections(app=DEST,version=VERSION):
    # A paired device can have an idle tunnel even on USB. A read-only probe
    # wakes just the original three devices. The installer rechecks every ID.
    models,_=installer.authorized(app,version)
    devices=installer.device('list','devices')['devices']
    for dev in devices:
        cp=dev.get('connectionProperties',{})
        if (cp.get('tunnelState')=='connected' or
                str(cp.get('transportType','')).lower() not in ('usb','wired','localnetwork')):
            continue
        for uid in installer.candidates([dev],models):
            try:
                installer.version(uid)
            except (Stop,OSError,ValueError,KeyError,subprocess.SubprocessError):
                print(models[uid],'暂时无法读取，请解锁并保持连接。')

def release(version=VERSION):
    require(version in PRIOR[-8:]+(VERSION,),'仅支持最新版或前八版。')
    prior=tuple(x for x in PRIOR if x[1]<version[1])
    return LOCAL/version[0]/'ZCZCRM.app',prior

def build_offline():
    with tempfile.TemporaryDirectory(prefix="crm-sim-") as tmp:
        subprocess.run(["/usr/bin/xcodebuild", "-project", str(PROJECT/"ZCZCRM.xcodeproj"),
            "-scheme", "ZCZCRM", "-configuration", "Debug", "-destination", "generic/platform=iOS Simulator",
            "-derivedDataPath",tmp,"-quiet","-disableAutomaticPackageResolution","CODE_SIGNING_ALLOWED=NO",
            "CODE_SIGNING_REQUIRED=NO","build"],check=True,timeout=600)
        require((Path(tmp)/"Build/Products/Debug-iphonesimulator/ZCZCRM.app/Info.plist").is_file(),"Simulator build failed")
        print("PASS simulator-only build", VERSION)

if __name__ == "__main__":
    if sys.argv[1:] != ["--build"]:
        raise SystemExit("Only --build (unsigned simulator) is supported.")
    build_offline()
