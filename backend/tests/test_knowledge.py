import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db,catalog
from backend.app.knowledge import router, vectors


class Knowledge(unittest.TestCase):
    def test_vector_shape(self):
        with patch.object(vectors,"KEY","fake"),patch.object(vectors.requests,"post") as send:
            send.return_value.json.return_value={"data":[{"index":0,"embedding":[1]}]}
            with self.assertRaises(ValueError):
                vectors.embed_query("问")

    @unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","test MySQL only")
    def test_workspace(self):
        assert db.DB!=db.TEST and db.TEST.endswith("_test")
        with TemporaryDirectory() as folder, patch.object(router,"FILES",Path(folder)),patch.object(
            db,"engine",return_value=db.engine(db.TEST)),patch.dict(catalog.MODELS["deepseek-flash"],available=True):
            c=TestClient(app)
            prefix="/api/v1/knowledge/spaces"
            key={"Idempotency-Key":uuid4().hex}
            data={"name":uuid4().hex,"brand":"青屿"}
            r=c.post(prefix,json=data,headers=key)
            self.assertEqual(r.status_code,201,r.text)
            sid=r.json()["id"]
            self.assertEqual(c.post(prefix,json=data,headers=key).json()["id"],sid)
            self.assertEqual(c.post(prefix,json=dict(data,brand="其他"),headers=key).status_code,409)
            url=f"{prefix}/{sid}"
            for name in ["青屿","青屿","其他"]:
                p=c.post("/api/v1/monitoring/projects",json=dict(name=uuid4().hex,brand=name,domain="example.org",models=["deepseek-flash"])).json()["id"]
                link=url+"/projects/"+str(p)
                self.assertEqual(c.put(link).status_code,200 if name=="青屿" else 422)
            links=next(v for v in c.get(prefix).json() if v["id"]==sid)["projects"]
            self.assertEqual(len(links),2)
            def send(blob,key=None):
                return c.post(url+"/documents",headers=key or {"Idempotency-Key":uuid4().hex},
                    data={"kind":"file"},files={"file":("demo.txt",blob)})
            first=send(b"one",key)
            self.assertEqual(first.status_code,200,first.text)
            self.assertTrue(send(b"one").json()["duplicate"])
            self.assertEqual(send(b"two",key).status_code,409)
            self.assertEqual(send(b"two").json()["version"],2)
            self.assertEqual(c.get("/api/v1/knowledge/documents/%d/original"%first.json()["id"]).content,b"one")
            self.assertFalse(first.json()["allow_embedding"])
            self.assertFalse(first.json()["allow_llm"])
            self.assertEqual(c.delete(url+"/projects/"+str(links[0])).status_code,200)
            self.assertEqual(len(c.get(url+"/documents").json()),2)
            self.assertEqual(len(list((Path(folder)/str(sid)).iterdir())),2)
            for kind,content in [("url","https://example.org/info"),("website","https://example.org"),("text","产品信息")]:
                response=c.post(url+"/documents",headers={"Idempotency-Key":uuid4().hex},data=dict(kind=kind,content=content,title=kind))
                self.assertEqual(response.status_code,200,response.text)
                self.assertEqual(response.json()["status"],"stored" if kind=="text" else "registered")
