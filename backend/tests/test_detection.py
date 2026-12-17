import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from backend.app.providers import normalize, hostname
from backend.app.agents.agent_1001 import evidence
from backend.app.main import Detection, events


class DetectionTests(unittest.IsolatedAsyncioTestCase):
    target = SimpleNamespace(brand="飞书", aliases=["Lark"], domain="feishu.cn")

    def test_search_result_is_not_citation(self):
        item = {"url":"https://www.feishu.cn/docs"}
        data = {"stop_reason":"end_turn","content":[
            {"type":"web_search_tool_result","content":[item]},
            {"type":"text","text":"Lark 支持多人协作。"}]}
        answer = normalize("deepseek",data)
        facts = evidence(self.target,"协作软件",answer)
        self.assertEqual((facts["mention"],facts["citation"]),("yes","no"))
        data["content"][1]["citations"] = [item]
        self.assertEqual(evidence(self.target,"",normalize("deepseek",data))["citation"],"yes")

    def test_domain_boundary(self):
        self.assertFalse(hostname("https://user@feishu.cn"))
        self.assertFalse(hostname("com.cn"))
        data = {"status":"completed","output":[{"type":"message","content":[{"text":"见官网",
            "annotations":[dict(type="url_citation",url="https://feishu.cn.example.com",start_index=0,end_index=3)]}]}]}
        self.assertEqual(evidence(self.target,"",normalize("openai",data))["citation"],"no")

    def test_unresolved(self):
        data = {"output":{"choices":[{"finish_reason":"stop","message":{"content":"见[ref_4]"}}]}}
        self.assertEqual(evidence(self.target,"",normalize("qwen",data))["citation"],"unknown")

    async def test_partial(self):
        d = Detection(provider="deepseek",model_id="deepseek-flash",region="global",
                      target=vars(self.target),question="协作软件")
        with patch("backend.app.main.sample",AsyncMock(return_value={"text":"raw"})), \
             patch("backend.app.main.analyze",AsyncMock(side_effect=ValueError("private"))):
            stream = "".join([e async for e in events(d,"dummy")])
        self.assertIn("raw",stream)
        self.assertIn("partial",stream)
        self.assertNotIn("private",stream)

