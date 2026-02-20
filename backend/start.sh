#!/bin/bash
# 启动后端服务器的 shell 脚本（Linux/Mac）

echo "正在激活 conda 环境 ChatgptWechat..."
source $(conda info --base)/etc/profile.d/conda.sh
conda activate ChatgptWechat

if [ $? -ne 0 ]; then
    echo "错误：无法激活 conda 环境 ChatgptWechat"
    echo "请确保已安装 conda 并创建了该环境"
    exit 1
fi

echo "当前 conda 环境已激活"
echo ""

cd "$(dirname "$0")"

echo "正在启动后端服务器..."
echo "访问地址: http://localhost:8000"
echo "API 文档: http://localhost:8000/docs"
echo ""

python main.py

















