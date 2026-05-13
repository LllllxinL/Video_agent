# 出海视频生成 Agent

基于 LangGraph + Streamlit 的端到端视频生成系统，支持韩国/台湾 × TikTok/Instagram 矩阵化生产。

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env，填入你的 API Key

# 3. 初始化数据库
python -c "from src.database import init_db; init_db()"

# 4. 启动 Streamlit 看板
streamlit run src/app.py
```

## 项目结构

```
video-agent/
├── config/         # 配置（平台参数、全局设置）
├── prompts/        # Prompt YAML 文件
├── src/            # 源代码
│   ├── nodes/      # 工作流节点
│   ├── providers/  # 视频生成 Provider
│   └── utils/      # 工具函数
├── output/         # 生成的视频
└── docs/           # 文档
```

## 技术栈

- LangGraph：工作流编排
- kimi (Moonshot AI)：LLM
- 可灵/Seedance：视频生成
- Streamlit：Web 看板
- SQLite：数据存储
