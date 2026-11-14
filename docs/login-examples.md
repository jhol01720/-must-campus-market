# 登录成功与失败黄金样例

**登录协议 v1 候选版的预期字节，不是真实服务器运行结果。** 每个空格分隔的十六进制数表示一个字节，空格和换行不发送。样例与 [协议](protocol.md)、[公共头文件](../include/protocol.h) 配套。

## 先看四个场景

模拟账号为 demo_seller / demo123，user_id=1；这里只约定测试数据，还没有创建服务器账号文件。成功例假定服务器分配 session_id=1001。所有场景独立，不能把它们按顺序发到同一连接上。

| 场景 | 前置条件 | 请求样例 | 响应样例 | 预期 |
|---|---|---|---|---|
| success | 全新连接，账号不在线；下一会话编号为 1001 | `login_request` | `login_success` | 建立会话 |
| wrong_password | 全新未登录连接，模拟账号密码为 demo123 | `login_wrong_password` | `login_invalid_credentials` | 1004，仍未登录 |
| duplicate_login | 另一个连接已登录同一账号；本次从新连接发送正确凭证 | `login_request` | `login_duplicate` | 1003，旧连接不变 |
| invalid_padding | 全新未登录连接；student_id 尾部填充被改成非零字节 | `login_bad_padding` | `login_invalid_message` | 1001，不建立会话 |

## 正确登录请求

样例 ID：`login_request`。请求编号 42（十六进制 2A）；负载 48 字节（30）；登录名占 16 字节，密码占 32 字节，总长 64 字节。末尾的 00 都是实际需要发送的零字节。

<!-- vector:login_request -->
```hex
4D 43 4D 31 01 01 00 00 00 00 00 2A 00 00 00 30
64 65 6D 6F 5F 73 65 6C 6C 65 72 00 00 00 00 00
64 65 6D 6F 31 32 33 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
```

## 成功响应

样例 ID：`login_success`。LOGIN 类型不变，flags=0001；负载 8 字节：session_id=1001（000003E9）、user_id=1。总长 24 字节。1001 是本例的会话 ID，与错误码 1001 所在的消息位置不同。

<!-- vector:login_success -->
```hex
4D 43 4D 31 01 01 00 01 00 00 00 2A 00 00 00 08
00 00 03 E9 00 00 00 01
```

## 错误密码请求

样例 ID：`login_wrong_password`。使用 wrongpw；它满足字段格式，但与模拟账号密码不匹配。请求编号仍为 42，因为这个例子使用独立的新连接。

<!-- vector:login_wrong_password -->
```hex
4D 43 4D 31 01 01 00 00 00 00 00 2A 00 00 00 30
64 65 6D 6F 5F 73 65 6C 6C 65 72 00 00 00 00 00
77 72 6F 6E 67 70 77 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
```

## 凭证错误响应

样例 ID：`login_invalid_credentials`。ERROR_RESPONSE=7F，flags=0003，错误码 1004=03EC；original_type=01；文本长度 19=13，负载 23=17，总长 39 字节。不存在的账号也返回此错误码。

<!-- vector:login_invalid_credentials -->
```hex
4D 43 4D 31 01 7F 00 03 00 00 00 2A 00 00 00 17
03 EC 01 13 69 6E 76 61 6C 69 64 20 63 72 65 64
65 6E 74 69 61 6C 73
```

## 重复登录响应

样例 ID：`login_duplicate`。对另一个连接的正确登录请求返回：错误码 1003=03EB，文本 duplicate login 长 15=0F，负载 19=13，总长 35 字节；原在线连接保持有效。

<!-- vector:login_duplicate -->
```hex
4D 43 4D 31 01 7F 00 03 00 00 00 2A 00 00 00 13
03 EB 01 0F 64 75 70 6C 69 63 61 74 65 20 6C 6F
67 69 6E
```

## 错误零填充请求

样例 ID：`login_bad_padding`。整帧偏移 31，即 student_id 字段最后一字节，被改为 58（X）。它位于第一个 00 之后，违反全零填充规则。帧长度仍然正确，字段解码应拒绝。

<!-- vector:login_bad_padding -->
```hex
4D 43 4D 31 01 01 00 00 00 00 00 2A 00 00 00 30
64 65 6D 6F 5F 73 65 6C 6C 65 72 00 00 00 00 58
64 65 6D 6F 31 32 33 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
```

## 格式错误响应

样例 ID：`login_invalid_message`。错误码 1001=03E9；文本长 21=15，负载 25=19，总长 41 字节；本场景连接保留但仍未登录。

<!-- vector:login_invalid_message -->
```hex
4D 43 4D 31 01 7F 00 03 00 00 00 2A 00 00 00 19
03 E9 01 15 69 6E 76 61 6C 69 64 20 6C 6F 67 69
6E 20 70 61 79 6C 6F 61 64
```

## 逐字段核对方法

A 先按协议表编码请求，B 对照 0、4、5、6、8、12 的头部偏移解读。再交换角色，检查成功响应的两个 uint32、错误响应的状态码和文本长度。编码器实现后将输出逐字节与这些样例比较；不要用 sizeof(struct) 推导长度。

同一连接重放 login_request 应得到同一份 login_success；同连接改成 wrongpw 并继续使用编号 42 则是 REQUEST_ID_CONFLICT（1006），不是本表的独立错误密码场景。密码错误后想改正重试，使用新编号 43。

## 自动核对

机器可读字节与场景：[vectors.json](../tests/fixtures/login/vectors.json)。从仓库根目录执行：

```sh
python3 scripts/check_login_contract.py
```

检查范围是黄金字节长度、字段、错误文本、零填充、文档样例和 C11 头文件常量。本脚本不会连接服务器，也不会上传文件。真实编码器用 `make test-protocol` 检查，会话及分片／粘连用 `make test` 检查；结果见 [编解码验收](results/protocol-codec-checks.md)。
