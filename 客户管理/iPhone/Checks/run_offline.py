"""Run the native regression checks locally. Never load a real customer or device."""
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent

def main():
    with tempfile.TemporaryDirectory(prefix="zcz-native-regression-") as tmp:
        exe = Path(tmp) / "model-tests"
        subprocess.run(["swiftc", "-warnings-as-errors", str(HERE.parent / "ZCZCRM/Models.swift"),
                        str(HERE / "main.swift"), "-o", str(exe)], check=True, timeout=60)
        subprocess.run([str(exe)], check=True, timeout=30)
    for script in ("test_install_sales.py", "login_smoke.py", "health_sync.py", "reply_sync.py", "media_sync.py", "history_sync.py", "media_export.py", "voice_sync.py"):
        subprocess.run([sys.executable, "-B", str(HERE / script)], check=True, timeout=180)
    subprocess.run([sys.executable, "-B", str(HERE / "reply_sync.py"), "--pending"], check=True, timeout=180)
    print("PASS all offline iPhone regression checks")

if __name__ == "__main__":
    main()
