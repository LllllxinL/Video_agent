"""LLM 统一调用层

支持 OpenAI 兼容 API（DeepSeek / Gemini / 任意中转站）。
"""

import asyncio
import json
import re
from typing import Optional, Dict, Any
import httpx
from config.settings import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL

# Gemini reasoning 模式消耗大量 completion tokens（90%+），需更大预算
_DEFAULT_MAX_TOKENS = 4000


class LLMClient:
    """OpenAI 兼容 API 客户端"""

    def __init__(self):
        self.api_key = LLM_API_KEY
        self.base_url = LLM_BASE_URL
        self.model = LLM_MODEL

    async def call(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.7,
        max_tokens: int = _DEFAULT_MAX_TOKENS,
        response_format: Optional[str] = None
    ) -> str:
        """异步调用 LLM，返回文本响应。"""

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens
        }

        if response_format == "json":
            payload["response_format"] = {"type": "json_object"}

        # Gemini reasoning 需要更长处理时间，120s timeout
        async with httpx.AsyncClient(timeout=120.0) as client:
            for attempt in range(3):
                try:
                    response = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=headers,
                        json=payload
                    )
                    response.raise_for_status()

                    # 检测到非 JSON 响应体时重试（中转站偶发返回 HTML）
                    ct = response.headers.get("content-type", "")
                    if "html" in ct:
                        if attempt < 2:
                            await asyncio.sleep(2 ** attempt)
                            continue
                        raise LLMError("API 返回了 HTML 页面，可能是网关超时")

                    result = response.json()
                    content = result["choices"][0]["message"]["content"]
                    return content or ""

                except httpx.TimeoutException:
                    if attempt < 2:
                        await asyncio.sleep(2 ** attempt)
                    else:
                        raise
                except LLMError:
                    raise
                except Exception as e:
                    if attempt < 2:
                        await asyncio.sleep(2 ** attempt)
                    else:
                        raise LLMError(f"LLM调用失败: {str(e)}")

    async def call_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.7,
        max_tokens: int = _DEFAULT_MAX_TOKENS
    ) -> Dict[str, Any]:
        """调用 LLM 并解析 JSON 响应。

        自动在 system_prompt 中注入 JSON 输出指令，
        兼容 Gemini reasoning 模式（content 可能混入思考文本）。
        """
        if "json" not in system_prompt.lower():
            system_prompt = f"请以 JSON 格式输出，不要包含 markdown 代码块。\n\n{system_prompt}"

        last_content = ""
        for attempt in range(3):
            content = await self.call(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format="json"
            )
            last_content = content

            if not content or not content.strip():
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise LLMError(f"LLM连续{attempt+1}次返回空内容")

            # 解析 JSON：先直接解析，失败后从文本中提取
            try:
                return json.loads(content)
            except json.JSONDecodeError:
                json_match = re.search(r'\{.*\}', content, re.DOTALL)
                if json_match:
                    try:
                        return json.loads(json_match.group())
                    except json.JSONDecodeError:
                        pass
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)
                    continue

        raise LLMError(f"无法解析JSON响应: {last_content[:500]}")


    async def call_vision_json(
        self,
        system_prompt: str,
        user_text: str,
        image_paths: list[str],
        temperature: float = 0.3,
        max_tokens: int = 2000,
    ) -> Dict[str, Any]:
        """调用 LLM 视觉能力分析图片，返回 JSON。

        image_paths: 本地图片路径列表（转为 base64 data URI）。
        其他参数同 call_json。
        """
        import base64
        import mimetypes

        # 构建 multimodal user content
        user_content: list[dict] = [{"type": "text", "text": user_text}]
        for path in image_paths[:9]:  # 最多 9 张
            mime_type = mimetypes.guess_type(path)[0] or "image/png"
            with open(path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("utf-8")
            user_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime_type};base64,{b64}"},
            })

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }

        last_content = ""
        async with httpx.AsyncClient(timeout=120.0) as client:
            for attempt in range(3):
                try:
                    resp = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=headers,
                        json=payload,
                    )
                    resp.raise_for_status()
                    ct = resp.headers.get("content-type", "")
                    if "html" in ct:
                        if attempt < 2:
                            await asyncio.sleep(2 ** attempt)
                            continue
                        raise LLMError("API 返回了 HTML 页面")
                    data = resp.json()
                    content = data["choices"][0]["message"]["content"] or ""
                    last_content = content
                    if not content.strip():
                        if attempt < 2:
                            await asyncio.sleep(2 ** attempt)
                            continue
                        raise LLMError("连续返回空内容")
                    try:
                        return json.loads(content)
                    except json.JSONDecodeError:
                        json_match = re.search(r'\{.*\}', content, re.DOTALL)
                        if json_match:
                            try:
                                return json.loads(json_match.group())
                            except json.JSONDecodeError:
                                pass
                        if attempt < 2:
                            await asyncio.sleep(2 ** attempt)
                            continue
                except LLMError:
                    raise
                except httpx.TimeoutException:
                    if attempt < 2:
                        await asyncio.sleep(2 ** attempt)
                    else:
                        raise
                except Exception as e:
                    if attempt < 2:
                        await asyncio.sleep(2 ** attempt)
                    else:
                        raise LLMError(f"视觉调用失败: {str(e)}")

        raise LLMError(f"无法解析视觉响应: {last_content[:300]}")


class LLMError(Exception):
    """LLM 调用错误"""
    pass


# 全局实例
llm_client = LLMClient()
