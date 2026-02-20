@echo off
REM 启动后端服务器的批处理脚本（Windows）

echo 正在激活 conda 环境 ChatgptWechat...
call conda activate ChatgptWechat

if errorlevel 1 (
    echo 错误：无法激活 conda 环境 ChatgptWechat
    echo 请确保已安装 conda 并创建了该环境
    pause
    exit /b 1
)

echo 当前 conda 环境已激活
echo.

cd /d %~dp0

echo 正在启动后端服务器...
echo 访问地址: http://localhost:8000
echo API 文档: http://localhost:8000/docs
echo.

REM 使用 uvicorn 启动（推荐方式）
uvicorn main:app --host 0.0.0.0 --port 8000 --reload

REM 如果 uvicorn 不可用，使用 python 直接运行
REM python main.py

pause














