import hashlib
import os
import re
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Depends, Form, UploadFile, HTTPException
from fastapi.responses import FileResponse
from pydantic import Field

from ..monitoring.catalog import brands, project, norm, digest, require
from ..monitoring.db import ROOT, encode
from ..monitoring.router import S, Payload, idempotency
from ..providers import hostname
from .vectors import health

router = APIRouter(prefix="/api/v1/knowledge",tags=["品牌知识库"])
FILES = Path(os.getenv("KB_FILE_ROOT") or ROOT.parent/"storage"/"knowledge").resolve()
LIMIT = 25*1024*1024


class Space(Payload):
    name: str = Field(min_length=1,max_length=150)
    brand: str = Field(min_length=1,max_length=100)


def space(s,k,lock=False):
    row=s.one("SELECT * FROM kb_space WHERE id=:k AND owner_id=1"+(" FOR UPDATE" if lock else ""),k=k)
    require(row,"知识库不存在",404)
    return row


@router.get("/health")
def availability():
    return health()


@router.get("/spaces")
def spaces(s=S):
    rows=s.rows("""SELECT id,name,brand,created_at FROM kb_space WHERE owner_id=1 ORDER BY id DESC""")
    for row in rows:
        row["projects"]=[v["project_id"] for v in s.rows("SELECT project_id FROM kb_space_project WHERE space_id=:k",k=row["id"])]
    return rows


@router.post("/spaces",status_code=201)
def create(d:Space,key=Depends(idempotency),s=S):
    old=s.one("SELECT id,name,brand FROM kb_space WHERE owner_id=1 AND request_key=:key",key=key)
    if old:
        require(old["name"]==d.name and old["brand"]==d.brand,"请求编号已使用",409)
        return old
    pk=s.execute("INSERT INTO kb_space(name,brand,request_key) VALUES(:name,:brand,:key)",key=key,**d.model_dump()).lastrowid
    return dict(id=pk,**d.model_dump())


@router.put("/spaces/{k}/projects/{p}")
def bind(k:int,p:int,s=S):
    lib=space(s,k,True)
    project(s,p,True)
    primary=next(b for b in brands(s,p) if b["role"]=="primary")
    require(norm(lib["brand"]) in {norm(v) for v in [primary["name"],*primary["aliases"]]},"主品牌或别名不匹配")
    old=s.one("SELECT space_id FROM kb_space_project WHERE project_id=:p FOR UPDATE",p=p)
    require(not old or old["space_id"]==k,"请先从原知识库解绑",409)
    if not old:
        s.execute("INSERT INTO kb_space_project(space_id,project_id) VALUES(:k,:p)",k=k,p=p)
    return {"ok":True}


@router.delete("/spaces/{k}/projects/{p}")
def unbind(k:int,p:int,s=S):
    space(s,k,True)
    project(s,p)
    s.execute("DELETE FROM kb_space_project WHERE space_id=:k AND project_id=:p",k=k,p=p)
    return {"ok":True}


def validate_file(name,data):
    ext=Path(name).suffix.lower()
    require(data,"文件为空")
    if ext in (".txt",".md"):
        require(b"\0" not in data,"请选择文本文件")
        try:
            require(data.decode("utf-8-sig").strip(),"文本内容为空")
        except UnicodeError:
            raise HTTPException(422,"请使用 UTF-8 文本")
    elif ext==".pdf":
        require(data.startswith(b"%PDF-"),"PDF 格式无效")
    elif ext in (".doc",".xls"):
        require(data.startswith(bytes.fromhex("D0CF11E0A1B11AE1")),"Office 格式无效")
    elif ext in (".docx",".xlsx"):
        try:
            with zipfile.ZipFile(BytesIO(data)) as z:
                require(sum(x.file_size for x in z.infolist())<=100*1024*1024,"文档解压后超过 100 MB",413)
                expected="word/document.xml" if ext==".docx" else "xl/workbook.xml"
                require(expected in z.namelist() and not any("vbaproject" in n.lower() for n in z.namelist()),"文件结构不匹配或含宏")
        except zipfile.BadZipFile:
            raise HTTPException(422,"Office 文档损坏")
    else:
        raise HTTPException(415,"仅支持 PDF、Word、Excel、TXT 和 Markdown")


def persist(k,data,sha):
    folder=FILES/str(k)
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/sha
    if path.exists():
        require(hashlib.sha256(path.read_bytes()).hexdigest()==sha,"已有原件校验失败",409)
    else:
        tmp=folder/uuid4().hex
        try:
            tmp.write_bytes(data)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    return path.relative_to(FILES).as_posix()


@router.post("/spaces/{k}/documents")
def submit(k:int,kind:Literal["file","text","url","website"]=Form(),title:str=Form("",max_length=255),
           content:str=Form("",max_length=500000),file:UploadFile|None=None,
           visibility:Literal["internal","public"]=Form("internal"),allow_llm:bool=Form(False),
           allow_embedding:bool=Form(False),key=Depends(idempotency),s=S):
    space(s,k,True)
    data=b""
    locator=name=None
    title=title.strip()
    if kind=="file":
        require(file and file.filename and not content,"请选择文件")
        name=re.split(r"[\\/]",file.filename)[-1]
        require(0<len(name)<=255 and not any(ord(c)<32 for c in name),"文件名无效")
        title=title or name
        data=file.file.read(LIMIT+1)
        require(len(data)<=LIMIT,"单个文件最大 25 MB",413)
        validate_file(name,data)
    else:
        require(not file and content.strip(),"请填写内容")
        if kind=="text":
            require(title,"请填写资料标题")
            data=content.encode()
            name="source.txt"
        else:
            locator=content.strip()
            require(len(locator)<=2048 and locator.startswith(("https://","http://")) and hostname(locator)
                    and not any(c.isspace() for c in locator),"请输入完整公开网址")
            title=title or urlsplit(locator).hostname
    sha=hashlib.sha256(data).hexdigest() if data else None
    ident=digest(encode([kind,locator or norm(title)]))
    fp=digest(encode([ident,title,name,sha,visibility,allow_llm,allow_embedding]))
    existing=s.one("SELECT * FROM kb_submission WHERE space_id=:k AND request_key=:key",k=k,key=key)
    if existing:
        require(existing["fingerprint"]==fp,"相同请求编号的提交内容不同",409)
        return detail(existing["document_id"],s)
    source=s.one("SELECT id FROM kb_source WHERE space_id=:k AND identity_hash=:h",k=k,h=ident)
    sid=source["id"] if source else s.execute("""INSERT INTO kb_source(space_id,kind,title,locator,identity_hash)
        VALUES(:k,:kind,:title,:url,:h)""",k=k,kind=kind,title=title,url=locator,h=ident).lastrowid
    last=s.one("SELECT * FROM kb_document WHERE source_id=:x ORDER BY version DESC LIMIT 1",x=sid)
    fields=dict(sha256=sha,visibility=visibility,allow_llm=allow_llm,allow_embedding=allow_embedding,original_name=name)
    duplicate=bool(last and all(last[x]==v for x,v in fields.items()))
    if duplicate:
        pk=last["id"]
    else:
        path=persist(k,data,sha) if sha else None
        pk=s.execute("""INSERT INTO kb_document(source_id,version,original_name,storage_key,sha256,byte_count,
            visibility,allow_llm,allow_embedding,status) VALUES(:sid,:version,:original_name,:path,:sha256,:size,
            :visibility,:allow_llm,:allow_embedding,:status)""",sid=sid,version=last["version"]+1 if last else 1,
            path=path,size=len(data),status="stored" if path else "registered",**fields).lastrowid
    s.execute("""INSERT INTO kb_submission(space_id,request_key,fingerprint,document_id)
        VALUES(:k,:key,:fp,:d)""",k=k,key=key,fp=fp,d=pk)
    return dict(**detail(pk,s),duplicate=duplicate)


SELECT="""SELECT d.*,src.space_id,src.kind,src.title,src.locator FROM kb_document d
          JOIN kb_source src ON d.source_id=src.id JOIN kb_space sp ON src.space_id=sp.id WHERE sp.owner_id=1"""


@router.get("/spaces/{k}/documents")
def documents(k:int,s=S):
    space(s,k)
    rows=s.rows(SELECT+" AND src.space_id=:k ORDER BY d.id DESC",k=k)
    for row in rows:
        row.pop("storage_key")
    return rows


@router.get("/documents/{d}")
def detail(d:int,s=S):
    row=s.one(SELECT+" AND d.id=:d",d=d)
    require(row,"资料不存在",404)
    row.pop("storage_key")
    return row


@router.get("/documents/{d}/original")
def original(d:int,s=S):
    row=s.one(SELECT+" AND d.id=:d",d=d)
    require(row and row["storage_key"],"无可下载原件",404)
    path=(FILES/row["storage_key"]).resolve()
    require(path.parent==FILES/str(row["space_id"]) and path.name==row["sha256"] and path.is_file(),"原件不存在",404)
    return FileResponse(path,filename=row["original_name"],media_type="application/octet-stream",
                        headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
