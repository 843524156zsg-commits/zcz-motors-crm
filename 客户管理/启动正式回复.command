#!/bin/zsh
echo "离线交付副本不启动外发服务。"
exit 1
set -eu
umask 077
cd "$(dirname "$0")"
/usr/bin/python3 -B - <<'PY'
import http.client,subprocess,time,sys
def active():
    c=http.client.HTTPConnection('127.0.0.1',28782,timeout=1)
    try:
        c.request('GET','/')
        r=c.getresponse()
        return r.status==200 and 'ZCZ Motors · 正式客户回复' in r.read(65536).decode()
    except Exception:
        return False
    finally:
        c.close()
if not active():
    with open('/dev/null','r+b') as none:
        p=subprocess.Popen(['/usr/bin/python3','-B','sales_service.py'], stdin=none,
                           stdout=none,stderr=none,start_new_session=True)
    for _ in range(40):
        if active(): break
        time.sleep(0.2)
    else: sys.exit('请检查 CRM 服务是否正在运行。本次未能打开正式回复。')
print('本机回复服务已启动。请核对页面上的直发状态。')
PY
/usr/bin/open 'http://127.0.0.1:28782/'
