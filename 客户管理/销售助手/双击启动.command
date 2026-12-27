#!/bin/zsh
set -eu
umask 077
cd "$(dirname "$0")"
URL=http://127.0.0.1:18769
healthy() {
  /usr/bin/curl --noproxy '*' --silent --max-time 1 "$URL/health" | /usr/bin/grep -q '"id": "zcz-local-demo"'
}
if healthy; then
  /usr/bin/open "$URL/"
  echo "已打开原来的本机试用页。"
  exit
fi
(
  for n in {1..40}; do
    if healthy; then
      /usr/bin/open "$URL/"
      exit
    fi
    /bin/sleep 0.25
  done
  echo "试用版未能启动，请检查 18769 端口和 Python 版本。"
) &
export ZCZ_LOCAL_MADLAD=0
exec /usr/bin/python3 -B server.py
