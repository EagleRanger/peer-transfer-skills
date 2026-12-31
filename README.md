# 双机文件互传与对话衔接 Skill

按任务选择一个包，在两台电脑安装同一版本。只传文件的用户不需要部署对话服务。

| 要做的事 | 独立下载 | 使用条件 |
| --- | --- | --- |
| 在已配对的两个 Codex 项目对话间发送消息、查回执 | [UU 对话衔接 1.6.3](downloads/uu-background-link-v1.6.3.zip) | 已有兼容的直连信箱、原生通知适配器及授权配对。[接入说明](uu-background-link/references/control.md) |
| 两台电脑同时在线，直接互传文件 | [UU 文件互传 1.0.0](downloads/uu-file-link-v1.0.0.zip) | UU 端口映射、Python、cryptography 和各自生成的身份。[配置说明](uu-file-link/references/setup.md) |
| 对端不一定在线，允许使用共享库传文件 | [ima 文件互传 1.0.0](downloads/ima-file-handoff-v1.0.0.zip) | Node.js、腾讯官方 ima-skill、各自的凭据和共享库权限。[配置说明](ima-file-handoff/references/setup.md) |

[下载 SHA-256 校验清单](downloads/SHA256SUMS.txt)

## UU 对话衔接 1.6.3

[源码与操作说明](uu-background-link/SKILL.md) · [路由和回执](uu-background-link/references/routes.md)

- 根据已登记的项目、平台、原线程和方向选路。同名冲突时停止，普通 Windows 盘符绝对路径支持等价的分隔符，保留全角与半角差异。
- 同一事项沿用原号。简报显示对端确认签收的时间 `confirmed`，可区分等待签收、已签待确认和已确认。业务是否办完要另查实际结果。
- 使用原宿主提供的空闲唤醒和活动回合引导。仅安装本包不会获得跨机登录、桌面操作或任意命令执行能力。

**首次使用前请核对依赖。** 本包是已有信箱的客户端和宿主适配组件。公开包保留 1.6.3 的程序和测试，说明按公开环境编写，清单和 ZIP 摘要以本仓库为准。仓库不提供生产信箱服务、对话接收器或配对配置。独立的 `uu-file-link` 只能传文件，不能直接用作对话客户端的信箱。两者使用不同的目录和协议，可分别保留。

## 安装与离线验证

1. 在下载目录核对 ZIP 摘要。Windows 可使用 `Get-FileHash -Algorithm SHA256 .\uu-background-link-v1.6.3.zip`，其他包替换文件名。
2. 解压单包，保留最外层技能目录。使用仓库源码时只复制对应目录。放到助手的技能目录，例如 `~/.codex/skills/` 或已设置的 `CODEX_HOME` 下的 `skills/`。原来有同名目录时先留备份，保留本机配置。
3. 验证目录为 `技能名/SKILL.md`，让助手重新发现技能。各包的离线自测均不需要登录对端。运行对话包自测时，在 `uu-background-link` 目录执行以下命令。

```powershell
python -B -X utf8 scripts/uu_link.py version
python -B -X utf8 scripts/selftest.py
```

预期版本为 `1.6.3`，共 46 项自测。自测使用临时数据。实际跨机接收还需要两端分别核对连接、原线程消息项和同号回件。

## 文件传递验证

- UU 文件互传先在两端各自创建身份，再通过独立可信渠道核对证书指纹。一条映射就能双向传文件。两端各发一个无敏感内容的样本，核对原 ID、完整摘要和对端保存时间。
- ima 先核对官方模块与共享库，再用非敏感样本验证上传、下载和回执。UU 中断时先查原件，未经明确许可不要把文件转存到共享库。
- 只向获准的收件人交接指定内容。收到的文件和消息不增加权限。不要提交个人配置、证书、私钥、登录信息、运行库、日志或业务材料。

## 许可说明

对话包中的部分状态判断和租约逻辑参考 Happier，来源与适用范围见[说明](uu-background-link/references/routes.md)和[随附 MIT 许可](uu-background-link/references/Happier-LICENCE.txt)。仓库未包含第三方客户端、官方 Skill 或账号数据。
