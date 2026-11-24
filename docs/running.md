# 运行指南

适用 `main` 分支的完整 Demo。选择自己的系统准备环境，再下载、编译和启动。

## 一、首次安装环境

### macOS

打开“终端”，安装 C 编译工具：

```sh
xcode-select --install
```

如果提示已经安装，可以继续；如果弹出安装窗口，先等安装完成。

执行 brew --version 检查是否安装了 Homebrew。没有的话，先打开 https://brew.sh ，按官网说明安装，并执行安装结束时显示的 Next steps 命令，让终端能找到 brew。

然后执行：

```sh
brew install python@3.12 node@24 gh
export PATH="$(brew --prefix node@24)/bin:$PATH"
python3.12 --version
node --version
```

Python 应显示 3.12.x，Node 应显示 v24.x。
后面需要重新构建网页时，如果新终端找不到 node/npm，再执行上面的 export PATH 那一行。

### Windows

使用 Windows 11 或 Windows 10 2004 及以上。项目的 C 服务端使用 POSIX Socket，在 Windows 上通过 WSL 的 Ubuntu 环境运行。

右键 PowerShell，选择“以管理员身份运行”，执行：

```sh
wsl --install -d Ubuntu-24.04
```

按提示重启电脑。然后从开始菜单打开 Ubuntu 24.04，按提示设置 Linux 用户名和密码；输入密码时不显示字符是正常的。
如果已经安装了 Ubuntu 24.04，直接打开即可，不用重复安装。

从这里开始，Windows 用户的所有命令都在 Ubuntu 窗口中执行，不在 PowerShell 或 CMD 中执行。

```sh
sudo apt update
sudo apt install -y build-essential libssl-dev python3.12 python3.12-venv git curl gh
```

安装 Node 24：

```sh
export NVM_DIR="$HOME/.nvm"
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.41.0/install.sh | bash
. "$NVM_DIR/nvm.sh"
nvm install 24
nvm use 24
python3.12 --version
node --version
```

Python 应显示 3.12.x，Node 应显示 v24.x。
以后新开 Ubuntu 窗口，如果提示找不到 npm，执行：

```sh
export NVM_DIR="$HOME/.nvm"
. "$NVM_DIR/nvm.sh"
nvm use 24
```

## 二、下载项目（两种系统共用）

项目地址：https://github.com/jhol01720/-must-campus-market

用已经加入这个仓库的 GitHub 账号登录即可下载。

登录 GitHub 命令行：

```sh
gh auth login --hostname github.com --git-protocol https --web
```

按照提示完成浏览器授权。WSL 没有自动弹出浏览器时，把终端显示的网址复制到 Windows 浏览器，并输入终端给出的授权码。

在用户目录下下载一个独立的项目文件夹：

```sh
cd ~
gh repo clone jhol01720/-must-campus-market campus-market-demo -- --branch main --single-branch
cd campus-market-demo
```

如果提示 campus-market-demo 已经存在，先确认是不是之前已经下载好的这份项目，不要直接删除已有文件。
这里下载的是 main 分支上的完整项目，不需要再切换其他分支。
PPT 的 md 文件和 Demo 视频不能代替项目源码，需要完成这一步。

## 三、安装项目依赖、编译并启动

确认终端当前位于 campus-market-demo 文件夹中，依次执行：

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r gateway/requirements.lock
npm --prefix web ci
make all udp-listener
npm --prefix web run build
.venv/bin/python scripts/run_web_demo.py --no-ai
```

最后一条命令会同时启动 C 服务端和网页服务。看到下面的地址后，在浏览器里打开：

http://127.0.0.1:8000

Windows 用户用 Windows 上的浏览器打开即可。启动服务的终端保持打开。

这里的 --no-ai 只关闭本地图片识别：图片仍然可以上传，商品标题和描述可以手动填写，注册、浏览、聊天、议价和交易功能照常使用。整个指南使用的是同一份完整项目。

## 四、登录和查看功能

可用演示账号：
账号 user1，密码 test123
账号 user2，密码 test123
账号 user3，密码 test123

也可以在网页里注册自己的账号。每个账号都可以发布商品，也可以购买别人的商品。

想同时查看买家和卖家的页面，可以用两个不同的浏览器，或普通窗口与无痕窗口分别登录。不要只在同一个浏览器的两个普通标签页中登录不同账号，它们会共享登录状态。

当前交易规则：线上议价、线下付款。双方对同一个报价都点“成交”后，商品才会预留；改价后需要双方重新同意。线下交接后由买家点“交易完成”。预留不代表已经付款，网站不核实到账。

预留后取消交接，会结束这笔交接并使商品下架；卖家可沿用原商品编号重新上架，不会自动恢复在售。

## 五、停止和下次启动

停止：回到运行服务的终端，按 Ctrl+C。
账号、商品和交易数据保存在项目的 data/runtime/web 文件夹中，正常停止后会保留。

下次使用不需要重新安装依赖或编译，打开终端（Windows 打开 Ubuntu）执行：

```sh
cd ~/campus-market-demo
.venv/bin/python scripts/run_web_demo.py --no-ai
```

再打开 http://127.0.0.1:8000 即可。

如果提示端口被占用，可以改用另一组端口：

```sh
.venv/bin/python scripts/run_web_demo.py --no-ai --port 8001 --tcp-port 24031
```

这时打开 http://127.0.0.1:8001 。

## 六、需要体验“图片生成标题和描述”时再安装本地模型

先在运行网页的终端按 Ctrl+C 停止服务，再按照自己的系统操作。安装需要联网下载模型，模型文件约 1.9 GB，另需运行程序和安装空间。识别速度取决于电脑配置。

### macOS

```sh
cd ~/campus-market-demo
.venv/bin/python scripts/setup_local_vision.py
.venv/bin/python scripts/run_web_demo.py
```

第一条 Python 命令负责准备本地 Ollama 和 Qwen 模型；安装成功后，启动时不加 --no-ai 即可使用识别。

### Windows / WSL

在 Ubuntu 中安装 Linux 版 Ollama，再让项目找到它：

```sh
curl -fsSL https://ollama.com/install.sh | sh
cd ~/campus-market-demo
export MCM_OLLAMA_BIN="$(command -v ollama)"
.venv/bin/python scripts/setup_local_vision.py
.venv/bin/python scripts/run_web_demo.py
```

网页与模型会分别启动；首次启动后，等本地模型服务就绪再识别。如果刚启动时提示识别暂不可用，稍等后重试，也可先手动填写。

后续要启用图片识别，只需执行：

```sh
cd ~/campus-market-demo
.venv/bin/python scripts/run_web_demo.py
```

模型不需要付费 API Key。模型安装或识别失败时，仍可以用 --no-ai 启动，手动填写商品信息。

## 七、启动出错时提供的信息

把报错的那条命令及其后面的完整错误文字发给维护者，同时说明使用 Windows/WSL 还是 macOS。
如果命令提示“启动失败”或“服务意外退出”，还可以查看：

data/runtime/web/logs/c-server.log
data/runtime/web/logs/gateway.log

验证说明：项目功能测试已在开发用 Mac 上运行；这里的 Windows/WSL 安装路径按 Linux 构建依赖和官方安装方法整理，尚未在目标电脑上实测。

安装方法依据：
Homebrew：https://brew.sh
Windows WSL：https://learn.microsoft.com/en-us/windows/wsl/install
Node 版本管理工具 nvm：https://github.com/nvm-sh/nvm
Ollama Linux：https://docs.ollama.com/linux
