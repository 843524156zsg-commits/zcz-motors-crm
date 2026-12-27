#!/bin/zsh
set -eu
cd "$(dirname "$0")"
umask 077
url="http://127.0.0.1:28761"
isZczReady() {
  /usr/bin/curl --noproxy '*' -fsS --max-time 2 "$url/check" 2>/dev/null | /usr/bin/grep -q 'zcz-motors-crm-1'
}
if isZczReady; then
  /usr/bin/open "$url/"
  exit
fi
/usr/bin/python3 -B crm.py &
server=$!
for i in {1..35}; do
  if isZczReady; then
    /usr/bin/open "$url/"
    echo "客户管理台只在这台 Mac 运行。保留此窗口即可使用。"
    wait $server
    exit
  fi
  sleep 0.2
done
echo "暂未能打开管理台。可以先查看同目录的客户跟进清单。"
exit 1
