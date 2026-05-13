# 启动指南

## 启动看板

```bash
cd video-agent
python3 -m streamlit run src/app.py
```

浏览器会自动打开 `http://localhost:8501`

## 后台运行（关闭终端不停止）

```bash
cd video-agent
nohup python3 -m streamlit run src/app.py &
```

关闭后访问：`http://localhost:8501`

## 停止服务

```bash
pkill -f streamlit
```

## 配置 API Key

编辑 `.env` 文件：
```
DEEPSEEK_API_KEY=sk-你的Key
```

## 快速测试流程

1. 启动后访问 `http://localhost:8501`
2. 极简模式输入：`夏天油皮救星，这款美白精华一抹化水，清爽不黏腻`
3. 生成数量：1
4. 点击「生成样稿」
5. 检查样稿是否有分镜/旁白/画面描述
6. 点击「确认风格并生成」
7. 等待 Step 3 完成（Mock 模式约 30 秒）
