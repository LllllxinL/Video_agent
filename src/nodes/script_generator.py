"""Seedance 提示词生成器：统一模板，输出标签式时间轴 prompt

新架构（第三阶段 v2）：
- 不再按 scene_type 路由不同模板
- 统一加载 prompts/seedance_template.yaml
- 一次 LLM 调用产出 {content（摘要）+ seedance_prompt（标签式时间轴）}
"""

from typing import Optional

from src.models import StructuredInfo, ScriptDraft
from src.utils.llm_client import llm_client
from src.utils.prompt_loader import load_prompt
from config.duration_rules import (
    DEFAULT_DURATION,
    MIN_SHOT_DURATION,
    get_shot_range,
)


def _build_user_prompt(
    info: StructuredInfo,
    duration: int,
    num_shots: Optional[int],
) -> str:
    """构建喂给 LLM 的用户消息"""
    mode = "单镜模式" if duration <= 7 else "多镜模式"

    if num_shots is not None:
        shots_hint = f"严格 {num_shots} 镜"
    else:
        min_s, max_s = get_shot_range(duration)
        shots_hint = f"{min_s}-{max_s} 镜" if min_s != max_s else f"必须 {min_s} 镜"

    parts = [
        f"创意描述：{info.subject} — {info.theme}",
        f"情绪基调：{info.mood}",
        f"目标受众：{info.audience}",
    ]
    if info.key_elements:
        parts.append(f"关键元素：{', '.join(info.key_elements)}")
    if info.product_name:
        parts.append(f"产品名称：{info.product_name}")
    if info.selling_points:
        parts.append(f"核心卖点：{', '.join(info.selling_points)}")

    parts.append(f"总时长：{duration}s")
    parts.append(f"分镜数：{shots_hint}（每镜最短 {MIN_SHOT_DURATION}s）")
    parts.append(f"输出模式：{mode}")

    # 如果是单镜，提示 LLM 用紧凑段落格式
    if duration <= 7:
        parts.append("注意：单镜模式不需要 [00:00-00:0X] 时间码分段，直接写成一段紧凑自然语言。")

    # 多模态引用提示
    imgs = getattr(info, "reference_images", None) or []
    vids = getattr(info, "reference_videos", None) or []
    auds = getattr(info, "reference_audios", None) or []
    if imgs or vids or auds:
        ref_parts = []
        if imgs:
            ref_parts.append(f"{len(imgs)} 张图片（图片1~图片{len(imgs)}）")
        if vids:
            ref_parts.append(f"{len(vids)} 个视频（视频1~视频{len(vids)}，参考运镜/动作）")
        if auds:
            ref_parts.append(f"{len(auds)} 个音频（音频1~音频{len(auds)}，参考配乐/节奏）")
        parts.append(
            f"\n**重要**：用户上传了 {'，'.join(ref_parts)}。"
            f"在写 prompt 时必须引用：图片用'【图片1】中的服装/场景'，"
            f"视频用'【视频1】的运镜方式'，音频用'【音频1】的配乐风格'。"
        )

    return "\n".join(parts)


def _extract_result(result: dict) -> tuple[str, str]:
    """从 LLM 返回中提取 content + seedance_prompt"""
    content = str(result.get("content") or "").strip()
    seedance_prompt = str(result.get("seedance_prompt") or "").strip()
    return content, seedance_prompt


def _fallback_prompt(info: StructuredInfo, duration: int) -> ScriptDraft:
    """LLM 异常时的兜底 prompt"""
    subject = info.subject or "主体"
    theme = info.theme or "内容展示"
    mood = info.mood or "自然"

    if duration <= 7:
        seedance = (
            f"[风格] 治愈清新，暖色调，柔光散射\n"
            f"[场景] 明亮干净的室内空间，自然窗光\n\n"
            f"一位自然的东亚女性，{subject}，{theme}。"
            f"缓慢展示主体，动作轻柔连贯。"
            f"近景，固定镜头，暖光从侧面洒入。"
            f"4K超高清，细节丰富。\n\n"
            f"[约束] 画面稳定无抖动，面部稳定不变形，五官清晰，人体结构正常，比例自然，动作自然流畅不僵硬"
        )
    else:
        seedance = (
            f"[风格] 治愈清新，暖色调，柔光散射\n"
            f"[场景] 明亮干净的室内空间，自然窗光\n"
            f"[主体] {subject}\n\n"
            f"[00:00-00:{duration // 2:02d}] 镜头1：主体展示\n"
            f"画面：{subject}位于画面中央，背景简洁\n"
            f"动作：缓慢展示{theme}\n"
            f"光影/镜头：中景，固定镜头，自然光\n"
            f"细节：{mood}氛围\n\n"
            f"[00:{duration // 2:02d}-00:{duration:02d}] 镜头2：细节呈现\n"
            f"画面：近景特写{subject}\n"
            f"动作：镜头缓慢推近\n"
            f"光影/镜头：近景，缓慢推镜，柔光\n"
            f"细节：质感清晰，{', '.join(info.key_elements) if info.key_elements else '自然光影'}\n\n"
            f"[约束] 画面稳定无抖动，4K超高清，电影质感，面部稳定不变形，五官清晰，人体结构正常，比例自然，动作自然流畅不僵硬"
        )

    return ScriptDraft(
        content=f"{subject}的{theme}",
        seedance_prompt=seedance,
        reference_images=list(info.reference_images),
        metadata={"fallback": True},
    )


async def generate_script_draft(
    structured_info: StructuredInfo,
    duration: int = DEFAULT_DURATION,
    num_shots: Optional[int] = None,
) -> ScriptDraft:
    """基于 structured_info 生成 Seedance prompt。

    统一加载 seedance_template.yaml，一次 LLM 调用产出
    content（叙事摘要）+ seedance_prompt（标签式时间轴，直接喂 Seedance）。
    """
    config = load_prompt("seedance_template")
    system_prompt = config.get("system", "")
    user_prompt = _build_user_prompt(structured_info, duration, num_shots)

    # 注入 output_format 确保 LLM 按期望 schema 输出
    output_format = config.get("output_format", "")
    if output_format:
        user_prompt = f"{user_prompt}\n\n{output_format}"

    try:
        result = await llm_client.call_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.7,
            max_tokens=3000,
        )
    except Exception:
        return _fallback_prompt(structured_info, duration)

    content, seedance_prompt = _extract_result(result)

    # 兜底
    if not seedance_prompt:
        return _fallback_prompt(structured_info, duration)
    if not content:
        content = f"{structured_info.subject}的{structured_info.theme}"

    return ScriptDraft(
        content=content,
        seedance_prompt=seedance_prompt,
        reference_images=list(structured_info.reference_images),
        reference_videos=list(structured_info.reference_videos),
        reference_audios=list(structured_info.reference_audios),
        metadata={"mode": "seedance_template"},
    )
