"""创意解析器：通用字段提取 + 多模态图片分析

新架构（第三阶段 v2 + 多模态）：
- 图片分析：Gemini 视觉能力提取外观/材质/光影等视觉特征
- 1 次 LLM 调用：创意解析 → 通用字段（subject/theme/mood/audience/key_elements）
- minimal 模式：LLM 解析；standard 模式：透传用户输入
"""

from typing import Optional

from src.models import CreativeInput, StructuredInfo
from src.utils.llm_client import llm_client
from src.utils.prompt_loader import load_prompt

_IMAGE_ANALYSIS_SYSTEM = """你是一位专业的产品/场景视觉分析师。分析上传的图片，提取以下信息用于视频生成。

输出 JSON：
{
  "appearance": "主体的外观特征描述（颜色、材质、形状、纹理、尺寸感）。用具体的画面语言，不用抽象形容词。例如：'白色陶瓷瓶，哑光磨砂表面，银色金属瓶盖，标签淡蓝色渐变，瓶身有水滴凝结'",
  "scene_bg": "背景/场景特征描述。例如：'浅灰色大理石台面，背后是柔和的自然窗光，右侧有一盆绿植虚化'",
  "lighting": "光线特征：方向、色温、强度、质感。例如：'侧逆自然光，暖白色调，柔光散射，面部有轻微轮廓光'",
  "style": "画面风格：色调、质感、氛围。例如：'韩系极简风，冷调高级，磨砂质感，留白构图'",
  "visual_elements": ["可在视频中突出的具体视觉点，3-5个。例如：'瓶身水滴滑落轨迹'、'标签烫金反光'、'按压喷头的动作瞬间'"]
}
如果图片中没有某类信息（如纯色背景无特征），对应字段输出空字符串或空数组。"""


def _build_text(ci: CreativeInput) -> str:
    """将 CreativeInput 转化为统一描述文本（喂给 LLM）"""
    if ci.mode == "standard":
        parts: list[str] = []
        if ci.subject:
            parts.append(f"主体：{ci.subject}")
        if ci.theme:
            parts.append(f"主题：{ci.theme}")
        if ci.mood:
            parts.append(f"情绪基调：{ci.mood}")
        if ci.audience:
            parts.append(f"目标受众：{ci.audience}")
        if ci.key_elements:
            parts.append(f"关键元素：{', '.join(ci.key_elements)}")
        if ci.product_name:
            parts.append(f"产品名称：{ci.product_name}")
        if ci.selling_points:
            parts.append(f"核心卖点：{', '.join(ci.selling_points)}")
        if ci.text:
            parts.append(f"补充说明：{ci.text}")
        return "\n".join(parts)
    return (ci.text or "").strip()


async def extract_structured_info(input_text: str) -> dict:
    """创意解析：输出通用字段 dict（subject/theme/mood/audience/key_elements）"""
    config = load_prompt("creative_parser")
    system_prompt = config.get("system", "")
    user_prompt = f"创意描述：{input_text}\n\n请提取通用字段。"

    try:
        return await llm_client.call_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.3,
            max_tokens=3000,
        )
    except Exception:
        return {}


async def analyze_images(image_paths: list[str]) -> Optional[dict]:
    """用 Gemini 视觉能力分析图片，提取视觉特征。

    返回 dict {appearance, scene_bg, lighting, style, visual_elements}。
    失败或无图片时返回 None。
    """
    if not image_paths:
        return None
    try:
        return await llm_client.call_vision_json(
            system_prompt=_IMAGE_ANALYSIS_SYSTEM,
            user_text="请分析这张图片的视觉特征。",
            image_paths=image_paths,
            temperature=0.2,
            max_tokens=2000,
        )
    except Exception:
        return None


def _merge_image_features(text: str, image_features: Optional[dict]) -> str:
    """将图片分析结果拼入文本描述"""
    if not image_features or not isinstance(image_features, dict):
        return text
    parts = [text] if text else []
    appearance = (image_features.get("appearance") or "").strip()
    scene = (image_features.get("scene_bg") or "").strip()
    lighting = (image_features.get("lighting") or "").strip()
    style = (image_features.get("style") or "").strip()
    elements = image_features.get("visual_elements") or []

    if appearance:
        parts.append(f"主体外观：{appearance}")
    if scene:
        parts.append(f"场景背景：{scene}")
    if lighting:
        parts.append(f"光线特征：{lighting}")
    if style:
        parts.append(f"画面风格：{style}")
    if elements:
        parts.append(f"视觉元素：{', '.join(elements)}")
    return "\n".join(parts)


async def parse_creative_input(creative_input: CreativeInput) -> StructuredInfo:
    """主入口：解析用户创意输入为 StructuredInfo"""

    text = _build_text(creative_input)

    # ── 多模态：分析参考图片 ──
    image_features = await analyze_images(creative_input.reference_images)
    if image_features:
        text = _merge_image_features(text, image_features)

    if not text.strip():
        return StructuredInfo(
            subject="",
            theme="",
            mood="",
            audience="",
            key_elements=[],
            reference_images=creative_input.reference_images,
            reference_videos=creative_input.reference_videos,
            reference_audios=creative_input.reference_audios,
        )

    # standard 模式：透传用户填写的字段
    if creative_input.mode == "standard":
        return StructuredInfo(
            subject=creative_input.subject,
            theme=creative_input.theme,
            mood=creative_input.mood,
            audience=creative_input.audience,
            key_elements=list(creative_input.key_elements),
            reference_images=list(creative_input.reference_images),
            reference_videos=list(creative_input.reference_videos),
            reference_audios=list(creative_input.reference_audios),
            product_name=creative_input.product_name if creative_input.product_name else None,
            selling_points=creative_input.selling_points if creative_input.selling_points else None,
        )

    # minimal 模式：LLM 通用字段解析
    fields = await extract_structured_info(text)

    subject = (fields.get("subject") or "").strip()
    theme = (fields.get("theme") or "").strip()
    mood = (fields.get("mood") or "").strip()
    audience = (fields.get("audience") or "").strip()

    key_elements = fields.get("key_elements") or []
    if not isinstance(key_elements, list):
        key_elements = [str(key_elements)]
    key_elements = [str(e).strip() for e in key_elements if str(e).strip()]

    product_name = fields.get("product_name")
    if isinstance(product_name, str) and not product_name.strip():
        product_name = None

    selling_points = fields.get("selling_points")
    if isinstance(selling_points, list):
        selling_points = [str(p).strip() for p in selling_points if str(p).strip()]
        if not selling_points:
            selling_points = None
    elif not selling_points:
        selling_points = None

    # 全空兜底
    if not any([subject, theme, mood, audience, key_elements]):
        subject = text[:20]
        theme = text[:80]
        mood = "自然"
        audience = "18-35 岁观众"
        key_elements = [text[:30]]

    return StructuredInfo(
        subject=subject,
        theme=theme,
        mood=mood,
        audience=audience,
        key_elements=key_elements,
        product_name=product_name,
        selling_points=selling_points,
        reference_images=list(creative_input.reference_images),
        reference_videos=list(creative_input.reference_videos),
        reference_audios=list(creative_input.reference_audios),
    )
