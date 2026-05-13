"""Streamlit 主应用"""

import streamlit as st
import asyncio
import nest_asyncio
import json
import time
from typing import Optional
from pathlib import Path
from datetime import datetime

# 修复 asyncio 嵌套事件循环问题（必须在任何异步操作前应用）
nest_asyncio.apply()

# 初始化数据库
from src.database import init_db, get_db, Project, Script, Video
init_db()

from src.models import CreativeInput, StructuredInfo
from src.nodes.creative_parser import parse_creative_input
from src.nodes.script_generator import generate_script_draft
from src.nodes.experts import generate_all_variants
from src.nodes.quality_checker import batch_check_quality
from src.nodes.prompt_compressor import compress_prompt
from src.nodes.safety_checker import check_safety
from src.nodes.post_processor import add_subtitles
from src.nodes.seedance_formatter import SeedancePromptFormatter
from src.providers.mock import MockProvider
from src.providers.seedance import SeedanceProvider, VideoError
from src.utils.cost_tracker import write_gen_log, add_actual_cost, flush_provider_logs
from config.settings import (
    OUTPUT_DIR, LLM_API_KEY,
    MAX_CONCURRENT_GENERATIONS, SEEDANCE_API_KEY, POLL_INTERVAL, MAX_POLL_ATTEMPTS,
)
from config.duration_rules import DEFAULT_DURATION, get_shot_range
from config.parameter_defaults import RESOLUTION_OPTIONS, DEFAULT_PARAMS

# 设置页面
st.set_page_config(
    page_title="出海视频生成 Agent",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 出海视频生成 Agent")
st.markdown("输入创意，自动生成韩国/台湾 × TikTok/Instagram 矩阵视频")

# ============ API Key 检查 ============
api_key_missing = not LLM_API_KEY or len(LLM_API_KEY) < 20
if api_key_missing:
    st.warning("⚠️ **DeepSeek API Key 未配置** — 脚本生成将使用基础模板（质量受限）。"
               "请在 `.env` 文件中设置 `DEEPSEEK_API_KEY`。")

# Session State 初始化
if "page" not in st.session_state:
    st.session_state.page = "input"
if "structured_info" not in st.session_state:
    st.session_state.structured_info = None
if "draft_script" not in st.session_state:
    st.session_state.draft_script = None
if "project_id" not in st.session_state:
    st.session_state.project_id = None
if "scripts" not in st.session_state:
    st.session_state.scripts = []
if "generation_mode" not in st.session_state:
    st.session_state.generation_mode = "mock"

# 侧边栏
with st.sidebar:
    st.header("⚙️ 设置")

    st.markdown("**生成模式**")
    generation_mode = st.session_state.get("generation_mode", "mock")
    col_test, col_seedance = st.columns(2)
    with col_test:
        if st.button("🧪 测试", use_container_width=True,
                     type="primary" if generation_mode == "mock" else "secondary"):
            st.session_state.generation_mode = "mock"
            st.rerun()
    with col_seedance:
        if st.button("🎬 Seedance", use_container_width=True,
                     type="primary" if generation_mode == "full" else "secondary"):
            st.session_state.generation_mode = "full"
            st.rerun()

    st.divider()
    st.markdown("**矩阵配置**")

    # 地区选择
    if "selected_regions" not in st.session_state:
        st.session_state.selected_regions = ["korea", "taiwan"]
    if "selected_platforms" not in st.session_state:
        st.session_state.selected_platforms = ["tiktok", "instagram"]

    regions = st.multiselect(
        "地区",
        options=["korea", "taiwan"],
        default=st.session_state.selected_regions,
        format_func=lambda x: {"korea": "韩国", "taiwan": "台湾"}[x],
    )
    st.session_state.selected_regions = regions

    platforms = st.multiselect(
        "平台",
        options=["tiktok", "instagram"],
        default=st.session_state.selected_platforms,
        format_func=lambda x: {"tiktok": "TikTok", "instagram": "Instagram"}[x],
    )
    st.session_state.selected_platforms = platforms

    combo_count = len(regions) * len(platforms)
    st.markdown(f"- 当前组合：{combo_count} 个版本")
    st.markdown(f"- 预计视频数：n × {combo_count}")

    # 费用预估（按 Seedance 单个视频约 2.5 元估算）
    n_val = st.session_state.get("n", 2)
    est_cost = n_val * combo_count * 2.5
    st.caption(f"💰 预计消耗：约 ¥{est_cost:.1f}（按当前选择）")

    st.divider()
    st.markdown("**基础参数**")

    if "duration" not in st.session_state:
        st.session_state.duration = DEFAULT_DURATION
    if "resolution" not in st.session_state:
        st.session_state.resolution = DEFAULT_PARAMS["resolution"]
    if "watermark" not in st.session_state:
        st.session_state.watermark = DEFAULT_PARAMS["watermark"]

    duration = st.selectbox(
        "视频时长",
        options=[5, 7, 9, 11, 13, 15],
        index=[5, 7, 9, 11, 13, 15].index(st.session_state.duration) if st.session_state.duration in [5, 7, 9, 11, 13, 15] else 2,
        format_func=lambda x: f"{x}s",
    )
    st.session_state.duration = duration

    resolution = st.selectbox("分辨率", RESOLUTION_OPTIONS, index=RESOLUTION_OPTIONS.index(st.session_state.resolution))
    st.session_state.resolution = resolution

    watermark = st.toggle("添加水印", value=st.session_state.watermark)
    st.session_state.watermark = watermark

    num_shots = st.number_input(
        "分镜数（0=自动）",
        min_value=0, max_value=None, value=st.session_state.get("num_shots_val", 0),
        help="0 表示由系统按时长弹性规则自动判断。非 0 时按指定值生成",
    )
    st.session_state.num_shots = int(num_shots) if num_shots > 0 else None
    st.session_state.num_shots_val = int(num_shots)
    # 动态软上限提示
    if num_shots > 0:
        max_shots = max(1, duration // 3)  # 每镜最短 3s
        if num_shots > max_shots:
            st.warning(f"当前时长 {duration}s，每镜最短 3s，建议最多 {max_shots} 镜")

    st.divider()
    if st.button("🔄 重置"):
        for key in list(st.session_state.keys()):
            del st.session_state[key]
        st.session_state.page = "input"
        st.session_state.generation_mode = "mock"
        st.rerun()


# ============ 页面 1：创意输入 ============
def render_input_page():
    st.header("Step 1: 输入创意")

    input_mode = st.radio(
        "输入模式",
        ["极简模式", "标准模式"],
        help="极简=一句话快速生成；标准=详细配置"
    )

    if input_mode == "极简模式":
        text = st.text_area(
            "描述你的创意",
            placeholder="例如：夏天到了，美白精华强调清爽不黏腻，适合油皮",
            height=100
        )

        ref_images = st.file_uploader(
            "参考图片（可选，1-9张）", type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True, key="ref_minimal",
            help="产品主图 / 风格参考图"
        )

        # 动态计算组合数
        combo_count = len(st.session_state.get("selected_regions", ["korea", "taiwan"])) * \
                      len(st.session_state.get("selected_platforms", ["tiktok", "instagram"]))

        col1, col2 = st.columns(2)
        with col1:
            n = st.number_input("生成数量 (n)", min_value=1, max_value=10, value=2,
                              help=f"每条创意生成 {combo_count} 个版本")
        with col2:
            st.markdown(f"**预计生成 {int(n) * combo_count} 个视频**")

        if st.button("🚀 生成样稿", type="primary"):
            if not text.strip():
                st.error("请输入创意描述")
                return

            # 保存上传图片到本地
            image_paths: list[str] = []
            if ref_images:
                img_dir = Path(OUTPUT_DIR) / "_uploads" / datetime.now().strftime("%Y%m%d_%H%M%S")
                img_dir.mkdir(parents=True, exist_ok=True)
                for f in ref_images[:9]:
                    fpath = img_dir / f.name
                    fpath.write_bytes(f.read())
                    image_paths.append(str(fpath))

            with st.spinner("正在解析创意并生成样稿..."):
                creative_input = CreativeInput(
                    mode="minimal", text=text,
                    reference_images=image_paths,
                )

                try:
                    # 使用 asyncio.run() 统一执行异步代码
                    structured_info = asyncio.run(parse_creative_input(creative_input))
                    st.session_state.structured_info = structured_info

                    duration = st.session_state.get("duration", DEFAULT_DURATION)
                    num_shots = st.session_state.get("num_shots", None)
                    draft = asyncio.run(generate_script_draft(structured_info, duration=duration, num_shots=num_shots))
                    st.session_state.draft_script = draft

                    # 创建项目记录（预生成 id，避免 SQLAlchemy 默认值要 flush 才生效）
                    import uuid as _uuid
                    proj_id = str(_uuid.uuid4())[:8]
                    with get_db() as db:
                        project = Project(
                            id=proj_id,
                            name=text[:30],
                            input_mode="minimal",
                            raw_input=text,
                            creative_info=structured_info.model_dump(),
                            draft_script={
                                "content": draft.content,
                                "seedance_prompt": draft.seedance_prompt,
                            },
                            status="draft",
                            total_scripts=int(n * combo_count)
                        )
                        db.add(project)
                    st.session_state.project_id = proj_id
                    st.session_state.n = int(n)
                    st.session_state.duration = duration
                    st.session_state.num_shots = num_shots

                    st.session_state.page = "draft_confirm"
                    st.rerun()

                except Exception as e:
                    st.error(f"生成失败: {str(e)}")
                    import traceback
                    st.code(traceback.format_exc())

    else:  # 标准模式
        with st.form("standard_input"):
            st.markdown("📝 通用创意配置")
            col_a, col_b = st.columns(2)
            with col_a:
                subject = st.text_input("主体", placeholder="例如：美白精华 / 办公室翻包 / 台北早餐",
                                       help="视频的核心主体（产品、人物、物品或场景）")
                theme = st.text_input("主题/内容", placeholder="例如：补水提亮 / 夏日清爽护肤")
            with col_b:
                mood = st.selectbox("情绪基调", ["", "高级", "治愈", "搞笑", "热血", "悬疑", "慵懒", "元气", "专业", "温馨", "冷峻"])
                audience = st.text_input("目标受众", placeholder="例如：25-35岁女性，油皮 / 18-30岁Z世代")

            key_elements = st.text_area("关键元素（每行一个）", placeholder="清爽不黏腻\n维C美白\n适合油皮\n微距质感",
                                        height=60, help="你希望视频出现的视觉点、道具或关键卖点")

            # 电商字段（可选）
            st.markdown("---\n🛒 **电商字段（可选）**")
            col_p, col_s = st.columns(2)
            with col_p:
                product_name = st.text_input("产品名称", placeholder="例如：Glow Essence 精华水")
            with col_s:
                selling_points_str = st.text_input("核心卖点（逗号分隔）", placeholder="深层补水, 提亮肤色, 清爽不黏腻")

            text_extra = st.text_area("补充描述（可选）", placeholder="任何额外的创意描述...", height=60)
            ref_images = st.file_uploader(
                "参考图片（可选，1-9张）", type=["png", "jpg", "jpeg", "webp"],
                accept_multiple_files=True,
                help="产品主图 / 风格参考图，会传给视频生成模型"
            )

            # 动态计算组合数
            combo_count = len(st.session_state.get("selected_regions", ["korea", "taiwan"])) * \
                          len(st.session_state.get("selected_platforms", ["tiktok", "instagram"]))

            col1, col2 = st.columns(2)
            with col1:
                n = st.number_input("生成数量 (n)", min_value=1, max_value=10, value=2,
                                  help=f"每条创意生成 {combo_count} 个版本")
            with col2:
                st.markdown(f"**预计生成 {int(n) * combo_count} 个视频**")

            submitted = st.form_submit_button("🚀 生成样稿", type="primary")

        # 保存上传图片到本地
        image_paths: list[str] = []
        if ref_images:
            img_dir = Path(OUTPUT_DIR) / "_uploads" / datetime.now().strftime("%Y%m%d_%H%M%S")
            img_dir.mkdir(parents=True, exist_ok=True)
            for f in ref_images[:9]:
                fpath = img_dir / f.name
                fpath.write_bytes(f.read())
                image_paths.append(str(fpath))

        if submitted:
            if not subject.strip():
                st.error("请填写主体")
                return

            with st.spinner("正在生成样稿..."):
                key_elements_list = [s.strip() for s in key_elements.split("\n") if s.strip()]
                selling_points_list = [s.strip() for s in selling_points_str.split(",") if s.strip()] if selling_points_str else []

                creative_input = CreativeInput(
                    mode="standard",
                    subject=subject,
                    theme=theme,
                    mood=mood,
                    audience=audience,
                    key_elements=key_elements_list,
                    product_name=product_name.strip() or None,
                    selling_points=selling_points_list or None,
                    text=text_extra,
                    reference_images=image_paths,
                )

                try:
                    structured_info = asyncio.run(parse_creative_input(creative_input))
                    st.session_state.structured_info = structured_info

                    duration = st.session_state.get("duration", DEFAULT_DURATION)
                    num_shots = st.session_state.get("num_shots", None)
                    draft = asyncio.run(generate_script_draft(structured_info, duration=duration, num_shots=num_shots))
                    st.session_state.draft_script = draft

                    import uuid as _uuid
                    proj_id = str(_uuid.uuid4())[:8]
                    with get_db() as db:
                        project = Project(
                            id=proj_id,
                            name=subject[:30],
                            input_mode="standard",
                            raw_input=json.dumps({
                                "subject": subject,
                                "theme": theme,
                                "mood": mood,
                                "audience": audience,
                                "key_elements": key_elements_list,
                                "product_name": product_name.strip() or "",
                                "selling_points": selling_points_list,
                            }, ensure_ascii=False),
                            creative_info=structured_info.model_dump(),
                            draft_script={
                                "content": draft.content,
                                "seedance_prompt": draft.seedance_prompt,
                            },
                            status="draft",
                            total_scripts=int(n * combo_count)
                        )
                        db.add(project)
                    st.session_state.project_id = proj_id
                    st.session_state.n = int(n)
                    st.session_state.duration = duration
                    st.session_state.num_shots = num_shots

                    st.session_state.page = "draft_confirm"
                    st.rerun()

                except Exception as e:
                    st.error(f"生成失败: {str(e)}")
                    import traceback
                    st.code(traceback.format_exc())


# ============ 页面 2：样稿确认 ============
def render_draft_confirm_page():
    st.header("Step 2: 确认样稿")

    draft = st.session_state.draft_script
    structured_info = st.session_state.structured_info

    if not draft:
        st.error("没有样稿，请先输入创意")
        st.session_state.page = "input"
        st.rerun()
        return

    st.subheader("📋 解析结果")
    st.markdown(
        f"**主体：** {structured_info.subject}  &nbsp;&nbsp;|&nbsp;&nbsp;  **主题：** {structured_info.theme}"
    )
    st.markdown(
        f"**情绪：** {structured_info.mood}  &nbsp;&nbsp;|&nbsp;&nbsp;  **受众：** {structured_info.audience}"
    )
    if structured_info.key_elements:
        st.markdown(f"**关键元素：** {', '.join(structured_info.key_elements)}")

    st.divider()

    st.subheader("📝 Seedance 提示词预览")

    if api_key_missing:
        st.info("💡 提示：由于 API Key 未配置，样稿使用了基础模板。配置 Key 后可获得高质量脚本。")

    st.caption(f"叙事摘要：{draft.content}")

    edited_prompt = st.text_area(
        "Seedance 提示词（可直接编辑后确认）",
        value=draft.seedance_prompt,
        height=400,
        help="这是最终输入 Seedance 2.0 的提示词。你可以直接修改任何内容。"
    )

    regions = st.session_state.get("selected_regions", ["korea", "taiwan"])
    platforms = st.session_state.get("selected_platforms", ["tiktok", "instagram"])
    combo = len(regions) * len(platforms)
    st.info(f"预计生成 **{st.session_state.n * combo}** 个视频（{st.session_state.n} 条创意 × {combo} 个版本）")

    col1, col2 = st.columns(2)
    with col1:
        if st.button("✏️ 修改后重新生成", use_container_width=True):
            draft.seedance_prompt = edited_prompt
            st.session_state.draft_script = draft
            st.success("已更新样稿")
            st.rerun()

    with col2:
        if st.button("✅ 确认风格并生成", type="primary", use_container_width=True):
            with get_db() as db:
                project = db.query(Project).filter(Project.id == st.session_state.project_id).first()
                if project:
                    project.draft_script = {
                        "content": draft.content,
                        "seedance_prompt": edited_prompt,
                    }
                    project.draft_approved = True
                    project.status = "generating"

            draft.seedance_prompt = edited_prompt
            st.session_state.draft_script = draft

            st.session_state.page = "generating"
            st.rerun()


def _get_provider(mode: str):
    """根据模式选择 Provider，未配置 Seedance 时自动回退 Mock"""
    if mode == "full":
        if SEEDANCE_API_KEY and len(SEEDANCE_API_KEY) >= 20:
            try:
                return SeedanceProvider()
            except VideoError as e:
                st.warning(f"⚠️ Seedance 初始化失败，回退到 Mock: {e.message}")
                return MockProvider()
        else:
            if mode == "full":
                st.info("ℹ️ Seedance API Key 未配置，当前使用 Mock 模式。配置 `SEEDANCE_API_KEY` 后可切换真实生成。")
            return MockProvider()
    return MockProvider()


# ============ 页面 3：批量生成 ============
def render_generating_page():
    st.header("Step 3: 批量生成中")

    if not st.session_state.draft_script or not st.session_state.structured_info:
        st.error("数据丢失，请重新开始")
        st.session_state.page = "input"
        st.rerun()
        return

    if not st.session_state.project_id:
        st.error("会话状态丢失（缺少 project_id），请回到输入页重新开始")
        st.session_state.page = "input"
        st.rerun()
        return

    draft = st.session_state.draft_script
    structured_info = st.session_state.structured_info
    n = st.session_state.get("n", 1)
    project_id = st.session_state.project_id
    mode = st.session_state.generation_mode

    # 读取用户选择的地区/平台
    regions = st.session_state.get("selected_regions", ["korea", "taiwan"])
    platforms = st.session_state.get("selected_platforms", ["tiktok", "instagram"])
    combo_count = len(regions) * len(platforms)

    st.info(f"当前组合：{combo_count} 个版本（{', '.join(regions)} × {', '.join(platforms)}）")

    progress_bar = st.progress(0)
    status_text = st.empty()
    log_placeholder = st.empty()

    # ---- 进度回调（在 asyncio.run 内同步调用安全） ----
    progress_state = {"pct": 0, "logs": []}

    def _update_status(pct: int, msg: str):
        progress_state["pct"] = pct
        progress_bar.progress(pct)
        status_text.text(msg)

    def _append_log(line: str, level: str = "info"):
        progress_state["logs"].append((line, level))
        if level == "success":
            log_placeholder.success(line)
        elif level == "warning":
            log_placeholder.warning(line)
        elif level == "error":
            log_placeholder.error(line)
        else:
            log_placeholder.text(line)

    # ---- 主异步管线 ----
    async def _run_pipeline() -> list[dict]:
        nonlocal mode
        completed = 0
        failed_skipped = 0
        total = int(n * combo_count)

        # 1) 批量裂变（传入用户选择的地区/平台）
        _update_status(10, "正在生成多语言脚本...")
        user_override = {}
        if st.session_state.get("watermark") is not None:
            user_override["watermark"] = st.session_state.watermark
        if st.session_state.get("seed") is not None:
            user_override["seed"] = st.session_state.seed
        scripts = await generate_all_variants(
            draft, n, regions, platforms,
            st.session_state.get("duration", DEFAULT_DURATION),
            st.session_state.get("resolution"),
            user_override or None,
        )
        st.session_state.scripts = scripts
        _update_status(25, f"已生成 {len(scripts)} 条脚本")

        # 2) 自动质检
        _update_status(30, "正在进行质量检查...")
        scripts = await batch_check_quality(
            scripts=scripts, original_content=draft.content,
            product_name=structured_info.product_name or structured_info.subject,
        )
        _update_status(40, f"质检完成，{sum(1 for s in scripts if s.status == 'qa_passed')} 条通过")

        # 3) 保存脚本到 DB
        script_map: dict[tuple, str] = {}
        with get_db() as db:
            for s in scripts:
                rec = Script(
                    project_id=project_id, variant_index=s.variant_index,
                    region=s.region, platform=s.platform,
                    content=s.content, seedance_prompt=getattr(s, 'seedance_prompt', ''),
                    qa_result=s.qa_result, status=s.status,
                )
                db.add(rec)
                db.flush()
                script_map[(s.variant_index, s.region, s.platform)] = rec.id

        # 4) 视频并发合成
        _update_status(50, "开始视频合成...")
        provider = _get_provider(mode)
        sem = asyncio.Semaphore(MAX_CONCURRENT_GENERATIONS)

        # 准备每个脚本的 pre-check
        async def _pre_check(script) -> Optional[dict]:
            """返回 None 表示应跳过"""
            sp = await compress_prompt(script.seedance_prompt if hasattr(script, 'seedance_prompt') and script.seedance_prompt else script.visual_prompt)
            safety = await check_safety(sp)
            if not safety["safe"]:
                _append_log(f"跳过 {script.region}-{script.platform}: {safety['reason']}", "warning")
                return None
            return {"seedance_prompt": sp}

        pre_results = await asyncio.gather(*[_pre_check(s) for s in scripts])

        # 初始化翻译官（放在循环外，避免重复创建）
        formatter = SeedancePromptFormatter()

        async def _process_one(idx: int, script, pre_info: Optional[dict]):
            nonlocal completed, failed_skipped, total
            if pre_info is None:
                total -= 1
                return {"script": script, "result": None, "video_id": None}

            vid = script_map.get((script.variant_index, script.region, script.platform), "")
            if not vid:
                _append_log(f"跳过 {script.region}-{script.platform}: 未找到脚本ID", "error")
                return {"script": script, "result": None, "video_id": None}

            # ── 翻译官：将上游脚本洗练为 Seedance 规范 prompt ──
            seedance_output = formatter.format(
                script=script,
                region=script.region,
                platform=script.platform,
                fixed_duration=script.api_params.get("duration"),
            )
            seedance_prompt = seedance_output["content"][0]["text"]
            api_params = seedance_output.get("api_params", {})

            # ── 保存翻译官输出到本地（供调试查看）──
            debug_dir = Path(OUTPUT_DIR) / project_id / "_seedance_prompts"
            debug_dir.mkdir(parents=True, exist_ok=True)
            # 保存为 .txt 保留换行格式
            txt_path = debug_dir / f"{script.region}_{script.platform}_{script.variant_index}.txt"
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write(seedance_prompt)
            # 同时保存 JSON 供程序读取
            json_path = debug_dir / f"{script.region}_{script.platform}_{script.variant_index}.json"
            with open(json_path, "w", encoding="utf-8") as f:
                import json as _json
                _json.dump(seedance_output, f, ensure_ascii=False, indent=2)

            async with sem:
                out_dir = Path(OUTPUT_DIR) / project_id
                out_dir.mkdir(parents=True, exist_ok=True)
                out_path = str(out_dir / f"{script.region}_{script.platform}_{script.variant_index}.mp4")

                t0 = time.monotonic()

                # ── Step 1: 提交任务 ──
                _append_log(f"[{idx+1}/{total}] {script.region}-{script.platform} → 提交中...", "info")
                try:
                    reference_imgs = getattr(script, 'reference_images', []) or []
                    task_id = await provider.submit_task(
                        prompt=seedance_prompt,
                        reference_images=reference_imgs,
                        api_params=api_params,
                    )
                except Exception as exc:
                    failed_skipped += 1
                    with get_db() as db:
                        db.add(Video(
                            script_id=vid, project_id=project_id, provider=provider.name,
                            status="failed", error_code="SUBMIT_FAILED",
                            error_message=str(exc), cost=0.0,
                        ))
                        db.flush()
                    _append_log(f"[{idx+1}] 提交失败: {exc}", "error")
                    return {"script": script, "result": None, "video_id": vid}

                _append_log(f"[{idx+1}] 已提交 task_id: {task_id[:24]}...", "success")

                # ── Step 2: 轮询状态（实时显示）──
                poll_count = 0
                final_status = None
                while poll_count < MAX_POLL_ATTEMPTS:
                    status = await provider.check_status(task_id)
                    state = status.get("state", "unknown")

                    if state == "completed":
                        video_url = status.get("video_url", "")
                        if not video_url:
                            failed_skipped += 1
                            with get_db() as db:
                                db.add(Video(
                                    script_id=vid, project_id=project_id, provider=provider.name,
                                    status="failed", error_code="NO_VIDEO_URL",
                                    error_message="任务完成但无视频URL", cost=0.0,
                                ))
                                db.flush()
                            _append_log(f"[{idx+1}] 完成但无视频URL", "error")
                            return {"script": script, "result": None, "video_id": vid}
                        final_status = status
                        break

                    if state in ("failed", "error"):
                        failed_skipped += 1
                        with get_db() as db:
                            db.add(Video(
                                script_id=vid, project_id=project_id, provider=provider.name,
                                status="failed", error_code=status.get("error_code", "UNKNOWN"),
                                error_message=status.get("error_message", ""), cost=0.0,
                            ))
                            db.flush()
                        _append_log(f"[{idx+1}] 生成失败: {status.get('error_message', '')}", "error")
                        return {"script": script, "result": None, "video_id": vid}

                    _append_log(
                        f"[{idx+1}] {script.region}-{script.platform} 状态: {state} "
                        f"({poll_count+1}/{MAX_POLL_ATTEMPTS})", "info"
                    )
                    await asyncio.sleep(POLL_INTERVAL)
                    poll_count += 1

                if final_status is None:
                    failed_skipped += 1
                    with get_db() as db:
                        db.add(Video(
                            script_id=vid, project_id=project_id, provider=provider.name,
                            status="failed", error_code="TIMEOUT",
                            error_message=f"轮询超时 ({MAX_POLL_ATTEMPTS}次)", cost=0.0,
                        ))
                        db.flush()
                    _append_log(f"[{idx+1}] 超时", "error")
                    return {"script": script, "result": None, "video_id": vid}

                # ── Step 3: 下载视频 ──
                video_url = final_status.get("video_url", "")
                _append_log(f"[{idx+1}] 下载中...", "info")
                try:
                    file_path = await provider.download_video(video_url, out_path)
                except Exception as exc:
                    failed_skipped += 1
                    with get_db() as db:
                        db.add(Video(
                            script_id=vid, project_id=project_id, provider=provider.name,
                            status="failed", error_code="DOWNLOAD_FAILED",
                            error_message=str(exc), cost=0.0,
                        ))
                        db.flush()
                    _append_log(f"[{idx+1}] 下载失败: {exc}", "error")
                    return {"script": script, "result": None, "video_id": vid}

                elapsed_ms = int((time.monotonic() - t0) * 1000)
                cost = getattr(provider, "cost_per_video", 0.0)

                # ── Step 4: 字幕后处理 ──
                final_path = out_path.replace(".mp4", "_final.mp4")
                await add_subtitles(out_path, script.content[:100], final_path)
                final_file = final_path if Path(final_path).exists() else out_path

                # ── Step 5: 保存结果 ──
                with get_db() as db:
                    db.add(Video(
                        script_id=vid, project_id=project_id, provider=provider.name,
                        file_path=final_file, status="completed",
                        cost=cost, duration=elapsed_ms,
                    ))
                    db.flush()

                add_actual_cost(project_id, cost)
                flush_provider_logs(video_id=vid, provider_name=provider.name, gen_logs=provider.gen_logs)
                write_gen_log(vid, provider.name, "completed", elapsed_ms, "success", cost=cost)

                completed += 1
                _append_log(f"[{completed}/{total}] {script.region}-{script.platform} 完成", "success")
                _update_status(50 + int(completed / max(total, 1) * 45), f"完成 {completed}/{total}")
                return {"script": script, "result": {"status": "completed"}, "video_id": vid}

        results = await asyncio.gather(*[
            _process_one(i, scripts[i], pre_results[i]) for i in range(len(scripts))
        ])

        # 5) 更新项目
        with get_db() as db:
            p = db.query(Project).filter(Project.id == project_id).first()
            if p:
                p.status = "completed"
                p.completed_videos = completed
                p.completed_at = datetime.utcnow()

        st.session_state.completed = completed
        st.session_state.total = total
        return results

    # ---- 执行 ----
    try:
        asyncio.run(_run_pipeline())
        progress_bar.progress(100)
        status_text.text(f"全部完成！成功 {st.session_state.completed}/{st.session_state.total}")
        st.session_state.page = "results"
        st.rerun()
    except Exception as e:
        st.error(f"生成过程中出错: {str(e)}")
        import traceback
        st.code(traceback.format_exc())


# ============ 页面 4：结果展示 ============
def render_results_page():
    st.header("Step 4: 生成结果")

    project_id = st.session_state.get("project_id", "")
    if not project_id:
        st.error("项目数据丢失")
        return

    with get_db() as db:
        project = db.query(Project).filter(Project.id == project_id).first()

    if not project:
        st.error("项目数据丢失")
        return

    # 统计卡片
    cols = st.columns(4)
    with cols[0]:
        st.metric("总脚本数", project.total_scripts)
    with cols[1]:
        st.metric("成功视频", project.completed_videos)
    with cols[2]:
        failed = project.total_scripts - project.completed_videos
        st.metric("失败/跳过", failed)
    with cols[3]:
        st.metric("预估成本", f"¥{project.actual_cost:.1f}")

    st.divider()

    # 视频展示
    with get_db() as db:
        videos = db.query(Video).filter(Video.project_id == project.id).all()

    if videos:
        st.subheader("🎬 成品视频")

        for video in videos:
            with get_db() as db:
                script = db.query(Script).filter(Script.id == video.script_id).first()

            if not script:
                continue

            with st.expander(f"📹 {script.region.upper()} | {script.platform.upper()} | 变体 {script.variant_index + 1}"):
                col1, col2 = st.columns([2, 1])

                with col1:
                    if video.file_path and Path(video.file_path).exists():
                        st.video(video.file_path)
                    else:
                        st.info("视频文件不存在")

                with col2:
                    st.markdown(f"**地区:** {script.region}")
                    st.markdown(f"**平台:** {script.platform}")
                    st.markdown(f"**状态:** {video.status}")
                    if video.file_path and Path(video.file_path).exists():
                        with open(video.file_path, "rb") as f:
                            st.download_button(
                                "⬇️ 下载视频",
                                f,
                                file_name=f"{script.region}_{script.platform}_{script.variant_index}.mp4",
                                mime="video/mp4",
                                key=f"dl_{video.id}"
                            )

                st.markdown("**脚本内容:**")
                st.text(script.content)

                if script.qa_result and script.qa_result.get("issues"):
                    st.warning(f"质检提示: {', '.join(script.qa_result['issues'])}")

    # 生成报告
    st.divider()
    st.subheader("📊 生成报告")

    report_data = {
        "项目ID": project.id,
        "输入模式": project.input_mode,
        "总脚本数": project.total_scripts,
        "成功视频数": project.completed_videos,
        "失败数": project.total_scripts - project.completed_videos,
        "预估成本": f"¥{project.estimated_cost:.2f}",
        "实际成本": f"¥{project.actual_cost:.2f}",
        "生成时间": str(project.completed_at) if project.completed_at else "未完成",
    }
    st.json(report_data)

    if st.button("🔄 开始新项目", type="primary"):
        for key in ["structured_info", "draft_script", "project_id", "scripts", "completed", "total"]:
            if key in st.session_state:
                del st.session_state[key]
        st.session_state.page = "input"
        st.rerun()


# ============ 主路由 ============
page = st.session_state.page

if page == "input":
    render_input_page()
elif page == "draft_confirm":
    render_draft_confirm_page()
elif page == "generating":
    render_generating_page()
elif page == "results":
    render_results_page()
else:
    st.error(f"未知页面: {page}")
    st.session_state.page = "input"
    st.rerun()
