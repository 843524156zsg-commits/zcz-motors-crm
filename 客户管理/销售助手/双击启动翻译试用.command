#!/bin/zsh
set -eu
echo "交接版仅支持离线测试，未启用外部服务。"
exit 1
# 以下保留原启动流程供代码审阅。
umask 077
cd "$(dirname "$0")"
url=http://127.0.0.1:18778/
available() {
  /usr/bin/curl --noproxy '*' --silent --fail --max-time 2 "$url" | /usr/bin/grep -Fq '双向翻译试用 · ZCZ Motors'
}
if available; then
  /usr/bin/open "$url"
  echo '已打开当前试用，不重复请求模型。'
  exit
fi
echo '仅测试虚构例句。启动将核对 Pro 包含用量，并用 GPT-6 Luna 试译两句。'
echo '退出请在本窗口按 Control + C。不会改动其他工作台或发送 WhatsApp。'
(
  for n in {1..150};do
    if available;then /usr/bin/open "$url";exit;fi
    /bin/sleep 1
  done
) &
exec /usr/bin/python3 -B luna_server.py --check-fixtures
