#!/bin/bash
# GitHub 仓库设置脚本
# 使用方法: bash setup_github.sh YOUR_GITHUB_USERNAME

if [ -z "$1" ]; then
    echo "使用方法: bash setup_github.sh YOUR_GITHUB_USERNAME"
    echo "例如: bash setup_github.sh octocat"
    exit 1
fi

USERNAME=$1
REPO_NAME="agent-kbScraper"

echo "设置远程仓库: https://github.com/$USERNAME/$REPO_NAME.git"
git remote add origin https://github.com/$USERNAME/$REPO_NAME.git

echo ""
echo "远程仓库已添加。现在可以运行以下命令推送代码："
echo "  git push -u origin master"
echo ""
echo "或者如果 GitHub 仓库使用 main 分支："
echo "  git branch -M main"
echo "  git push -u origin main"






























