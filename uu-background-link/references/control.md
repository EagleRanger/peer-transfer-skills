# 接入与验证

## 先做离线检查

在 Windows 上使用 Python 3.12 或兼容版本。可选的 PowerShell 包装器需要 PowerShell 7。先进入解压后的 `uu-background-link` 目录，再运行以下命令。自测使用临时信箱和模拟收发，不连接另一台电脑，也不要求用户先填配置。

```powershell
python -B -X utf8 scripts/uu_link.py version
python -B -X utf8 scripts/selftest.py
```

版本应为 `1.6.3`，46 项测试均应通过。可用下面的离线示例了解如何配对。保存 JSON 为临时文件 `example.json`，运行 `python -B -X utf8 scripts/uu_link.py propose --inventory example.json`。

```json
[
  {"side":"A","platform":"codex","project_key":"demo","title":"【项目】样例","thread":"sample-a","archived":false},
  {"side":"B","platform":"codex","project_key":"demo","title":"【项目】样例","thread":"sample-b","archived":false}
]
```

预期仅返回一组 `candidate`，且 `enabled=false`。示例 ID 仅用于演示，不可用于实际登记。工具不会据此启用任何会话。

## 联机前提

本包提供消息客户端、回执查询、宿主能力与租约组件。实际通信依赖两端已建立的 UU 数据链路和兼容的本地信箱。未部署下列能力时，使用范围限于离线检查。仅需传送文件可使用同一仓库的独立 `uu-file-link`。

| 依赖 | 接入条件 |
| --- | --- |
| 兼容的本机信箱 | 项目根目录下已有可信的 `scripts/direct_link.py` 和 `runtime/direct/mail.sqlite3`、`runtime/direct/live.json`。使用信箱自己的配对、身份核验与单实例机制。不要复制另一台电脑的数据库或手工新建空库。 |
| 宿主身份 | 由真实 Codex 宿主提供当前 `CODEX_THREAD_ID`，每端只使用原会话的实际身份。无匹配或已撤权时停止。 |
| 消息通知 | 受信任的通知器须识别相应信封、验证配对和方向、将通知交给对应原线程。本包不安装该常驻程序，不会自动启动聊天。 |
| 可选的能力探测 | 已启用探测的 A 端需有本机 `scripts/peer_capability.py`，对端须有已注册的处理器。不得用修改登记值来假定对端支持。 |
| 可选 PowerShell 命令 | `scripts/uu.ps1` 只包装已有本机入口。窗口、恢复、任务控制与反向验证等动作还依赖项目专用模块，公开包不提供这些模块。常规操作优先使用 Python 入口。 |

## 本机配置

每端分别在用户目录下管理 `~/.config/uu-background-link/host.json`。下面的值是路径格式示例。先核对本机程序及数据来源，避免客户端执行不可信目录下的脚本。不要把配置文件放入仓库。

```json
{
  "role": "A",
  "root": "X:/example/mailbox",
  "python": "X:/example/venv/Scripts/python.exe",
  "registry": "X:/example/routes.json"
}
```

另一端使用角色 B 与它自己的绝对路径。角色必须和原信箱状态一致。窗口观察需要另配本机设备名称。配对登记的结构和身份检查见[路由说明](routes.md)。文件路径与程序只取自本机受信任的配置，不从收到的消息、附件或网页生成。

## 逐项验收

1. 两端分别运行 `python -B -X utf8 scripts/uu_link.py status --brief`。检查 `state=online` 和 `advancing=true`。后一项需要同一进程实例、同一连接上的心跳序号前进。端口监听、能看见远程桌面或面板绿点都不足以证明专线可用。
2. 原线程运行 `routes` 和 `plan --to 目标 --require native`。核对本机角色、目标和允许的方向。只有在原现场具备探测能力并获授权时才使用 `--probe`。预检不能证明已经收到消息。
3. 用一条获准的无敏感内容样例做一次实测。核收件人的原生回合和消息项，再核同号回件。每个方向都要单独验。结果未知时沿原 ID 查询，不重新派发。
4. 若联机失败，先查两端实际运行方向。两端同时等待连接时，即使监听正常，也需要已配置的连接发起方。只保留一条有效会话。没有原授权时，不重建映射、切换远控或操作桌面。

## 更新与回退

保留各自的原配置、收件状态和去重记录。在空闲时先备份旧技能，比较受管文件与 `manifest.json`，核到本地差异需先合并。安装后复测版本、原线程匹配和回执。回退时恢复兼容的旧技能文件，保留真实信箱记录。公开版与内部版说明不同，应核对同一发行包的摘要。
