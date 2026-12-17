"""Evidence-bound diagnosis. Graph nodes only access data through a per-run session."""
from typing import TypedDict, Literal
from langgraph.graph import StateGraph, START, END
from pydantic import BaseModel, Field, ConfigDict

from ..diagnosis.data import statistics, sources


class State(TypedDict, total=False):
    A: dict
    B: dict
    C: dict
    D: dict
    E: dict
    F: dict
    G: dict
    H: dict
    K: dict
    I: dict


class Notes(BaseModel):
    notes: list[str] = Field(max_length=12)


class Finding(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True,extra="forbid")
    title: str = Field(min_length=2,max_length=100)
    hypothesis: str = Field(min_length=2,max_length=400)
    action: str = Field(min_length=3,max_length=500)
    verify: str = Field(min_length=3,max_length=250)
    intent: Literal["high","medium","low"]
    ease: Literal["high","medium","low"]
    evidence: dict[str,str] = Field(min_length=1,max_length=12)


class Suggestions(BaseModel):
    issues: list[Finding] = Field(max_length=8)


class Decision(BaseModel):
    decision: Literal["accept","revise","manual","reject"]
    target: Literal["analysis","strategy"]
    reason: str
    check: str


class Verdict(BaseModel):
    decisions: dict[str,Decision]


def priority(item, samples, groups):
    refs = [s for s in samples if "s"+str(s["id"]) in item["evidence"]]
    level = {"high":1,"medium":.5,"low":0}
    values = [(35,len(refs)/len(samples)),(20,level[item["intent"]]),(15,level[item["ease"]])]
    gaps = []
    for g in groups:
        rows = [s for s in refs if s["signature"]==g["signature"]]
        ratios = {}
        for brand in g["brands"]:
            v = [f["mention"]=="yes" for s in rows for f in s["facts"]
                 if f["brand_id"]==brand["id"] and f["mention"]!="unknown"]
            if v:
                ratios[brand["id"]] = sum(v)/len(v)
        primary = next(b["id"] for b in g["brands"] if b["role"]=="primary")
        if primary in ratios and len(ratios)>1:
            gaps.append(max(ratios.values())-ratios[primary])
    if gaps:
        values.append((30,max(gaps)))
    score = round(100*sum(w*v for w,v in values)/sum(w for w,v in values))
    return dict(priority="P0" if score>=75 else "P1" if score>=50 else "P2",importance=score)


def verify(item, texts):
    evidence = item["evidence"]
    return (any(k.startswith("s") for k in evidence) and
            all(k in texts and len(v.strip())>=2 and v in texts[k] for k,v in evidence.items()))


def build_graph(job):
    graph = StateGraph(State)
    async def perform(n,s):
        previous = s.get("H",{})
        feedback = previous.get("feedback",{})
        if n=="A":
            return {"groups":statistics(job.snap)}
        if n=="D":
            return {"domains":sources(job.items,{b["domain"] for bs in job.snap["groups"].values() for b in bs})}
        if n=="E":
            return await job.website()
        if n in ("B","C"):
            prompt = ("按问题分析品牌曝光、缺失、引用与负面描述，区分未知。" if n=="B" else
                      "分析竞品被推荐的理由、主品牌优势与缺失机会，未排名不推断领先。")
            return await job.ask(n,prompt+"每条注明样本编号和原句。",Notes,job.context)
        if n=="K":
            return await job.ask(n,"仅修订反馈中的分析，逐条给出证据支持的更正。",Notes,
                                 dict(feedback=feedback,samples=job.context))
        if n=="F":
            return await job.ask(n,"按用户意图区分需求机会与内容缺口。未取得官网正文时只列待核验主题。"
                "已采集网页只能说明片段中能否找到相关内容，标明页面编号。",Notes,
                dict(brand=s["B"],competition=s["C"],pages=job.excerpts(),correction=s.get("K"),feedback=feedback,
                     sources=[v["domain"] for v in s["D"]["domains"][:15]]))
        if n=="G":
            return await job.ask(n,"生成1至5条独立可执行的优化草案。每项 evidence 是编号到逐字原文片段的映射，"
                "必须至少一个样本 s编号，涉及官网时还要有 p编号。禁止拼接、省略或改写引句。"
                "hypothesis 写可能原因，action 写具体动作，verify 写如何用原问题复测。intent 购买意图，ease 可行性。"
                "有反馈时仅修订被退回的草案，遵循反馈顺序和数量。",Suggestions,
                dict(context=job.context,pages=job.excerpts(),gaps=s["F"],feedback=feedback,
                     locked=[v["title"] for v in previous.get("locked",{}).values()]))
        if n=="H":
            locked = previous.get("locked",{}).copy()
            manual = previous.get("manual",[]).copy()
            issues = s["G"].get("issues",[])
            ids = list(feedback) if feedback else [f"i{i+1}" for i in range(len(issues))]
            if len(ids)!=len(issues):
                raise ValueError("revision size")
            choices = dict(zip(ids,issues))
            eligible = {k:v for k,v in choices.items() if verify(v,job.texts)}
            votes = {}
            if eligible:
                result = await job.ask(n,"独立审核每个编号，decisions 键必须与 issues 一致。拒绝重复、虚构、因果断言、"
                    "无原文支持的官网判断或错误归因；可修改时给出具体 reason 和 check。仅证据充分且可执行时 accept。",
                    Verdict,dict(issues=eligible,context=job.context,pages=job.excerpts()))
                votes = result["decisions"]
                if votes.keys()!=eligible.keys():
                    raise ValueError("missing review")
            retry = {}
            turns = previous.get("round",0)+1
            for key,item in choices.items():
                vote = votes.get(key,dict(decision="revise",target="strategy",reason="引文无法核实",check="使用样本原句"))
                if vote["decision"]=="accept" and item["title"] not in [v["title"] for v in locked.values()]:
                    locked[key] = dict(**item,**priority(item,job.items,s["A"]["groups"]),review=vote["reason"])
                elif vote["decision"]=="revise" and turns<3 and item!=feedback.get(key,{}).get("item"):
                    retry[key] = dict(item=item,**vote)
                else:
                    manual.append(dict(title=item["title"],reason=vote["reason"]))
            return dict(round=turns,locked=locked,feedback=retry,manual=manual)
        return dict(knowledge=job.knowledge(),groups=s["A"]["groups"],domains=s["D"]["domains"],website=s["E"],
                    exposure=s["B"].get("notes",[]),competition=s["C"].get("notes",[]),
                    gaps=s["F"].get("notes",[]),manual=s["H"].get("manual",[]),
                    findings=list(s["H"].get("locked",{}).values()))

    def wrap(n):
        async def run(state):
            turn = state.get("H",{}).get("round",0)+1 if n in "FGHK" else 1
            return {n:await job.node(n,turn,lambda:perform(n,state))}
        return run

    for name in "ABCDEFGHIK":
        graph.add_node(name,wrap(name))
    graph.add_edge(START,"A")
    for name in "BCDE":
        graph.add_edge("A",name)
    graph.add_node("join",lambda s:{})
    graph.add_edge(list("BCDE"),"join")
    for a,b in [("join","F"),("K","F"),("F","G"),("G","H"),("I",END)]:
        graph.add_edge(a,b)
    def route(s):
        updates = s["H"].get("feedback",{})
        if not updates:
            return "I"
        return "K" if any(v["target"]=="analysis" for v in updates.values()) else "G"
    graph.add_conditional_edges("H",route,["G","K","I"])
    return graph.compile()
