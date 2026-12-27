#!/bin/zsh
set -eu
echo "交接版仅支持离线测试，未启用外部服务。"
exit 1
# 以下保留原启动流程供代码审阅。
umask 077
cd "$(dirname "$0")"
url=http://127.0.0.1:18773
healthy() {
  /usr/bin/curl --noproxy '*' --silent --fail --max-time 2 "$url/status" | /usr/bin/python3 -B -c 'import json,sys
try:
 d = json.load(sys.stdin)
 assert d.get("ok") is True and "transport" in d and "verified" in d and "counts" in d
except Exception: sys.exit(1)'
}
if healthy; then
  /usr/bin/open "$url/"
  echo "已打开当前测试，沿用原接收地址。"
  exit
fi
if [[ ! -x var/pilot-tools/cloudflared ]]; then
  echo "本机缺少免费接收工具，请保留窗口反馈。"
  exit 1
fi
echo "只开放 WhatsApp 回调接收地址，不对外开放销售工作台。"
echo "测试将在两小时后自动停止。重启后请重新核验业务号。"
echo "请保留窗口。结束时请先在接入面板点「停止并断开」，确认 YCloud 已停用本轮通知再按 Control+C。"
(
  for n in {1..45}; do
    if healthy; then
      /usr/bin/open "$url/"
      exit
    fi
    /bin/sleep 0.25
  done
  echo "未能打开测试页，请检查端口 18773 是否已占用。"
) &
exec /usr/bin/python3 -B pilot_gateway.py
