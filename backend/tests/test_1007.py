import os
import unittest
from backend.app.agents.agent_1007 import build, Pause, Plan, Angles


def facts():
    return {"K1": {"text": "青屿工具提供设备巡检清单模板，支持记录检查日期和负责人。"}}


class Writer(unittest.IsolatedAsyncioTestCase):
    async def test_gap_routes(self):
        searches = []
        async def search(gaps, check):
            searches.append(gaps)
            return {"W1": {"excerpt":"行业背景"}}

        async def ask(prompt, schema, data):
            if schema == Angles:
                return {"questions":["如何检查？"]}, 1
            if schema == Plan:
                return {"outline":["使用方法"],"gaps":[] if data.get("searched") else ["行业标准"]}, 1
            self.assertNotIn("reference", data["brief"])
            return {"title":"巡检","body_md":"可以记录检查日期",
                    "claims":[{"quote":"记录检查日期","source":"K1"}]}, 1

        graph = build(facts, lambda *args: None, ask, search)
        with self.assertRaises(Pause):
            await graph.ainvoke({"brief":{"allow_web":False}})
        self.assertEqual(searches, [])
        out = await graph.ainvoke({"brief":{"allow_web":True,"reference":"竞品文章"}})
        self.assertEqual(len(searches), 1)
        self.assertEqual(out["angles"], ["如何检查？"])
        self.assertIn("W1", out["evidence"])

    @unittest.skipUnless(os.getenv("GEO_LIVE_1007")=="1", "explicit paid model test")
    async def test_live(self):
        steps = []
        graph = build(facts, lambda *args: steps.append(args))
        out = await graph.ainvoke({"brief":{"brand":"青屿工具","topic":"简短介绍巡检清单可记录的两个字段",
                                            "allow_web":False}})
        self.assertIn("青屿", out["draft"]["body_md"])
        print("Agent 1007", len(out["draft"]["body_md"]), "chars", steps)
