<p align="center">
  <img src="docs/banner.svg" width="100%" alt="羽研 Yuyan · Feishu × Codex · 在手机上，继续电脑里的科研对话">
</p>

<p align="center">
  <strong>手机发消息，电脑跑任务，结果回到同一个飞书私聊。</strong>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a>　·　
  <a href="docs/feishu.md">配置飞书</a>　·　
  <a href="#手机端指令">手机端指令</a>　·　
  <a href="docs/guide.md">使用手册</a>　·　
  <a href="docs/feishu.md#排查">常见问题</a>
</p>

## 从上次实验继续

离开工位后，想知道刚才那组消融实验值不值得复测？在安卓飞书里打开 **羽研**，选中电脑上讨论过这组实验的 Codex 对话，直接追问。

> **你**　帮我对比这三组实验，接下来应该优先验证哪一组？
>
> **羽研**　建议先复测 B 组。与基线相比，推理延迟从 120 ms 降到 96 ms，准确率只下降 0.2 个百分点。可以固定验证集，用三个随机种子复测。

<p align="center">
  <img src="docs/workbench.png" width="100%" alt="羽研工作台示例。左侧是项目与对话列表，右侧展示同一条对话中的实验对比表。">
  <br>
  <sub>本机工作台 · 示例使用虚构数据</sub>
</p>

| 你想做什么 | 在羽研里怎么做 |
| :--- | :--- |
| 找回原来的上下文 | 按项目浏览、搜索对话，向前翻阅历史。归档对话只读。 |
| 远程跟进实验 | 总结会话进展、检查日志异常，或让 Codex 给出下一步实验计划。 |
| 选择模型和思考强度 | 通过飞书卡片为当前对话选择模型和可用档位，下轮生效。 |
| 看看本周还能用多少 | 刷新账号返回的剩余额度和重置时间。缺少周额度时显示暂无数据。 |

## 快速开始

**电脑**　Windows · Python 3.11+ · 已登录的 Codex 桌面版或支持 `app-server` 的 CLI<br>
**手机**　安卓飞书 · 可使用企业自建应用的账号

### 1. 启动电脑端

下载并解压仓库，在 Codex 中完成至少一轮对话，随后双击 [start.cmd](start.cmd)。也可以在仓库目录下运行

```powershell
.\start.cmd --cwd "D:\Research"
```

将示例路径换成已有的项目目录。首次启动会创建虚拟环境、安装依赖并打开 [本机工作台](http://127.0.0.1:18765/)。在左侧选中目标对话，核对执行目录。

### 2. 连接飞书

按 [飞书接入指南](docs/feishu.md) 创建飞书企业自建应用，添加机器人，在工作台点「接入飞书」。凭证只填在本机，完成长连接配置后发布应用。

| 飞书后台 | 配置项 |
| :--- | :--- |
| 应用身份权限 | `im:message.p2p_msg:readonly` · `im:message:send_as_bot` |
| 事件配置 | 使用长连接接收 `im.message.receive_v1` |
| 回调配置 | 使用长连接接收 `card.action.trigger`，用于卡片按钮 |

### 3. 在手机上续聊

在工作台生成一次性绑定指令，用本人账号私聊机器人发送。绑定后试一遍

1. 发 `/home`，选择「项目 → 进入 → 切换」。
2. 发 `/status`，确认对话标题、占用情况和权限。
3. 发「只根据这条对话，总结上一次实验的结论」，等待私聊回复。

> [!TIP]
> 电脑需要保持开机、清醒、联网，羽研也要保持运行。电脑主动连接飞书，无需公网 IP、端口转发或手机与电脑连接同一个 Wi-Fi。重启羽研后需重新输入凭证并绑定。

## 手机端指令

| 用途 | 飞书私聊输入 |
| :--- | :--- |
| 打开面板、查看状态和额度 | `/home`　`/status`　`/usage` |
| 找项目、找对话 | `/projects`　`/threads`　`/search 关键词` |
| 按编号选择、翻页 | `/选 1`　`/next`　`/prev` |
| 阅读记录 | `/history`　`/more`　`/archive` |
| 设置模型、强度、恢复跟随 | `/model`　`/effort`　`/model auto` |
| 总结进展、检查异常、规划实验 | `/progress`　`/check`　`/plan` |
| 管理权限、停止飞书任务 | `/权限`　`/只读`　`/stop` |

[完整指令表](docs/guide.md#使用方式) · [按钮没有反应时如何排查](docs/feishu.md#排查)

## 访问范围

**默认只读。** 绑定账号能浏览本机当前 Codex 账号可见的项目、对话和归档。需要编辑文件时，发 `/权限` 核对实际目录并确认工作区写入。切换对话会恢复只读。

> [!WARNING]
> [可选的完整访问](docs/feishu.md#完整访问)允许飞书任务联网、执行命令并读写工作区外的文件。请仅在可信的个人电脑上使用，限制应用可用范围，妥善保管绑定指令。不要把本机工作台暴露到公网。

- **原对话被占用**　桌面端可能在任务结束后继续持有写入锁。先关闭该对话，再发 `/status`。如果仍被占用，保存工作后完全退出桌面客户端，保持羽研运行。确认消息未提交后再手动重发。
- **数据流向**　网页仅监听本机回环地址。私聊消息、请求查看的历史和机器人回复会经过飞书。任务内容会交给本机配置的 Codex 服务，并进入原对话历史。

<details>
<summary><strong>开发与测试</strong></summary>

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

[工作台与 API](bridge/server.py) · [飞书事件](bridge/feishu.py) · [卡片菜单](bridge/mobile.py) · [Codex 通信](bridge/codex.py) · [测试](tests/)

前端使用原生 HTML、CSS 和 JavaScript，无需 Node 构建。测试使用模拟飞书事件。检测到 Codex 后，还会用独立的临时会话和本地固定响应服务测试续聊。

</details>

---

<sub>羽研是独立的个人项目，与飞书及 OpenAI 无官方隶属关系。</sub>
