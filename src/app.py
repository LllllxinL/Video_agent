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
from src.nodes.kling_formatter import KlingPromptFormatter
from src.providers.mock import MockProvider
from src.providers.seedance import SeedanceProvider, VideoError
from src.providers.kling import KlingProvider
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
if "provider_name" not in st.session_state:
    st.session_state.provider_name = "seedance"

# 侧边栏
with st.sidebar:
    st.header("⚙️ 设置")

    st.markdown("**视频生成引擎**")
    provider_options = {
        "seedance": "🎬 Seedance 2.0",
        # "kling": "🎥 Kling 3.0",  # demo 录制暂时隐藏
        "mock": "🧪 测试模式",
    }
    current_provider = st.session_state.get("provider_name", "seedance")
    selected_provider = st.selectbox(
        "选择引擎",
        options=list(provider_options.keys()),
        format_func=lambda k: provider_options[k],
        index=list(provider_options.keys()).index(current_provider),
        label_visibility="collapsed",
    )
    if selected_provider != current_provider:
        st.session_state.provider_name = selected_provider
        st.session_state.generation_mode = "mock" if selected_provider == "mock" else "full"
        st.rerun()

    # 显示当前引擎特点
    if selected_provider == "seedance":
        st.caption("支持文生视频、图生视频、视频参考、多模态融合。适合精细控制。")
    elif selected_provider == "kling":
        st.caption("支持文生视频、图生视频、多镜头、4K 画质、内置音效。适合高质感输出。")
    else:
        st.caption("本地复制 demo 视频，不消耗 API 额度。")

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

    est_cost = combo_count * 2.5
    st.caption(f"💰 预计消耗：约 ¥{est_cost:.1f}（{combo_count} 个视频）")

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

    # watermark = st.toggle("添加水印", value=st.session_state.watermark)  # demo 暂时隐藏
    # st.session_state.watermark = watermark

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

    text = st.text_area(
            "描述你的创意",
            placeholder="",
            height=100
        )

    ref_images = st.file_uploader(
        "参考图片（上传后自动引用）", type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True, key="ref_minimal",
    )
    ref_videos = st.file_uploader(
        "参考视频（运镜/动作参考）", type=["mp4", "mov"],
        accept_multiple_files=True, key="ref_vid_minimal",
    )
    ref_audios = st.file_uploader(
        "参考音频（配乐/节奏参考）", type=["mp3", "wav"],
        accept_multiple_files=True, key="ref_aud_minimal",
    )

    combo_count = len(st.session_state.get("selected_regions", ["korea", "taiwan"])) * \
                  len(st.session_state.get("selected_platforms", ["tiktok", "instagram"]))

    if st.button("🚀 生成样稿", type="primary"):
        if not text.strip():
            st.error("请输入创意描述")
            return

        # 保存上传媒体到本地
        img_dir = Path(OUTPUT_DIR) / "_uploads" / datetime.now().strftime("%Y%m%d_%H%M%S")
        img_dir.mkdir(parents=True, exist_ok=True)
        image_paths: list[str] = []
        video_paths: list[str] = []
        audio_paths: list[str] = []
        if ref_images:
            for f in ref_images[:9]:
                fpath = img_dir / f"img_{f.name}"
                fpath.write_bytes(f.read())
                image_paths.append(str(fpath))
        if ref_videos:
            for f in ref_videos[:3]:
                fpath = img_dir / f"vid_{f.name}"
                fpath.write_bytes(f.read())
                video_paths.append(str(fpath))
        if ref_audios:
            for f in ref_audios[:3]:
                fpath = img_dir / f"aud_{f.name}"
                fpath.write_bytes(f.read())
                audio_paths.append(str(fpath))

        with st.spinner("正在解析创意并生成样稿..."):
            creative_input = CreativeInput(
                mode="minimal", text=text,
                reference_images=image_paths,
                reference_videos=video_paths,
                reference_audios=audio_paths,
            )

            try:
                # 使用 asyncio.run() 统一执行异步代码
                structured_info = asyncio.run(parse_creative_input(creative_input))
                st.session_state.structured_info = structured_info

                duration = st.session_state.get("duration", DEFAULT_DURATION)
                num_shots = st.session_state.get("num_shots", None)
                draft = asyncio.run(generate_script_draft(structured_info, duration=duration, num_shots=num_shots))
                st.session_state.draft_script = draft

                # ── 立即本地化所有变体 ──
                with st.spinner("正在生成本地化脚本..."):
                    scripts = asyncio.run(generate_all_variants(
                        draft, 1, regions, platforms,
                        duration, st.session_state.get("resolution"),
                    ))
                st.session_state.scripts = scripts

                # 创建项目记录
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
                        total_scripts=combo_count
                    )
                    db.add(project)
                st.session_state.project_id = proj_id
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
    scripts = st.session_state.get("scripts", [])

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

    # ── 变体选择（多组合时显示标签页）──
    if scripts:
        region_labels = {"korea": "韩国", "taiwan": "台湾"}
        platform_labels = {"tiktok": "TikTok", "instagram": "Instagram"}

        if "current_variant_idx" not in st.session_state:
            st.session_state.current_variant_idx = 0
        idx = st.session_state.current_variant_idx
        if idx >= len(scripts):
            idx = 0
            st.session_state.current_variant_idx = 0

        current_script = scripts[idx]

        if len(scripts) > 1:
            st.markdown("**选择变体：**")
            cols = st.columns(len(scripts))
            for i, s in enumerate(scripts):
                label = f"{region_labels.get(s.region, s.region)} {platform_labels.get(s.platform, s.platform)}"
                with cols[i]:
                    btn_type = "primary" if i == idx else "secondary"
                    if st.button(label, key=f"tab_{i}", use_container_width=True, type=btn_type):
                        st.session_state.current_variant_idx = i
                        st.rerun()

        st.subheader(f"📝 Seedance 提示词（{region_labels.get(current_script.region, current_script.region)} × {platform_labels.get(current_script.platform, current_script.platform)}）")

        if api_key_missing:
            st.info("💡 提示：由于 API Key 未配置，样稿使用了基础模板。配置 Key 后可获得高质量脚本。")

        st.caption(f"叙事摘要：{current_script.content}")

        edited_prompt = st.text_area(
            "Seedance 提示词（可直接编辑后确认）",
            value=current_script.seedance_prompt,
            height=400,
            key=f"edit_{idx}",
            help="这是最终输入 Seedance 2.0 的提示词。你可以直接修改任何内容。"
        )
        # 编辑后实时更新当前变体
        current_script.seedance_prompt = edited_prompt
        scripts[idx] = current_script
        st.session_state.scripts = scripts

    else:
        # 无预生成变体时显示母版（兼容旧逻辑）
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
    st.info(f"预计生成 **{combo}** 个视频（{', '.join(regions)} × {', '.join(platforms)}）")

    col1, col2 = st.columns(2)
    with col1:
        if st.button("🔄 让 LLM 重新生成", use_container_width=True):
            with st.spinner("正在重新生成..."):
                duration = st.session_state.get("duration", DEFAULT_DURATION)
                num_shots = st.session_state.get("num_shots", None)
                new_draft = asyncio.run(generate_script_draft(
                    structured_info, duration=duration, num_shots=num_shots
                ))
                new_scripts = asyncio.run(generate_all_variants(
                    new_draft, 1, regions, platforms,
                    duration, st.session_state.get("resolution"),
                ))
                st.session_state.draft_script = new_draft
                st.session_state.scripts = new_scripts
                st.session_state.current_variant_idx = 0
            st.success("已重新生成")
            st.rerun()

    with col2:
        if st.button("✅ 确认并生成视频", type="primary", use_container_width=True):
            # 更新 DB
            with get_db() as db:
                project = db.query(Project).filter(Project.id == st.session_state.project_id).first()
                if project:
                    project.draft_script = {
                        "content": draft.content if not scripts else scripts[0].content,
                        "seedance_prompt": draft.seedance_prompt if not scripts else scripts[0].seedance_prompt,
                    }
                    project.draft_approved = True
                    project.status = "generating"

            if not scripts:
                draft.seedance_prompt = edited_prompt
                st.session_state.draft_script = draft

            st.session_state.page = "generating"
            st.rerun()


def _get_provider():
    """根据 session_state 选择 Provider，未配置时自动回退 Mock"""
    provider_name = st.session_state.get("provider_name", "seedance")
    if provider_name == "mock":
        return MockProvider()

    if provider_name == "kling":
        try:
            return KlingProvider()
        except VideoError as e:
            st.warning(f"⚠️ Kling 初始化失败，回退到 Mock: {e.message}")
            return MockProvider()

    # seedance (default)
    if SEEDANCE_API_KEY and len(SEEDANCE_API_KEY) >= 20:
        try:
            return SeedanceProvider()
        except VideoError as e:
            st.warning(f"⚠️ Seedance 初始化失败，回退到 Mock: {e.message}")
            return MockProvider()
    else:
        st.info("ℹ️ Seedance API Key 未配置，当前使用 Mock 模式。配置 `SEEDANCE_API_KEY` 后可切换真实生成。")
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
    project_id = st.session_state.project_id
    mode = st.session_state.generation_mode

    regions = st.session_state.get("selected_regions", ["korea", "taiwan"])
    platforms = st.session_state.get("selected_platforms", ["tiktok", "instagram"])
    combo_count = len(regions) * len(platforms)

    st.info(f"当前组合：{combo_count} 个版本（{', '.join(regions)} × {', '.join(platforms)}）")

    # ── 步骤状态展示（静态清单，pipeline 前渲染，完成后更新）──
    steps_placeholder = st.empty()

    def _render_steps(completed: int, msg: str = ""):
        """completed: 0=质量检查中, 1=视频合成中, 2=全部完成"""
        names = [
            "解析创意并生成母版",
            "生成本地化脚本",
            "质量检查",
            "视频合成",
            "完成",
        ]
        lines = ["✅ 解析创意并生成母版", "✅ 生成本地化脚本"]
        if completed == 0:
            lines.append(f"🔄 质量检查 — {msg}" if msg else "🔄 质量检查")
            lines.append("⏳ 视频合成")
            lines.append("⏳ 完成")
        elif completed == 1:
            lines.append("✅ 质量检查")
            lines.append(f"🔄 视频合成 — {msg}" if msg else "🔄 视频合成")
            lines.append("⏳ 完成")
        else:
            lines.append("✅ 质量检查")
            lines.append("✅ 视频合成")
            lines.append("✅ 完成")
        steps_placeholder.markdown("  \n".join(lines))

    _render_steps(0)

    # ---- 主异步管线 ----
    async def _run_pipeline() -> list[dict]:
        nonlocal mode
        completed = 0
        failed_skipped = 0
        total = combo_count

        # 1) 使用确认页预生成的脚本（跳过重复 LLM 调用）
        scripts = st.session_state.get("scripts", [])
        if not scripts:
            scripts = await generate_all_variants(
                draft, 1, regions, platforms,
                st.session_state.get("duration", DEFAULT_DURATION),
                st.session_state.get("resolution"),
            )
        st.session_state.scripts = scripts

        # 2) 自动质检
        _render_steps(0, "正在进行质量检查...")
        scripts = await batch_check_quality(
            scripts=scripts, original_content=draft.content,
            product_name=structured_info.product_name or structured_info.subject,
        )
        _render_steps(1, f"正在生成 {total} 个视频...")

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
        # (步骤已在质检后更新)
        provider = _get_provider()
        sem = asyncio.Semaphore(MAX_CONCURRENT_GENERATIONS)

        # 准备每个脚本的 pre-check
        async def _pre_check(script) -> Optional[dict]:
            sp = await compress_prompt(script.seedance_prompt if hasattr(script, 'seedance_prompt') and script.seedance_prompt else script.visual_prompt)
            safety = await check_safety(sp)
            if not safety["safe"]:
                return None
            return {"seedance_prompt": sp}

        pre_results = await asyncio.gather(*[_pre_check(s) for s in scripts])

        provider_name = provider.name

        async def _process_one(idx: int, script, pre_info: Optional[dict]):
            nonlocal completed, failed_skipped, total
            if pre_info is None:
                total -= 1
                return {"script": script, "result": None, "video_id": None}

            vid = script_map.get((script.variant_index, script.region, script.platform), "")
            if not vid:
                return {"script": script, "result": None, "video_id": None}

            # ── 按 Provider 选择 Formatter ──
            if provider_name == "kling":
                formatter = KlingPromptFormatter(
                    resolution=script.api_params.get("resolution", "720p"),
                    sound=script.api_params.get("sound", False),
                )
                kling_output = formatter.format(
                    script=script,
                    fixed_duration=script.api_params.get("duration"),
                )
                kling_params = kling_output["api_params"]
                prompt_text = kling_params.get("prompt", "")
                if not prompt_text and kling_params.get("multiPrompt"):
                    prompt_text = " ".join(s["prompt"] for s in kling_params["multiPrompt"])
                api_params = kling_params
                debug_dir = Path(OUTPUT_DIR) / project_id / "_kling_prompts"
                debug_dir.mkdir(parents=True, exist_ok=True)
                txt_path = debug_dir / f"{script.region}_{script.platform}_{script.variant_index}.txt"
                with open(txt_path, "w", encoding="utf-8") as f:
                    f.write(prompt_text)
                json_path = debug_dir / f"{script.region}_{script.platform}_{script.variant_index}.json"
                with open(json_path, "w", encoding="utf-8") as f:
                    import json as _json
                    _json.dump(kling_output, f, ensure_ascii=False, indent=2)
            else:
                formatter = SeedancePromptFormatter()
                seedance_output = formatter.format(
                    script=script,
                    region=script.region,
                    platform=script.platform,
                    fixed_duration=script.api_params.get("duration"),
                )
                prompt_text = seedance_output["content"][0]["text"]
                api_params = seedance_output.get("api_params", {})
                debug_dir = Path(OUTPUT_DIR) / project_id / "_seedance_prompts"
                debug_dir.mkdir(parents=True, exist_ok=True)
                txt_path = debug_dir / f"{script.region}_{script.platform}_{script.variant_index}.txt"
                with open(txt_path, "w", encoding="utf-8") as f:
                    f.write(prompt_text)
                json_path = debug_dir / f"{script.region}_{script.platform}_{script.variant_index}.json"
                with open(json_path, "w", encoding="utf-8") as f:
                    import json as _json
                    _json.dump(seedance_output, f, ensure_ascii=False, indent=2)

            async with sem:
                out_dir = Path(OUTPUT_DIR) / project_id
                out_dir.mkdir(parents=True, exist_ok=True)
                out_path = str(out_dir / f"{script.region}_{script.platform}_{script.variant_index}.mp4")

                t0 = time.monotonic()

                try:
                    reference_imgs = getattr(script, 'reference_images', []) or []
                    reference_vids = getattr(script, 'reference_videos', []) or []
                    reference_auds = getattr(script, 'reference_audios', []) or []
                    task_id = await provider.submit_task(
                        prompt=prompt_text,
                        reference_images=reference_imgs,
                        reference_videos=reference_vids,
                        reference_audios=reference_auds,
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
                    return {"script": script, "result": None, "video_id": vid}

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
                        return {"script": script, "result": None, "video_id": vid}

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
                    return {"script": script, "result": None, "video_id": vid}

                video_url = final_status.get("video_url", "")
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
                    return {"script": script, "result": None, "video_id": vid}

                elapsed_ms = int((time.monotonic() - t0) * 1000)
                cost = getattr(provider, "cost_per_video", 0.0)

                final_path = out_path.replace(".mp4", "_final.mp4")
                await add_subtitles(out_path, script.content[:100], final_path)
                final_file = final_path if Path(final_path).exists() else out_path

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
                _render_steps(1, f"已完成 {completed}/{total}")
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

        return results

    # ---- 执行 ----
    try:
        with st.spinner("正在生成视频..."):
            asyncio.run(_run_pipeline())
        _render_steps(2)
        st.session_state.page = "results"
        st.rerun()
    except Exception as e:
        _render_steps(1, f"出错: {str(e)[:100]}")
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
        for key in ["structured_info", "draft_script", "project_id", "scripts"]:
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
