# 出海视频生成 Agent — 迭代计划

> 当前基线：统一 Seedance 模板 + 标签式时间轴 + Gemini 多模态 + 中转站文件上传 + 图片/视频多模态已跑通。

---

## 一、项目概览

| 维度 | 状态 |
|---|---|
| 核心链路 | 用户输入 → LLM 解析 → 脚本生成 → 本地化 → Provider API → 视频下载 ✅ 已跑通 |
| 支持模型 | Seedance 2.0 + Kling 3.0（leonecloud 中转站），运行时可选 |
| LLM 调用链 | 3 次/变体（creative_parser → script_generator → culture_skills） |
| 多模态 | 图片参考 ✅ / 视频参考 ✅ / 音频参考 📋 未验证 |
| 已知最大风险 | Seedance 对参考视频的内容审核策略（含真人可能触发隐私拦截），官方文档未明示 |

---

## 二、已完成 ✅

### P0 核心架构

| # | 模块 | 交付物 | 验证状态 |
|---|------|--------|----------|
| 1 | 项目脚手架 | Streamlit + LangGraph + SQLite | 全链路跑通 |
| 2 | 数据库 | projects / scripts / videos / generation_logs 4 张表 | 生产环境稳定运行 |
| 3 | 创意解析 | `creative_parser.py` 通用字段解析 | LLM 1 次调用，输出稳定 |
| 4 | 脚本生成 | `script_generator.py` 统一模板 | 直接产出标签式时间轴 seedance_prompt |
| 5 | 本地化 | `experts.py` 韩/台文化适配 | 并行 asyncio.gather，8 组合同时跑 |
| 6 | 安全兜底 | `seedance_formatter.py` 合规清洗 + 约束补全 | 纯规则，0 LLM 调用 |
| 6a | Motion Control（隐化） | `seedance_template.yaml` 按场景类型自动分配运镜风格 + motion 词汇有效性参考 | A/B 验证：固定提示词出片静止，动态提示词出片有轻微镜头运动 |
| 7 | 视频 Provider | `seedance.py` 对接 leonecloud 中转站 | 提交/轮询/下载 全链路 |
| 7a | Kling Provider | `kling.py` 对接 leonecloud 中转站 Kling 3.0 | 提交/轮询/下载 全链路，端到端 success（1080×1920×5s） |
| 7b | Kling Formatter | `kling_formatter.py` 把 seedance_prompt 自动转 Kling 格式（单镜/多镜） | 多镜模式利用 Kling multiShots + multiPrompt |
| 7c | Provider 选择器 | Streamlit 侧边栏 selectbox（Seedance / Kling / 测试模式） | 运行时切换，无需重启 |
| 8 | 并发控制 | `asyncio.Semaphore(5)` + `asyncio.gather` | 同时跑 5 个任务不炸 |
| 9 | 成本追踪 | `cost_tracker.py` + `generation_logs` 表 | 每次生成写入日志 |

### P1 UI 与交互

| # | 功能 | 说明 |
|---|------|------|
| 10 | 极简输入模式 | 单输入框 + 上传区，类似 ChatGPT |
| 11 | 参数控制 | 时长 selectbox、分辨率、分镜数、去 seed/去固定时长 |
| 12 | 样稿确认 | 可编辑 seedance_prompt + 分镜卡片 |
| 13 | 变体标签页 | 韩×TikTok / 韩×Ins / 台×TikTok / 台×Ins 切换 |
| 14 | 批量生成 | `🔄重新生成` 按钮 + 步骤进度展示 |

### P2 多模态

| # | 功能 | 交付物 | 验证状态 |
|---|------|--------|----------|
| 15 | 图片参考 | `image_url` + `role=reference_image` | 端到端 success，输出 720×1280 视频 |
| 16 | 视频参考 | `video_url` + `role=reference_video` | 端到端 success，输出 720×1280 视频（task_20260514010845_834bh3lq） |
| 17 | 文件上传 | 中转站 `POST /api/v2/open/upload` | 图片/视频均可上传，返回公网 URL |
| 18 | 视频预处理 | `file_uploader.py` 自动放大 + 慢放 | 758×426@1.1s → 872×490@2.0s，无感 |

### 关键 Bug 修复

| 日期 | Bug | 根因 | 修复 |
|------|-----|------|------|
| 5-14 | SUBMIT_FAILED NameError | `seedance.py` 重构重试循环时误删 `task_data` 赋值 | 补回 `task_data = data.get("data", {})` |
| 5-14 | InvalidParameter 视频像素不足 | Seedance r2v 要求像素 ≥ 409600，文档未写 | `file_uploader.py` ffmpeg 自动放大 |
| 5-14 | InvalidParameter 视频时长不足 | Seedance r2v 要求时长 ≥ 1.8s，文档未写 | `file_uploader.py` ffmpeg setpts 慢放 |

---

## 三、已知问题 / 风险 ⚠️

| # | 问题 | 影响 | 缓解措施 |
|---|------|------|----------|
| 1 | Seedance 参考视频内容审核 | 含真人视频可能触发 `InputVideoSensitiveContentDetected.PrivacyInformation` 拦截 | 已在 UI 提示用户避免真人素材 |
| 2 | `cameraFixed` API 参数在 t2v 模式下不支持 | 提交时返回 `InvalidParameter: camera_fixed is not supported in t2v, must be empty` | motion control 完全走提示词层面，不在 API 层传 cameraFixed |
| 3 | Seedance 对 prompt 运镜指令服从率有限 | "推近/环绕" 等词汇实际出片效果不稳定 | 当前模板默认保守写法（慢、稳、固定） |
| 4 | 音频参考未验证 | `audio_url` 流程代码已通，但从未真跑过 | 标记为待测，用户上传时给出提示 |
| 4 | 余额/消耗监控缺失 | 中转站无余额查询接口，无法精准计费 | 依赖 code=10006 拦截 + 本地消耗估算 |
| 5 | Kling multiPrompt 单段 prompt >500 字符 | 提交返回 code=10002: multiPrompt[0].prompt 不能超过500字符 | ✅ 已在 KlingFormatter 加截断（>500 截到 497+...） |
| 6 | 轮询策略固定间隔 | 当前 20s 固定轮询，不符合文档建议的自适应阶梯 | 低优先级，不影响功能 |

---

## 四、待推进 📋

### 当前阶段重点

| 优先级 | 任务 | 交付标准 | 预估工时 |
|--------|------|----------|----------|
| **P0** | **Motion Control（已完成隐化层）** | `seedance_template.yaml` 已按场景类型自动分配运镜风格，A/B 验证通过 | ✅ 已完成 |
| P1 | UI 加「稳定/动态」二选一 | Streamlit 侧边栏加一个 selectbox，覆盖模板默认的 motion 强度（提示词层面） | 1 小时 |
| P1 | 音频参考链路验证 | 上传音频 → 提交任务 → 轮询成功 → 下载视频，全流程跑通 | 2 小时 |

### 后续阶段

| 优先级 | 任务 | 交付标准 |
|--------|------|----------|
| P2 | 接入可灵（Kling） | 替换/补充 Seedance，按真实文档实现鉴权/请求/响应 | ✅ 已完成（v1.9）|
| P2 | 生成前关键帧确认 | 脚本确认页展示 AI 生成首帧预览，用户确认后再提交视频任务 |
| P3 | 轮询策略自适应 | 前 30s 每 3s / 30s~2min 每 5s / 2min 后每 10s |
| P3 | 参考视频内容合规预检 | 上传后先走一次轻量安全检测，避免提交后才被拒 |
| 持续 | 提示词质量优化 | 收集 Seedance 出片反馈，迭代 `seedance_template.yaml` |

---

## 五、版本记录

| 版本 | 日期 | 说明 |
|------|------|------|
| v1.0 | 2026-05-13 17:58 | 初稿 |
| v1.1 | 2026-05-13 18:35 | P0 参数UI完成 |
| v1.2 | 2026-05-13 19:20 | P1 批量管线+确认交互完成 |
| v1.3 | 2026-05-13 21:45 | P2 图片多模态完成 |
| v1.4 | 2026-05-13 22:30 | 删除标准模式 + 长期计划 |
| v1.5 | 2026-05-13 23:50 | 中转站上传替代 OSS（视频多模态阻塞结论后被推翻） |
| v1.6 | 2026-05-14 00:35 | 视频多模态解除阻塞：修 NameError + 加分辨率自动放大 |
| v1.7 | 2026-05-14 10:45 | 补 r2v 时长 ≥1.8s 自动慢放 + 端到端 success 验证（用户裁剪视频跑通） |
| v1.8 | 2026-05-14 11:50 | Motion Control 隐化完成：模板按场景分配运镜 + A/B 验证提示词层面有效；发现 cameraFixed 在 t2v 下不支持 |
| v1.9 | 2026-05-14 13:48 | Kling 3.0 接入：完整 Provider + Formatter + UI 选择器；端到端 success（1080×1920×5s）；与 Seedance 共享 leonecloud 中转站 |
