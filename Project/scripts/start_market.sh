#!/usr/bin/env bash
# Identical application and build on macOS, Linux and WSL.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")/.."
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
export PYTHONNOUSERSITE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
system=$(uname -s)
die() { printf '%s\n' "$*" >&2; exit 1; }
ask() {
    local answer
    printf '%s [y/N] ' "$1"
    read -r answer || return 1
    [[ "$answer" == y || "$answer" == Y ]]
}
apt_install() {
    local elevate=()
    if (( EUID != 0 )); then
        command -v sudo >/dev/null || die "请让管理员安装 $*"
        elevate=(sudo)
    fi
    printf '需要安装的系统组件　%s\n' "$*"
    ask '是否通过 apt 安装以上组件？' || die '已取消。装好组件后可重新启动。'
    "${elevate[@]}" apt-get update
    "${elevate[@]}" apt-get install -y --no-install-recommends "$@"
}
find_python() {
    local program
    for program in python3.12 python3.13 python3.14 python3; do
        if command -v "$program" >/dev/null &&
           "$program" -c 'import sys,venv,ensurepip;sys.exit(not ((3,12)<=sys.version_info[:2]<=(3,14)))' >/dev/null 2>&1; then
            echo "$program"; return
        fi
    done
    return 1
}
prepare_system() {
    if [[ "$system" == Linux ]]; then
        local missing=()
        command -v cc >/dev/null && command -v make >/dev/null || missing+=(build-essential)
        [[ -f /usr/include/openssl/evp.h ]] || missing+=(libssl-dev)
        [[ -f /usr/include/sqlite3.h ]] || missing+=(libsqlite3-dev)
        command -v curl >/dev/null && [[ -f /etc/ssl/certs/ca-certificates.crt ]] || missing+=(curl ca-certificates)
        if ! find_python >/dev/null; then
            if [[ -e /etc/os-release ]] && grep -q '^VERSION_ID="*24\.04"*$' /etc/os-release; then
                missing+=(python3.12 python3.12-venv)
            else
                missing+=(python3 python3-venv)
            fi
        fi
        if (( ${#missing[@]} )); then
            command -v apt-get >/dev/null || die "请按发行版安装相应组件　${missing[*]}。详见 README.md。"
            apt_install "${missing[@]}"
        fi
    elif [[ "$system" == Darwin ]]; then
        xcrun --find cc >/dev/null 2>&1 || die '请先在终端运行 xcode-select --install，完成后再打开。'
        if ! find_python >/dev/null && command -v brew >/dev/null; then
            ask '需要 Python 3.12。通过 Homebrew 安装吗？' && brew install python@3.12
        fi
    else
        die 'Windows 请双击 Windows.bat。'
    fi
    find_python >/dev/null || die '需要 Python 3.12 至 3.14 和对应的 venv 组件。推荐 Ubuntu 24.04 或 Python 3.12。'
}
if [[ "${1:-}" == --windows ]]; then
    shift
    [[ "$system" == Linux ]] || die '请在 Windows 的 Ubuntu 中运行。'
    if ! command -v python3 >/dev/null && ! command -v python3.12 >/dev/null; then apt_install python3; fi
    bootstrap=$(command -v python3.12 || command -v python3)
    local_root=$("$bootstrap" -I scripts/wsl_workspace.py)
    export MCM_WINDOWS_HOST=1
    echo "Ubuntu 本地工作目录　$local_root"
    exec /bin/bash "$local_root/scripts/start_market.sh" "$@"
fi
action=${1:-menu}
if [[ "$action" == menu ]]; then
    printf '\n校园集市\n\n'
    printf '  1   测试环境   老师验收选这里，直接用 stuA 至 stuE 登录\n'
    printf '  2   正式环境   买卖账号仅限 @student.must.edu.mo 学生邮箱\n'
    printf '  3   安装或修复识图、图片视频核查和验签工具\n'
    printf '  4   配置正式环境的发信邮箱\n'
    printf '  5   检查运行环境\n'
    printf '  6   备份并重置测试数据\n'
    printf '  0   退出\n\n'
    printf '老师验收无需注册或配置邮箱。要体验识图，请先选 3 安装，再选 1。\n'
    printf '请输入编号，回车默认进入测试环境　'
    read -r choice || exit 1
    case "$choice" in
        1|"") action=classroom ;;
        2) action=campus ;;
        3) action=ai ;;
        4) action=mail ;;
        5) action=check ;;
        6) action=reset ;;
        0) exit 0 ;;
        *) die '请输入 0 至 6 之间的编号。' ;;
    esac
    if [[ "$action" != classroom && "$action" != campus ]]; then
        /bin/bash scripts/start_market.sh "$action" || echo '操作未完成，请查看上方提示。'
        read -r -p '按回车返回主菜单　' answer || exit 0
        exec /bin/bash scripts/start_market.sh
    fi
fi
case "$action" in
    classroom|campus|check|ai|mail) ;;
    reset)
        echo '请先停止测试环境。旧测试记录会自动备份，正式环境不变。'
        printf '输入 RESET 后按回车确认，其他输入取消　'
        read -r answer && [[ "$answer" == RESET ]] || exit 0 ;;
    *) die '不支持的启动选项。' ;;
esac
prepare_system
if [[ ! -x .venv/bin/python ]]; then
    echo '正在创建独立运行环境…'
    "$(find_python)" -m venv .venv
fi
py=.venv/bin/python
"$py" -c 'import sys;sys.exit(not ((3,12)<=sys.version_info[:2]<=(3,14)))' ||
    die '当前 .venv 不适用。请将完整交付包解压到新目录再打开。'
if ! "$py" - <<'PY'
import importlib.metadata as md
from pathlib import Path
for req in Path("gateway/requirements.lock").read_text().splitlines():
    if not req or req.startswith("#"):
        continue
    name, version = req.split("==")
    try:
        if md.version(name) != version:
            raise SystemExit(1)
    except md.PackageNotFoundError:
        raise SystemExit(1)
PY
then
    echo '正在安装交接包指定的运行组件，首次需要联网。'
    "$py" -m pip install -r gateway/requirements.lock || die '组件安装未完成。请检查网络和 Python 版本后重试。'
fi
if [[ "$action" == mail ]]; then
    exec "$py" -m gateway.smtp_config --setup
fi
if [[ "$action" == ai ]]; then
    echo '仅在本机运行。首次下载数 GB，请预留足够的磁盘空间。'
    if [[ "$system" == Linux ]] && ! command -v zstd >/dev/null; then
        command -v apt-get >/dev/null || die '请先安装 zstd。'
        apt_install zstd
    fi
    if ! python3.12 -c "import venv, ensurepip" >/dev/null 2>&1; then
        if [[ "$system" == Darwin ]] && command -v brew >/dev/null && ask '检测模型需要 Python 3.12。现在安装吗？'; then
            brew install python@3.12
        elif [[ "$system" == Linux ]] && command -v apt-get >/dev/null; then
            apt_install python3.12 python3.12-venv
        fi
    fi
    command -v python3.12 >/dev/null || die '检测工具需要单独安装 Python 3.12，请查看 README.md。'
    exec "$py" -u scripts/market_tools.py ai
fi
echo '正在检查交易服务和网页…'
make -s all udp-listener
if [[ ! -s web/dist/index.html ]] || "$py" scripts/market_tools.py rebuild; then
    command -v npm >/dev/null || die '缺少预打包网页或源码有改动。请完整解压原包，或安装 Node.js 24 后重试。'
    [[ -x web/node_modules/.bin/vite ]] || npm --prefix web ci
    npm --prefix web run build
fi
exec "$py" -u scripts/market_tools.py "$action"
