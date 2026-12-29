# 两台电脑各做一次

## 准备

1. 两端安装 Node.js 22 或 24，在终端用 `node --version` 确认。把 ZIP 里的 `ima-file-handoff` 文件夹解压到本机的 Skill 根目录。可以用 Codex 用户目录 `~/.codex/skills/`，其他宿主使用其实际技能目录。若同名已存在，先另存核对，不覆盖旧配置。
2. 两端分别从[腾讯 ima 官方配置页](https://ima.qq.com/agent-interface)取得本人凭据和官方 Skill。已按官方包 1.1.10 的接口适配，历史[官方发行包](https://app-dl.ima.qq.com/skills/ima-skills-1.1.10.zip)只作定位参考。解压后让 `ima-skill` 与本包同级。若位置不同，将 `IMA_SKILL_DIR` 设成包含 `ima_api.cjs` 的官方目录，不要指向 ZIP 或总技能目录。只信任自己核实过来源的官方组件。
3. 在 ima 中建一个专用共享知识库，另一端接受邀请。双方须能读取和添加文件。共享范围以库成员为准，文件名中的项目代号只起筛选作用。用测试库先跑验收，禁止将账号、证件、密钥或不允许上云的材料用作测试。

## 只填自己的内容

| 内容 | A 机 | B 机 |
| --- | --- | --- |
| 角色 | A | B |
| 项目代号 | 双方自定，例如 team-demo | 必须与 A 一致，区分大小写 |
| 共享库名称 | 自己的库全名，例如 文件传递 | 完全一致 |
| 凭据 | 本人 Client ID 和 API Key | 本人 Client ID 和 API Key，不互发 |
| 官方组件目录 | 同级免填 | 同级免填 |
| 数据目录 | 默认当前用户家目录下 .peer-transfer/ima | 各自独立，换项目设 IMA_HANDOFF_HOME |

项目代号 1–32 位，由英文字母或数字开头，可有短横线。运行时绑定和记录不在 Skill 目录内。重装 Skill 后继续使用原数据目录即可。不要同步两台电脑的数据目录。

## 连接向导

在本 Skill 根目录打开 PowerShell。官方组件在别处时，才使用第一行。路径示例要替换为自己实际位置。

```powershell
$env:IMA_SKILL_DIR = Read-Host '官方 ima-skill 完整目录'
node scripts/ima.cjs doctor
node scripts/selftest.cjs
```

`sdk_ready` 需为真。离线自测使用模拟库，不验证账号。已有官方凭据时可复用其受保护的本机配置。若 `credential_sources_present` 为假，在本机专用终端执行下行，根据遮蔽提示输入；不要将值粘到聊天或命令行。脚本只给当前进程环境赋值，子进程会继承，用完关闭终端。若系统不允许脚本，使用官方的本机配置方式，不修改执行策略。

```powershell
& ./scripts/session.ps1
```

其他系统可从本机密钥管理器注入 `IMA_OPENAPI_CLIENTID` 和 `IMA_OPENAPI_APIKEY`。不要把不同账号的旧变量混用。凭据检测仅代表有来源，权限与有效性以真实接口为准。接着两端分别执行：

```powershell
node scripts/ima.cjs setup
```

精确同名多库时，用 `node scripts/ima.cjs find "共享库全名"` 核对候选，取得库管理员确认的 ID 后，用 `node scripts/ima.cjs bind A team-demo "共享库全名" "已核实的库ID"`。另一端改成 B。绑定成功后不重复执行。切换目标用新的空数据目录，不改原来那份。两端输出的库校验短码相同后再发。

## 一次完整演练

命令中的尖括号表示替换项，不要保留尖括号。只有 send 和 receipt 会往共享库添加内容，会占用相应的存储和接口次数。

A 先执行 `node scripts/ima.cjs sample`。它只在本机创建一个随机命名的无敏感测试文件，返回 path、title 和 sha256。确认后按顺序执行。

| 端 | 命令 | 检查点 |
| --- | --- | --- |
| A | `node scripts/ima.cjs send "<path>"` | 必须返回 verified，记下 title 和 sha256 |
| B | `node scripts/ima.cjs inbox` | 看到 A-to-B 的完整文件名 |
| B | `node scripts/ima.cjs get "<title>" "<sha256>"` | 本地 inbox 保存，摘要与 A 一致 |
| B | `node scripts/ima.cjs receipt "<title>"` | 回执文件也必须 verified |
| A | `node scripts/ima.cjs confirm "<title>"` | 收到 peer_reported_received |

交换 A、B 再做一轮。日常文件保留原文件名。要使用项目筛选时，由使用者在生成文件时采用北京时间命名，例如 `20260101-090000+0800__A-to-B__team-demo__核对单__v01.txt`。inbox 只筛方向和项目相符的 TXT、MD；普通文件用 list 配合 get。文件必须在专用共享库根目录。不要主动下载整个列表。

## 异常和限额

- `220021` 表示当前读取次数受限。脚本按北京时间暂停至次日再判断，实际恢复看服务端，期间不要循环调用或换端刷请求。
- 同名、文件不唯一、身份有变、官方预检不通过都要停。上传按预检、重名核实、创建媒体、COS 上传、入库、回下载验摘要进行。凭据仅交官方 API，COS 由官方助手使用临时授权。包内不含调用者凭据。
- 发送过程异常时先用 verify 核原件。若云端尚未显示，保留本地 sent 记录，稍后只核一次。确认未写入且需要重发时由发送方决定新版本名，禁止删除记录后重跑。接收方若已有同名异内容文件，保留旧件，不覆盖。
- 接收方没有预先获得可信摘要时，get 可以只传文件名，但此时只能报告本地计算值，不能当成与发件方一致。针对重要材料，另行核对 SHA-256 和来源。
- 只支持官方预检通过且不超过本工具 200 MiB 上限的原始文件；不要将不支持的文件伪装成文档。二进制、压缩包可另用 UU 文件互传 Skill。
