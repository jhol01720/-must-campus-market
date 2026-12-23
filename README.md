# MUST Campus Market

A campus marketplace with a C server, a native TCP client, an optional UDP listener and a browser interface.

[Watch the final demo](docs/final-demo.mp4) (4 min 16 sec, MP4)

## Run the market

Download the ZIP from **Code**, extract the entire folder and open [Start Here.html](Start%20Here.html) locally. The first launch needs internet access. Use `macOS.command` on macOS, `Linux.sh` on Linux or `Windows.bat` on Windows 11 x64. On Windows, the launcher uses WSL 2 and Ubuntu 24.04.

Choose **1** for the test market. Instructors can use **stuA** and **stuB** in separate browser profiles without an email account. Live trading requires a verified student email address.

See the [setup and testing guide](Project/README.md) for prerequisites, sample accounts and test commands.

## Network programming

- [Login message examples](Project/tests/fixtures/login/examples.md) show the request and response bytes.
- [Native client](Project/src/client/) and [shared networking code](Project/src/common/) handle TCP messaging and UDP events.
- [Server](Project/src/server/) and [gateway](Project/gateway/) process student requests.
- [Concurrent transaction tests](Project/tests/test_concurrent_orders.py) check competing offers, retries and handover.

The [midterm demo](docs/demo.mp4) is kept for reference. Use the setup guide above for the current application.
