# GitHub 仓库设置说明

## 步骤 1: 在 GitHub 上创建仓库

1. 访问 https://github.com/new
2. 仓库名称填写: `agent-kbScraper`
3. 选择 Public 或 Private
4. **不要**初始化 README、.gitignore 或 license（因为本地已有这些文件）
5. 点击 "Create repository"

## 步骤 2: 添加远程仓库并推送

### 方法 1: 使用 PowerShell 脚本（Windows）

```powershell
.\setup_github.ps1 YOUR_GITHUB_USERNAME
git push -u origin master
```

### 方法 2: 手动添加远程仓库

```bash
# 添加远程仓库（替换 YOUR_USERNAME 为您的 GitHub 用户名）
git remote add origin https://github.com/YOUR_USERNAME/agent-kbScraper.git

# 推送代码
git push -u origin master
```

### 方法 3: 如果仓库使用 main 分支

```bash
# 重命名分支为 main
git branch -M main

# 添加远程仓库
git remote add origin https://github.com/YOUR_USERNAME/agent-kbScraper.git

# 推送代码
git push -u origin main
```

## 步骤 3: 验证

推送成功后，访问 `https://github.com/YOUR_USERNAME/agent-kbScraper` 查看您的代码。

## 注意事项

- 如果使用 HTTPS，推送时可能需要输入 GitHub 用户名和 Personal Access Token（不是密码）
- 如果使用 SSH，确保已配置 SSH 密钥，并使用 `git@github.com:USERNAME/agent-kbScraper.git` 格式

