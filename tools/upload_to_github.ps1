#requires -Version 5.1
<#
.SYNOPSIS
    用 GitHub Contents API 把 ashar-ipo-ics 项目上传到指定仓库（无需安装 git）。

.DESCRIPTION
    逐个文件调用 PUT /repos/{owner}/{repo}/contents/{path}，支持空仓库首次提交、
    已存在文件的更新（自动取 sha）。全部完成后校验 raw 链接是否返回 200。

.PARAMETER Token
    GitHub 个人访问令牌。细粒度令牌（fine-grained）需要：
      - Repository access: 只勾选目标仓库
      - Permissions → Contents: Read and write
      - Permissions → Workflows: Read and write   ← 少了这个传不了 .github/workflows/*

.PARAMETER Owner
    仓库所有者，默认 duohuizhan-art

.PARAMETER Repo
    仓库名，默认 20261204

.PARAMETER Branch
    目标分支，默认 main

.PARAMETER SourceDir
    本地项目目录，默认本脚本所在目录

.PARAMETER IncludeCalendar
    同时上传 docs/ipo.ics。默认**不**上传：该文件由 GitHub Actions 生成并提交，
    本地版本的 DTSTAMP 与 CI 不同，反复覆盖会让工作流每次再提交一次。
    只有首次建仓想要一份初始日历时才用它。

.EXAMPLE
    .\upload_to_github.ps1 -Token "github_pat_xxx"

.EXAMPLE
    .\upload_to_github.ps1 -Token $env:MY_PAT -Owner duohuizhan-art -Repo 20261204

.EXAMPLE
    .\upload_to_github.ps1 -Token "ghp_xxx" -IncludeCalendar   # 首次建仓，带上 ipo.ics
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Token,
    [string]$Owner = 'duohuizhan-art',
    [string]$Repo = '20261204',
    [string]$Branch = 'main',
    [string]$SourceDir = '',
    [string]$Message = 'feat: A 股打新 ICS 日历',
    [switch]$IncludeCalendar
)

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# $PSScriptRoot 在参数默认值里取不到（PS 5.1 行为），这里补兜底
if ([string]::IsNullOrWhiteSpace($SourceDir)) { $SourceDir = $PSScriptRoot }
if ([string]::IsNullOrWhiteSpace($SourceDir)) { $SourceDir = (Get-Location).Path }
if (-not (Test-Path -LiteralPath $SourceDir)) {
    Write-Host "[error] 源目录不存在：$SourceDir" -ForegroundColor Red
    exit 1
}
$SourceDir = (Resolve-Path -LiteralPath $SourceDir).Path

# 要上传的文件（相对路径，顺序有意义：先传内容，workflow 放后面）。
# 注意：默认不传 docs/ipo.ics —— 它是 CI 的产物，本地版本 DTSTAMP 与 CI 不同，
# 每次覆盖会让工作流再提交一次，形成提交空转。首次建仓需要初始日历时加
# -IncludeCalendar。
$Files = @(
    'requirements.txt',
    '.gitignore',
    'README.md',
    'scripts/gen_ipo_ics.py',
    'scripts/check_ics.py',
    'tests/renamed_columns.csv',
    'tools/README.md',
    'tools/upload_to_github.ps1',
    '.github/workflows/update-ipo-calendar.yml'
)

if ($IncludeCalendar) { $Files += 'docs/ipo.ics' }

$Headers = @{
    Authorization            = "Bearer $Token"
    Accept                   = 'application/vnd.github+json'
    'User-Agent'             = 'ashare-ipo-ics-uploader'
    'X-GitHub-Api-Version'   = '2022-11-28'
}

function Invoke-GitHubRequest {
    <# 统一处理 Invoke-RestMethod 的报错，把 GitHub 返回的 message 提出来 #>
    param(
        [Parameter(Mandatory)][string]$Method,
        [Parameter(Mandatory)][string]$Uri,
        [object]$Body
    )
    try {
        $params = @{
            Method      = $Method
            Uri         = $Uri
            Headers     = $Headers
            TimeoutSec  = 60
            ErrorAction = 'Stop'
        }
        if ($null -ne $Body) {
            $params['Body'] = ($Body | ConvertTo-Json -Depth 6 -Compress)
            $params['ContentType'] = 'application/json; charset=utf-8'
        }
        return Invoke-RestMethod @params
    } catch {
        $detail = $_.Exception.Message
        if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $detail = $_.ErrorDetails.Message }
        throw "HTTP $Method $Uri 失败：$detail"
    }
}

function Get-GitBlobSha {
    <# 计算 git blob 的 SHA1。GitHub contents API 返回的 sha 就是这个值，
       两者相等即表示文件内容未变化，可以直接跳过，避免产生空提交。 #>
    param([Parameter(Mandatory)][byte[]]$Bytes)
    $header = [Text.Encoding]::ASCII.GetBytes("blob $($Bytes.Length)`0")
    $buffer = New-Object byte[] ($header.Length + $Bytes.Length)
    [Array]::Copy($header, 0, $buffer, 0, $header.Length)
    [Array]::Copy($Bytes, 0, $buffer, $header.Length, $Bytes.Length)
    $sha1 = [Security.Cryptography.SHA1]::Create()
    try {
        return ([BitConverter]::ToString($sha1.ComputeHash($buffer)) -replace '-', '').ToLowerInvariant()
    } finally {
        $sha1.Dispose()
    }
}

Write-Host "目标仓库：$Owner/$Repo（分支 $Branch）" -ForegroundColor Cyan
Write-Host "源目录  ：$SourceDir`n" -ForegroundColor Cyan

# 先确认仓库存在且可写
try {
    $repoInfo = Invoke-GitHubRequest -Method GET -Uri "https://api.github.com/repos/$Owner/$Repo"
    Write-Host ("仓库状态：'{0}'  private={1}  default_branch={2}  size={3}" -f `
        $repoInfo.full_name, $repoInfo.private, $repoInfo.default_branch, $repoInfo.size) -ForegroundColor DarkGray
} catch {
    Write-Host "[error] 仓库不可访问（检查 Owner/Repo 与令牌权限）：$_" -ForegroundColor Red
    exit 1
}

$ok = 0
$same = 0
$failed = @()

foreach ($rel in $Files) {
    $full = Join-Path $SourceDir $rel
    if (-not (Test-Path -LiteralPath $full)) {
        Write-Host ("[skip] 本地不存在：{0}" -f $rel) -ForegroundColor Yellow
        $failed += $rel
        continue
    }

    $bytes = [IO.File]::ReadAllBytes($full)

    # 已存在则先取远端 sha：既用于更新，也用于判断内容是否真的变了
    $uri = "https://api.github.com/repos/$Owner/$Repo/contents/$rel"
    $remoteSha = $null
    try {
        $existing = Invoke-GitHubRequest -Method GET -Uri "$uri`?ref=$Branch"
        if ($existing -and $existing.sha) { $remoteSha = $existing.sha }
    } catch {
        # 404 = 文件还没传过；空仓库取 ref 也会失败，都属正常，继续
    }

    $localSha = Get-GitBlobSha -Bytes $bytes
    if ($remoteSha -and $remoteSha -eq $localSha) {
        Write-Host ("[same] {0,-45} 未变更，跳过" -f $rel) -ForegroundColor DarkGray
        $same++
        continue
    }

    $body = @{
        message = "$Message :: $rel"
        content = [Convert]::ToBase64String($bytes)
        branch  = $Branch
    }
    if ($remoteSha) { $body['sha'] = $remoteSha }

    try {
        $result = Invoke-GitHubRequest -Method PUT -Uri $uri -Body $body
    } catch {
        # 空仓库首次提交时 branch 可能还不存在，去掉 branch 再试一次
        if ($body.ContainsKey('branch')) {
            $body.Remove('branch')
            try {
                $result = Invoke-GitHubRequest -Method PUT -Uri $uri -Body $body
            } catch {
                Write-Host ("[fail] {0}`n       {1}" -f $rel, $_) -ForegroundColor Red
                $failed += $rel
                continue
            }
        } else {
            Write-Host ("[fail] {0}`n       {1}" -f $rel, $_) -ForegroundColor Red
            $failed += $rel
            continue
        }
    }

    $size = [math]::Round($bytes.Length / 1KB, 1)
    Write-Host ("[ok]   {0,-45} {1,7} KB" -f $rel, $size) -ForegroundColor Green
    $ok++
}

Write-Host ""
Write-Host ("上传完成：更新 {0} 个，跳过 {1} 个（内容未变更），失败 {2} 个" -f $ok, $same, $failed.Count) -ForegroundColor Cyan
if ($failed.Count -gt 0) {
    Write-Host ("失败列表：`n  " + ($failed -join "`n  ")) -ForegroundColor Red
}

# 校验 raw 链接
Write-Host "`n校验 raw 链接…" -ForegroundColor Cyan
$rawUrl = "https://raw.githubusercontent.com/$Owner/$Repo/$Branch/docs/ipo.ics"
try {
    $resp = Invoke-WebRequest -Uri $rawUrl -Headers @{ 'User-Agent' = 'ashare-ipo-ics-uploader' } -TimeoutSec 60 -UseBasicParsing
    $head = ($resp.Content -split "`n")[0].Trim()
    Write-Host ("[ok] HTTP {0}，首行：{1}" -f $resp.StatusCode, $head) -ForegroundColor Green
    Write-Host "订阅地址：$rawUrl" -ForegroundColor Green
} catch {
    Write-Host ("[warn] raw 链接暂不可用（CDN 可能有几秒延迟）：{0}" -f $_.Exception.Message) -ForegroundColor Yellow
}

if ($failed.Count -gt 0) { exit 1 }
exit 0
