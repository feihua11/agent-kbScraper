#!/bin/bash
# 设置当前仓库的 Git 提交/日志为 UTF-8，避免推送到 GitHub 后中文乱码
git config --local i18n.commitEncoding utf-8
git config --local i18n.logOutputEncoding utf-8
git config --local core.quotepath false
echo "Done. Commit messages will use UTF-8 in this repo."
