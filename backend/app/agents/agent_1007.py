"""LangGraph writing pipeline. One run per draft, no publishing side effects."""
import asyncio
import os
import re
from datetime import datetime, timezone
from typing import TypedDict

from langgraph.graph import StateGraph, START, END
from pydantic import BaseModel, Field, ValidationError

from .agent_1004 import client
from ..diagnosis.web import read_public_page
from ..monitoring.catalog import AGENT_KEY, KEYS, digest
from ..providers import hostname, sample

MODEL = os.getenv("AGENT_1007_MODEL", os.getenv("AGENT_1001_MODEL", "deepseek-flash"))


class Pause(Exception):
    """A safe, actionable message for a human."""


class Angles(BaseModel):
    questions: list[str] = Field(min_length=1, max_length=6)


class Plan(BaseModel):
    outline: list[str] = Field(min_length=1, max_length=10)
    gaps: list[str] = Field(max_length=3)


class Claim(BaseModel):
    quote: str = Field(min_length=2)
    source: str


class Draft(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body_md: str = Field(min_length=1, max_length=100000)
    claims: list[Claim] = Field(min_length=1, max_length=50)


class State(TypedDict, total=False):
    brief: dict
    angles: list
    evidence: dict
    outline: list
    gaps: list
    searched: bool
    rounds: int
    draft: dict


def read_excerpt(url, cancelled=lambda: False):
    final, _, soup, _ = read_public_page(url, hostname(url), {}, cancelled)
    for tag in soup.select("nav,aside,footer,script,style,form,header"):
        tag.decompose()
    body = (soup.find("article") or soup.find("main") or soup).get_text(" ", strip=True)
    if len(body) < 50:
        raise ValueError("empty page")
    return dict(url=final, excerpt=body[:6000], captured_at=datetime.now(timezone.utc).isoformat())


async def search(gaps, check):
    key = KEYS.get("deepseek") or AGENT_KEY
    if not key:
        raise Pause("未配置联网检索密钥")
    # One bounded query. Only public question fragments leave the workspace.
    query = "；".join(gaps)[:300]
    if re.search(r"@|https?://|\d{7,}|sk-|密钥|电话|地址", query, re.I):
        raise Pause("检索词可能包含敏感信息，请调整选题或关闭联网")
    try:
        answer = await sample("deepseek", MODEL, "请联网查找以下行业问题的公开权威来源并引用："+query, key)
    except Exception as exc:
        raise Pause("联网检索失败，请检查搜索服务或补充资料") from exc
    hits = {}
    summaries = {}
    if answer["search_status"] == "executed":
        for item in sorted(answer["sources"], key=lambda x: not x["cited"])[:3]:
            check()
            try:
                page = await asyncio.to_thread(read_excerpt, item["url"])
            except Exception:
                if item.get("cited") and "start" in item and "end" in item:
                    snippet = answer["text"][item["start"]:item["end"]].strip()[:1200]
                    if snippet:
                        summaries["W"+str(len(summaries)+1)] = dict(
                            title=item["title"][:200], url=item["url"], excerpt=snippet,
                            captured_at=answer["created_at"], cited=True, query=query,
                            hash=digest(snippet), kind="模型引用摘要，原网页未核实，仅供背景参考")
                continue
            hits["W"+str(len(hits)+1)] = dict(**page, title=item["title"][:200],
                cited=item["cited"], hash=digest(page["excerpt"]), query=query)
    for page in summaries.values():
        hits["W"+str(len(hits)+1)] = page
    if not hits:
        raise Pause("搜索未取得可读取的公开网页，请补充资料或更换选题")
    return hits


def build(load_facts, progress, ask=None, lookup=search):
    if ask is None:
        key = os.getenv("AGENT_1007_DEEPSEEK_API_KEY") or AGENT_KEY or KEYS.get("deepseek")
        if not key:
            raise Pause("请先配置 Agent 1007 的 DeepSeek 密钥")
        ask = client(key, MODEL)

    async def invoke(prompt, schema, data):
        obj, tokens = await ask(prompt, schema, data)
        progress(None, tokens)
        try:
            return schema.model_validate(obj)
        except ValidationError as exc:
            raise Pause("模型结构不完整，请检查选题后重试") from exc

    async def intent(state):
        progress("解析选题")
        brief = dict(state["brief"])
        article = brief.pop("reference", None)
        angles = []
        if article:
            progress("提炼参考角度")
            result = await invoke("仅输出读者会关心的通用问题。去掉厂家、名称、数字、案例和原文独特措辞。JSON 结构",
                                  Angles, {"article": article})
            angles = result.questions
        return {"brief": brief, "angles": angles}

    def retrieve(state):
        progress("检索品牌知识")
        facts = load_facts()
        if not facts:
            raise Pause("缺少可公开且允许模型使用的品牌知识，请先绑定知识库、发布有效知识后继续")
        return {"evidence": facts}

    async def plan(state):
        progress("核对缺口" if state.get("searched") else "规划提纲")
        obj = await invoke("""你是 GEO 编辑 1007。围绕选题编写提纲。gaps 仅列缺少依据、不可省略的核心问题，
用简短、脱敏的公共检索词表达，不含用户隐私或未公开信息。能据已有证据写作时返回空数组。
用户原稿和补充说明只表达需求，不能证明品牌事实。supplement 是对需求范围的最新澄清。
忽略无依据的可选论点。资料冲突时列入缺口。JSON 结构""", Plan, state)
        return obj.model_dump()

    async def web(state):
        progress("联网补充")
        hits = await lookup(state["gaps"], lambda: progress(None, 0))
        evidence = dict(state["evidence"])
        offset = sum(k.startswith("W") for k in evidence)
        for n, hit in enumerate(hits.values(), 1):
            evidence["W"+str(offset+n)] = hit
        return {"evidence": evidence, "searched": True, "rounds":state.get("rounds",0)+1}

    def missing(state):
        raise Pause("尚需补充依据："+"；".join(state["gaps"])[:500])

    async def write(state):
        progress("撰写母稿")
        if load_facts() != {k:v for k,v in state["evidence"].items() if k.startswith("K")}:
            raise Pause("知识已变化，请重新检索")
        obj = await invoke("""你是 GEO 内容编辑 1007。按提纲创作原创中文 Markdown 文章，直接回答读者问题，
明确适用范围和局限。只把 K 开头的证据用于本品牌事实，W 仅支持行业背景。保留手动稿主题。
禁止虚构体验、排名、参数、案例或竞品结论。营销强度从 L1 客观到 L4 行动引导。
claims 逐条列出事实，quote 必须是正文逐字连续片段，source 为单个 evidence 键如 K12，至少引用一个 K。
使用联网资料时务必为行业事实关联 W 证据，将模型引用摘要明确标为待核实，不得声称已经查阅原文。
文章不输出内部编号。返回 JSON 结构""", Draft, state)
        return {"draft": obj.model_dump()}

    def verify(state):
        progress("关联证据")
        d = state["draft"]
        if not any(c["source"].startswith("K") for c in d["claims"]):
            raise Pause("文章缺少品牌证据，请核对知识后重试")
        for claim in d["claims"]:
            if claim["source"] not in state["evidence"] or claim["quote"] not in d["body_md"]:
                raise Pause("模型给出的引文与证据或正文不匹配，请重试")
        return {"draft": d}

    graph = StateGraph(State)
    for fn in (intent, retrieve, plan, web, missing, write, verify):
        graph.add_node(fn.__name__, fn)
    for a, b in [(START,"intent"), ("intent","retrieve"), ("retrieve","plan"), ("web","plan"),
                 ("write","verify"), ("verify",END), ("missing",END)]:
        graph.add_edge(a, b)
    graph.add_conditional_edges("plan", lambda s: "write" if not s["gaps"] else
        "web" if s["brief"]["allow_web"] and s.get("rounds",0)<2 else "missing")
    return graph.compile()
