"""Mock Provider tests"""
import sys
import os
import asyncio
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.providers.mock import MockProvider


class TestMockProvider(unittest.TestCase):
    def setUp(self):
        self.provider = MockProvider()

    def test_name(self):
        self.assertEqual(self.provider.name, "mock")

    def test_cost_zero(self):
        self.assertEqual(self.provider.cost_per_video, 0.0)

    def test_gen_logs_init(self):
        self.assertEqual(self.provider.gen_logs, [])

    def test_submit_task(self):
        tid = asyncio.run(self.provider.submit_task())
        self.assertTrue(tid.startswith("mock_task_"))

    def test_check_status(self):
        status = asyncio.run(self.provider.check_status("test_123"))
        self.assertEqual(status["state"], "completed")
        self.assertIn("video_url", status)

    def test_submit_and_wait(self):
        """End-to-end mock flow through base class"""
        async def go():
            return await self.provider.submit_and_wait(
                prompt="test prompt", output_path="/tmp/video_agent_test_output.mp4"
            )

        result = asyncio.run(go())
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.cost, 0.0)
        self.assertTrue(os.path.exists("/tmp/video_agent_test_output.mp4"))
        # base submit_and_wait populates gen_logs
        self.assertGreater(len(self.provider.gen_logs), 0)

    def test_file_content(self):
        """Output file should be a real mp4"""
        async def go():
            return await self.provider.submit_and_wait(
                prompt="x", output_path="/tmp/video_agent_test3.mp4"
            )

        asyncio.run(go())
        self.assertTrue(os.path.exists("/tmp/video_agent_test3.mp4"))
        size = os.path.getsize("/tmp/video_agent_test3.mp4")
        self.assertGreater(size, 1000, f"Video file too small: {size} bytes")


if __name__ == "__main__":
    unittest.main()
