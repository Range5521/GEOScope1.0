"""Wan async jobs and local editorial layouts. Source bytes are immutable."""
import asyncio
import hashlib
import io
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from PIL import Image, ImageDraw, ImageFont, ImageOps, PngImagePlugin

from ..monitoring.db import ROOT

STORE=ROOT.parent/"storage"/"content"
MODEL=os.getenv("WAN_MODEL","wan2.6-t2i")
BASE=os.getenv("WAN_BASE_URL","https://dashscope.aliyuncs.com/api/v1").rstrip("/")
MAX_BYTES=12*1024*1024
SIZES={"xiaohongshu":(1080,1440),"zhihu":(1440,900)}


class ArtError(Exception):
    pass


def read(key):
    if not re.fullmatch("[0-9a-f]{64}",key):
        raise ArtError("素材标识无效")
    raw=(STORE/key[:2]/key).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=key:
        raise ArtError("素材校验失败")
    return raw


def store(raw):
    key=hashlib.sha256(raw).hexdigest()
    dest=STORE/key[:2]/key
    dest.parent.mkdir(exist_ok=True,parents=True)
    if not dest.exists():
        temp=dest.with_name(uuid4().hex)
        temp.write_bytes(raw)
        temp.replace(dest)
    return key


def decode(raw):
    if len(raw)>MAX_BYTES:
        raise ArtError("图片超过 12 MB")
    try:
        with Image.open(io.BytesIO(raw),formats=["JPEG","PNG","WEBP"]) as img:
            if min(img.size)<240 or img.width*img.height>16000000 or getattr(img,"is_animated",False):
                raise ArtError("请使用边长不少于 240 像素、最多 1600 万像素的静态图")
            return ImageOps.exif_transpose(img).convert("RGB")
    except ArtError:
        raise
    except Exception as exc:
        raise ArtError("图片无效，请使用 PNG、JPEG 或 WebP") from exc


def font(size):
    path=os.getenv("CONTENT_FONT_PATH")
    if not path:
        path=next((p for p in ("C:/Windows/Fonts/NotoSansSC-VF.ttf","C:/Windows/Fonts/msyhbd.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc") if Path(p).is_file()),None)
    if not path:
        raise ArtError("请配置 CONTENT_FONT_PATH 中文字体")
    f=ImageFont.truetype(path,size)
    if path.endswith("-VF.ttf"):
        f.set_variation_by_axes([700])
    return f


def wrap(chars,width,height,maximum):
    for size in range(maximum,29,-3):
        f=font(size)
        lines=[""]
        for c in chars.strip():
            if c=="\n" or f.getlength(lines[-1]+c)>width:
                lines.append("")
            if c!="\n":
                lines[-1]+=c
        if len(lines)*int(size*1.28)<=height:
            missing=bytes(f.getmask("\U0010ffff"))
            if any(not c.isspace() and bytes(f.getmask(c))==missing for c in set(chars)):
                raise ArtError("文字含不支持的字符，请修改后重排")
            return f,lines
    raise ArtError("图中文字过长，请精简后重排")


def demo(platform,index):
    """Local fixture, deliberately labelled on the original and on the poster."""
    w,h=(1080,920) if platform=="xiaohongshu" else (1440,615)
    img=Image.new("RGB",(w,h),"#E4F3F0" if not index else "#D8E4FB")
    draw=ImageDraw.Draw(img)
    for n,color in enumerate(("#8DCEBE","#2E928B","#174D57") if not index else ("#A7B9EF","#617DC3","#304481")):
        x=w*(0.28+n*0.31)
        draw.ellipse((x-h*.55,h*(.06+n*.14),x+h*.55,h*1.45),fill=color)
    draw.text((44,h-82),"模拟底图 · 仅供排版验收",fill="white",font=font(34),anchor="lt",
              stroke_width=2,stroke_fill="#174D57")
    buf=io.BytesIO()
    img.save(buf,"PNG")
    return store(buf.getvalue())


def render(source,platform,brand,caption,index):
    img=decode(read(source))
    w,h=SIZES[platform]
    portrait=platform=="xiaohongshu"
    band=520 if portrait else 285
    bg,fg,accent=(("#122C39","#FFFFFF","#9FF1D7") if index==0 else ("#F9F5EB","#182E3A","#09725F"))
    canvas=Image.new("RGB",(w,h),bg)
    thumb=ImageOps.contain(img,(w,h-band),Image.Resampling.LANCZOS)
    # No cropping or painting over the original image or its watermark.
    canvas.paste(thumb,((w-thumb.width)//2,band+(h-band-thumb.height)//2))
    draw=ImageDraw.Draw(canvas)
    label_font=font(31)
    label=brand[:16]+"    /    "+("封面" if not index else "要点 01")
    if label_font.getlength(label)>w-410:
        label=brand[:10]+"…    /    "+("封面" if not index else "要点 01")
    draw.text((56,35),label,fill=accent,font=label_font,anchor="lt")
    draw.text((w-52,37),"AI 辅助创作 · 示意图",font=font(24),fill=accent,anchor="rt")
    draw.line((56,90,w-56,90),fill=accent,width=2)
    face,lines=wrap(caption,w-116,band-128,96 if portrait else 74)
    top=110+(band-110-len(lines)*int(face.size*1.28))//2
    for i,line in enumerate(lines):
        draw.text((54,top+i*int(face.size*1.28)),line,font=face,fill=fg,anchor="lt")
    buf=io.BytesIO()
    meta=PngImagePlugin.PngInfo()
    meta.add_text("SourceSHA256",source)
    meta.add_text("Description","AI-assisted editorial illustration")
    canvas.save(buf,"PNG",pnginfo=meta)
    return store(buf.getvalue())


async def generate(prompt,platform,on_id,existing=None):
    key=os.getenv("WAN_API_KEY")
    if not key:
        raise ArtError("未配置 WAN_API_KEY，可上传自有底图")
    headers={"Authorization":"Bearer "+key}
    async with httpx.AsyncClient(timeout=60,follow_redirects=False) as client:
        task=existing
        if not task:
            body=dict(model=MODEL,input={"messages":[{"role":"user","content":[{"text":
                prompt+"。无字编辑插画，画面完整，不出现文字、商标、图标和可识别人物。"}]}]},
                parameters=dict(n=1,size="1344*1280" if platform=="xiaohongshu" else "2048*896",
                                watermark=True,prompt_extend=False))
            response=await client.post(BASE+"/services/aigc/image-generation/generation",
                headers={**headers,"X-DashScope-Async":"enable"},json=body)
            if not response.is_success:
                raise ArtError("万相提交失败 HTTP "+str(response.status_code)+" "+str(response.json().get("code",""))[:50])
            task=response.json()["output"]["task_id"]
            on_id(task)
        for _ in range(70):
            await asyncio.sleep(3)
            res=await client.get(BASE+"/tasks/"+task,headers=headers)
            res.raise_for_status()
            out=res.json()["output"]
            if out["task_status"] in ("PENDING","RUNNING"):
                continue
            if out["task_status"]!="SUCCEEDED":
                raise ArtError("万相任务未成功 "+str(out.get("code",out["task_status"]))[:60])
            if out.get("results"):
                url=out["results"][0]["url"]
            else:
                url=next(x["image"] for x in out["choices"][0]["message"]["content"] if x.get("image"))
            u=urlsplit(url)
            if u.scheme!="https" or not (u.hostname or "").endswith((".aliyuncs.com",".aliyuncs.com.cn",".alicdn.com")):
                raise ArtError("图片来源域名未通过校验")
            async with client.stream("GET",url) as stream:
                stream.raise_for_status()
                raw=bytearray()
                async for part in stream.aiter_bytes():
                    raw.extend(part)
                    if len(raw)>MAX_BYTES:
                        raise ArtError("图片过大")
            decode(raw)
            return store(raw)
        raise ArtError("万相任务仍未结束，请稍后继续查询")
