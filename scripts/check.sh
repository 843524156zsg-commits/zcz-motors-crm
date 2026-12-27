#!/bin/bash
# 只对新解压的交付副本执行。每个测试使用临时库，工作台构建会生成本地文件。
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
unset ZCZ_VERIFY_LOCAL_DIRECT ZCZ_LOCAL_MADLAD ZCZ_LOCAL_MCP_TOKEN ZCZ_LOCAL_MCP_ROLE ZCZ_SYNTHETIC_SIGNING_KEY
export npm_config_offline=true npm_config_update_notifier=false
python3 -B scripts/init_demo.py
python3 -B scripts/smoke.py
cd 客户管理
python3 -B 界面/build.py
python3 -B crm.py --test
(cd 手机私有版 && npm --offline test)
(cd 专用接收 && npm --offline test)
python3 -B -m unittest discover -s . -p 'test_*.py'
node --test test*.mjs
for f in 界面/test-*.cjs; do
    if [[ "$f" != 界面/test-desk.cjs ]]; then
        node "$f"
    fi
done
(cd 销售助手 && python3 -B -m unittest discover -s tests && node --test tests/test_local_voice_ui.js)
echo 'OK · 离线回归结束。设备与渠道需另行验收。'
