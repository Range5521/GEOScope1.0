import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, ConfigDict

from .agents.agent_1001 import analyze
from .providers import CATALOG, hostname, sample

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / "backend/.env", interpolate=False)
KEY = os.getenv("AGENT_1001_DEEPSEEK_API_KEY", "")
LOCAL = bool(KEY) and os.getenv("ALLOW_LOCAL_DEEPSEEK") == "true"
MODEL = os.getenv("AGENT_1001_MODEL","deepseek-flash")
app = FastAPI(title="GEO Scope")
from .monitoring.router import router as monitoring_router
app.include_router(monitoring_router)
from .keywords import router as keyword_router
app.include_router(keyword_router)
from .diagnosis.router import router as diagnosis_router
app.include_router(diagnosis_router)
from .knowledge.router import router as knowledge_router
app.include_router(knowledge_router)
from .knowledge.pipeline import router as pipeline_router
app.include_router(pipeline_router)
from .knowledge.mining import router as mining_router
app.include_router(mining_router)
from .knowledge.reviews import router as review_router
app.include_router(review_router)
from .knowledge.workspace import router as workspace_router
app.include_router(workspace_router)
from .knowledge import retrieval,linked
app.include_router(retrieval.router)
from .content.router import router as content_router
app.include_router(content_router)
from .content.generation import router as generation_router
app.include_router(generation_router)
from .content.reviews import router as content_reviews
app.include_router(content_reviews)
from .content.variants import router as content_variants
app.include_router(content_variants)
from .content.zhihu import router as account_router
app.include_router(account_router)
from .content.publications import router as publication_router
app.include_router(publication_router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


class Target(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    brand: str = Field(min_length=1,max_length=100)
    aliases: list[str] = Field(default_factory=list,max_length=10)
    domain: str = Field(max_length=500)


class Detection(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    provider: str
    model_id: str
    region: str
    target: Target
    question: str = Field(min_length=1,max_length=4000)


def fail(status, message):
    return JSONResponse(dict(message=message, code=status, request_id=uuid4().hex), status)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    if request.url.path.startswith("/api/content"):
        return fail(422,"请检查项目、版本和稿件内容，标题最多 200 字，正文最多 10 万字")
    if request.url.path.startswith("/api/v1/knowledge"):
        return fail(422,"请检查知识库名称、品牌、资料格式和字段长度")
    if request.url.path.startswith("/api/v1/monitoring"):
        return fail(422,"请检查必填项、名称长度、问题数量和所选模型")
    return fail(422, "请检查品牌、官网、别名和问题长度")


@app.get("/api/v1/providers")
def providers():
    return dict(local_deepseek=LOCAL, providers=[
        dict(id=id,label=name,models=[dict(id=m,label=label,region=region,available=True,
             search_mode="auto" if id=="deepseek" else "required", disabled_reason=None)
             for m,label in models.items()]) for id,(name,region,models) in CATALOG.items()])


async def events(d, key):
    rid = uuid4().hex
    def emit(event, **fields):
        payload = json.dumps(dict(event=event, request_id=rid, **fields),ensure_ascii=False)
        return f"event: {event}\ndata: {payload}\n\n"

    yield emit("started")
    stage = "sample"
    status = "success"
    try:
        async with asyncio.timeout(120):
            answer = await sample(d.provider, d.model_id, d.question, key)
        yield emit("answer", **answer)
        stage = "analysis"
        async with asyncio.timeout(60):
            report = await analyze(d.target, d.question, answer, KEY, MODEL)
        try:
            comparisons=await asyncio.to_thread(linked.detection,d.target,d.question,answer["text"])
            if comparisons:
                report["knowledge"]=comparisons
        except Exception:
            report["knowledge_unavailable"]=True
        yield emit("analysis", **report)
    except Exception as exc:
        status = "partial" if stage == "analysis" else "failed"
        code = exc.response.status_code if isinstance(exc,httpx.HTTPStatusError) else getattr(exc, "status_code", None)
        reason = {401:"密钥无效",402:"额度不足",403:"无权使用该模型",429:"调用过于频繁",
                  400:"模型或联网参数不受支持"}.get(code,"请检查网络、模型权限或稍后重试")
        prefix = "1001 分析失败，原回答已保留" if stage=="analysis" else "获取回答失败"
        yield emit("error", stage=stage, code=code or 502, message=prefix+"，"+reason, retryable=True)
    yield emit("done", status=status)


@app.post("/api/v1/detections")
async def detect(d: Detection, request: Request):
    if request.headers.get("sec-fetch-site") == "cross-site":
        return fail(403,"仅允许本地访问")
    if not KEY:
        return fail(503,"请配置分析服务")
    platform = CATALOG.get(d.provider)
    if not platform or d.region != platform[1] or d.model_id not in platform[2]:
        return fail(422,"模型不可用")
    d.target.domain = hostname(d.target.domain)
    if not d.target.domain or any(not a or len(a)>100 for a in d.target.aliases):
        return fail(422,"请检查官网域名或品牌别名")
    auth = request.headers.get("authorization","")
    key = auth[7:].strip() if auth.startswith("Bearer ") else ""
    if not key and LOCAL and d.provider=="deepseek" and request.client.host in ("127.0.0.1","::1"):
        key = KEY
    if not key:
        return fail(401,"请输入该平台的 API Key")
    return StreamingResponse(events(d,key),media_type="text/event-stream",
                             headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})


dist = ROOT / "frontend/dist"
if dist.is_dir():
    app.mount("/assets", StaticFiles(directory=dist/"assets"))
    @app.get("/")
    @app.get("/detection")
    @app.get("/keywords")
    @app.get("/diagnosis")
    @app.get("/content")
    @app.get("/accounts")
    @app.get("/publications")
    @app.get("/content/{path:path}")
    @app.get("/knowledge")
    @app.get("/knowledge/{path:path}")
    @app.get("/monitoring")
    @app.get("/monitoring/{path:path}")
    def page():
        return FileResponse(dist/"index.html")

