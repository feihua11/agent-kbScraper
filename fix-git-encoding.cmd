@echo off
chcp 65001 >nul
echo Setting Git encoding for this repo to UTF-8...
git config --local i18n.commitEncoding utf-8
git config --local i18n.logOutputEncoding utf-8
git config --local core.quotepath false
echo Done. You can now use Chinese in commit messages (use "chcp 65001" in CMD before committing).
pause
