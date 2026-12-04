# tools/

辅助脚本,不参与日历生成流程。

## upload_to_github.ps1

用 **GitHub Contents API** 把本项目文件上传/更新到仓库,**不需要安装 git**。

适合场景:

- 本机没装 git(全新 Windows 机器很常见)
- 只想改一两个文件,不想为一次提交去配 SSH key
- 改完 `scripts/gen_ipo_ics.py` 想立刻让 Actions 用新版本跑一次

### 用法

```powershell
cd ashare-ipo-ics
.\tools\upload_to_github.ps1 -Token "ghp_xxxxxxxx"
```

带全部参数:

```powershell
.\tools\upload_to_github.ps1 `
    -Token   "ghp_xxxxxxxx" `
    -Owner   duohuizhan-art `
    -Repo    20261204 `
    -Branch  main `
    -Message "fix: 修正缴款日回退逻辑"
```

若被执行策略拦住:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

### 令牌怎么建

classic token(`ghp_` 开头)至少需要:

| Scope | 用途 |
|---|---|
| `repo` | 读写仓库内容 |
| `workflow` | 修改 `.github/workflows/*`;**缺了会报 `refusing to allow a Personal Access Token to create or update workflow`** |

用 fine-grained token 则勾:

- Repository access → 只选目标仓库
- Permissions → **Contents**: Read and write
- Permissions → **Workflows**: Read and write

> 令牌只在本次运行时使用,**不会被写进任何文件**。用完请去 GitHub 设置里 Revoke。
> 更稳妥的做法是设 7 天有效期,只在推送时临时生成。

### 它做了什么

1. `GET /repos/{owner}/{repo}` 确认仓库可访问、令牌有 push 权限
2. 逐个文件 `PUT /repos/{owner}/{repo}/contents/{path}`
   - 已存在 → 先 `GET` 取 `sha` 再带 `sha` 更新(幂等,可反复跑)
   - 内容未变（本地 git blob SHA1 == 远端 sha）→ **跳过**,不产生空提交
   - 空仓库首次提交 → 自动去掉 `branch` 参数重试
3. 回读 `raw.githubusercontent.com/<owner>/<repo>/<branch>/docs/ipo.ics`,校验 HTTP 200 且首行为 `BEGIN:VCALENDAR`

### 为什么不传 `docs/ipo.ics`

该文件是 **GitHub Actions 的产物**。本地生成的和 CI 生成的 `DTSTAMP` 不同,内容永远「有差异」,于是:

```
本地推送 → 覆盖 CI 版本 → 工作流再提交一次 → 下次本地推送又覆盖 …
```

形成永远停不下来的提交空转。所以默认排除它,让 CI 独占。只有**首次建仓**想立刻有一份可用的日历时,才加 `-IncludeCalendar`。

```powershell
.\tools\upload_to_github.ps1 -Token "ghp_xxx" -IncludeCalendar
```

平时改代码**不要**带这个开关,推完等 Actions 跑一遍(约 1~2 分钟)日历就更新了。

### 已知的两个 PowerShell 5.1 坑(脚本已处理)

| 坑 | 表现 | 处理 |
|---|---|---|
| `.ps1` 无 BOM | 中文被按 GBK 解析,报 `Array index expression is missing` 等语法错误 | 文件必须以 **UTF-8 BOM** 保存;编辑后若报错,重新另存为带 BOM 的 UTF-8 |
| `$PSScriptRoot` 取不到 | 参数默认值为空,报 `Cannot bind argument to parameter 'Path' because it is an empty string` | `-SourceDir` 默认值留空,进脚本后依次回退到 `$PSScriptRoot` 和 `Get-Location` |

第二条是本脚本早期的真实 bug,第一次运行就撞上了,留着这段说明是为了以后改脚本时别再踩。
