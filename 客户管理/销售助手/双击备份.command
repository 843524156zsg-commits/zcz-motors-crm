#!/bin/zsh
cd -- "${0:A:h}" || exit 1
/usr/bin/python3 -B backup.py backup
code=$?
if [[ -t 0 ]]; then
    read -r '?按回车键关闭窗口。'
fi
exit "$code"
