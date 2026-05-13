# 出海视频生成 Agent — 项目进度跟踪

> 本文档用于跟踪各阶段进度，每次进入新阶段时更新并追加记录。

---

## 第一阶段（2026-05-08）— 基础架构与 Mock 链路打通

### 已完成 ✅

| 模块 | 文件 | 说明 |
|------|------|------|
| 项目脚手架 | 全仓库 | LangGraph + Streamlit + SQLite 架构搭建 |
| 数据库模型 | `src/database.py` | 4 张表：projects / scripts / videos / generation_logs |
| 创意解析 | `src/nodes/creative_parser.py` | 极简/标准双模式，DeepSeek 接入 |
| 脚本生成 | `src/nodes/script_generator.py` | 含分镜/旁白/画面描述，多字段名兼容兜底 |
| 脚本确认 | `src/app.py` 第 220-304 行 | 可编辑 + 确认，唯一人工卡点 |
| 批量裂变 | `src/nodes/experts.py` | 韩/台 × TikTok/Ins，asyncio.gather 并行 |
| 自动质检 | `src/nodes/quality_checker.py` | LLM 质检，标记 passed/warning |
| 安全预检 | `src/nodes/safety_checker.py` | 内容合规检查 |
| Prompt 压缩 | `src/nodes/prompt_compressor.py` | 超长自动压缩 |
| 错误处理 | `src/utils/error_handler.py` | 错误分类 + 退避重试策略 |
| 视频 Provider 抽象 | `src/providers/base.py` | 统一接口 + 异步轮询 + gen_logs |
| Mock Provider | `src/providers/mock.py` | demo 视频复制，用于测试 |
| Kling Provider | `src/providers/kling.py` | 骨架代码，待按真实文档补全 |
| Seedance Provider | `src/providers/seedance.py` | 骨架代码，待接入 |
| 字幕压制 | `src/nodes/post_processor.py` | ffmpeg SRT 合成 |
| 发布 Mock | `src/nodes/publisher_mock.py` | 模拟发布流程 + 标签建议 |
| 成本追踪 | `src/utils/cost_tracker.py` | GenerationLog 写入 + actual_cost 累计 |
| Streamlit 看板 | `src/app.py` | 4 页：输入 → 确认 → 生成 → 结果 |
| 并发控制 | `src/app.py` 第 390 行 | Semaphore(5) + asyncio.gather |
| 参考图上传 | `src/app.py` 标准模式 | 1-9 张图片上传并保存本地路径 |
| Pydantic 兼容 | `src/app.py` / `src/workflow.py` | `.dict()` → `.model_dump()` |
| SQLAlchemy Session 修复 | `src/database.py` | `expire_on_commit=False`，解决 DetachedInstanceError |
| 单元测试 | `tests/test_core.py` | 15 项：模型 / 错误处理 / 解析器 |
| Provider 测试 | `tests/test_providers.py` | 7 项：MockProvider 全流程 |
| E2E 集成测试 | `tests/test_e2e.py` | 46 项：输入 → 视频 → DB 全链路 |

### 修复的关键 Bug

| Bug | 原因 | 修复文件 |
|-----|------|---------|
| Python 3.9 `dict \| None` 语法错误 | Streamlit 环境为 Python 3.9，不支持 PEP 604 | `src/app.py` |
| `project.id` 为 None 导致数据丢失 | SQLAlchemy `default` 在 flush 后才赋值 | `src/app.py`（预生成 UUID 显式传入） |
| `DetachedInstanceError` | `expire_on_commit=True` + 跨 with 块访问 ORM | `src/database.py` |
| 旁白台词为空 | 解析器只识别 `narration`，未覆盖其他字段名 | `src/nodes/script_generator.py` |

### 已知问题 / 风险 ⚠️

1. **视频 API 未接入**：当前所有视频为 demo 复制，无真实生成
2. **可灵 API Key 为占位符**：`KLING_API_KEY=your_kling_api_key`
3. **余额检查未实现**：`MIN_BALANCE_THRESHOLD` 定义了但无检查逻辑
4. **Streamlit 进度非实时**：`asyncio.run` 阻塞页面渲染，进度条是阶段性更新

---

## 第二阶段（进行中）— Seedance Prompt Engineering + UI 灵活控制

### 目标
Mentor 要求优先完成两项：
1. **Seedance Prompt 翻译官**：将上游专家系统输出的脚本转化为 Seedance 能看懂的高质量画面描述
2. **UI 灵活控制**：让用户自选地区/平台组合，而非固定 n×1 或 n×4

### 待做清单

#### A. Seedance Prompt 翻译官（`SeedancePromptFormatter`）

- [ ] **新建 `src/nodes/seedance_formatter.py`**
  - 核心类 `SeedancePromptFormatter`，接收上游脚本 + region + platform 参数
  - **合规清洗**：自动替换真人/明星/网红名字 → "虚拟数字人" / "精致的东亚女性虚拟面容"
  - **翻译扩写**：干瘪描述（如"展示精华水"）→ K-beauty 爆款视觉（如"微距镜头，水光肌质感..."）
  - **语法组装**：严格按「主体动作 + 空间光影背景 + 镜头特效调度」重组
  - **风格注入**：根据 (region, platform) 动态选择（Korea→K-beauty，Taiwan→台式生活感）
  - **旁白融合**：将 voiceover 嵌入为 `「角色」说："..."，画面底部出现字幕`
  - **正向约束**：Seedance 不支持 negative prompt，约束写进正向描述（"纯净画面无水印..."）
  - **最终清洗**：去除 markdown / SD 标签 / 括号内容 / AI 废话
  - **API 参数输出**：`ratio`（按 platform）、`duration`（按文字量动态 4s/8s）、`generate_audio`

- [ ] **修改 `src/nodes/prompt_compressor.py`**
  - 从字符截断改为结构化精简（保持 6 步公式完整性）

- [ ] **修改 `src/providers/seedance.py`**
  - 按火山引擎真实 API 格式实现；支持 content 数组
  - 鉴权：AK/SK → Bearer token

#### B. UI 灵活控制（地区/平台自选）

- [ ] **修改 `src/nodes/experts.py`**
  - `generate_all_variants` 改为接收 `regions` / `platforms` 列表参数
  - 只生成用户选中的组合，不再固定 n×4

- [ ] **修改 `src/app.py` 输入页**
  - 增加地区复选框：☑ 韩国 ☑ 台湾
  - 增加平台复选框：☑ TikTok ☑ Instagram
  - 预计视频数实时计算：`n × len(regions) × len(platforms)`
  - 默认全选（正式使用），测试阶段用户可只勾 1-2 个组合

---

## 第三阶段（2026-05-11 14:20:12）— Agent 架构重构（12 步 → 7 步）

### 目标
重构当前过度复杂的 Agent 链路，从电商带货专用收敛为通用化场景路由，LLM 调用次数从 42 次降至 11 次（减少 74%）。

### 一、新数据流（12 步 → 7 步）

```
用户输入（文本 + 可选多模态素材 + 参数）
    ↓
Step 0: LLM 场景识别 → scene_type（6 类）
    ↓
Step 1: LLM 创意解析 → 通用字段（subject/theme/mood/audience/key_elements）
    ↓
Step 2: LLM 脚本生成（按 scene_type 路由不同模板）→ ScriptDraft
    ↓
Step 3: 样稿确认（结构化卡片，用户可改文本/参数/分镜数/素材）
    ↓
Step 4: LLM 地区适配（韩/台 × culture_skill.yaml）→ 本地化 visual_prompt
    ↓
Step 5: 平台参数确定（只产 api_params，不改内容）
    ↓
Step 6: 安检（合规清洗 + 最终清洗）+ 多模态 content 数组组装
    ↓
Step 7: Seedance API 调用
```

**LLM 调用次数（n=2，4 组合）**：1（场景识别）+ 1（创意解析）+ 1（脚本生成）+ 8（地区适配）= **11 次**，比当前 42 次减少 74%。

### 二、模型层设计

| 模型 | 字段 | 说明 |
|------|------|------|
| `CreativeInput` | text, subject, theme, mood, audience, key_elements[], reference_images/videos/audios[] | 用户输入 |
| `StructuredInfo` | scene_type, subject, theme, mood, audience, key_elements[], product_name(可选), selling_points(可选) | 通用化 |
| `ScriptDraft` | scene_type, content, scenes[], visual_prompt, metadata | 母版脚本 |
| `LocalizedScript` | region, platform, content, visual_prompt, scenes[], api_params, style_tags | 本地化后 |

**兼容策略**：`StructuredInfo` 保留 `product_name` / `selling_points` 为 `Optional`，电商场景下由 `scene_type` 分支填充。

### 三、Prompt 文件结构

```
prompts/
├── scene_classifier.yaml          # Step 0: 场景识别
├── creative_parser.yaml           # Step 1: 创意解析（通用字段）
├── script_templates/              # Step 2: 按场景路由
│   ├── commerce.yaml              # 电商带货
│   ├── entertainment.yaml         # 娱乐内容
│   ├── lifestyle.yaml             # 生活记录
│   ├── education.yaml             # 教育科普
│   ├── drama.yaml                 # 剧情短片
│   └── generic.yaml               # 通用兜底
├── culture_skills/                # Step 4: 地区文化技能
│   ├── culture_korea.yaml
│   └── culture_taiwan.yaml
└── safety_checker.yaml            # Step 6: 安全预检
```

### 四、参数规则

| 参数 | 用户可改 | 用户没填 |
|------|----------|----------|
| `duration` | ✅ | 默认 9s |
| `ratio` | ✅ | 平台映射（TikTok/Ins=9:16） |
| `resolution` | ✅ | 720p |
| `watermark` | ✅ | false |
| `seed` | ✅ | 随机 |
| `num_shots` | ✅（高级） | LLM 在弹性规则内判断 |
| `generate_audio` | ❌ | LLM 判断 |
| `camera_fixed` | ❌ | false |

**分镜弹性规则**：
- 4-7s → 强制 1 镜
- 8-10s → 1-2 镜
- 11-15s → 1-3 镜（含单镜长视频）
- 每镜最短 3s，多镜时建议 ≤ 8s

### 五、删除清单（死代码 + 冗余）

| 文件/逻辑 | 原因 |
|-----------|------|
| `workflow.py` | `app.py` 不调用，独立流程已废弃 |
| `src/nodes/experts.py` 中 `_enhance_visual_prompt()` | 合并到翻译官风格注入 |
| `src/nodes/experts.py` 中 `tiktok_formatter` LLM 调用 | 不改 content，浪费调用 |
| `src/nodes/experts.py` 中 `instagram_formatter` LLM 调用 | 同上 |
| `seedance_formatter.py` 中 voiceover 相关逻辑 | `generate_audio=false` 默认，旁白不生效 |
| `seedance_formatter.py` 中 `_step2_translate_expand()` | 上游已是长文本，死代码 |
| `config/platforms.py` 中硬编码文化规则 | 改为 `culture_skills` yaml |
| `post_processor.py` 中 `_create_srt` 空格分句 | 中文 bug，改为字符数分句 |

### 六、后续 12 个执行步骤

| # | 任务 | 依赖 | 优先级 |
|---|------|------|--------|
| 1 | `config/duration_rules.py` + `parameter_defaults.py` | 无 | P0 |
| 2 | 重写 `models.py`（通用字段） | 无 | P0 |
| 3 | 新建 `prompts/scene_classifier.yaml` | 无 | P0 |
| 4 | 新建 6 个 `prompts/script_templates/*.yaml` | 无 | P0 |
| 5 | 重写 `creative_parser.py`（通用化 + 场景识别） | 2, 3 | P0 |
| 6 | 重写 `script_generator.py`（按 `scene_type` 路由） | 2, 4 | P0 |
| 7 | 简化 `experts.py`（移除 `_enhance` + formatter LLM 调用） | 无 | P0 |
| 8 | 精简 `seedance_formatter.py`（移除 voiceover） | 无 | P0 |
| 9 | 重写 `app.py`（通用场景表单 + 高级参数） | 1, 2 | P0 |
| 10 | 改 `database.py`（Script 表加 scenes） | 2 | P1 |
| 11 | 删除死代码（`workflow.py` / voiceover / formatter LLM） | 7, 8 | P1 |
| 12 | 修复 `quality_checker.py` + `post_processor.py` | 无 | P1 |

### 进度状态（2026-05-11 15:26:57 全部完成）

- [x] **Step 1**：配置文件（`config/duration_rules.py` + `parameter_defaults.py`）
- [x] **Step 2**：`models.py` 已重写为通用字段
- [x] **Step 3**：`prompts/scene_classifier.yaml` 新建
- [x] **Step 4**：6 个 `prompts/script_templates/*.yaml` 新建
- [x] **Step 5**：`creative_parser.py` 重写（通用化 + 场景识别，2 次/1 次 LLM）
- [x] **Step 6**：`script_generator.py` 重写（按 `scene_type` 路由 6 模板）
- [x] **Step 7**：`experts.py` 简化 + `culture_skills/{korea,taiwan}.yaml` 新建
- [x] **Step 8**：`seedance_formatter.py` 精简（移除 voiceover + `_step2_translate_expand`）
- [x] **Step 9**：`app.py` 重写（通用场景表单 + 高级参数 sidebar）
- [x] **Step 10**：`database.py` 改 Script 表加 `scenes` JSON 字段
- [x] **Step 11**：删除死代码（`workflow.py`、`platforms.py`、4 个旧 formatter prompt）
- [x] **Step 12**：`quality_checker.py` + `post_processor.py` 修复

### LLM 调用优化结果
重构前：42 次（电商专用链路）
重构后：11 次（通用化 6 场景路由）
**减少 74%**

---

## 第四阶段（待开始）— 真实视频 API 接入

### 目标
拿到 API Key 后，把 Mock 换成真实视频生成。

### 待做清单

- [ ] **可灵 API 接入**
  - 目标文件：`src/providers/kling.py`
  - 说明：按真实文档修正鉴权/请求/响应字段
- [ ] **Seedance API 接入**
  - 目标文件：`src/providers/seedance.py`
  - 说明：火山引擎 AccessKey/SecretKey 鉴权
- [ ] **余额检查 + 熔断**
  - 目标文件:新建 `src/utils/balance_checker.py`
  - 说明：生成前检查余额，低于阈值自动暂停
- [ ] **Prompt 持续优化**
  - 目标文件：`prompts/*.yaml`
  - 说明：视觉描述质量、本地化准确度、负向提示词
- [ ] **端到端演示数据**
  - 说明：3-5 组不同场景的真实成品视频

---

## 第五阶段（待开始）— 锦上添花

### 待做清单

- [ ] 脚本确认页分镜卡片式预览
- [ ] 结果页批量下载（ZIP 打包）
- [ ] 成本预估弹窗（确认前显示费用）
- [ ] Whisper 精准字幕对齐（替代当前均匀分配）

---

## 第三阶段 v2（2026-05-12 10:42:35）— Seedance 最佳实践重构

### 背景
阅读 Seedance 2.0 官方指南 + 2868 条社区高质量 prompt 示例后，发现：
- 8 维公式（主体+动作+场景+光影+镜头+风格+画质+约束）是**场景无关**的
- 6 类场景分类是伪命题，统一模板 + 用户确认即可覆盖
- LLM 应该直接输出 Seedance 可消费的标签式时间轴格式，不需要"翻译官"中间层

### 核心改动

| 改动 | 说明 |
|------|------|
| 删除 6 个 scene_type 模板 | `script_templates/{commerce,entertainment,...}.yaml` 全删 |
| 删除 scene_classifier.yaml | 不再需要 LLM 场景识别 |
| 新建 `seedance_template.yaml` | 1 个统一模板，嵌入 5 条铁律 + 8 维公式 + 内容类型引导 + 单镜/多镜双模式 |
| 删除 classify_scene | `creative_parser.py` 移除场景识别，1 次 LLM 完成通用字段解析 |
| 重写 `script_generator.py` | 直接加载统一模板，产出 `{content, seedance_prompt}` |
| 重写 `experts.py` | 本地化直接作用于 seedance_prompt 文本，保持标签结构 |
| 精简 `seedance_formatter.py` | 从 700 行 → 160 行，只留合规清洗 + 约束补全 + 长度告警 |
| 重写 `culture_skills/*.yaml` | 只做视觉风格注入，**不改 prompt 语言**（Seedance 中文原生最佳） |
| 修改 `models.py` | ScriptDraft/LocalizedScript 加 seedance_prompt，删 force_scene_type |
| 修改 `app.py` | 移除场景选择器，样稿确认页展示 seedance_prompt 可编辑 |

### 最终 LLM 调用链（3 次）
```
用户输入
  → creative_parser (1次 LLM：通用字段解析)
  → script_generator (1次 LLM：seedance_prompt 生成)
  → 人工确认
  → culture_skills (1次 LLM/地区：视觉风格注入，保持中文)
  → seedance_formatter (纯规则安全兜底)
  → Seedance API
```

### 关键 bug 修复
| 问题 | 修复 |
|------|------|
| DeepSeek json_object 400 | `llm_client.call_json` 自动注入 JSON 提示 |
| LLM 不按 schema 输出 | `_extract_script` 兼容 shots/scenes、title/content 等别名 |
| 场景识别全返 generic | 兼容 scene/scene_type 字段名（后整层删除） |
| culture_skills 缺 output_format | `experts.py` 注入 output_format |
| formatter 同步/异步不匹配 | app.py 去掉 await |

### 已删除文件（17 个）
- `prompts/scene_classifier.yaml`
- `prompts/script_templates/` 下 6 个 yaml
- `prompts/script_draft.yaml`
- `prompts/korean_localizer.yaml` / `taiwan_localizer.yaml`
- `prompts/tiktok_formatter.yaml` / `instagram_formatter.yaml`
- `src/workflow.py`
- 旧 `seedance_formatter.py` 中 500+ 行逻辑（_step3/5/6, _build_shots_*, _MAP 常量等）

---

## 第四阶段（2026-05-12 13:55:22）— 真实 Seedance API 接入

### 背景
拿到第三方中转站（leonecloud）API，$100 测试额度。接入后跑多条真实视频，prompt 质量验证通过。

### API 信息（leonecloud 中转站）

| 项目 | 值 |
|------|-----|
| Base URL | `https://mm-internal-cn.leonecloud.com` |
| 创建任务 | `POST /api/v2/open/aigc/seedance2-0` |
| 查询任务 | `GET /api/v2/open/aigc/{taskId}` |
| 鉴权 | `Bearer Token` |
| 时长 | 4~15 秒 |
| 分辨率 | 480p / 720p / 1080p |
| 处理时间 | 1~3 分钟（文本）/ 2~5 分钟（多模态） |

### 改动

| 改动 | 说明 |
|------|------|
| 重写 `seedance.py` | 端点改为 `/api/v2/open/aigc/seedance2-0`，响应解析适配中转站格式（`data.taskId` / `data.status` / `data.result[]`） |
| `.env` 配置 | 新增 `SEEDANCE_API_KEY` / `SEEDANCE_BASE_URL` / `SEEDANCE_MODEL` |
| 状态映射 | `processing` → `success` → `completed`；`failed` → `failed` |
| 参数 camelCase | `generateAudio` / `cameraFixed` / `returnLastFrame` 适配中转站命名 |

### 测试结论
- 全链路跑通：输入创意 → prompt 生成 → 本地化 → seedance API → 下载视频 → 结果展示
- prompt 质量达标：标签式时间轴格式产出质量良好，Seedance 生成的视频效果满意

### 已知待办
- [ ] **余额/消耗监控**（P0）：当前中转站无余额查询接口，需等官方文档后实现 code=10006 拦截 + 本地消耗统计
- [ ] **轮询策略优化**：当前采用固定间隔，文档建议自适应（前 30s 每 3s / 30s~2min 每 5s / 2min 后每 10s）

---

## 第五阶段（规划中）— 多模态感知

| 任务 | 说明 |
|------|------|
| 图片 → 视觉描述 | 用户上传产品/场景图，LLM 自动提取外观、材质、颜色，写入 prompt |
| @引用透传 | 参考图作为 `image_url` 嵌入 Seedance API content 数组 |
| 视频/音频参考 | 支持运镜参考视频、风格参考音频 |

## 第六阶段（规划中）— 上下文记忆 + 知识库

| 任务 | 说明 |
|------|------|
| 品牌信息库 | 持久化品牌名、产品线、目标用户、品牌调性，自动注入 prompt |
| 风格偏好学习 | 记录用户历史确认/修改的风格偏好，后续自动推荐 |
| 项目模板复用 | 同品牌不同产品复用同一套风格参数 |

## 第七阶段（规划中）— 交互体验优化

| 任务 | 说明 |
|------|------|
| 分镜卡片式预览 | 样稿确认页可视化展示每个镜头 |
| 结果页批量下载 | ZIP 打包下载 |
| 成本预估 | 确认前显示预估费用（依赖余额接口） |

## 第八阶段（远期）— 自主规划

| 任务 | 说明 |
|------|------|
| 内容系列编排 | AI 规划多期内容主题 |
| A/B 版本测试 | 同一创意多风格版本 |
| 效果反馈闭环 | 用户评分反馈到 prompt 迭代 |

## 灵活规划事项

| 事项 | 优先级 | 说明 |
|------|--------|------|
| 余额/消耗监控 | P0 | 等官方文档，实现 code=10006 拦截 + 精准统计 |
| 轮询策略自适应 | P1 | 按文档建议的阶梯轮询 |
| AI Native 产品形态 | P2 | 讨论 skill/API/SaaS 封装方向 |

---

## 时间轴

| 阶段 | 日期 | 里程碑 |
|------|------|--------|
| 第一阶段 | 2026-05-08 | 基础架构完成，Mock 链路全通 |
| 第二阶段 | 2026-05-11 14:20:12 | 12 步重构（调用 -74%，通用化） |
| 第三阶段 v2 | 2026-05-12 10:42:35 | Seedance 最佳实践（统一模板 + 标签式时间轴 + 砍翻译官） |
| 第四阶段 | 2026-05-12 13:55:22 | 真实 Seedance API 接入（leonecloud 中转站）+ 测试验证通过 |
| 第五阶段 | 待定 | 多模态感知 |
| 第六阶段 | 待定 | 上下文记忆 + 知识库 |
| 第七阶段 | 待定 | 交互体验优化 |
| 第八阶段 | 远期 | 自主规划 |
