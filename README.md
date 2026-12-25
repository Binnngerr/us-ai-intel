# 美股 AI · 显卡 · 科技每日情报时间轴系统 V2

基于 **RSS / 官方 API（精确北京时间）+ Scrapling（正文补抓）+ Gemini / DeepSeek（双通道 A/B 对比 + 增量缓存）** 的本地自动化情报系统。

## V2 核心升级

1. **增量缓存 + 后台 15 分钟自动轮询**：SQLite（`event_cache`）记住已分析过的新闻，每 15 分钟静默扫描 15 个公开信源时，**只对新增新闻调用大模型**，老新闻直接复用，极大省钱。
2. **精确 Token 与费用统计**：每次运行与本月/今日累计都会统计输入/输出 Token 数以及人民币/美元估算成本（DeepSeek 自动按北京时间峰谷时段半价计算）。
3. **Gemini vs DeepSeek 同批 A/B 对比 + 一键切换默认引擎**：网页右上角「⚙️ 模型与定时设置」可同时保存两个 API Key；点击「⚖️ 双模型对比」即可用同一批高优新闻对比标题质量、美股点评和真实费用，并一键设为默认。
4. **每条新闻「📋 复制深挖包」**：看到感兴趣的新闻点一下，自动用 Scrapling 补抓原文并拼好专业美股研报提示词，直接 `Ctrl+V` 发给 Gemini 网页版/手机版写深度长文（**0 API 费用**）。
5. **一键静默启动 & 开机自启**：双击根目录 [一键启动.bat](一键启动.bat) 会在后台**无黑框静默启动**并自动打开浏览器 `http://127.0.0.1:8765`（关闭浏览器后后台仍继续自动轮询与飞书推送）。
   - 双击 [设置开机自启.bat](设置开机自启.bat)：开机登录自动在后台静默运行，不弹黑框、不占任务栏。
   - 双击 [取消开机自启.bat](取消开机自启.bat)：移除开机自启快捷方式。
   - 双击 [停止后台服务.bat](停止后台服务.bat)：立即停止后台运行的服务。
   - 后台运行日志保存在 `data/server.log`（超过 2 MB 自动截断）。

## 命令行常用操作

```powershell
cd "d:\软件\gemini antigravity\反重力项目\数据搜集分析系统"

# 启动本地服务（默认每 15 分钟后台增量更新）
.\.venv\Scripts\python.exe main.py serve

# 手动运行一次增量采集（老新闻直接命中缓存）
.\.venv\Scripts\python.exe main.py run --hours 24

# 忽略缓存强制全量重分析
.\.venv\Scripts\python.exe main.py run --hours 24 --force

# 运行 Gemini vs DeepSeek 同批对比（默认 12 条）
.\.venv\Scripts\python.exe main.py compare --sample 12

# 查看当前 API 配置、飞书推送状态、缓存条数与本月累计费用
.\.venv\Scripts\python.exe main.py status

# 向已配置的飞书机器人发送测试卡片
.\.venv\Scripts\python.exe main.py feishu-test

# 立即将最新一期的重点情报速览卡推送到飞书
.\.venv\Scripts\python.exe main.py feishu-push
```

## 飞书手机推送（3 步接入，安卓/iOS 秒达）

1. **电脑端飞书**左上角 `+` → 创建群组（不选其他人，建一个自己的单人群）。
2. 进入该群 → 右上角群设置 `···` → **群机器人** → **添加机器人** → **自定义机器人** → 复制 **Webhook 地址**。
3. 打开本系统网页右上角 **「⚙️ 模型 / 定时 / 飞书设置」** → 填入 Webhook 地址（如启用了签名校验再填 Secret）→ 点 **「📤 发送测试消息」** → 确认手机收到卡片后点 **「保存设置」**。

- 默认推送门槛为 `high`（仅高影响 + SEC EDGAR / 美联储官方公告）。
- 自动去重：SQLite `pushed_events` 表记住已推送链接，绝不重复推送。
- 自动防刷屏：单次新增 1~3 条逐条发送彩色交互卡片；超过 3 条自动合并为 1 张精选速览卡。

## 可选：手机看完整暗黑时间轴（PWA + 局域网 / GitHub Pages）

### 方式 1：家里同 Wi-Fi 立刻用（无需上传 GitHub）
1. 首次使用右键双击 [开放手机局域网访问(右键管理员运行).bat](开放手机局域网访问(右键管理员运行).bat) → **以管理员身份运行**（放行 Windows 防火墙 TCP 8765 端口）。
2. 手机连同一个 Wi-Fi，用浏览器打开 `http://<你的电脑局域网IP>:8765`（运行 `python main.py status` 或点网页设置即可看到准确地址）。
3. 在手机浏览器菜单点 **「添加到主屏幕」**，桌面会生成深色发光图标，点开即全屏 App 体验。
4. 飞书推送的每张卡片底部也会自动带上 **「🌐 完整时间轴」** 按钮，点一下直达手机网页。

### 方式 2：电脑关机 & 出门 4G/5G 也能 24 小时推送并查看（GitHub Actions + Pages）

项目已附带 [`.github/workflows/intel_feishu.yml`](.github/workflows/intel_feishu.yml)：
1. 将本项目上传到一个 **GitHub 仓库**（建议私有仓库；如需免费开启 GitHub Pages，公开仓库免付费，`.env` 与 `data/*.db` 已被 `.gitignore` 忽略不会被上传）。
2. 在仓库 `Settings → Secrets and variables → Actions` 中填入 `FEISHU_WEBHOOK_URL`（以及可选的 `FEISHU_SECRET`、`DEEPSEEK_API_KEY`、`GEMINI_API_KEY`、`LLM_PROVIDER`、`FEISHU_MIN_IMPACT`、`TIMELINE_PUBLIC_URL`）。
3. 在仓库 `Settings → Pages` 中将 `Source` 选为 `GitHub Actions`。
4. 之后每 30 分钟会自动在云端运行轻量抓取（通过 `actions/cache` 保留 `data/intel.db` 去重与缓存）、推送新重点消息到飞书，并自动更新你的专属手机暗黑时间轴网址。

## 配置文件说明

复制 `.env.example` 为 `.env`（或直接在网页「⚙️ 模型 / 定时 / 飞书设置」中填写，Key 仅保存在本地 `.env`）：
- `LLM_PROVIDER`: `gemini` | `deepseek` | `auto`
- `POLL_INTERVAL_MINUTES`: 后台增量轮询间隔（分钟，`0` 表示关闭，推荐 `15`）
- `GEMINI_API_KEY` / `GEMINI_MODEL`（默认 `gemini-3.5-flash-lite`）
- `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL`（默认 `deepseek-chat`）
- `FEISHU_ENABLED`: `1`（开启）| `0`（暂停）
- `FEISHU_WEBHOOK_URL` / `FEISHU_SECRET`（可选签名密钥）
- `FEISHU_MIN_IMPACT`: `high` | `medium` | `all`
- `FEISHU_MAX_PER_RUN`: 单张速览卡最多展示条数（默认 `10`）
