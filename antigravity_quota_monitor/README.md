# Google Antigravity Gemini 额度重置监控脚本（飞书机器人推送）

轻量级、**零第三方依赖**（仅使用 Python 标准库）的监控脚本，定时抓取 [ResetGemini Antigravity Quota](https://resetgemini.com/antigravity-quota/) 页面，追踪最新的 Gemini 全量额度重置动态与历史间隔统计，并通过飞书自定义群机器人推送卡片或文本通知。

## 核心功能

1. **精准抓取与解析**：
   - 解析最新一次全量重置时间戳（自动换算 **UTC 与北京时间**）、距今天数、历史重置列表及历史平均间隔天数（同时支持从历史记录回退计算平均间隔）。
   - 解析失败或网络异常时，**绝不误报为新重置**：默认静默写入 `monitor.log`，也可按需开启 `ALERT_ON_ERROR=1` 发送带冷却防刷屏的异常告警。
2. **粗略概率 / 窗口估算**：
   - 根据 `距上次重置天数 / 历史平均间隔` 给出分段参考概率区间（5% ~ 90%）与关注窗口提示。
   - 每条消息均醒目标注：**「官方不定期公告，仅供参考」**。
3. **本地 `state.json` 状态去重**：
   - **发现新的全量重置时**（仅当页面时间戳严格晚于已记录时间，防止 CDN 缓存回滚误报）：立刻推送飞书提醒，包含 UTC/北京时间、**本次是否影响周刷新时间说明**（自动解析官方公告原文）及官方原帖链接。
   - **未发现新重置时**：每天按北京时间仅发送 **1 次每日简报**（当前已间隔天数 + 历史平均间隔 + 参考概率区间 + 近期历史记录）；同一天重复运行自动跳过，不刷屏。
4. **安全配置 & 本地试跑**：
   - 通过环境变量 `FEISHU_WEBHOOK_URL` 读取 Webhook（支持从同目录 `.env` 自动加载，代码内零硬编码），并兼容飞书「签名校验 (`FEISHU_SECRET`)」。
   - 支持 `--dry-run` 本地试跑打印完整推送内容，不发飞书也不改写 `state.json`。

## 目录结构

```text
antigravity_quota_monitor/
├── monitor.py       # 主监控脚本（仅依赖 Python 3.9+ 标准库）
├── test_monitor.py  # 单元测试
├── .env.example     # 环境变量模板
├── .gitignore       # 忽略 .env / state.json / monitor.log
└── README.md        # 使用与定时任务配置说明
```

## 快速上手

### 1. 配置飞书群机器人 Webhook

复制 `.env.example` 为 `.env`，填入你的飞书自定义群机器人 Webhook 地址：

```powershell
cd "d:\软件\gemini antigravity\反重力项目\数据搜集分析系统\antigravity_quota_monitor"
Copy-Item .env.example .env
```

编辑 `.env`：

```dotenv
FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/你的真实token
# 若机器人启用了签名校验则填写，否则留空
FEISHU_SECRET=
# interactive（推荐卡片）或 text（纯文本）
FEISHU_MSG_TYPE=interactive
# 解析失败是否推送飞书告警：0=仅写日志（默认），1=发告警（6小时冷却）
ALERT_ON_ERROR=0
```

> 也可以不创建 `.env`，直接在操作系统环境变量中设置 `FEISHU_WEBHOOK_URL`。

### 2. 本地试跑（`--dry-run`，不发消息、不改状态）

```powershell
# 默认试跑（首次无 state.json 时将预览“最新全量重置”通知）
python monitor.py --dry-run

# 预览“每日简报”内容
python monitor.py --dry-run --force-brief

# 预览“发现新的全量重置”通知内容
python monitor.py --dry-run --simulate-new-reset

# 预览纯文本格式及完整飞书 JSON 请求体
python monitor.py --dry-run --force-brief --format text --show-payload
```

### 3. 正式运行

```powershell
# 如果不想把“已知道的历史重置”推成第一条通知，可先静默初始化 state.json：
python monitor.py --init-state

# 正式运行一次（发现新重置立刻推；无新重置则发送今日简报）
python monitor.py
```

### 4. 运行单元测试

```powershell
python -m unittest test_monitor.py -v
```

---

## 云端 24 小时运行（推荐：GitHub Actions，独立飞书群不混发）

仓库已附带独立工作流 [`.github/workflows/antigravity_quota_monitor.yml`](../.github/workflows/antigravity_quota_monitor.yml)：

- **海外节点直连**：直接访问 `resetgemini.com`，免代理、不弹黑框、电脑关机也 24 小时运行。
- **独立飞书群通道**：读取专属 Secret `ANTIGRAVITY_FEISHU_WEBHOOK_URL`（以及可选 `ANTIGRAVITY_FEISHU_SECRET`），**完全不与主项目的 `FEISHU_WEBHOOK_URL` 混发**。
- **智能频率**：每小时第 5 分钟巡检一次 + `DAILY_BRIEF_HOUR=9`：
  - 发现官方新全量重置：**1 小时内随时秒推**（绿色卡片）；
  - 未发现新重置：**每天北京时间 09:05 左右仅推 1 次每日简报**（蓝色卡片），其余时段静默跳过，并用 `actions/cache` 持久化 `state.json` 去重。

### 配置步骤（3 分钟完成）

1. **新建独立飞书群机器人**：在飞书里建一个单独接收额度提醒的群 → 群设置 → 群机器人 → 添加自定义机器人 → 复制 Webhook 地址（如开启签名校验，顺便记下密钥）。
2. **添加 GitHub Secret**：打开仓库页面 `Settings → Secrets and variables → Actions → New repository secret`：
   - Name: `ANTIGRAVITY_FEISHU_WEBHOOK_URL`，Value: 填入上面复制的 Webhook 地址
   - *(可选)* Name: `ANTIGRAVITY_FEISHU_SECRET`，Value: 填入签名校验密钥
3. **推送代码并一键测试**：
   - 将 `antigravity_quota_monitor/` 和 `.github/workflows/antigravity_quota_monitor.yml` 推送到 GitHub。
   - 打开仓库 `Actions` → 左侧选择 **Antigravity Quota Monitor -> Feishu** → 点击右侧 **Run workflow**：
     - 选 `dry-run`：仅在日志中试跑预览，不发飞书；
     - 选 `force-brief`：立即向你的独立飞书群发一张每日简报卡片，确认推送正常；
     - 选 `init-state`：静默记录当前已知最新重置（之后仅在出现更新的重置或每天 09:05 简报时推送）。

---

## 本地定时任务配置（可选，每天早上 09:00 运行）

> 以下仅提供配置命令与操作步骤，脚本及本指南不会擅自修改你的系统计划任务。

### 方案 A：Windows 任务计划程序（命令行一键创建）

先确认本机 `python.exe` 绝对路径（在 PowerShell 中运行 `(Get-Command python).Source` 查看，例如 `C:\Users\HP\AppData\Local\Programs\Python\Python311\python.exe`，或使用项目虚拟环境 `d:\软件\gemini antigravity\反重力项目\数据搜集分析系统\.venv\Scripts\python.exe`）。

#### 方式 1：使用 `schtasks` 命令（推荐在 PowerShell 中复制执行）

```powershell
$PythonExe = (Get-Command python).Source
$ScriptPath = "d:\软件\gemini antigravity\反重力项目\数据搜集分析系统\antigravity_quota_monitor\monitor.py"

schtasks /Create `
  /TN "AntigravityQuotaMonitor" `
  /TR "`"$PythonExe`" `"$ScriptPath`"" `
  /SC DAILY `
  /ST 09:00 `
  /F
```

常用管理命令：

```powershell
# 查看任务状态
schtasks /Query /TN "AntigravityQuotaMonitor" /V /FO LIST

# 手动立即触发一次测试
schtasks /Run /TN "AntigravityQuotaMonitor"

# 删除该计划任务
schtasks /Delete /TN "AntigravityQuotaMonitor" /F
```

#### 方式 2：Windows 任务计划程序图形界面（可配置“错过补跑”与“不弹黑框”）

1. 按 `Win + R`，输入 `taskschd.msc` 回车打开「任务计划程序」。
2. 右侧点击 **创建任务…**（建议用「创建任务」而非基本任务，选项更完整）。
3. **常规** 选项卡：
   - 名称填 `AntigravityQuotaMonitor`
   - 若不想弹出命令行黑框，可把程序改为 `pythonw.exe`（与 `python.exe` 同目录，日志仍自动写入 `monitor.log`）。
4. **触发器** 选项卡 → **新建**：
   - 开始任务：`按预定计划` → 选择 **每天**，开始时间设为 `09:00:00`。
5. **操作** 选项卡 → **新建**：
   - 程序或脚本：填入 `pythonw.exe`（或 `python.exe`）的完整路径
   - 添加参数：`"d:\软件\gemini antigravity\反重力项目\数据搜集分析系统\antigravity_quota_monitor\monitor.py"`
   - 起始于（可选）：`d:\软件\gemini antigravity\反重力项目\数据搜集分析系统\antigravity_quota_monitor`
6. **设置** 选项卡：
   - 勾选 **如果过了计划开始时间，立即启动任务**（电脑 9 点未开机时，开机后会自动补跑）。
7. 点击 **确定** 保存即可。

> **进阶提示（更快捕捉突发全量重置）**：如果你希望官方刚宣布全量重置就能在 1 小时内收到提醒，同时每天仍只收 1 次简报：
> 1. 在 `.env` 中设置 `DAILY_BRIEF_HOUR=9`；
> 2. 将计划任务频率改为每小时触发一次（`schtasks` 加 `/SC HOURLY`）。
> `state.json` 会保证**新重置随时秒推，无重置时每天 09:00 后仅发 1 次简报**。

---

### 方案 B：Linux / macOS / WSL 使用 `crontab`

在终端运行 `crontab -e`，添加以下一行（假设系统时区为 `Asia/Shanghai`；若服务器为 UTC 时区，北京时间 09:00 对应 `0 1 * * *`）：

```cron
# 服务器为北京时间 (Asia/Shanghai) 时每天 09:00 运行
0 9 * * * /usr/bin/python3 /path/to/antigravity_quota_monitor/monitor.py >> /path/to/antigravity_quota_monitor/cron.log 2>&1

# 若服务器为 UTC 时区（对应北京时间 09:00）：
# 0 1 * * * /usr/bin/python3 /path/to/antigravity_quota_monitor/monitor.py >> /path/to/antigravity_quota_monitor/cron.log 2>&1
```

## 常用命令行参数一览

| 参数 | 说明 |
| :--- | :--- |
| `--dry-run` | 本地试跑并打印内容，不请求飞书，不修改 `state.json` |
| `--force-brief` | 忽略当日已发标记，强制生成/推送每日简报 |
| `--simulate-new-reset` | 仅配合 `--dry-run` 使用，预览“发现新重置”通知模板 |
| `--init-state` | 静默抓取当前最新重置时间戳写入 `state.json`，不推送飞书 |
| `--format interactive\|text` | 临时指定消息格式（卡片 / 纯文本） |
| `--show-payload` | 配合 `--dry-run` 打印完整飞书 JSON 请求体 |
| `--verbose` | 输出更详细的调试日志 |
