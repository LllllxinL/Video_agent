#!/bin/bash
# 启动出海视频生成 Agent

echo "🎬 启动出海视频生成 Agent..."

# 检查依赖
python3 -c "import streamlit" 2>/dev/null || {
    echo "❌ 缺少依赖，正在安装..."
    pip3 install -r requirements.txt
}

# 初始化数据库
python3 -c "from src.database import init_db; init_db()"

# 启动 Streamlit
echo "✅ 正在启动 Streamlit 看板..."
python3 -m streamlit run src/app.py
