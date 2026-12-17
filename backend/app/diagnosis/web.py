"""Restricted public static HTML fetcher for explicitly selected domains."""
import hashlib
import ipaddress
import json
import re
import socket
import time
from urllib.parse import urlsplit, urljoin, urldefrag
from urllib.robotparser import RobotFileParser

import certifi
import urllib3
from bs4 import BeautifulSoup

from ..providers import hostname
from ..monitoring.db import transaction, encode

LIMIT = 1500000
BOT = "GeoScopeBot"


def allowed(url, domain):
    u = urlsplit(url)
    return (u.scheme in ("https","http") and u.port is None and hostname(url) in
            {domain,domain.removeprefix("www."),"www."+domain.removeprefix("www.")})


def fetch(url, domain):
    if not allowed(url, domain):
        raise ValueError()
    u = urlsplit(url)
    host = hostname(url)
    ip = ipaddress.ip_address(socket.getaddrinfo(host,None,type=socket.SOCK_STREAM)[0][4][0])
    if not ip.is_global or ip.is_multicast or ip.is_reserved or getattr(ip,"ipv4_mapped",None):
        raise ValueError()
    # Connect to the validated IP, keep the original host for TLS and HTTP.
    secure = u.scheme=="https"
    pool = (urllib3.HTTPSConnectionPool(str(ip),server_hostname=host,assert_hostname=host,
            cert_reqs="CERT_REQUIRED",ca_certs=certifi.where()) if secure else urllib3.HTTPConnectionPool(str(ip)))
    with pool:
        res = pool.urlopen("GET",u._replace(scheme="",netloc="",fragment="").geturl() or "/",
            headers={"Host":host,"User-Agent":BOT,"Accept-Encoding":"identity"},
            timeout=urllib3.Timeout(connect=4,read=6),retries=False,redirect=False,preload_content=False)
        try:
            body = res.read(LIMIT+1,decode_content=False)
            if len(body)>LIMIT:
                raise ValueError()
            return res.status,res.headers,body
        finally:
            res.close()


def read_public_page(url, domain, robots, cancelled):
    current = url
    for _ in range(4):
        if not allowed(current,domain) or cancelled():
            raise ValueError()
        origin = urljoin(current,"/robots.txt")
        if origin not in robots:
            code,_,raw = fetch(origin,domain)
            rules = RobotFileParser()
            rules.parse(raw.decode("utf8","replace").splitlines() if code==200 else
                        ([] if code==404 else ["User-agent: *","Disallow: /"]))
            robots[origin] = rules
        rules = robots[origin]
        if not rules.can_fetch(BOT,current):
            raise ValueError()
        delay = rules.crawl_delay(BOT) or 1
        if delay>10:
            raise ValueError()
        time.sleep(delay)
        code,headers,raw = fetch(current,domain)
        if code in (301,302,303,307,308):
            current = urljoin(current,headers["Location"])
            continue
        if code!=200 or "html" not in headers.get("Content-Type","").lower():
            raise ValueError()
        break
    else:
        raise ValueError()
    soup = BeautifulSoup(raw,"html.parser")
    links = []
    for a in soup.select("a[href]")[:500]:
        link = urldefrag(urljoin(current,a["href"]))[0]
        try:
            keep = allowed(link,domain) and len(link)<1000 and not urlsplit(link).query
        except ValueError:
            continue
        if keep:
            links.append(link)
    return current, raw, soup, links


def crawl(r, site, limit, cancelled):
    domain = site["domain"]
    todo, seen, robots = ["https://"+domain+"/"],set(),{}
    primary = site["role"]=="primary"
    def priority(url):
        return not re.search("product|solution|price|pricing|case|faq|help|about|docs|产品|方案|案例",url,re.I)
    while todo and len(seen)<limit and not cancelled():
        url = todo.pop(0)
        if url in seen:
            continue
        seen.add(url)
        body, meta, status = "", {}, "failed"
        try:
            with transaction() as s:
                old = s.one("""SELECT body,meta FROM diagnosis_web_page WHERE brand_id=:b AND url=:u
                    AND status='ok' AND created_at>UTC_TIMESTAMP()-INTERVAL 24 HOUR ORDER BY id DESC LIMIT 1""",b=site["id"],u=url)
            if old:
                body,meta = old["body"],json.loads(old["meta"])
            else:
                current, raw, soup, links = read_public_page(url,domain,robots,cancelled)
                for tag in soup.select("script,style,nav,footer,svg,noscript"):
                    tag.decompose()
                body = " ".join(soup.stripped_strings)[:30000]
                meta = dict(title=soup.title.get_text()[:150] if soup.title else "",final=current,
                            links=sorted(set(links),key=lambda v:(priority(v),v))[:60],at=int(time.time()),
                            sha256=hashlib.sha256(body.encode()).hexdigest())
            todo.extend(meta["links"])
            status = "ok" if len(body)>=80 else "thin"
        except Exception as exc:
            meta = {"reason":type(exc).__name__}
        with transaction() as s:
            s.execute("""INSERT INTO diagnosis_web_page (diagnosis_id,brand_id,url,body,status,meta)
                VALUES (:r,:b,:u,:body,:st,:m)""",r=r,b=site["id"],u=url,body=body,st=status,
                m=encode(dict(**meta,brand=site["name"],primary=primary)))
    return len(seen)
