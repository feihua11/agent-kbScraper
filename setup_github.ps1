# GitHub 仓库设置脚本 (PowerShell)
# 使用方法: .\setup_github.ps1 YOUR_GITHUB_USERNAME

param(
    [Parameter(Mandatory=$true)]
    [string]$Username
)

$RepoName = "agent-kbScraper"
$RemoteUrl = "https://github.com/$Username/$RepoName.git"

Write-Host "设置远程仓库: $RemoteUrl" -ForegroundColor Green
git remote add origin $RemoteUrl

Write-Host ""
Write-Host "远程仓库已添加。现在可以运行以下命令推送代码：" -ForegroundColor Yellow
Write-Host "  git push -u origin master" -ForegroundColor Cyan
Write-Host ""
Write-Host "或者如果 GitHub 仓库使用 main 分支：" -ForegroundColor Yellow
Write-Host "  git branch -M main" -ForegroundColor Cyan
Write-Host "  git push -u origin main" -ForegroundColor Cyan






























