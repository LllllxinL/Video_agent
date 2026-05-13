"""Prompt 结构化精简器

从"暴力字符截断"升级为 LLM 结构化精简。
核心原则：精简时必须保留「主体动作 + 空间光影背景 + 镜头特效调度」的 6 步公式结构。
"""

from src.utils.llm_client import llm_client


# Seedance 推荐 prompt 长度：60-100 词（中文约 100-150 字）
_TARGET_WORDS_MIN = 60
_TARGET_WORDS_MAX = 120


async def compress_prompt(prompt: str, max_chars: int = 800) -> str:
    """
    如果 Prompt 超长，调用 LLM 进行结构化精简。
    绝不破坏 6 步公式结构。
    """
    # 短 prompt 直接返回
    if len(prompt) <= max_chars:
        return prompt

    system_prompt = """你是一位视频生成 Prompt 精简专家。

【铁律——最高优先级】
精简时必须保留原有的「主体动作 + 空间光影背景 + 镜头特效调度」画面公式结构，绝不可破坏画面连贯性和光影设定。

【精简原则】
1. 保留核心主体和动作（谁、在做什么）
2. 保留关键环境/光影/风格描述（在哪里、什么氛围）
3. 保留镜头运动指令（怎么拍）
4. 删除冗余修饰词、重复描述、AI 废话
5. 删除 markdown 标记、括号内容、特殊符号
6. 优先使用常用字，避免生僻字
7. **严禁修改或删除 [MAIN_ACTOR_X] 等占位符 Token，这些是未来替换 Asset ID 的关键标记**

【输出格式】
只输出精简后的 prompt 文本，不要任何解释、不要前缀、不要编号。"""

    user_prompt = f"""
请将以下视频生成 Prompt 精简到 {_TARGET_WORDS_MIN}-{_TARGET_WORDS_MAX} 个中文字以内：

{prompt}

当前长度：{len(prompt)} 字符
目标长度：{_TARGET_WORDS_MIN}-{_TARGET_WORDS_MAX} 字

要求：保留「主体动作 + 空间光影背景 + 镜头特效调度」结构，直接输出精简后的文本。"""

    try:
        result = await llm_client.call(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.2,  # 低 temperature 保证结构稳定性
            max_tokens=500,
        )
        compressed = result.strip()

        # 兜底：如果仍然超长，暴力截断（但保留前 800 字符）
        if len(compressed) > max_chars:
            compressed = compressed[:max_chars]

        return compressed
    except Exception:
        # LLM 失败时，暴力截断
        return prompt[:max_chars]
