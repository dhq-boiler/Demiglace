"""Synthetic Compute Engine pages, no Google credentials or network."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock

import gcp_rates as g


def sample():
    approved={}
    rows=[]
    for i,region in enumerate(g.REGIONS):
        approved[region]={}
        for j,(name,unit) in enumerate(g.UNITS.items()):
            code=f"TEST-{i:04}-{j:04}"
            desc=name+" "+region
            approved[region][name]=dict(skuId=code,description=desc)
            money=dict(currencyCode="USD",nanos=[20000000,5000000,46000000,52500000,10000000][j])
            expr=dict(usageUnit=unit,tieredRates=[dict(startUsageAmount=0,unitPrice=money)])
            rows.append(dict(name=f"services/{g.SERVICE}/skus/{code}",skuId=code,description=desc,
                serviceRegions=[region],category=dict(usageType="OnDemand"),
                pricingInfo=[dict(effectiveTime="2020-01-01T00:00:00Z",pricingExpression=expr)]))
    return rows,approved,datetime.now(timezone.utc)-timedelta(seconds=5)


def shared_sample():
    rows,approved,now=sample()
    a,b=g.REGIONS[:2]
    rows[2]["serviceRegions"]=["global"]
    approved[b]["windows"]=approved[a]["windows"]
    return rows,approved,now


class MeterTest(unittest.TestCase):
    def test_export_only_reviewed_web_ids(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        rows,approved,_=shared_sample()
        with TemporaryDirectory() as tmp, patch.object(g.requests,"Session") as network:
            review=Path(tmp)/"review.json"
            selection=Path(tmp)/"approved.json"
            review.write_text(json.dumps(list(g.candidates(rows))))
            selection.write_text(json.dumps(approved))
            args=["rates","--approval",str(selection),"--check-against",str(review),"--web-ids"]
            with patch("sys.argv",args),redirect_stdout(StringIO()) as out:
                g.main()
                self.assertEqual(json.loads(out.getvalue()),{region+"/"+name:entry["skuId"]
                    for region,area in approved.items() for name,entry in area.items()})
                review.write_text("[]")
                with self.assertRaises(ValueError),redirect_stdout(StringIO()) as rejected:
                    g.main()
                self.assertEqual(rejected.getvalue(),"")
            network.assert_not_called()

    def test_offline_review_without_key_or_publication(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        rows,approved,_=sample()
        a,b=g.REGIONS[:2]
        rows[0]["serviceRegions"]=["global"]
        approved[b]["cpu"]=approved[a]["cpu"]
        with TemporaryDirectory() as tmp, patch.dict(os.environ,DG_GCP_CATALOG_KEY=""), patch.object(g.requests,"Session") as network:
            review=Path(tmp)/"review.json"
            selection=Path(tmp)/"approved.json"
            review.write_text(json.dumps(list(g.candidates(rows))))
            raw=json.dumps(approved)
            selection.write_text(raw)
            args=["rates","--approval",str(selection),"--check-against",str(review)]
            with patch("sys.argv",args):
                g.main()
                for field in (a,"cpu","skuId","description"):
                    key=json.dumps(field)+":"
                    selection.write_text(raw.replace(key,key+'null,'+key,1))
                    with self.assertRaisesRegex(ValueError,"Duplicate JSON field"):
                        g.main()
                selection.write_text(raw)
                review.write_text("[]")
                with self.assertRaises(ValueError):
                    g.main()
            with patch("sys.argv",args+["--directory",tmp]), patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    g.main()
            network.assert_not_called()
            self.assertEqual(set(Path(tmp).iterdir()),{review,selection})

    def test_offline_candidate_mismatch(self):
        rows,approved,_=sample()
        wanted=g.approved_uses(approved)
        choices=list(g.candidates(rows))
        for change in (dict(description="other"),dict(unit="GiBy.h"),dict(regions=[g.REGIONS[1]]),
                       dict(regions=g.REGIONS[0]),dict(category=dict(usageType="Spot"))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                g.check_review([dict(choices[0],**change),*choices[1:]],wanted)
        with self.assertRaises(ValueError):
            g.check_review(choices+choices[:1],wanted)
        with self.assertRaisesRegex(g.ReviewError,"asia-northeast1/cpu"):
            g.check_review(choices[1:],wanted)
        with self.assertRaisesRegex(g.ReviewError,"service regions"):
            list(g.candidates([dict(rows[0],serviceRegions=g.REGIONS[0])]))

    def test_global_meter_can_repeat_only_for_the_same_component(self):
        rows,approved,now=sample()
        first,second=g.REGIONS[:2]
        rows[0]["serviceRegions"]=["global"]
        approved[second]["cpu"]=approved[first]["cpu"]
        result=g.collect(rows,approved,now)
        self.assertEqual(result["areas"][0]["rates"]["cpu"],result["areas"][1]["rates"]["cpu"])
        approved[second]["windows"]=approved[first]["cpu"]
        with self.assertRaises(ValueError):
            g.collect(rows,approved,now)

    def test_pagination(self):
        rows,approved,now=sample()
        session=Mock()
        def response(data):
            reply=Mock(status_code=200)
            reply.json.return_value=data
            return reply
        first=response(dict(skus=rows[:6],nextPageToken="next"))
        session.get.side_effect=[first,response(dict(skus=rows[6:]))]
        result=g.collect(g.pages(session,"fake"),approved,now)
        assert result==g.collect(rows,approved,now)
        assert all(c.args==(g.URL,) and not c.kwargs["allow_redirects"] for c in session.get.call_args_list)
        session.get.side_effect=[first,first]
        with self.assertRaises(ValueError):
            list(g.pages(session,"fake"))
        session.get.side_effect=[Mock(status_code=302)]
        with self.assertRaises(ValueError):
            list(g.pages(session,"fake"))

    def test_capture_excludes_unrelated_skus_and_does_not_publish(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        rows,approved,_=shared_sample()
        with TemporaryDirectory() as tmp, patch.dict(os.environ,DG_GCP_CATALOG_KEY="fake-not-for-output"), patch.object(g,"pages",return_value=rows):
            proposal=Path(tmp)/"proposal.json"
            proposal.write_text(json.dumps(approved))
            output=Path(tmp)/"capture.json"
            with patch("sys.argv",["rates","--approval",str(proposal),"--capture",str(output)]):
                before=datetime.now(timezone.utc)
                g.main()
                snapshot=g.read_json(output)
                self.assertLessEqual(before,datetime.fromisoformat(snapshot["start"]))
                self.assertEqual(len(snapshot["rows"]),19)
                self.assertNotIn("fake-not-for-output",output.read_text())
                self.assertFalse((Path(tmp)/"gcp.json").exists())
                with self.assertRaises(FileExistsError):
                    g.main()
                output.unlink()
                rows.pop()
                with self.assertRaises(ValueError):
                    g.main()
                self.assertFalse(output.exists())

    def test_review_and_collection(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        rows,approved,_=sample()
        data=rows+[dict(rows[0],category=dict(usageType="Preemptible"))]
        with TemporaryDirectory() as tmp, patch.dict(os.environ,DG_GCP_CATALOG_KEY="fake-not-for-output"), patch.object(g,"pages",return_value=data):
            review=Path(tmp)/"review.json"
            with patch("sys.argv",["rates","--review",str(review)]):
                g.main()
                self.assertEqual(len(json.loads(review.read_text())),20)
                with self.assertRaises(FileExistsError):
                    g.main()
            self.assertFalse((Path(tmp)/"gcp.json").exists())
            selection=Path(tmp)/"approved.json"
            selection.write_text(json.dumps(approved))
            with patch("sys.argv",["rates","--approval",str(selection),"--directory",tmp]):
                data.pop()
                g.main()
                saved=(Path(tmp)/"gcp.json").read_text()
                self.assertNotIn("fake-not-for-output",saved)
                data[0]["description"]="wrong"
                with self.assertRaises(ValueError):
                    g.main()
                self.assertEqual((Path(tmp)/"gcp.json").read_text(),saved)

    def test_only_reviewed_free_tiers_use_the_paid_rate(self):
        for code,(component,description,group,threshold) in g.PAID_TIERS.items():
            rows,approval,now=sample()
            region=g.REGIONS[0]
            sku=rows[list(g.UNITS).index(component)]
            approval[region][component]=dict(skuId=code,description=description)
            sku.update(name=f"services/{g.SERVICE}/skus/{code}",**approval[region][component])
            sku["category"]["resourceGroup"]=group
            info=sku["pricingInfo"][0]
            info["aggregationInfo"]=dict(aggregationLevel="ACCOUNT",aggregationInterval="MONTHLY",aggregationCount=1)
            tiers=info["pricingExpression"]["tieredRates"]
            tiers[0]["startUsageAmount"]=threshold
            tiers.insert(0,dict(startUsageAmount=0,unitPrice=dict(currencyCode="USD",units="0",nanos=0)))
            choices=list(g.candidates(rows))
            g.check_review(choices,g.approved_uses(approval))
            price=g.collect(rows,approval,now)["areas"][0]["rates"][component]["usd"]
            self.assertEqual(price,"0.01" if component=="ip" else "0.0525")
            for target,key,value in [(tiers[0]["unitPrice"],"nanos",1),(tiers[1],"startUsageAmount",threshold+1),
                                     (info["aggregationInfo"],"aggregationInterval","DAILY"),
                                     (sku["category"],"resourceGroup","other")]:
                previous=target[key]
                target[key]=value
                with self.assertRaises(ValueError):
                    g.collect(rows,approval,now)
                target[key]=previous
            tiers.append(deepcopy(tiers[1]))
            with self.assertRaises(ValueError):
                g.collect(rows,approval,now)

    def test_on_demand_category_does_not_override_spot_description(self):
        rows,approved,_=sample()
        ip=rows[4]
        ip["description"]="External IP Charge on a Spot Preemptible VM"
        self.assertEqual(list(g.candidates([ip])),[])
        approved[g.REGIONS[0]]["ip"]["description"]=ip["description"]
        with self.assertRaises(g.ReviewError):
            g.approved_uses(approved)

    def test_mismatch(self):
        rows,approved,now=sample()
        for key,value in [("description","other"),("category",dict(usageType="Preemptible")),
                          ("serviceRegions",["other"]),("pricingInfo",[])]:
            with self.assertRaises(ValueError):
                g.collect([dict(rows[0],**{key:value})],approved,now)
        for field,value in [("tieredRates",[]),("usageUnit","GiBy.h")]:
            changed=deepcopy(rows)
            changed[0]["pricingInfo"][0]["pricingExpression"][field]=value
            with self.assertRaises(ValueError):
                g.collect(changed,approved,now)
        with self.assertRaises(ValueError):
            g.collect(rows*2,approved,now)
        result=g.collect(rows[1:],approved,now)
        assert "cpu" not in result["areas"][0]["rates"]


def exercise_google(folder,api,project,sample_request,url,owner):
    path=folder/"gcp.json"
    rows,approved,now=shared_sample()
    def publish(data):
        path.write_text(json.dumps(data))
    def state():
        return api(project+"/cloud/rates")["catalogs"][2]["state"]
    estimates=project+"/cloud/reference-quotes"
    shared=g.collect(rows,approved,now)
    raw=json.dumps(shared)
    for field in ("retrieved","region","usd","meterId"):
        key=json.dumps(field)+":"
        path.write_text(raw.replace(key,key+'"conflict",'+key,1))
        assert state()=="invalid",field
        refused=api(estimates,"POST",dict(sample_request,selection="gcp",gcpTransfer=0))
        assert not refused.get("selected") and len(refused["rows"])==12
    print("PASS duplicated Google catalog keys rejected without selecting a different provider",flush=True)
    for code in ("FAKE-0000-0000",shared["areas"][1]["rates"]["cpu"]["meterId"]):
        changed=deepcopy(shared)
        changed["areas"][0]["rates"]["cpu"]["meterId"]=code
        publish(changed)
        assert state()=="invalid"
        refused=api(estimates,"POST",dict(sample_request,selection="gcp",gcpTransfer=0))
        assert not refused.get("selected") and len(refused["rows"])==12
    print("PASS Google unreviewed and wrong-region IDs rejected without substitution",flush=True)
    windows=shared["areas"][0]["rates"]["windows"]
    for component in ("windows","ip","cpu"):
        changed=deepcopy(shared)
        changed["areas"][1]["rates"][component]["meterId"]=windows["meterId"]
        publish(changed)
        assert state()==("available" if component=="windows" else "invalid")
        changed["areas"][1]["rates"][component]["usd"]="0.001"
        publish(changed)
        assert state()=="invalid"
    print("PASS shared Google meter needs matching component and price across regions",flush=True)
    publish(g.collect(rows,approved,now))
    assert state()=="available"
    def quote(**kwargs):
        return api(estimates,"POST",dict(sample_request,**kwargs))
    assert not quote()["selected"].startswith("gcp-")
    saved=quote(gcpTransfer=0)
    assert saved["selected"]=="gcp-asia-northeast1" and len(saved["rows"])==16
    assert saved["simulationOnly"] and saved["incomplete"]
    for row in saved["rows"]:
        if row["id"].startswith("gcp-"):
            # 2 CPUs, 8 GiB, two Windows licenses, disk, IPv4. 30 minutes, two trials.
            assert abs(row["totalYen"]-((.02*2+.005*8+.046*2)/2+.01+.01+.03)*330)<1e-7
    assert not quote(gcpTransfer=2)["selected"].startswith("gcp-")
    api(estimates,"POST",dict(sample_request,gcpTransfer=-1),expect=400)
    print("PASS 12 regions, CPU + RAM + Windows + disk + IP, zero versus missing transfer and winner switch",flush=True)
    subprocess.run(["node","ops/public_rates_ux.cjs"],check=True,
        env=dict(os.environ,NODE_PATH=str(Path("artifacts/ui/node_modules").resolve())),
        input=json.dumps(dict(url=url.removesuffix("/api/projects"),owner=owner,google=True)).encode())
    only=quote(selection="gcp-us-west1",gcpTransfer=0,awsIp=None,awsTransfer=None,azureTransfer=None)
    assert only["selected"]=="gcp-us-west1"
    assert all(row.get("excluded")=="price" and row.get("totalYen")==None
               for row in only["rows"] if not row["id"].startswith("gcp-"))
    api(estimates,"POST",dict(sample_request,selection="aws",awsIp=None),expect=400)
    api(estimates,"POST",dict(sample_request,selection="azure",azureTransfer=None),expect=400)
    api(estimates,"POST",dict(sample_request,selection="azure",awsTransfer=-1),expect=400)
    for provider in ("aws","azure","gcp"):
        chosen=quote(gcpTransfer=0,selection=provider)
        assert chosen["selected"].startswith(provider+"-")
        for offer in chosen["input"]["offers"]:
            if offer["scope"]["provider"]!=provider:
                continue
            wanted=provider+"-"+offer["scope"]["region"]
            selected=quote(gcpTransfer=0,selection=wanted)
            assert selected["selected"]==wanted
            assert all(row["totalYen"]>0 and row.get("excluded")==(None if row["id"] in (wanted,wanted+"-m7i-large") else "manual")
                       for row in selected["rows"])
    for bad in ("azure-us-east1","gcp-","AWS","", "gcp-us-west1 "):
        api(estimates,"POST",dict(sample_request,selection=bad),expect=400)
    for change in (dict(gcpTransfer=3),dict(gcpTransfer=0,usedYen=2999),dict()):
        denied=quote(selection="gcp",**change)
        assert not denied.get("selected")
        assert all(row.get("excluded") for row in denied["rows"])
    print("PASS all 3 provider and 12 regional selections, invalid scope and no budget or transfer fallback",flush=True)
    publish(g.collect(rows[1:],approved,now))
    assert not quote(selection="gcp-asia-northeast1",gcpTransfer=0).get("selected")
    assert state()=="partial" and quote(gcpTransfer=0)["selected"]=="gcp-asia-northeast2"
    publish(g.collect(rows,approved,now-timedelta(minutes=20)))
    assert state()=="expired" and not quote(gcpTransfer=0)["selected"].startswith("gcp-")
    assert not quote(selection="gcp",gcpTransfer=0).get("selected")
    for field,value in [("unit","GiBy.mo"),("usd","-1"),("meterId","wrong")]:
        data=g.collect(rows,approved,now)
        data["areas"][0]["rates"]["cpu"][field]=value
        publish(data)
        assert state()=="invalid"
    assert not quote(selection="gcp",gcpTransfer=0).get("selected")
    assert api(project+"/cloud/quotes/"+saved["id"])==saved
    print("PASS Google partial, expired, invalid, immutable saved component proof",flush=True)


if __name__=="__main__":
    unittest.main()

