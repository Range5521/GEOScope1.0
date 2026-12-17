import hashlib
import os
from fastapi import HTTPException
from ..agents.agent_1001 import fold
from ..providers import CATALOG, hostname

LIMIT=200
AGENT_KEY=os.getenv("AGENT_1001_DEEPSEEK_API_KEY","")
KEYS={p:os.getenv(p.upper()+"_API_KEY","") for p in CATALOG}
if os.getenv("ALLOW_LOCAL_DEEPSEEK")=="true" and not KEYS["deepseek"]:
    KEYS["deepseek"]=AGENT_KEY
MODELS={m:dict(provider=p,region=r,model_id=m,label=l,available=bool(KEYS[p]))
        for p,(_,r,models) in CATALOG.items() for m,l in models.items()}


def require(condition,detail="参数无效",code=422):
    if not condition:
        raise HTTPException(code,detail)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def norm(value):
    return " ".join(fold(value).split())


def project(s,p,write=False):
    row=s.one("SELECT * FROM monitor_project WHERE id=:p AND owner_id=1"+(" FOR UPDATE" if write else ""),p=p)
    require(row,"项目不存在",404)
    if write:
        require(not row["archived_at"],"项目已归档",409)
    return row


def brands(s,p):
    rows=s.rows("SELECT * FROM monitor_brand WHERE project_id=:p ORDER BY id",p=p)
    names=s.rows("SELECT * FROM monitor_brand_name WHERE project_id=:p ORDER BY id",p=p)
    for b in rows:
        b["aliases"]=[n["display_name"] for n in names if n["brand_id"]==b["id"] and n["display_name"]!=b["name"]]
    return rows


def save_names(s,p,b,names):
    for name in names:
        key=norm(name)
        require(key and len(key)<=255 and len(name)<=150,"品牌或别名长度无效")
        old=s.one("SELECT brand_id FROM monitor_brand_name WHERE project_id=:p AND normalized_name=:k",p=p,k=key)
        if old:
            require(old["brand_id"]==b,"名称已被其他品牌使用",409)
        else:
            s.add("brand_name",project_id=p,brand_id=b,normalized_name=key,display_name=name)


def edit_brand(s,p,b,name,aliases,domain):
    host=hostname(domain) if domain else None
    require(not domain or host,"请输入正确的官网域名")
    s.execute("UPDATE monitor_brand SET name=:n,domain=:h WHERE id=:b",n=name,h=host,b=b)
    s.execute("DELETE FROM monitor_brand_name WHERE brand_id=:b",b=b)
    save_names(s,p,b,[name,*aliases])


def models(s,p):
    return s.rows("SELECT * FROM monitor_model WHERE project_id=:p AND enabled=1 ORDER BY id",p=p)


def questions(s,p):
    return s.rows("SELECT id,body,enabled FROM monitor_question WHERE project_id=:p ORDER BY id",p=p)


def bump(s,p):
    s.execute("UPDATE monitor_project SET revision=revision+1 WHERE id=:p",p=p)


def save_project(s,data,p=None):
    if p:
        old=project(s,p,True)
        require(old["revision"]==data.revision and not old["active_run_id"],"项目已更新或任务正在执行",409)
        s.execute("UPDATE monitor_project SET name=:n,category=:c,revision=revision+1 WHERE id=:p",n=data.name,c=data.category,p=p)
        b=s.one("SELECT id FROM monitor_brand WHERE project_id=:p AND role='primary'",p=p)["id"]
    else:
        p=s.add("project",name=data.name,category=data.category)
        b=s.add("brand",project_id=p,role="primary",origin="manual")
    edit_brand(s,p,b,data.brand,data.aliases,data.domain)
    s.execute("UPDATE monitor_model SET enabled=0 WHERE project_id=:p",p=p)
    for m in data.models:
        require(m in MODELS and MODELS[m]["available"],"请先配置该模型密钥")
        s.execute("""INSERT INTO monitor_model(project_id,provider,region,model_id)
                     VALUES(:p,:provider,:region,:model_id) ON DUPLICATE KEY UPDATE enabled=1""",p=p,**MODELS[m])
    return {"id":p}

