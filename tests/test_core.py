"""Core modules unit tests"""
import sys
import os
import unittest
import asyncio

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.models import CreativeInput, StructuredInfo, ScriptDraft, Scene, LocalizedScript
from src.utils.error_handler import classify_error, get_strategy, calc_backoff


class TestModels(unittest.TestCase):
    def test_creative_input_minimal(self):
        ci = CreativeInput(mode="minimal", text="美白精华清爽不黏腻")
        self.assertEqual(ci.mode, "minimal")
        self.assertEqual(ci.text, "美白精华清爽不黏腻")

    def test_creative_input_standard(self):
        ci = CreativeInput(
            mode="standard", product_name="XX精华",
            selling_points=["清爽", "美白"],
            target_audience="油皮", brand_tone="专业",
            creative_angle="夏日护肤",
        )
        self.assertEqual(ci.product_name, "XX精华")
        self.assertEqual(len(ci.selling_points), 2)

    def test_structured_info_defaults(self):
        si = StructuredInfo()
        self.assertEqual(si.selling_points, [])
        self.assertEqual(si.reference_images, [])

    def test_script_draft_serialization(self):
        draft = ScriptDraft(
            content="测试内容", voiceover="配音文本",
            visual_prompt="视觉描述", scenes=[Scene(scene_number=1, description="开场")],
        )
        d = draft.model_dump()
        self.assertEqual(d["content"], "测试内容")
        self.assertEqual(len(d["scenes"]), 1)

    def test_localized_script(self):
        s = LocalizedScript(
            id="s1", project_id="p1", variant_index=0,
            region="korea", platform="tiktok", content="한국어 콘텐츠",
        )
        self.assertEqual(s.status, "pending")
        self.assertEqual(s.region, "korea")


class TestErrorHandler(unittest.TestCase):
    def test_classify_rate_limit(self):
        self.assertEqual(classify_error(Exception("rate limit exceeded")), "RATE_LIMIT_EXCEEDED")
        self.assertEqual(classify_error(Exception("too many requests")), "RATE_LIMIT_EXCEEDED")

    def test_classify_timeout(self):
        self.assertEqual(classify_error(Exception("connection timed out")), "TIMEOUT")

    def test_classify_network(self):
        self.assertEqual(classify_error(Exception("connection refused")), "NETWORK_ERROR")
        self.assertEqual(classify_error(Exception("dns error")), "NETWORK_ERROR")

    def test_classify_content_filter(self):
        self.assertEqual(classify_error(Exception("content_filter violation")), "CONTENT_FILTER_VIOLATION")

    def test_classify_unknown(self):
        self.assertEqual(classify_error(Exception("some random error")), "UNKNOWN")

    def test_get_strategy_retryable(self):
        s = get_strategy("RATE_LIMIT_EXCEEDED")
        self.assertTrue(s["retry"])
        self.assertGreater(s["max_retries"], 0)

    def test_get_strategy_non_retryable(self):
        s = get_strategy("CONTENT_FILTER_VIOLATION")
        self.assertFalse(s["retry"])

    def test_get_strategy_unknown(self):
        s = get_strategy("UNKNOWN")
        self.assertEqual(s["max_retries"], 1)

    def test_calc_backoff(self):
        s = get_strategy("RATE_LIMIT_EXCEEDED")
        b1 = calc_backoff(s, 1)
        b2 = calc_backoff(s, 2)
        self.assertAlmostEqual(b1, 60.0)
        self.assertAlmostEqual(b2, 120.0)


class TestCreativeParserNoLLM(unittest.TestCase):
    def test_standard_mode_passthrough(self):
        """Standard mode should return structured info without LLM call"""
        ci = CreativeInput(
            mode="standard", product_name="测试产品",
            selling_points=["卖点1", "卖点2"],
            target_audience="测试受众", brand_tone="高端",
            creative_angle="测试角度",
        )

        async def run():
            from src.nodes.creative_parser import parse_creative_input
            return await parse_creative_input(ci)

        result = asyncio.run(run())
        self.assertEqual(result.product_name, "测试产品")
        self.assertEqual(len(result.selling_points), 2)
        self.assertEqual(result.brand_tone, "高端")


if __name__ == "__main__":
    unittest.main()
