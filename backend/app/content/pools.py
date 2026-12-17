"""Account assignment for assisted publishing. No network or model calls inside locks."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from .router import OWNER, local_request, project, require
from ..monitoring.db import transaction
from ..agents.agent_1008 import guarded

router=APIRouter(prefix="/api/content",tags=["accounts"],dependencies=[Depends(local_request)])
Platform=Literal["xiaohongshu","zhihu"]
PLATFORMS={
    "xiaohongshu":("小红书","https://creator.xiaohongshu.com/","https://agora.xiaohongshu.com/doc"),
    "zhihu":("知乎","https://zhuanlan.zhihu.com/write","https://developer.zhihu.com/docs?key=zhihu_oauth_integrated")
}


class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)


class Register(Strict):
    external_id:str=Field(min_length=1,max_length=128,pattern=r"^[a-zA-Z0-9_.-]+$")
    name:str=Field(min_length=1,max_length=80)
    quota:int=Field(ge=1,le=1000,default=3)


class Change(Strict):
    revision:int=Field(ge=0)
    action:Literal["platform","bind","detach","toggle","up","down","settings"]
    account_id:PositiveInt|None=None
    name:str|None=Field(default=None,min_length=1,max_length=80)
    quota:int|None=Field(default=None,ge=1,le=1000)
    enabled:bool|None=None


def check(value,message,status=409):
    if not value:
        raise HTTPException(status,message)


def pool(s,pid,platform):
    p=project(s,pid)
    args=dict(o=OWNER,p=pid,b=p["brand_id"],code=platform)
    s.execute("""INSERT INTO publish_account_pool(owner_id,project_id,brand_id,platform)
        VALUES (:o,:p,:b,:code) ON DUPLICATE KEY UPDATE id=id""",**args)
    return s.one("""SELECT * FROM publish_account_pool WHERE owner_id=:o AND project_id=:p
        AND brand_id=:b AND platform=:code FOR UPDATE""",**args)


def inventory(s,row):
    # Lock shared accounts in a consistent order before checking cross-pool quota.
    accounts=s.rows("""SELECT id,external_id,name,quota,enabled,auth_mode,verified_at,expires_at,
        (expires_at IS NOT NULL AND expires_at<=UTC_TIMESTAMP(6)) expired
        FROM publish_account WHERE owner_id=:o AND platform=:code ORDER BY id FOR UPDATE""",
        o=OWNER,code=row["platform"])
    bindings=s.rows("""SELECT account_id,enabled FROM publish_account_binding
        WHERE pool_id=:i ORDER BY position_no,account_id FOR UPDATE""",i=row["id"])
    mapping={a["id"]:a for a in accounts}
    for a in accounts:
        a.update(used=0,busy=False,last_success=None)
    held=None
    records=s.rows("""SELECT r.account_id,r.pool_id,r.status,r.published_at,
        r.published_at>=DATE(UTC_TIMESTAMP()+INTERVAL 8 HOUR)-INTERVAL 8 HOUR today
        FROM publish_reservation r JOIN publish_account a ON a.id=r.account_id
        WHERE a.owner_id=:o AND a.platform=:code AND (r.status IN ('submitted','unknown','blocked','success')
        OR (r.status='reserved' AND r.lease_until>UTC_TIMESTAMP(6))) ORDER BY r.id FOR UPDATE""",
        o=OWNER,code=row["platform"])
    for r in records:
        a=mapping[r["account_id"]]
        if r["status"]=="success":
            a["used"]+=int(r["today"])
            a["last_success"]=max(a["last_success"] or r["published_at"],r["published_at"])
        else:
            a["busy"]=True
            if r["pool_id"]==row["id"]:
                held=r["status"]
    members=[]
    for b in bindings:
        a=mapping.pop(b["account_id"])
        a["bound_enabled"]=bool(b["enabled"])
        a["reason"]=("本池暂停" if not b["enabled"] else "账号停用" if not a["enabled"] else
                     "授权到期" if a["expired"] else "占用中" if a["busy"] else
                     "今日已满" if a["used"]>=a["quota"] else "")
        members.append(a)
    start=next((n+1 for n,a in enumerate(members) if a["id"]==row["last_account_id"]),0)
    order=[a["id"] for a in members[start:]+members[:start] if not a["reason"]]
    if held or not row["enabled"]:
        order=[]
    return dict(revision=row["revision"],enabled=bool(row["enabled"]),members=members,
                available=list(mapping.values()),order=order,held=held,last_id=row["last_account_id"])


def bump(s,row):
    s.execute("UPDATE publish_account_pool SET revision=revision+1 WHERE id=:i",i=row["id"])


def bind(s,row,aid):
    require(s.one("""SELECT id FROM publish_account WHERE id=:i AND owner_id=:o
        AND platform=:code FOR UPDATE""",i=aid,o=OWNER,code=row["platform"]))
    if not s.one("SELECT account_id FROM publish_account_binding WHERE pool_id=:p AND account_id=:a FOR UPDATE",
                 p=row["id"],a=aid):
        pos=s.one("SELECT COALESCE(MAX(position_no),0)+1 n FROM publish_account_binding WHERE pool_id=:i FOR UPDATE",
                  i=row["id"])["n"]
        s.execute("INSERT INTO publish_account_binding(pool_id,account_id,position_no) VALUES (:p,:a,:n)",
                  p=row["id"],a=aid,n=pos)
    bump(s,row)


def register(s,row,data,expires=None):
    check(not guarded(data.name+" "+data.external_id),"只填写昵称和公开账号标识，请勿输入密码、令牌或手机号",422)
    args=dict(o=OWNER,code=row["platform"],ext=data.external_id)
    existing=s.one("""SELECT id FROM publish_account WHERE owner_id=:o AND platform=:code
        AND external_id=:ext FOR UPDATE""",**args)
    if existing:
        check(expires is not None,"该账号已登记，可从已有账号中绑定")
        aid=existing["id"]
    else:
        aid=s.execute("""INSERT INTO publish_account(owner_id,platform,external_id,name,quota)
            VALUES (:o,:code,:ext,:n,:q)""",**args,n=data.name,q=data.quota).lastrowid
    if expires is not None:
        s.execute("""UPDATE publish_account SET auth_mode='oauth',verified_at=UTC_TIMESTAMP(6),
            expires_at=TIMESTAMPADD(SECOND,:ttl,UTC_TIMESTAMP(6)) WHERE id=:i""",ttl=expires,i=aid)
    bind(s,row,aid)
    return aid


@router.get("/platforms")
def platforms():
    from .zhihu import configured
    return [dict(code=k,name=v[0],creator=v[1],docs=v[2],oauth=k=="zhihu" and configured(),
                 capabilities=dict(session=False,drafts=False,media=False,publish=False,receipt=False))
            for k,v in PLATFORMS.items()]


@router.get("/pools/{code}")
def details(project_id:PositiveInt,code:Platform):
    with transaction() as s:
        return inventory(s,pool(s,project_id,code))


@router.post("/pools/{code}/accounts",status_code=201)
def create(project_id:PositiveInt,code:Platform,data:Register):
    with transaction() as s:
        return dict(id=register(s,pool(s,project_id,code),data))


@router.post("/pools/{code}/bindings")
def change(project_id:PositiveInt,code:Platform,data:Change):
    with transaction() as s:
        row=pool(s,project_id,code)
        check(data.revision==row["revision"],"配置已变更，请刷新后重试")
        info=inventory(s,row)
        check(not info["held"],"请先处理本池未决任务")
        pid,aid=row["id"],data.account_id
        if data.action=="platform":
            s.execute("UPDATE publish_account_pool SET enabled=NOT enabled WHERE id=:i",i=pid)
        elif data.action=="bind":
            check(any(a["id"]==aid for a in info["available"]),"账号不可绑定",404)
            bind(s,row,aid)
            return {"ok":True}
        else:
            members=info["members"]
            member=require(next((a for a in members if a["id"]==aid),None))
            check(not member["busy"],"账号有未决任务")
            idx=members.index(member)
            if data.action=="settings":
                check(data.name and data.quota and data.enabled is not None and not guarded(data.name),
                      "请检查昵称和配额",422)
                s.execute("UPDATE publish_account SET name=:n,quota=:q,enabled=:e WHERE id=:i",
                          n=data.name,q=data.quota,e=data.enabled,i=aid)
            elif data.action=="toggle":
                s.execute("""UPDATE publish_account_binding SET enabled=NOT enabled
                    WHERE pool_id=:p AND account_id=:a""",p=pid,a=aid)
            elif data.action=="detach":
                if row["last_account_id"]==aid:
                    prev=members[idx-1]["id"] if len(members)>1 else None
                    s.execute("UPDATE publish_account_pool SET last_account_id=:a WHERE id=:p",p=pid,a=prev)
                s.execute("DELETE FROM publish_account_binding WHERE pool_id=:p AND account_id=:a",p=pid,a=aid)
            else:
                dest=idx+(-1 if data.action=="up" else 1)
                check(0<=dest<len(members),"已经到达边界")
                members[idx],members[dest]=members[dest],members[idx]
                for n,m in enumerate(members,1):
                    s.execute("UPDATE publish_account_binding SET position_no=:n WHERE pool_id=:p AND account_id=:a",
                              p=pid,a=m["id"],n=n)
        bump(s,row)
    return {"ok":True}


# Internal API for the next phase. Browser clients cannot invent success receipts.
def reserve(s,pid,code,task_key,preferred=None):
    row=pool(s,pid,code)
    info=inventory(s,row)
    prev=s.one("""SELECT *,lease_until<=UTC_TIMESTAMP(6) expired FROM publish_reservation
        WHERE pool_id=:i AND task_key=:k FOR UPDATE""",i=row["id"],k=task_key)
    if prev and not (prev["status"]=="reserved" and prev["expired"]):
        check(prev["status"]=="reserved","任务已提交或已结束，不得重新分配")
        return prev["account_id"]
    check(info["order"],"账号池暂停、占用或无可用账号")
    if preferred is not None:
        check(preferred in info["order"],"原账号不可用，请检查登录和配额")
    aid=preferred or info["order"][0]
    s.execute("""INSERT INTO publish_reservation(pool_id,account_id,task_key,status,lease_until)
        VALUES (:i,:a,:k,'reserved',UTC_TIMESTAMP(6)+INTERVAL 10 MINUTE)
        ON DUPLICATE KEY UPDATE account_id=:a,lease_until=UTC_TIMESTAMP(6)+INTERVAL 10 MINUTE""",
        i=row["id"],a=aid,k=task_key)
    return aid


def settle(s,pid,code,task_key,outcome,receipt=None,published_at=None):
    row=pool(s,pid,code)
    r=require(s.one("""SELECT *,lease_until<=UTC_TIMESTAMP(6) expired FROM publish_reservation
        WHERE pool_id=:p AND task_key=:k FOR UPDATE""",p=row["id"],k=task_key))
    if r["status"]=="success":
        check(outcome=="success" and r["receipt"]==receipt,"已结算")
        return
    check(not (r["status"]=="reserved" and r["expired"]),"预留已过期")
    allowed={"reserved":{"submitted","cancelled","blocked"},
             "submitted":{"unknown","blocked","success","cancelled"},
             "unknown":{"cancelled","success"},"blocked":{"cancelled","success"}}
    check(outcome in allowed.get(r["status"],set()),"无效的任务状态")
    if outcome=="submitted":
        check(s.one("""SELECT id FROM publish_account WHERE id=:i AND enabled=1
            AND (expires_at IS NULL OR expires_at>UTC_TIMESTAMP(6)) FOR UPDATE""",i=r["account_id"]),
              "账号已停用或授权已过期，请先取消预留")
    if outcome=="success":
        check(receipt and receipt.strip(),"缺少已核实回执")
        s.execute("UPDATE publish_account_pool SET last_account_id=:a WHERE id=:p",p=row["id"],a=r["account_id"])
        bump(s,row)
    s.execute("""UPDATE publish_reservation SET status=:st,lease_until=NULL,receipt=:r,
        published_at=IF(:st='success',COALESCE(:at,UTC_TIMESTAMP(6)),NULL) WHERE id=:i""",
        st=outcome,r=receipt if outcome=="success" else None,i=r["id"],at=published_at)
