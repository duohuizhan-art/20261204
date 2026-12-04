# A 股打新日历（ICS）

从**同花顺**「新股申购与中签」抓取数据，生成一份**可订阅的 `.ics` 日历**：哪天可以打新，自动出现在你的手机和电脑日历里，带提醒。

数据接口是 AKShare 的 `stock_ipo_ths`（同花顺）；同花顺缺的字段（尤其是缴款日）可以用东方财富 `stock_xgsglb_em` 补齐。GitHub Actions 定时刷新，产物提交到 `docs/ipo.ics`。

## 订阅地址

复制下面任意一条，粘进手机/电脑日历的「添加订阅 → 通过网址添加」：

```
https://raw.githubusercontent.com/duohuizhan-art/20261204/main/docs/ipo.ics
```

国内网络访问 `raw.githubusercontent.com` 不稳定时，改用 jsDelivr 镜像（有几分钟到几小时缓存延迟）：

```
https://cdn.jsdelivr.net/gh/duohuizhan-art/20261204@main/docs/ipo.ics
```

> 这两个地址同时也是仓库 `docs/ipo.ics` 文件的公开可访问链接——想确认日历是否正常，直接在浏览器打开，能看到 `BEGIN:VCALENDAR ... END:VCALENDAR` 就说明是活的。

---

## 特性

| 能力 | 说明 |
|---|---|
| 只做申购 | 默认只生成**申购**事件（缴款/上市已关闭，可用 `--kinds` 开启），日历干净不干扰 |
| 数据源 | 默认 **同花顺** `stock_ipo_ths`；`--source em` 换成东财，`--supplement em` 只补同花顺缺的字段 |
| 时区正确 | 全部时间按 `Asia/Shanghai` 解释；ICS 内嵌 `VTIMEZONE`，Outlook / Google / Apple 都能识别 |
| 列名兼容 | 列名归一化 + 精确匹配 + 包含兜底；东财改字段名时只需补一条别名 |
| RFC 5545 合规 | 按 **UTF-8 字节**在 75 字节处折行（不会切碎中文）、转义 `\ ; ,`、CRLF 行尾 |
| 幂等 | UID = `(事件类型, 股票代码, 日期)` 的哈希，重跑只更新时间不产生重复 |
| 可自检 | `scripts/check_ics.py` 校验结构，CI 里跑一遍才允许提交 |
| 离线调试 | `--from-csv` / `--save-csv` / `--dump-columns` |

---

## 生成的日历长什么样

```
BEGIN:VEVENT
UID:be9cc95f7869729aa021@ashare-ipo-ics
DTSTAMP:20261204T025633Z
SUMMARY:新股申购 920309 菊乐股份
DTSTART;TZID=Asia/Shanghai:20261104T093000
DTEND;TZID=Asia/Shanghai:20261104T150000
DESCRIPTION:板块：北交所\n发行价格：31.92 元/股\n发行市盈
  率：11.99\n行业市盈率：19.40\n申购上限：499\,700 股\n顶格
  申购需配市值：1\,595.04 万元\n发行总数：1\,175.77 万股\n
  网上发行：999.41 万股\n中签率：0.0284 %\n申购日：2026-11-04
  \n中签公布日：2026-11-09\n缴款日：2026-11-09\n上市日期：202
  6-11-17\n数据来源：AKShare · 同花顺「新股申购与中签」
CATEGORIES:打新,申购
STATUS:CONFIRMED
TRANSP:TRANSPARENT
BEGIN:VALARM
ACTION:DISPLAY
DESCRIPTION:新股申购 920309 菊乐股份
TRIGGER:-PT30M
END:VALARM
END:VEVENT
```

> 上面是真实输出，注意第 2 行起的续行空格——那是 RFC 5545 的折行，展开后是完整一行。

---

## 目录结构

```
ashare-ipo-ics/
├── .github/
│   └── workflows/
│       └── update-ipo-calendar.yml   # 定时抓取 → 校验 → 提交
├── scripts/
│   ├── gen_ipo_ics.py                # 主脚本：抓数 → 生成 ICS
│   └── check_ics.py                  # 结构校验（CI 用）
├── tests/
│   └── renamed_columns.csv           # 列名变化兼容性测试样例
├── docs/
│   └── ipo.ics                       # 产物（脚本生成，需要提交）
├── tools/
│   └── upload_to_github.ps1          # 用 API 推送，无需安装 git
├── requirements.txt
├── .gitignore
└── README.md
```

---

## 快速开始

### Windows（PowerShell）

```powershell
git clone <你的仓库地址> ashare-ipo-ics
cd ashare-ipo-ics

py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1          # 若报执行策略错误，先跑：
                                      # Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

pip install -r requirements.txt
python scripts/gen_ipo_ics.py
```

### macOS / Linux

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/gen_ipo_ics.py
```

运行后终端会打印统计，例如：

```
[ok] 数据行 4040 → 新股 4040 只 → 事件 20 条
     申购 7 / 缴款 7 / 上市 6（窗口 2026-11-04 ~ 2027-06-02）
     已写入 docs/ipo.ics（17,344 字节）
```

把 `docs/ipo.ics` 导入日历即可（见下方「订阅这份日历」）。

---

## 命令行参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--output` | `docs/ipo.ics` | 输出文件路径 |
| `--source` | `ths` | 主数据源：`ths`=同花顺，`em`=东方财富 |
| `--supplement` | 无 | 备用数据源，**只补主数据源的空字段**（推荐 `--supplement em`） |
| `--symbol` | 按数据源 | 同花顺：`全部A股` / `沪市主板` / `深市主板` / `创业板` / `科创板` / `京市主板`；东财：`全部股票` / … / `北交所` |
| `--kinds` | `subscription` | 要生成的事件类型；默认只有申购，想看缴款/上市写 `subscription,payment,listing` |
| `--past-days` | `30` | 保留多少天之前的事件 |
| `--future-days` | `180` | 保留多少天之后的事件 |
| `--tz` | `Asia/Shanghai` | 时区 |
| `--cal-name` | `A股打新日历` | 日历显示名称 |
| `--cal-desc` | `新股申购提醒` | 日历描述 |
| `--from-csv` | 无 | 从本地 CSV 读数据（离线调试） |
| `--save-csv` | 无 | 把原始数据另存为 CSV |
| `--dump-columns` | 关闭 | 只打印列名映射结果然后退出（诊断用） |
| `--retries` | `3` | 拉取失败重试次数 |
| `--require-events` | 关闭 | 事件为 0 时以非零码退出（CI 想更严格时用） |
| `--verbose` / `-v` | 关闭 | 输出详细日志 |

常见用法：

```bash
# 连缴款、上市一起生成
python scripts/gen_ipo_ics.py --kinds subscription,payment,listing

# 只看创业板，且保留 240 天
python scripts/gen_ipo_ics.py --symbol 创业板 --future-days 240

# 接口改版后，先看列名有没有变
python scripts/gen_ipo_ics.py --dump-columns

# 保存一份快照，之后离线反复调试
python scripts/gen_ipo_ics.py --save-csv raw.csv
python scripts/gen_ipo_ics.py --from-csv raw.csv
```

---

## 事件规则

**默认只生成「申购」事件**。缴款与上市默认关闭，需要时用 `--kinds subscription,payment,listing` 开启。

| 事件 | 日期来源 | 时间（Asia/Shanghai） | 标题 | 提醒 | 默认 |
|---|---|---|---|---|---|
| **申购** | 列 `申购日期` | 09:30 – 15:00 | `新股申购 301234 某某股份` | 提前 30 分钟 | ✅ 开启 |
| 缴款 | 列 `中签缴款日期`；为空时回退到 `中签号公布日` | 09:00 – 16:00 | `新股缴款 301234 某某股份` | 提前 2 小时 | ❌ 关闭 |
| 上市 | 列 `上市日期` | 全天（`VALUE=DATE`） | `新股上市 301234 某某股份` | 无 | ❌ 关闭 |

几点说明：

- **只要申购的理由**：打新最需要的是「别错过申购日」，缴款日是 T+2 且券商通常另有短信提醒，上市日与操作无关。日历只留申购最清爽。
- **缴款日回退**（仅在开启缴款事件时生效）：中签公布日与缴款日通常同为 T+2，东方财富部分板块（尤其北交所）不给 `中签缴款日期`，此时用中签公布日兜底。仍为空的股票就不生成缴款事件，避免编造日期。
- **同花顺没有「中签公布日」**，所以单独用 `--source ths` 又开了缴款事件时，缴款日缺失的股票会少几条（实测 7 只里缺 4 只，全是北交所）。加 `--supplement em` 即可补齐。
- **上市日为空**（显示为「待上市」）时不生成上市事件；等交易所公布后下一次运行会自动补上。
- 想改时间窗口或提醒提前量，改 `scripts/gen_ipo_ics.py` 顶部的常量即可：
  `SUBSCRIPTION_WINDOW`、`PAYMENT_WINDOW`，以及 `vevent_block()` 里的 `lead_minutes`。

---

## 数据字段与「列名兼容」机制

### 同花顺（默认，`stock_ipo_ths`）

> `stock_ipo_ths(symbol="全部A股")` 返回 **50 行 × 18 列**——只有近两个月，**没有历史**（akshare 没翻页）。所有字段都是**字符串**，缺失值是 `"-"`。

| 内部字段 | 同花顺列名 | 备注 |
|---|---|---|
| `code` / `name` / `sub_code` | `股票代码` / `股票简称` / `申购代码` | |
| `sub_date` | `申购日期` | **不带年份**，形如 `12-10 周四`，偶尔是 `2026-12-02` |
| `pay_date` | `中签缴款日期` | 常为 `-` |
| `listing_date` | `上市日期` | 未上市时为 `-` |
| `issue_total` | `发行总数（万股）` | 单位写在列名里 |
| `online_total` | `网上发行（万股）` | 东财这个字段是「股」，同花顺是「万股」 |
| `online_upper` | `申购上限（万股）` | 展示时换算成「股」 |
| `top_mv` | `顶格申购需配市值（万元）` | |
| `winning_rate` | `中签率（%）` | |
| `issue_pe` / `industry_pe` | `发行市盈率` / `行业市盈率` | |
| — | `中签号` | 一整段 HTML 文本，**已永久排除** |
| — | `交易所` / `板块` | **同花顺不提供**，按代码前缀推断 |

三个必须处理的坑（都已在代码里解决）：

1. **日期没有年份**：`12-10 周四` 得靠「星期几 + 离今天最近」推断年份。脚本在参考日期 ±2 年内找候选，先用 `周四` 过滤（几乎能唯一定年），再取最近的一个。跨年边界实测正确：`12-28` @2027-01-03 → 2026-12-28；`01-05` @2026-12-28 → 2027-01-05。
2. **单位写在列名里**：归一化会把 `（万股）` 去掉，所以单位只能从**原始列名**判断，不能靠字段名猜。`网上发行` 在东财是「股」、在同花顺是「万股」，脚本看列名再统一成万股。
3. **`中签号` 会污染映射**：那是一列巨型文本，归一化后和 `中签号公布日` 互为子串，会被误当成日期列。已用 `IGNORE_COLUMNS` 永久排除，`--dump-columns` 会把它列在「已排除的非结构化列」里。

### 东方财富（`--source em`，也可作补缺源）

> `stock_xgsglb_em(symbol="全部股票")` 返回 **4040 行 × 24 列**（含历史）。注意这个版本**没有** `market` 参数——老教程里的 `stock_xgsglb_em(symbol=..., market=...)` 会直接抛 `TypeError`。脚本已做签名探测，两种签名都能调。

| 内部字段 | 实测列名 | 用途 / 单位 |
|---|---|---|
| `code` | `股票代码` | 事件标题 |
| `name` | `股票简称` | 事件标题 |
| `sub_code` | `申购代码` | 描述（与代码不同时显示） |
| `exchange` / `board` | `交易所` / `板块` | 仅用于描述 |
| `price` | `发行价格` | 元/股 |
| `sub_date` | `申购日期` | 申购事件日期 |
| `pay_date` | `中签缴款日期` | 缴款事件日期（可能为空） |
| `lottery_date` | `中签号公布日` | 缴款日回退源 |
| `listing_date` | `上市日期` | 上市事件日期（待上市为空） |
| `issue_total` | `发行总数` | 万股 |
| `online_total` | `网上发行` | 股（展示时折算成万股） |
| `online_upper` | `申购上限` | 股 |
| `top_mv` | `顶格申购需配市值` | 万元 |
| `issue_pe` | `发行市盈率` | 倍 |
| `industry_pe` | `行业市盈率` | 倍 |
| `winning_rate` | `中签率` | 百分数（`0.0284` 即 0.0284%） |

### 兼容策略

列名解析分三轮，全部在 `resolve_columns()` 里：

1. **归一化精确匹配** —— 去掉括号注释（`发行价格(元)`）、空白、标点后再比。所以 `发行价格` / `发行价格(元)` / `发行价格（元）` 等价。
2. **包含匹配兜底** —— 例如 `网上-发行数量` 归一化成 `网上发行数量`，与别名互为子串即可命中。
3. **已占用列不复用** —— 防止 `申购代码` 被误认成 `股票代码`。

每个字段的候选别名集中在 `COLUMN_ALIASES`，已经覆盖了历史上出现过的写法：

```
code         ← 股票代码 / 证券代码 / 代码 / 带市场标识股票代码
name         ← 股票简称 / 证券简称 / 简称 / 股票名称
sub_date     ← 申购日期 / 申购日 / 网上发行日期 / 发行日期
pay_date     ← 中签缴款日期 / 缴款日期 / 缴款日 / 网上申购缴款日期 / 中签缴款日
lottery_date ← 中签号公布日 / 中签公布日期 / 中签公布日 / 中签结果公布日期 / 发行结果公告日期
listing_date ← 上市日期 / 上市日 / 上市首日-上市日 / 首发上市日期
online_total ← 网上发行 / 网上-发行数量 / 网上发行数量
online_upper ← 申购上限 / 网上-申购上限 / 网上申购上限
top_mv       ← 顶格申购需配市值 / 顶格申购市值 / 网上-顶格所需资金
...
```

**接口又改字段名了怎么办？** 三步：

```bash
python scripts/gen_ipo_ics.py --dump-columns   # 1. 看新旧列名差异
# 2. 在 COLUMN_ALIASES 对应字段的元组里加一条新列名
python scripts/gen_ipo_ics.py --require-events # 3. 跑一遍确认不再是 0 事件
```

字段缺失不会让脚本崩溃，只会降级：缺 `code`/`name` 的行被跳过，缺 `pay_date` 走回退，其余缺了就少一行描述。

---

## 部署到 GitHub Actions

### 1. 建仓库并推送

```bash
git init
git add .
git commit -m "feat: A 股打新 ICS 日历"
git branch -M main
git remote add origin https://github.com/<你的用户名>/ashare-ipo-ics.git
git push -u origin main
```

### 2. 打开写权限（关键，否则无法提交产物）

`Settings → Actions → General → Workflow permissions` → 选 **Read and write permissions** → Save。

工作流里已经声明了 `permissions: contents: write`，但仓库级开关仍必须是读写。

### 3. 触发时机

`update-ipo-calendar.yml` 里配了三个入口：

| 触发 | 时间 | 用途 |
|---|---|---|
| `schedule` | 每天 **08:30** 北京时间 | 早盘前刷新 |
| `schedule` | 每天 **16:30** 北京时间 | 收盘后东财更新数据 |
| `workflow_dispatch` | 手动 | 可临时指定 `symbol` 与 `future_days` |
| `push` | 改 `scripts/**` 等文件时 | 改完代码立即验证 |

> ⚠️ GitHub Actions 的 `cron` **一律按 UTC** 解释，且**只对默认分支生效**。北京时间 = UTC+8，所以 08:30 CST 写成 `30 0 * * *`，16:30 CST 写成 `30 8 * * *`。想加时段就自己换算，别照抄北京时间的数字。

定时任务在高峰期可能延迟几分钟到十几分钟，这属于 GitHub 的正常表现。

### 4. 工作流做了什么

1. `actions/setup-python@v5` 装 Python **3.11**
2. `pip install -r requirements.txt`
3. 跑 `gen_ipo_ics.py`，**最多重试 4 次**（东财接口偶发超时/限流，退避 20/40/60/80 秒）
4. `check_ics.py` 校验结构，不合格直接失败（避免把坏日历推上去）
5. 上传 `docs/ipo.ics` 和 `artifacts/raw_ipo.csv` 作为产物，方便失败排查
6. `git diff` 判断有无变化，无变化不提交，有变化以 `github-actions[bot]` 身份提交

### 5. 如果开了分支保护

bot 可能推不上去。两种解决：给 `github-actions[bot]` 开 bypass 权限，或去掉最后的 push 步骤、改用 `actions/upload-artifact` + GitHub Pages 发布。

---

## 订阅这份日历

本仓库的日历地址（repo 名 `20261204`、分支 `main`、文件 `docs/ipo.ics`）：

```
https://raw.githubusercontent.com/duohuizhan-art/20261204/main/docs/ipo.ics
```

镜像地址（国内更稳，CDN 有缓存延迟）：

```
https://cdn.jsdelivr.net/gh/duohuizhan-art/20261204@main/docs/ipo.ics
```

> 换个仓库名或分支名，就把 URL 里对应的那一段换掉，路径 `docs/ipo.ics` 不要动。

| 客户端 | 添加方式 |
|---|---|
| **iPhone / iPad** | 设置 → 日历 → 账户 → 添加账户 → 其他 → 添加已订阅的日历 → 粘贴 URL |
| **macOS 日历** | 文件 → 新建日历订阅 → 粘贴 URL |
| **Android** | Google 日历网页版「其他日历 → 通过网址添加」，手机端同步；或装 ICSx⁵ / DigiCal |
| **Outlook（桌面）** | 打开日历 → 添加日历 → 从 Internet → 粘贴 URL |
| **Google 日历** | 左侧「其他日历」+ → 通过网址添加 → 粘贴 URL |

**自动刷新的现实情况**：ICS 里写了 `REFRESH-INTERVAL;VALUE=DURATION:PT12H` 和 `X-PUBLISHED-TTL:PT12H`，但客户端多久真正拉一次由各家自己决定（Google 通常几小时到 24 小时，Apple 约 15 分钟到几小时）。急着看最新数据就直接重新导入文件。

> 用 `raw.githubusercontent.com` 是公开链接，请确保仓库是 **Public**；私有仓库的 raw 链接需要 token，日历客户端基本没法用。

---

## 自检 / 测试

```bash
# 结构校验：UTF-8、CRLF、75 字节折行、BEGIN/END 配对、必备属性、UID 唯一、TZID、VTIMEZONE
python scripts/check_ics.py docs/ipo.ics

# 列名变化兼容性测试：这份 CSV 用的是旧版/北交所分支的字段名，且没有「缴款」列
# 这里显式开三类事件，才验证得到缴款日回退逻辑
python scripts/gen_ipo_ics.py --from-csv tests/renamed_columns.csv \
    --kinds subscription,payment,listing \
    --output tests/compat.ics --past-days 400 --future-days 400
python scripts/check_ics.py tests/compat.ics
```

`tests/renamed_columns.csv` 故意用了 `证券代码` `中签公布日期` `网上-发行数量` `网上-顶格所需资金` 这些名字，并且**没有缴款列**。上面的命令预期输出 7 条事件（申购 3 / 缴款 2 / 上市 2）——缴款 2 条正是从 `中签公布日期` 回退来的。不带 `--kinds` 时则只有 3 条申购。

---

## 维护：改完代码怎么推上去

本机没装 git 也能推，用 `tools/upload_to_github.ps1`（走 GitHub Contents API，幂等，可反复跑）：

```powershell
cd ashare-ipo-ics
.\tools\upload_to_github.ps1 -Token "ghp_xxxxxxxx"
```

令牌需要 `repo` + `workflow` 两个 scope（后者用于改 `.github/workflows/*`）。详细说明、参数、以及两个 PowerShell 5.1 的坑（`.ps1` 必须带 UTF-8 BOM、`$PSScriptRoot` 取不到）见 [tools/README.md](tools/README.md)。

推完 `scripts/**` 会触发 workflow 自动跑一次，用新代码重新生成并提交 `docs/ipo.ics`。

---

## 常见问题

**Q: `ModuleNotFoundError: No module named 'akshare'`**
没激活虚拟环境，或装到了系统 Python。`pip install -r requirements.txt` 后确认 `python -c "import akshare; print(akshare.__version__)"`。

**Q: 报 `TypeError: stock_xgsglb_em() got an unexpected keyword argument 'market'`**
老教程抄的旧签名。本脚本已自动探测（先试 `symbol`，失败再试 `symbol+market`，最后无参）。若你用别的代码，删掉 `market` 即可。

**Q: 拉取失败 / 超时 / 返回空**
东财接口偶发限流。加大 `--retries`，或在 Actions 里手动重跑。CI 已内置 4 次退避重试。

**Q: 窗口内 0 条事件**
节假日或当期无新股。放宽 `--future-days`，或 `--save-csv raw.csv` 后用 `--from-csv` 看原始数据到底有没有新日期。注意「窗口」按 `Asia/Shanghai` 的今天算。

**Q: Windows 上出现 `找不到时区数据 'Asia/Shanghai'` 的警告**
系统缺 IANA 时区库。装 `tzdata`（已列入 requirements）即可消除；不装也不影响结果——脚本会退化成固定 `+08:00`，中国 1991 年后无夏令时，两者等价。

**Q: 日历里的时间是错的 / 差 8 小时**
说明客户端忽略了 `TZID`。本文件同时内嵌了 `VTIMEZONE` 并给每个 `DTSTART/DTEND` 标了 `TZID=Asia/Shanghai`，主流客户端都正常；个别老版本 Outlook 建议重新导入而不是订阅。

**Q: 为什么用 `stock_xgsglb_em` 而不是 `stock_ipo_info`？**
前者覆盖沪深京、同时给出申购日/缴款日/上市日，正好对应三类事件；后者字段更少且不含缴款日。现在默认改用同花顺 `stock_ipo_ths`，东财退居「补缺源」。

**Q: 同花顺怎么只有 50 条数据？**
那个页面就是一页 50 条（近两个月），akshare 没有做翻页。做日历够用（只需要近期和未来），但要查历史数据请用 `--source em`（4000+ 条）。

**Q: 同花顺的日期没年份，会不会推错年？**
脚本用「星期几 + 离今天最近」双重约束，并做了跨年测试（`12-28` @2027-01-03 → 2026、`01-05` @2026-12-28 → 2027）。万一某条偏了一年，用 `--save-csv` 存下原始 CSV 看那行的星期标记——那是判年的关键依据。

**Q: 为什么日历里只有申购，没有缴款和上市？**
刻意如此——打新只需要「别错过申购日」，缴款有券商短信，上市与操作无关。想加回来：

```bash
python scripts/gen_ipo_ics.py --kinds subscription,payment,listing
```

workflow 里也能改，在 `Generate calendar` 步骤的 `opts` 数组里加 `--kinds`。

**Q: 换到同花顺后（如果开了缴款事件）提醒变少了？**
同花顺没有「中签公布日」，`中签缴款日期` 又是 `-` 时无法回退，实测会丢 4 条（全是北交所）。加 `--supplement em` 补齐即可。默认只开申购，所以平时碰不到这个问题。

**Q: `--supplement` 会不会把同花顺的数据覆盖掉？**
不会。补缺只填**空值**，主数据源已有的值永远优先。而且补缺源请求失败只告警、不影响主流程。

**Q: 单位怎么理解？**
`发行总数` 是万股，`网上发行` 统一成万股（东财原始单位是股，脚本会换算），`顶格申购需配市值` 是万元，`中签率` 是百分数（`0.0284` = 0.0284%）。同花顺把单位写在列名里（`发行总数（万股）`），脚本从原始列名判断单位。

**Q: 北交所的数据列名不一样？**
东财 `symbol="北交所"` 走另一个报表，列名是 `代码` / `简称` / `网上-发行数量` / `上市首日-上市日` / `网上申购缴款日期` 这一套；同花顺对应的 symbol 叫 `京市主板`。两套写法都已在 `COLUMN_ALIASES` 里覆盖，默认值本身也都包含北交所，通常不需要单独指定。

**Q: 会不会重复推送刷屏？**
不会。内容无变化时工作流直接跳过提交；UID 稳定，客户端也不会产生重复事件。

---

## 数据说明与免责声明

- 数据来源：同花顺「新股申购与中签」（主）与东方财富「新股申购与中签查询」（补缺），经 AKShare 封装，仅供参考。
- 新股发行安排可能临时调整（推迟发行、改价、暂缓上市等），**请以交易所和券商公告为准**。
- 中签后未在缴款日 16:00 前备足资金视为放弃认购，且 12 个月内累计 3 次会被限制打新——本日历只是提醒工具，不承担任何责任。
- 本项目不构成任何投资建议。
