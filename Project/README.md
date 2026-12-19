# MUST Campus Market

Open [Start Here](../Start%20Here.html) for the classroom demo. Extract the whole ZIP to a writable local folder before you start. The first run needs internet access. The web client is already built.

## Installation

**Windows 11 (x64)** requires hardware virtualization, WSL 2 and Ubuntu 24.04. Double-click `Windows.bat`. If prompted, press **Y** to install WSL and Ubuntu. This may require administrator approval and a restart. Open Ubuntu from the Start menu, create your Linux username and password, then run `Windows.bat` again. If automatic setup fails, use `wsl --install -d Ubuntu-24.04` in an administrator PowerShell window.

The launcher checks the files against `SHA256SUMS.txt` and copies them into Ubuntu. It prints the working directory under `~/.local/share/must-campus-market/`. Keep that directory for subsequent runs and backups.

**macOS** requires the Command Line Tools and Python 3.12–3.14. Run `xcode-select --install` if the compiler is missing. With Homebrew, use `brew install python@3.12`. Double-click `macOS.command` or run `bash macOS.command` in the extracted folder.

**Linux** users can run `bash Linux.sh` in the extracted folder. On Ubuntu 24.04, the launcher asks before installing missing packages. To install them manually, run

```sh
sudo apt-get update
sudo apt-get install build-essential libssl-dev libsqlite3-dev python3.12 python3.12-venv curl ca-certificates zstd
```

## Launch menu

The menu and website are in Chinese. Enter a number and press **Enter**. The default is **1**.

| Key | Action |
| --- | --- |
| 1 | Start the test market. Instructors can use the sample accounts without email setup. |
| 2 | Start the live market. Trading requires a verified `@student.must.edu.mo` address. Faculty accounts cannot register for trading. |
| 3 | Install or repair local photo descriptions, media checks and signature tools. Allow 15 GB of free space and use Python 3.12. |
| 4 | Configure outgoing mail before registering live accounts. Keep the credentials private. |
| 5 | Check the local environment and build the services. |
| 6 | Back up and restore the sample market. Stop the test service first and type `RESET` to confirm. Live data stays separate. |
| 0 | Exit the menu. |

Keep the terminal open. If the browser does not open, use the address printed in the terminal, usually [127.0.0.1:8001](http://127.0.0.1:8001/). Press **Ctrl+C** in that terminal to stop.

## Test accounts

Choose **stuA** through **stuE** on the sign-in page and confirm. Use a private window for a second account. Regular tabs share a session. The sample photos are in `tests/enhanced/fixtures/`.

For a review, open the [staff page](http://127.0.0.1:8001/?portal=staff) in a separate browser profile. Use **stuZ** and the code in the on-screen inbox.

## Build and test

Use a separate extraction for tests. Select **5**, then exit the menu and run the commands below from `Project/`. To include checks that need local media tools, run **3** first.

On Windows, use Ubuntu and the working directory printed by the launcher. The launcher tests also need the folder containing `Windows.bat`. In the same Ubuntu terminal, set `MCM_LAUNCHER_DIR` to its actual path, for example `export MCM_LAUNCHER_DIR="/mnt/c/Users/Alex/Downloads/MUST Campus Market"`.

In Bash, activate the Python environment created by option 5 before running the tests. This gives Make the `python3` command it expects, even on a minimal Ubuntu installation that only provides `python3.12`. Repeat the activation step each time you open a new terminal.

```sh
source .venv/bin/activate
make all udp-listener
python3 scripts/check_login_contract.py
make test-core
make test-core-sanitize
make test-market
```

These commands build the C programs, compare the [login messages](tests/fixtures/login/examples.md) with the protocol, check transactions and memory access, and run the service tests. Check any skipped tests for missing prerequisites.

To rebuild the web client or run its tests, use Node.js 24.

```sh
npm --prefix web ci
npm --prefix web test
npm --prefix web run build
```

For a browser test, install Microsoft Edge or set `PLAYWRIGHT_BROWSER_PATH` to a compatible Chromium executable. After the builds above, run the account check and four browser scenarios from `Project/` in the same terminal. Each scenario uses temporary test data.

```sh
python3 web/tests/accounts.py
for scenario in media move-out case-review wish-lifecycle
do
  MCM_BROWSER_SCENARIO="$scenario" python3 web/tests/live_browser.py || break
done
```

## Dependencies and credits

The exact versions are in [gateway/requirements.lock](gateway/requirements.lock) and [web/package-lock.json](web/package-lock.json). Bundled license notices are in [web/dist/third-party/](web/dist/third-party/).

For message framing and header organization, we consulted [Beej’s Guide to Network Programming](https://beej.us/guide/bgnet/html/split/slightly-advanced-techniques.html) and [BaseMax/c-tcp-chat](https://github.com/BaseMax/c-tcp-chat/tree/573fbdfdf94e557680134f0f922af8f4cf8adee5).
