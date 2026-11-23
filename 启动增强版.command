#!/bin/zsh
# Start only the isolated B demo; Ctrl-C preserves its data and stops its children.
cd -- "$(dirname -- "$0")" || exit 1
if [[ ! -x .venv/bin/python ]]; then
  print '请先按 docs/enhanced/README.md 完成首次准备。'
  read -r '?按回车关闭。'
  exit 1
fi
print '浏览器打开 http://127.0.0.1:8000；按 Ctrl-C 停止。'
.venv/bin/python scripts/run_web_demo.py "$@"
status_code=$?
if (( status_code != 0 )); then
  read -r '?启动未完成，请查看上方提示。按回车关闭。'
fi
exit "$status_code"
