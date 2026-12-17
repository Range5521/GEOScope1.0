"""Optional Zhihu identity verification only. Never persist bearer tokens."""
import os
import secrets
from urllib.parse import urlencode,urlsplit

import httpx
from fastapi import HTTPException,Request,Response
from pydantic import Field,PositiveInt

from .pools import router,Strict,Register,register,pool,check
from .router import OWNER,project
from ..monitoring.catalog import digest
from ..monitoring.db import transaction

APP_ID=os.getenv("ZHIHU_APP_ID","")
APP_KEY=os.getenv("ZHIHU_APP_KEY","")
PROFILE=os.getenv("ZHIHU_PROFILE_URL","")
REDIRECT=os.getenv("ZHIHU_REDIRECT_URI","http://127.0.0.1:5173/accounts")
COOKIE="geo_zhihu_state"


def configured():
    return bool(APP_ID and APP_KEY and urlsplit(PROFILE).scheme=="https" and
                urlsplit(PROFILE).netloc=="openapi.zhihu.com" and urlsplit(PROFILE).path.strip("/") and
                REDIRECT in {f"http://{host}:{port}/accounts" for host in ("127.0.0.1","localhost")
                             for port in (5173,8000)})


class Callback(Strict):
    state:str=Field(pattern=r"^[A-Za-z0-9_-]{32,100}$")
    authorization_code:str=Field(min_length=1,max_length=2048)


@router.post("/zhihu/start")
def begin(project_id:PositiveInt,response:Response,request:Request):
    check(configured(),"知乎应用凭据或用户信息接口未配置",422)
    check(request.headers.get("origin")==REDIRECT.removesuffix("/accounts"),"请从已配置的回调站点打开账号池",422)
    nonce=secrets.token_urlsafe(32)
    with transaction() as s:
        p=project(s,project_id)
        s.execute("DELETE FROM publish_oauth WHERE expires_at<=UTC_TIMESTAMP(6)")
        s.execute("""INSERT INTO publish_oauth(nonce,owner_id,project_id,brand_id,expires_at)
            VALUES (:n,:o,:p,:b,UTC_TIMESTAMP(6)+INTERVAL 10 MINUTE)""",
            n=digest(nonce),o=OWNER,p=project_id,b=p["brand_id"])
    response.set_cookie(COOKIE,nonce,max_age=600,httponly=True,samesite="lax",path="/api/content/zhihu")
    return dict(url="https://openapi.zhihu.com/authorize?"+urlencode(dict(app_id=APP_ID,
                redirect_uri=REDIRECT,response_type="code",state=nonce)))


@router.post("/zhihu/finish")
async def finish(data:Callback,request:Request,response:Response):
    check(configured() and secrets.compare_digest(request.cookies.get(COOKIE,""),data.state),
          "授权会话无效，请重新授权",403)
    with transaction() as s:
        row=s.one("""SELECT * FROM publish_oauth WHERE nonce=:n AND owner_id=:o
            AND expires_at>UTC_TIMESTAMP(6) FOR UPDATE""",n=digest(data.state),o=OWNER)
        check(row,"授权请求已使用或已失效",403)
        s.execute("DELETE FROM publish_oauth WHERE nonce=:n",n=row["nonce"])
    response.delete_cookie(COOKIE,path="/api/content/zhihu")
    try:
        async with httpx.AsyncClient(timeout=15,follow_redirects=False) as client:
            r=await client.post("https://openapi.zhihu.com/access_token",data=dict(app_id=APP_ID,
                app_key=APP_KEY,code=data.authorization_code,grant_type="authorization_code",redirect_uri=REDIRECT))
            token=r.raise_for_status().json()
            ttl=int(token["expires_in"])
            if not 0<ttl<=31536000 or not token["access_token"]:
                raise ValueError()
            r=await client.get(PROFILE,headers={"Authorization":"Bearer "+token["access_token"]})
            obj=r.raise_for_status().json()
            info=obj.get("data",obj)
            if not info.get("id"):
                raise ValueError()
            account=Register(external_id=str(info["id"]),name=info.get("name") or "知乎用户")
    except Exception as exc:
        raise HTTPException(502,"知乎身份核验失败，请检查应用权限及用户信息接口配置") from None
    with transaction() as s:
        entry=pool(s,row["project_id"],"zhihu")
        check(entry["brand_id"]==row["brand_id"],"授权期间品牌已变化")
        aid=register(s,entry,account,ttl)
        return dict(project_id=row["project_id"],account_id=aid)
