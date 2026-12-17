import os
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from docx import Document
from openpyxl import Workbook
from reportlab.pdfgen.canvas import Canvas
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db
from backend.app.knowledge import pipeline,router
from backend.app.knowledge.clean import clean,ParseError


class Ingest(unittest.TestCase):
    def test_clean(self):
        text="# 参数\n每年 300 元，不支持退款。\n每年 500 元，支持退款。\n"+"品牌产品参数，版本不支持删除记录。"*350
        rows,stats=clean(text.encode(),"test.md")
        self.assertIn("300 元，不支持",rows[0]["body"])
        self.assertIn("500 元，支持",rows[0]["body"])
        self.assertEqual(rows[0]["section"],"参数")
        self.assertGreater(stats["tokens"],1200)
        self.assertTrue(all(v["tokens"]<=1200 for v in rows))

    def test_formats(self):
        buf=BytesIO()
        book=Workbook()
        book.active.title="价格"
        book.active.append(["型号","价格（元）","折扣"])
        book.active.append(["A",300,"=B2*0.8"])
        book.save(buf)
        block=clean(buf.getvalue(),"test.xlsx")[0][0]
        self.assertIn("价格（元）：300",block["body"])
        self.assertIn("[公式]",block["body"])
        self.assertIn("A2:C2",block["locations"][0]["label"])
        buf=BytesIO()
        word=Document()
        word.add_heading("产品功能",1)
        word.add_paragraph("支持权限管理")
        word.save(buf)
        self.assertIn("支持权限管理",clean(buf.getvalue(),"test.docx")[0][0]["body"])
        buf=BytesIO()
        canvas=Canvas(buf)
        for i in range(3):
            for n,line in enumerate(["Header",f"price {i}","More details","Terms","Footer"]):
                canvas.drawString(20,750-20*n,line)
            canvas.showPage()
        canvas.save()
        chunks,_=clean(buf.getvalue(),"test.pdf")
        self.assertEqual(len(chunks),3)
        self.assertNotIn("Header",chunks[0]["body"])
        self.assertEqual(chunks[1]["section"],"第 2 页")
        buf=BytesIO()
        canvas=Canvas(buf)
        canvas.showPage()
        canvas.save()
        with self.assertRaisesRegex(ParseError,"OCR"):
            clean(buf.getvalue(),"scan.pdf")

    def test_web(self):
        html="<html><body><nav>菜单</nav><main><h1>青屿</h1><p>知识管理</p></main></body></html>"
        row=clean(html.encode(),"",True)[0][0]
        self.assertIn("知识管理",row["body"])
        self.assertNotIn("菜单",row["body"])

    @unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","test MySQL only")
    def test_pipeline(self):
        assert db.DB!=db.TEST and db.TEST.endswith("_test")
        with TemporaryDirectory() as tmp, patch.object(db,"engine",return_value=db.engine(db.TEST)),patch.object(router,"FILES",Path(tmp)):
            c=TestClient(app)
            def api(path,body=None,form=None,key=None):
                r=c.request("POST" if body is not None or form else "GET","/api/v1/knowledge"+path,
                            json=body,data=form,headers={"Idempotency-Key":key or uuid4().hex})
                self.assertTrue(r.is_success,r.text[:120])
                return r.json()
            base="/spaces/"+str(api("/spaces",dict(name=uuid4().hex,brand="青屿"))["id"])
            a=api(base+"/documents",form=dict(kind="text",title="测试",content="产品说明，第一行\n不支持多人操作。"))
            b=api(base+"/documents",form=dict(kind="website",content="https://example.org/"))
            data=dict(document_ids=[a["id"],b["id"]],page_limit=2)
            data["preview_hash"]=api(base+"/runs/preview",data)["preview_hash"]
            run=api(base+"/runs",data,key="submit")
            self.assertEqual(run,api(base+"/runs",data,key="submit"))
            url="/runs/"+str(run["id"])
            with patch("backend.app.diagnosis.web.fetch",side_effect=TimeoutError):
                pipeline.tick()
            self.assertEqual(api(url)["status"],"partial")
            first=api(url+"/chunks")["rows"][0]
            self.assertIn("不支持",first["body"])
            api(url+"/retry",{})
            def fetch(link,domain):
                if link.endswith("robots.txt"):
                    return 404,{},b""
                return 200,{"Content-Type":"text/html"},b'<main>product <a href="/more">more</a></main>'
            with patch("backend.app.diagnosis.web.fetch",fetch),patch("backend.app.diagnosis.web.time.sleep"):
                pipeline.tick()
            self.assertEqual(api(url)["status"],"succeeded")
            rows=api(url+"/chunks")["rows"]
            self.assertEqual(len(rows),3)
            self.assertEqual(first["id"],rows[0]["id"])
            second=api(base+"/runs",data)
            api("/runs/"+str(second["id"])+"/cancel",{})
            self.assertEqual(api("/runs/"+str(second["id"]))["status"],"cancelled")
