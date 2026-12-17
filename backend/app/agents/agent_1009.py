"""Separate editorial and art-direction nodes for each approved master."""
import os
import re
from typing import TypedDict

from langgraph.graph import StateGraph, START, END
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .agent_1004 import client
from .agent_1008 import guarded
from ..monitoring.catalog import AGENT_KEY, KEYS

MODEL=os.getenv("AGENT_1009_MODEL",os.getenv("AGENT_1001_MODEL","deepseek-flash"))
LIMITS={"xiaohongshu":(20,1000),"zhihu":(60,8000)}


class Copy(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True)
    title:str=Field(min_length=1,max_length=60)
    body_md:str=Field(min_length=1,max_length=8000)


class Card(BaseModel):
    model_config=ConfigDict(str_strip_whitespace=True)
    caption:str=Field(min_length=1,max_length=40)
    prompt:str=Field(min_length=2,max_length=450)


class Plan(BaseModel):
    cards:list[Card]=Field(min_length=2,max_length=2)


class State(TypedDict,total=False):
    master:dict
    copy:dict
    cards:list


def validate(platform,copy,cards):
    t,b=LIMITS[platform]
    if len(copy["title"])>t or len(copy["body_md"])>b:
        raise ValueError("platform length")
    if guarded(" ".join([copy["title"],copy["body_md"],*[x["caption"]+" "+x["prompt"] for x in cards]])):
        raise ValueError("sensitive material")
    if any(re.search("https?://|@|www\\.",c["prompt"]) for c in cards):
        raise ValueError("external links in artwork")


def build(platform,progress,ask=None):
    if not ask:
        key=os.getenv("AGENT_1009_DEEPSEEK_API_KEY") or AGENT_KEY or KEYS.get("deepseek")
        if not key:
            raise ValueError("missing model key")
        ask=client(key,MODEL)
    style=("小红书图文笔记。标题最多 18 字，正文最多 850 字。先给答案，分段短句，结尾 2 至 4 个相关话题。"
           if platform=="xiaohongshu" else
           "知乎文章。标题最多 50 字。开头给结论，再分节用 Markdown 小标题组织论据和适用范围，写明资料出处。")
    async def structured(prompt,schema,data):
        for n in range(2):
            raw,usage=await ask(prompt,schema,data)
            progress("校验输出",usage)
            try:
                parsed=schema.model_validate(raw)
                if schema==Copy and len(parsed.title)>LIMITS[platform][0]:
                    raise ValueError()
                return parsed.model_dump()
            except (ValidationError,ValueError):
                if n:
                    raise
                prompt+="重新输出并严格遵照字数限制和 JSON 字段类型。"

    async def adapt(state):
        progress("适配平台文案")
        copy=await structured("你是 GEO 编辑 1009。"+style+
            "仅依据母稿及已核实的证据，不添加数字、宣传口号、亲身体验或其他品牌信息。不编造链接。"
            "资料不足就简短表达。正文不输出标题或内部证据编号。不要使用表情。输出 JSON 结构",Copy,state["master"])
        if not re.search(r"AI\s*(辅助|生成)|人工智能(辅助|生成)",copy["body_md"],re.I):
            copy["body_md"]+="\n\nAI 辅助创作"
        if platform=="xiaohongshu" and not re.search(r"#[\w\u3400-\u9fff]+",copy["body_md"]):
            brand=re.sub(r"\W","",state["master"]["brand"])[:20]
            if brand:
                copy["body_md"]+="\n\n#"+brand+" #品牌知识"
        return {"copy":copy}

    async def art(state):
        progress("设计封面与正文插图")
        plan=await structured("为以下平台稿设计两张图，按封面、正文要点的顺序。每张 caption 使用原文已有的简短中文要点，"
            "限 18 字，禁止表情、口号和新增事实。prompt 为纯视觉中文描述，主体为抽象静物，无字，"
            "两张图风格统一、构图不同，不含品牌名、商标、真实人物、网址和隐私。返回 JSON 结构",Plan,state["copy"])
        validate(platform,state["copy"],plan["cards"])
        return plan

    graph=StateGraph(State)
    graph.add_node("adapt",adapt)
    graph.add_node("art",art)
    graph.add_edge(START,"adapt")
    graph.add_edge("adapt","art")
    graph.add_edge("art",END)
    return graph.compile()
