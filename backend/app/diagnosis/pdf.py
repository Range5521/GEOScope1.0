import os
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph


def render(data):
    font=os.getenv("GEO_PDF_FONT",str(Path(os.getenv("WINDIR","C:/Windows"))/"Fonts/msyh.ttc"))
    pdfmetrics.registerFont(TTFont("GEO",font,subfontIndex=0))
    out=BytesIO()
    doc=SimpleDocTemplate(out,title="GEO 智能诊断报告",leftMargin=44,rightMargin=44,topMargin=48,bottomMargin=48)
    parts=[]
    def line(value,size=10):
        style=ParagraphStyle("body",fontName="GEO",fontSize=size,leading=size*1.6,spaceAfter=7,
            textColor="#2459db" if size>11 else "#1b2a44",wordWrap="CJK")
        parts.append(Paragraph(escape(str(value)),style))
    line("GEO Scope    /    智能诊断报告",20)
    line(data["project"]+" · "+("深度" if data["mode"]=="deep" else "基础")+"诊断",15)
    line(f"监测批次 {data['runs']}    {data['created']} UTC    有效回答 {len(data['samples'])}")
    for w in data["warnings"]:
        line(w)
    line("只统计联网已执行的回答，未知值不计入相应分母。不同口径分组列示。")
    for g in data["groups"]:
        line(f"样本组 {g['signature'][:8]}   {g['count']} 条",14)
        for b in g["brands"]:
            m=b["metrics"]
            line(b["name"]+"    综合分 "+str(m["score"] if m["score"] is not None else "—"))
            line("     ".join(label+" "+(str(m[k]["value"])+"%" if m[k]["d"] else "—")+
                f" ({m[k]['n']}/{m[k]['d']})" for k,label in [("mention","提及"),("citation","官网引用"),("first","首位")]))
    for k,label in [("exposure","曝光研判"),("competition","竞品研判"),("gaps","内容机会")]:
        line(label+" · AI 推断，需核实",14)
        for v in data[k]:
            line(v)
    if data.get("knowledge"):
        line("诊断时的知识对照 · 不计入历史引用",14)
        for item in data["knowledge"]:
            line(f"{item['text']}  ·  {item['source']} V{item['version_id']}  ·  证据 #{item['evidence_id']}")
            line(f"有效期 {item['period'] or '未标明'}    发布于 {item['published_at']} UTC    相关样本 {item['related_samples']}")
    line("来源与官网范围",14)
    for v in data["domains"]:
        line(f"{v['domain']}    引用回答 {len(v['cited'])}    仅检索 {len(v['retrieved'])}")
    for page in data["website"]["pages"]:
        line(f"p{page['id']}   {page['status']}    {page['url']}")
    line("优化建议 · 待人工复核 "+str(len(data["manual"]))+" 条",14)
    for v in data["issues"]:
        line(v["priority"]+"   "+v["title"],12)
        for k in ["hypothesis","action","verify"]:
            line(v[k])
        for ev in v["evidence"]:
            line(ev["ref"]+"   "+ev["quote"])
    line("样本索引",14)
    for v in data["samples"]:
        line(f"s{v['id']}  {v['model']}  {v['question']}")
    doc.build(parts)
    return out.getvalue()
