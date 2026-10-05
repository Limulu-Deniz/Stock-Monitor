# 我的美股监控台

每个交易日自动更新的美股监控页：**技术面、情绪面一页看完**，旁边附一个**按交易风格分板块的学习中心**——边盯盘，边学专业知识。

纯静态页面 + GitHub Actions + GitHub Pages：不用服务器，不用 API Key，不花钱。

> ⚠️ 仅供学习研究，不构成任何投资建议。页面上的指标和评分描述的是**历史价格的状态**，不是预测。
> 下面的截图用的是**程序生成的模拟数据**（页面顶部有“演示数据”横幅），与真实行情无关。

![总览（演示数据）](docs/screenshot-overview.png)

## 里面有什么

| 页面 | 内容 |
| --- | --- |
| **总览** | 恐惧与贪婪指数（本站自算 + CNN 官方读数对照）· 市场环境（多头/震荡/空头）· VIX 与期限结构 · 指数 / 股指期货 / 利率 / 商品 / 加密 · 11 个行业板块强弱 · 利率与信用利差 · 大盘新闻与标题情绪 · 未来 45 天的 FOMC / 期权到期 / 休市日历 · Reddit 讨论热度 · **今日一课** |
| **自选股** | 每只股票有**日内 / 短线 / 长线**三套 −100~+100 评分，**每个分数都能展开看“为什么”**；趋势标签、韦恩斯坦阶段、Minervini 趋势模板 8 条、周线共振、关键价位梯（枢轴点 / 昨高昨低 / 20 日 / 52 周）、K 线 + 成交量 + RSI + MACD 图（悬停看数值）、个股新闻与标题情绪 |
| **信号** | 今天触发了哪些事件（突破、放量、跳空、均线穿越、布林挤压……按股票分组、按重要性排序）· 涨跌榜 · 信号相对上一交易日的变化（翻转 / 连续同向） |
| **学习中心** | **9 个板块**：基础必修 · 日内交易 · 短线/波段 · 长线 · 期权 · 风控与交易心理 · 情绪与行为金融 · 量化与回测 · 宏观与板块轮动。每个板块是“入门 → 进阶 → 高级”的学习路径。**21 节站内课程可以直接在页面里学**（原创讲解 + 小测验 + 对应的练习，进度自动记录），每节课还指向对应的名校 / 平台课程；另有 69 个外部资源（名校公开课、Coursera/edX、监管与交易所教育、YouTube 频道、经典书籍）和 40 多个概念速查 |
| **方法与说明** | 评分与指数的算法、数据来源与局限 |

学习中心和行情是联动的：当天出现“放量突破”，今日一课就讲相对成交量；VIX 飙升、情绪极端、市场环境转空、3 天内有 FOMC 时，推荐的资源会跟着变。勾选“已学”的进度保存在你自己的浏览器里，可导出备份。

页面特性：深色 / 浅色（跟随系统）· 涨跌配色可切换（绿涨红跌 / 红涨绿跌 / 蓝红色盲友好）· 手机可用 · 所有涨跌都带 ▲▼ 符号，不只靠颜色 · 单个 HTML 文件，没有第三方脚本、统计或字体。

<table>
<tr>
<td width="60%"><img src="docs/screenshot-detail.png" alt="个股详情：K 线、量、RSI、MACD（演示数据）"></td>
<td width="40%"><img src="docs/screenshot-mobile.png" alt="手机上的总览（演示数据）"></td>
</tr>
</table>

![自选股（演示数据）](docs/screenshot-watchlist.png)
![学习中心（演示数据）](docs/screenshot-learn.png)

## 怎么看到页面

每次运行都会生成一个单文件的 `index.html`。有两种看法，选适合你的：

### 方式 A：发布到 GitHub Pages（打开网址就能看，手机也方便）

1. **开启 Pages**：仓库 **Settings → Pages → Build and deployment → Source** 选 **GitHub Actions**。
2. **手动跑一次**：**Actions → 每日更新 → Run workflow**。大约 1~2 分钟后，运行页面里的 `deploy` 任务会给出站点网址。
3. **打开网址**：`https://<你的用户名>.github.io/<仓库名>/`。之后每个交易日自动更新，不用再管。

> ⚠️ **前提**：仓库是公开的，或者你的账号是 GitHub Pro / Team / Enterprise（**私有仓库的 Pages 是付费功能**，免费账号的私有仓库在 Settings 里看不到这个选项）。
> ⚠️ **可见范围**：Pages 站点是**任何人都能访问**的，即使仓库是私有的（Enterprise Cloud 的私有 Pages 除外）。`config.toml` 里的自选股也会因此公开——只放你不介意公开的代码。

没开 Pages 时，`deploy` 任务会自动跳过并在运行页面上留一条说明，不会每天报红。

### 方式 B：不开 Pages，下载页面（私有仓库 + 免费账号用这个）

每次运行都会把页面存成名叫 `site` 的运行产物（保留 14 天）：**Actions → 点开某次“每日更新” → 页面底部 Artifacts → 下载 `site`**，
解压后双击 `index.html` 就能看。单文件、不联网也能打开；学习进度保存在浏览器本地。日报摘要也显示在每次运行的摘要页里。
也可以在自己电脑上直接运行（见下面“在自己电脑上运行”）。

### 方式 C：部署到 Vercel（私有仓库 + 免费账号也能有网址）

思路：数据在 GitHub Actions 里抓（已验证能连上数据源），生成好的页面由 Actions 用 Vercel CLI 直接推到 Vercel。
**Vercel 不需要访问你的私有仓库**；每次运行（定时、手动、或你推送了 `config.toml` / `content/` / 代码）都会自动更新线上页面，一般 1~2 分钟生效。

一次性设置：

1. 注册 [Vercel](https://vercel.com)（Hobby 免费档即可），新建一个空项目：Framework 选 **Other**，不用连接 Git、不用填构建命令。
2. 拿到三个值：**VERCEL_TOKEN**（vercel.com/account/tokens 新建）、**VERCEL_ORG_ID**（账号设置页的 Your ID）、**VERCEL_PROJECT_ID**（项目 Settings → General → Project ID）。
   也可以在本机执行 `npx vercel link`，值在生成的 `.vercel/project.json` 里（`orgId`、`projectId`）。
3. 仓库 **Settings → Secrets and variables → Actions → New repository secret**，添加上面三个同名 secret。
4. **Actions → 每日更新 → Run workflow**。运行摘要页会写出部署地址。

没配这三个 secret 时这一步完全不会执行。仓库里的 `vercel.json` 关掉了 Vercel 自己的 Git 构建，避免它把仓库根目录当网站重复部署。

> ⚠️ Vercel 的网址是公开可访问的（只是不好猜，且页面带 `noindex`，不会被搜索引擎收录）。Hobby 档不提供给生产域名加密码的功能；
> 想真正私密，需要在前面加一层登录（例如 Basic Auth 中间件）或升级 Vercel Pro。需要的话可以再加。
> Hobby 条款不允许商业用途；以后做公开的商业版本需要 Pro 或自建。

### 实时行情（部署到 Vercel 时自动生效）

页面打开后，**价格、涨跌幅每隔约 15 秒自动刷新**（自选股表、指数/期货/商品/加密卡片、VIX；盘前盘后会多显示一行延长时段价格；休市时降为每 5 分钟）。
右上角的小圆点显示状态：“实时 hh:mm:ss”表示在刷新，“快照数据”表示没有实时接口（比如你直接打开了下载的 `site` 文件，或部署在 GitHub Pages 上）。

原理：浏览器不能直接请求 Yahoo（没有 CORS），所以 `deploy/api/quote.js` 这个 Vercel Function 在服务端取价，并用 10 秒的边缘缓存合并所有访客的请求——不管开多少个窗口，对 Yahoo 都是每 10 秒一轮。`deploy/api/quote.test.js` 里有它的测试（CI 会跑）。

需要知道的限制，请不要把它当成交易依据：
- 数据来自 Yahoo 的**免费接口**，美股通常接近实时，但**没有任何延迟或可用性承诺**；它也可能对 Vercel 的服务器限流。出问题时页面会自动退回快照数据，状态点会显示原因。
- **只有价格和涨跌幅是实时的**。评分、指标、K 线图、新闻基于上一次生成的页面；盘中每小时自动重建一次（13:07~21:07 UTC，工作日），收盘后再重建一次。
- 想要真正的逐笔实时，需要付费行情源（如 Polygon、Alpaca 的实时行情），那是另一个量级的成本与授权。

### 几个需要知道的事

- **定时任务只在默认分支上运行。** 如果默认分支名字很难看（比如 `claude/…`），可以在 Settings → Branches 里把它改名成 `main`，工作流会照常运行。
- **公开仓库 60 天没有任何活动时，GitHub 会自动停用定时任务。** 每日快照的提交通常能让它保持活跃，但这一点没有保证；如果哪天发现停了，到 Actions 页面点一下 Enable 就行。
- **私有仓库有 Actions 分钟数额度**（免费账号每月 2000 分钟）。每次运行约 1~2 分钟，每个交易日约 11 次，一个月大约 300~400 分钟，在 2000 分钟额度内。
- 每个交易日跑多次：**12:47 UTC**（盘前简报）、**13:07~21:07 UTC 每小时一次**（盘中刷新评分、指标和新闻）、**22:23 UTC**（收盘后复盘，当天快照在这一次写入）。想改时间，编辑 `.github/workflows/daily.yml` 里的 `cron`（UTC 时间；刻意避开整点，整点最容易被延迟）。美国夏令时与冬令时相差一小时，这两个时间在两种情况下都在收盘之后 / 开盘之前。
- 失败了会怎样：基准（SPY）或自选股**全部**没抓到时，这次任务会变红并给你发邮件，线上页面保持上一次的内容；单个代码没抓到只会降级（用缓存并标“旧数据”，或跳过并在页面顶部写明）。
  页面上某块数据是空的？到 **Actions → 数据源体检 → Run workflow**，会逐个试各数据源并告诉你哪个连不上。

## 改成你自己的

**自选股、风格、配色** —— 编辑 [`config.toml`](config.toml)，提交即可（推送后会自动重新生成页面）：

```toml
watchlist = [
  { symbol = "NVDA", name = "英伟达", group = "AI 与半导体", style = "swing" },
  { symbol = "V",    name = "维萨",   group = "金融与价值", query = "Visa stock" },
]

[general]
styles = ["swing", "long"]   # 你主要玩的风格：day 日内 / swing 短线 / long 长线（影响学习推荐的排序）

[display]
price_colors = "us"          # us 绿涨红跌 / cn 红涨绿跌 / cb 蓝红
```

`symbol` 必填；`name`、`group`、`style`、`query`（新闻搜索词，代码容易重名时用）可选；最多 80 只，越多越慢也越容易被数据源限流。
指数、板块、宏观品种有内置默认值，需要时可以用 `[market]` 覆盖。写错了会得到明确的中文报错，指出是哪一行。

**可选：高收益债信用利差** —— 去 [FRED](https://fred.stlouisfed.org/docs/api/api_key.html) 免费申请一个 API key，
加到仓库的 **Settings → Secrets and variables → Actions → New repository secret**，名字叫 `FRED_API_KEY`。
不加也完全能用，只是总览里少一行“高收益债信用利差”，情绪指数的“垃圾债需求”分项改用 HYG 对 IEF 的表现估算。

**学习内容** —— 编辑 [`content/`](content) 下的 TOML：

- `lessons.toml`：**站内课程**（正文用极简 Markdown，每节带小测验、延伸资源 `refs`，可选的 YouTube 视频 `[[lesson.video]]`）
- `tracks.toml`：板块（名称、简介、你会学到什么、现实检验、规则提示）
- `courses.toml`：资源（标题、机构、类型、难度、成本、网址、一句话理由、挂靠的板块和知识点标签）
- `glossary.toml`：概念速查（一句话、公式、怎么读、常见误区、延伸阅读）

加载时会严格校验（标签、板块 id、难度、成本、网址必须是 https、测验答案序号、视频 id、`refs` 是否存在），写错了会告诉你是哪一条出的问题。
`verified = "日期"` 只应该写在你**亲自打开确认过**网址和内容的条目上；没写的会由每周的“链接体检”检查能否访问，确认失效（404/410）的会在页面上标出“链接可能已失效”。

## 在自己电脑上运行

需要 Python 3.11+。

```bash
pip install -r requirements.txt

# 不联网，用模拟数据看看页面长什么样（页面会标注“演示数据”）
python -m stockmonitor build --demo --out site
open site/index.html            # Windows 用 start，Linux 用 xdg-open

# 抓真实数据（需要能访问 Yahoo Finance / FRED 等；偶尔会被限流，重试一下即可）
python -m stockmonitor build --out site

python -m stockmonitor check-sources      # 试一下各数据源能不能连上（页面上某块数据是空的时用）
python -m stockmonitor check-links        # 检查学习资源的链接
pip install -r requirements-dev.txt && python -m pytest    # 跑测试
```

`build` 会在输出目录里生成 `index.html`（单文件页面）、`report.json`（全部分析结果，方便你二次开发）和 `digest.md`（日报摘要，Actions 里会显示在运行摘要页）。

## 数据来源与限制

| 数据 | 来源 | 说明 |
| --- | --- | --- |
| 日线行情 | Yahoo Finance chart 接口（非官方） | 没有 SLA，可能限流或改格式；失败时退回缓存并标注“旧数据”。未复权收盘价（含拆股调整，不含分红调整） |
| 利率（10 年期、2 年期、10Y−2Y 利差） | 美国财政部日收益率曲线（官方 CSV，免密钥） | 通常滞后 1 个交易日 |
| 高收益债信用利差 | FRED（美联储圣路易斯分行） | FRED 网站在 GitHub 的服务器上经常连不上，需要免费的 API key 才能稳定获取（见上面“可选：高收益债信用利差”）；没有时“垃圾债需求”分项改用 HYG 对 IEF 的表现估算 |
| 新闻标题 | Yahoo Finance RSS，失败时回退 Google News RSS | 只取标题、来源、时间、链接；情绪用词典法打分，不懂语境 |
| CNN 恐惧与贪婪 | CNN（非官方接口） | 仅作对照，失败自动忽略 |
| Reddit 讨论热度 | ApeWisdom | 只代表关注度，不代表看多看空 |
| FOMC 日程 | 美联储官网 | 2026 年日程已核对 |

这些都是免费公开接口，**没有可用性承诺**，数据可能延迟、缺失或有误。日线数据看不到盘中走势，日内交易请结合分时图与盘口。

## 评分怎么算

三套评分都是“因子 × 权重”的加总，页面上每个分数都能展开看每一项的读数与加减分：

- **日内**：收盘位置 · 涨跌幅/ATR · 放量确认 · 缺口 · 前日高低点
- **短线**：趋势（EMA8/21、50 日线）· 动量（MACD、RSI）· 延伸度 · 20 日通道结构 · 涨跌日量比
- **长线**：200 日线与韦恩斯坦阶段 · 12-1 个月动量 · 相对大盘强度 · 距 52 周高点（**只看价格，不含基本面和估值**）

数据不足时显示“数据不足”，而不是用 0 分冒充“中性”。恐惧与贪婪指数参照 CNN 的公开方法：6 个分项各自换算成“过去一年的百分位”后等权平均。
完整说明（含各指标的约定、事件规则、市场环境判定、学习推荐算法）见 [docs/METHODOLOGY.md](docs/METHODOLOGY.md)。

## 项目结构

```
config.toml            你的自选股与偏好
content/               学习内容（板块、资源、概念速查）
stockmonitor/
  providers/           数据源：yahoo / treasury / fred / news / cnn / buzz / cache / http / demo
  indicators.py        指标（纯 Python）
  signals.py           单只股票的三视角评分、事件、趋势模板
  sentiment.py         恐惧与贪婪指数
  market.py            总览：指数、板块、VIX、利率、市场环境
  learning.py          学习内容加载、推荐、每日一课；lessonmd.py 是站内课程的安全 Markdown 渲染
  report.py            把一切汇总成 report.json
  render.py, templates/, assets/   静态站点生成（Jinja2 + 内联 CSS/JS）
tests/                 pytest 测试（不联网）
.github/workflows/     daily.yml 每日更新 · links.yml 每周链接体检 · sources.yml 数据源体检 · ci.yml 测试
data/                  自动生成的每日快照与链接体检结果
docs/                  方法说明与截图
```

运行时只依赖 `requests` 和 `Jinja2`。

## 如果以后要做公开的商业版本

目前是自用设计，下面这些是商业化前要先解决的，不是现在就有的功能：

- **数据授权**：现在用的是 Yahoo、CNN、Google News 等免费非官方接口，条款一般只允许个人使用，不能转售或公开分发。商业版需要换成有授权的行情与新闻数据源（`stockmonitor/providers/` 是独立的一层，替换时下游代码不用动）。
- **多用户**：自选股、风格等偏好目前在 `config.toml`，是单用户设计；商业版要把它们移到用户账户里，页面生成也要从“每天一份静态页”改成按用户生成或在浏览器里渲染。
- **合规与免责**：公开发布评分和信号，在不少地区可能涉及投资建议相关的监管要求，上线前需要咨询专业人士。
- **托管**：Vercel Hobby 不允许商业用途，需 Pro 档。

## 隐私与安全

- 站点是纯静态的：没有后端、没有登录、没有统计脚本；学习进度和你的显示偏好只存在你浏览器的 localStorage 里。
- 外部数据（新闻标题、Reddit 代码）一律转义后才进入页面；链接只放行 http(s)；RSS 解析会拒绝带 DOCTYPE / ENTITY 的文件。
- 仓库里没有任何密钥，也不需要。

## 致谢

整体做法受以下公开项目与方法启发，代码在本仓库内独立实现：

- [himself65/finance-skills](https://github.com/himself65/finance-skills)：SEPA 趋势模板与市场环境的思路、TradingView 风格的指标约定
- [RKiding/Awesome-finance-skills](https://github.com/RKiding/Awesome-finance-skills)：词典法新闻情绪、信号走强/走弱/翻转追踪的思路
- CNN Fear & Greed 指数的公开方法说明
- 学习资源来自各机构的公开课程与教育页面，版权归原作者与机构所有

## 免责声明

本项目及其生成的页面仅供学习与研究，不是任何形式的投资建议、要约或推荐。所有数据来自第三方免费接口，可能延迟、缺失或有误；
技术指标与评分是对历史价格的描述，不是对未来的预测。日内交易者整体亏损的证据很强，杠杆与期权会放大亏损。
请在做任何决定之前自行核实，并自行承担盈亏。
