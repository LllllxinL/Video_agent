# 出海视频生成 Agent — 架构与工作流

---

## 1. 系统架构图

```mermaid
graph TB
    subgraph UI["🖥️ Streamlit 前端"]
        INPUT["文本输入 + 多模态上传<br/>图片/视频/音频"]
        CONFIRM["样稿确认页<br/>可编辑 seedance_prompt"]
        RESULT["结果展示页<br/>视频播放 + 下载"]
    end

    subgraph LLM["🧠 LLM 调用链 (3 次/变体)"]
        PARSER["creative_parser<br/>创意解析 → 通用字段"]
        GENERATOR["script_generator<br/>统一模板 → 标签式时间轴 prompt"]
        CULTURE["culture_skills<br/>地区本地化<br/>Korea / Taiwan"]
    end

    subgraph CORE["⚙️ 核心处理"]
        FORMATTER["seedance_formatter<br/>合规清洗 + 约束补全<br/>纯规则，0 LLM 调用"]
        SAFETY["safety_checker<br/>内容安全预检"]
        COMPRESS["prompt_compressor<br/>超长自动压缩"]
    end

    subgraph PROVIDER["🎬 视频生成 Provider"]
        SEEDANCE["SeedanceProvider<br/>POST /api/v2/open/aigc/seedance2-0"]
        FILE_UPLOAD["file_uploader<br/>中转站上传<br/>+ 分辨率/时长自动预处理"]
    end

    subgraph INFRA["🗄️ 基础设施"]
        DB["SQLite<br/>projects / scripts / videos<br/>generation_logs"]
        COST["cost_tracker<br/>成本追踪"]
    end

    INPUT --> PARSER
    PARSER --> GENERATOR
    GENERATOR --> CONFIRM
    CONFIRM -->|"用户确认"| CULTURE
    CULTURE --> FORMATTER
    FORMATTER --> SAFETY
    SAFETY --> COMPRESS
    COMPRESS --> FILE_UPLOAD
    FILE_UPLOAD --> SEEDANCE
    SEEDANCE -->|"轮询 + 下载"| RESULT
    RESULT --> DB
    RESULT --> COST

    style UI fill:#e1f5fe
    style LLM fill:#fff3e0
    style CORE fill:#f3e5f5
    style PROVIDER fill:#e8f5e9
    style INFRA fill:#fce4ec
```

---

## 2. 用户工作流图

```mermaid
sequenceDiagram
    actor User as 👤 用户
    participant UI as Streamlit UI
    participant LLM as Gemini LLM
    participant Up as 中转站上传
    participant API as Seedance API
    participant DB as SQLite

    Note over User,DB: ── Step 1: 输入创意 ──
    User->>UI: 输入文字创意
    User->>UI: 上传参考素材（图片/视频）
    UI->>Up: 上传文件，获取公网 URL
    Up-->>UI: fileUrl

    Note over User,DB: ── Step 2: 生成样稿 ──
    UI->>LLM: creative_parser（创意解析）
    LLM-->>UI: 结构化信息（主体/主题/情绪/受众）
    UI->>LLM: script_generator（统一模板）
    LLM-->>UI: seedance_prompt（标签式时间轴）
    UI->>User: 展示样稿，等待确认

    Note over User,DB: ── Step 3: 确认样稿 ──
    User->>UI: 编辑 prompt / 调整参数
    User->>UI: 点击「确认并生成」

    Note over User,DB: ── Step 4: 本地化 + 安全处理 ──
    UI->>LLM: culture_skills（地区适配）
    LLM-->>UI: 本地化 seedance_prompt
    UI->>UI: 合规清洗 + 约束补全
    UI->>UI: 安全预检 + prompt 压缩

    Note over User,DB: ── Step 5: 视频生成 ──
    UI->>Up: 按需上传参考素材
    Up-->>UI: 公网 URL
    UI->>API: 提交任务（content 数组含 text+image_url+video_url）
    API-->>UI: taskId
    loop 轮询（每 20s）
        UI->>API: GET /aigc/{taskId}
        API-->>UI: status: processing
    end
    API-->>UI: status: success + video_url

    Note over User,DB: ── Step 6: 结果展示 ──
    UI->>API: 下载视频
    API-->>UI: video.mp4
    UI->>DB: 写入 videos 表 + generation_logs
    UI->>User: 展示视频，可下载
```

---

## 3. 数据流图

```mermaid
graph LR
    subgraph 用户输入
        A[文字创意] --> B[CreativeInput]
        C[图片/视频/音频] --> B
    end

    B --> D[StructuredInfo<br/>scene_type, subject, theme, mood<br/>key_elements, reference_*]
    D --> E[ScriptDraft<br/>content, seedance_prompt<br/>scenes, reference_*]
    E --> F[LocalizedScript<br/>region, platform<br/>seedance_prompt, api_params]

    F --> G[Seedance API Payload]
    G -->|"content[0]: text"| H1[提示词]
    G -->|"content[1+]: image_url"| H2[参考图片]
    G -->|"content[n]: video_url"| H3[参考视频]
    G -->|"ratio/duration/resolution"| H4[参数]

    H1 & H2 & H3 & H4 --> I[Seedance 2.0]
    I --> J[taskId → 轮询 → video.mp4]

    style B fill:#e3f2fd
    style D fill:#fff8e1
    style E fill:#fce4ec
    style F fill:#e8f5e9
    style I fill:#f3e5f5
```

---

## 4. 关键指标

| 指标 | 数值 |
|---|---|
| LLM 调用次数/变体 | 3 次（creative_parser + script_generator + culture_skills） |
| 支持地区 | 韩国、台湾 |
| 支持平台 | TikTok、Instagram |
| 支持输入类型 | 纯文本 / 文本+图片 / 文本+视频 / 文本+图片+视频 |
| 视频时长 | 5-15 秒 |
| 分辨率 | 480p / 720p / 1080p |
| 宽高比 | 9:16（竖屏）/ 16:9（横屏）/ 1:1（方形） |
| 生成耗时 | 纯文本 1-3 分钟 / 多模态 2-5 分钟 |
