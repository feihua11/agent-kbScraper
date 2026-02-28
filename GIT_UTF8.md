# Git 提交信息乱码修复说明

## 原因

在中文 Windows 上，Git 默认使用系统编码（GBK/CP936）保存提交信息，推送到 GitHub（UTF-8）后会出现乱码。

## 一、本仓库已生效的配置（推荐先执行）

在项目根目录执行一次即可（仅影响当前仓库）：

```bash
git config --local i18n.commitEncoding utf-8
git config --local i18n.logOutputEncoding utf-8
git config --local core.quotepath false
```

或直接运行脚本：

- **Windows CMD**: `fix-git-encoding.cmd`
- **PowerShell / Git Bash**: `bash fix-git-encoding.sh`

## 二、提交时使用 UTF-8 控制台

在 **CMD** 里提交前先执行：

```cmd
chcp 65001
```

再执行 `git add`、`git commit`。这样本次会话中的中文会按 UTF-8 写入提交信息。

或在 **PowerShell** 中：

```powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:LC_ALL = 'zh_CN.UTF-8'
```

推荐使用 **Git Bash** 或 **VS Code 集成终端**（通常已为 UTF-8），直接写中文提交信息即可。

## 三、已乱码的提交如何修正（可选）

若希望修正已经推送到 GitHub 的乱码提交信息，只能通过改写历史：

1. **只改最近一次提交**（未推送或可强制推送时）  
   - 先执行上面“一、二”保证当前为 UTF-8  
   - `git commit --amend -m "feat: 正确的提交说明"`  
   - `git push --force-with-lease`

2. **修改多次提交**  
   - 使用 `git rebase -i` 对需要修改的提交执行 `reword`，在编辑器中用 UTF-8 保存提交信息后，再 `git push --force-with-lease`。  
   - 注意：会改写历史，若他人已基于该分支开发，需协调后再强制推送。

## 四、后续上传到 GitHub 的推荐流程

1. 在项目根目录执行一次“一”中的 `git config` 或脚本。  
2. 提交前在 CMD 执行 `chcp 65001`，或使用 Git Bash / VS Code 终端。  
3. 正常 `git add`、`git commit -m "你的中文说明"`、`git push`。

这样新提交在 GitHub 上会正常显示中文。
