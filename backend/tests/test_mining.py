import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.monitoring import db
from backend.app.knowledge import mining,extract as ex,router,pipeline


def sample(number):
    name="青屿协作企业版"
    quote=f"{name}的产品编号为QY2026，成员上限为{number}人。"
    return dict(entities=[dict(id="p",name=name,type="ProductVersion",identifier="QY2026",quote=quote)],
                facts=[dict(subject="p",predicate="成员上限",value=str(number),unit="人",quote=quote)],relations=[])


class Mining(unittest.TestCase):
    def test_evidence(self):
        batch=ex.Batch.model_validate(sample(300))
        accepted,rejected=ex.grounded(batch,"无关原文")
        self.assertEqual((len(accepted),len(rejected)),(0,2))
        batch.facts[0].value="900"
        self.assertEqual(len(ex.grounded(batch,batch.entities[0].quote)[1]),1)

    def test_ambiguous(self):
        first=dict(name="青屿",aliases=[],identifier="",attributes=[])
        self.assertEqual(ex.compare(first,first,1)[0],"review")
        self.assertEqual(ex.compare(dict(first,identifier="A001"),dict(first,identifier="B001"),1)[0],"conflict")

    def test_conflict(self):
        rows=[]
        for n in [300,500,500]:
            batch=ex.Batch.model_validate(sample(n))
            block=len(rows)
            for kind,item in ex.grounded(batch,batch.entities[0].quote)[0]:
                rows.append(dict(id=len(rows)+1,kind=kind,payload=item,chunk_id=block))
        result=ex.resolve(rows,{},lambda _: {})
        self.assertEqual(result[3]["target"],1)
        self.assertEqual(result[2]["status"],"conflict")
        self.assertEqual(result[4]["status"],"conflict")

    def test_type_and_id_variation(self):
        rows=[]
        for n in (300,500):
            raw=sample(n)
            if n==300:
                raw["entities"][0]["type"]="Product"
            else:
                raw["entities"][0]["identifier"]=""
                raw["facts"].append(dict(subject="p",predicate="产品编号",value="QY2026",
                                         quote="青屿协作企业版的产品编号为QY2026"))
            for kind,item in ex.grounded(ex.Batch.model_validate(raw),raw["entities"][0]["quote"])[0]:
                rows.append(dict(id=len(rows)+1,kind=kind,payload=item,chunk_id=n))
        decisions=ex.resolve(rows,{},lambda _: {})
        self.assertEqual(decisions[3]["target"],1)
        self.assertEqual(decisions[1]["fusion"]["members"],[1,3])
        self.assertEqual(decisions[4]["status"],"conflict")

    @unittest.skipUnless(os.getenv("GEO_TEST_MYSQL")=="1","test DB")
    def test_graph(self):
        assert db.DB!=db.TEST and db.TEST.endswith("_test")
        with TemporaryDirectory() as tmp,patch.object(db,"engine",return_value=db.engine(db.TEST)),patch.object(router,"FILES",Path(tmp)):
            c=TestClient(app)
            def api(path,body=None,form=None,code=200,key=None):
                res=c.request("POST" if body or form else "GET","/api/v1/knowledge"+path,json=body,data=form,
                              headers={"Idempotency-Key":key or uuid4().hex})
                self.assertEqual(res.status_code,code,res.text[:150])
                return res.json()
            k=api("/spaces",dict(name=uuid4().hex,brand="青屿"),code=201)["id"]
            base=f"/spaces/{k}"
            ids=[]
            for n in [300,500,600,700]:
                ids.append(api(base+"/documents",form=dict(kind="text",title=str(n),content=sample(n)["entities"][0]["quote"],
                        allow_llm=n!=600,allow_embedding=n!=700))["id"])
            data=dict(document_ids=ids)
            data["preview_hash"]=api(base+"/runs/preview",data)["preview_hash"]
            r=api(base+"/runs",data,code=202)["id"]
            pipeline.tick()
            url=f"/runs/{r}"
            chunks=api(url+"/chunks")["rows"]
            path=url+"/extractions"
            api(path,dict(chunk_ids=[chunks[2]["id"]],confirm=True),code=403)
            api(path,dict(chunk_ids=[chunks[3]["id"]],confirm=True,semantic=True),code=403)
            live=os.getenv("GEO_LIVE_1006")=="1"
            selection=dict(chunk_ids=[v["id"] for v in chunks[:2]],confirm=True,semantic=live)
            with patch.object(mining,"AGENT_KEY","test"):
                j=api(path,selection,key="confirm",code=202)["id"]
                self.assertEqual(api(path,selection,key="confirm",code=202)["id"],j)
            if live:
                mining.tick()
            else:
                with patch.object(ex,"ask",side_effect=[(ex.Batch.model_validate(sample(300)),5),TimeoutError()]):
                    mining.tick()
                self.assertEqual(api(f"/extractions/{j}")["status"],"failed")
                api(f"/extractions/{j}/retry",selection,code=202)
                with patch.object(ex,"ask",return_value=(ex.Batch.model_validate(sample(500)),5)) as mock:
                    mining.tick()
                    self.assertEqual(mock.call_count,1)
            out=api(f"/extractions/{j}")
            print(out["status"],out["stage"],out["usage_data"],out["error"])
            self.assertEqual(out["status"],"succeeded")
            self.assertTrue(out["items"])
            for v in out["items"]:
                p=v["payload"]
                self.assertEqual(out["sources"][str(v["chunk_id"])]["body"][p["start"]:p["end"]],p["quote"])
                self.assertTrue(v["resolution"])
            self.assertGreaterEqual(out["usage_data"]["counts"].get("conflict",0),2)
