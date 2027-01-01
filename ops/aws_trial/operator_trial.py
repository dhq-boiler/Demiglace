"""Probe is the default. The single creation path requires an owner-confirmed monthly budget."""
import argparse
import base64
from configparser import RawConfigParser
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from PIL import Image

from build_stack import encode, REGION
from guest_stages import BEFORE_DISPATCH, DIAGNOSTICS, REQUIRE_DIAGNOSTIC, STAGES, diagnostic_text, valid_diagnostic
from quote import collect, JST

BASE = Path.home()/".demiglace-aws"
REPO = Path(__file__).resolve().parents[2]
FOLDER = REPO/"artifacts/50-aws-ready"
SINGLE = Config(retries={"total_max_attempts":1},connect_timeout=4,read_timeout=10,ignore_configured_endpoint_urls=True)
NOW = lambda:int(time.time())


class Halt(Exception):
    pass


class GuestFailure(Halt):
    """A bound, fixed-format error from the disposable guest, never proof of success."""
    def __init__(self,phase,diagnostic=None):
        self.phase=phase
        self.diagnostic=diagnostic
        detail=""
        if diagnostic is not None:
            detail=" "+DIAGNOSTICS.get(phase,"")+diagnostic_text(phase,diagnostic)
        super().__init__("guest stopped at "+phase+detail)


def require(ok, why):
    if not ok:
        raise Halt(why)


def save(file, data):
    with file.open("x",encoding="utf-8") as f:
        json.dump(data,f,indent=2)
        f.flush()
        os.fsync(f.fileno())


def gate(folder, action):
    if action in ("probe","start"):
        require(not (folder/"HOLD").exists(),"owner paused deployment and launch")
    if action=="start":
        require(not (folder/"BUDGET_PENDING").exists(),"monthly budget pending, prepare only")


def cost_periods(at):
    # An AWS monthly total omits the first nine hours of the Japanese budget month.
    utc=datetime.fromtimestamp(at,timezone.utc)
    local_time=utc.astimezone(JST)
    begin=local_time.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    end=begin.replace(year=begin.year+int(begin.month==12),month=begin.month%12+1)
    return dict(budgetMonth=local_time.strftime("%Y-%m"),awsMonth=utc.strftime("%Y-%m"),
                fromInclusive=begin.astimezone(timezone.utc).isoformat(),
                toExclusive=end.astimezone(timezone.utc).isoformat())


def local():
    plan=json.loads((FOLDER/"plan.json").read_text(encoding="utf-8"))
    for key in ("token","project","run"):
        require(re.fullmatch("[a-f0-9]{32}",plan[key]),"bad id")
    require(re.fullmatch("ap-northeast-1[a-z]",plan["zone"]),"wrong zone")
    raw=encode(plan)
    require(raw == (FOLDER/"tokyo.json").read_bytes(),"template changed")
    kit=FOLDER/"fixture.zip"
    require(kit.stat().st_size==plan["size"] and sha256(kit.read_bytes()).hexdigest()==plan["kit"],"fixture changed")
    return plan, raw


def operator(plan):
    cfg = BASE/"config.example"
    empty = BASE/"empty-credentials"
    parser = RawConfigParser()
    parser.read(cfg,encoding="utf-8-sig")
    profile=parser["profile demiglace-login"]
    match=re.fullmatch("arn:aws:iam::([0-9]{12}):user/demiglace-login",profile["login_session"])
    require(match and not empty.stat().st_size and not set(profile)-{"region","output","login_session"} and
            profile["region"]==REGION and not parser.defaults(),"dedicated profile changed")
    account=match[1]
    for key in list(os.environ):
        if key.upper().startswith(("AWS_","BOTO_")):
            del os.environ[key]
    os.environ.update(AWS_CONFIG_FILE=str(cfg),AWS_SHARED_CREDENTIALS_FILE=str(empty),
        AWS_LOGIN_CACHE_DIRECTORY=str(BASE/"login-cache"),AWS_EC2_METADATA_DISABLED="true",
        AWS_MAX_ATTEMPTS="1",AWS_PAGER="",AWS_IGNORE_CONFIGURED_ENDPOINT_URLS="true")
    exe=Path(os.environ["ProgramFiles"])/"Amazon/AWSCLIV2/aws.exe"

    def sts(*args):
        run=subprocess.run([str(exe),"sts",*args,"--profile","demiglace-login","--region",REGION,
            "--output","json","--no-cli-pager","--cli-connect-timeout","5","--cli-read-timeout","10"],
            capture_output=True,stdin=subprocess.DEVNULL,timeout=25)
        if run.returncode:
            msg=run.stderr.decode(errors="replace")
            cause=next((k for k in ("expired","AccessDenied","InvalidClientTokenId","not authorized",
                        "login","Timeout","Could not connect") if k in msg), "denied")
            raise Halt(args[0]+" "+cause)
        return json.loads(run.stdout)

    actor=sts("get-caller-identity")
    require(actor["Account"]==account and actor["Arn"]==profile["login_session"],"unexpected profile identity")
    suffix=plan["token"][:12]
    name="DG50-"+suffix+"-Operator"
    session="dg50-"+suffix
    auth=sts("assume-role","--role-arn","arn:aws:iam::"+account+":role/"+name,
             "--role-session-name",session,"--duration-seconds","3600")["Credentials"]
    connection=boto3.Session(aws_access_key_id=auth["AccessKeyId"],aws_secret_access_key=auth["SecretAccessKey"],
                              aws_session_token=auth["SessionToken"],region_name=REGION)
    ident=connection.client("sts",config=SINGLE).get_caller_identity()
    require(ident["Account"]==account and ident["Arn"]=="arn:aws:sts::"+account+":assumed-role/"+name+"/"+session,
            "unexpected assumed role")
    return connection,account


def safe_cause(text):
    # AWS may include private account or resource identifiers and signed headers in exceptions.
    keys = ("AccessDenied","UnauthorizedOperation","InvalidParameterValue","ValidationException",
            "NoSuchKey","ExpiredToken","ConditionalCheckFailedException","Lambda.Unknown","ResourceNotFound",
            "ValueError","identity","preflight","StartExecution","Task timed out","DryRunOperation",
            "States.Timeout","States.Runtime","AccessDeniedException","InvalidAMIID","AuthorizationError")
    actions = re.findall(r"\b(?:ec2|dynamodb|iam|s3|lambda|sts|states):[A-Za-z]+\b",text)
    lines = re.findall(r"\bindex\.py.{1,9}line (\d{1,4})\b",text)
    return sorted({k for k in keys if k in text}.union(actions,{"handler line "+v for v in lines}))


def unique_fields(pairs):
    obj=dict(pairs)
    require(len(obj)==len(pairs),"duplicate result field")
    return obj


def signed_return(client,bucket):
    # Only this conditional write is delegated. Never persist its credential-bearing URL.
    url=client.generate_presigned_url("put_object",Params=dict(Bucket=bucket,Key="result.json",IfNoneMatch="*"),
                                      ExpiresIn=1800)
    q=parse_qs(urlsplit(url).query)
    require(url.startswith("https://"+bucket+".s3."+REGION+".amazonaws.com/result.json?") and
            q.get("X-Amz-Algorithm")==["AWS4-HMAC-SHA256"] and q.get("X-Amz-SignedHeaders")==["host;if-none-match"]
            and q.get("X-Amz-Expires")==["1800"] and q.get("X-Amz-Security-Token") and
            q.get("X-Amz-Signature") and len(url.encode("ascii"))<=2000,"invalid return capability")
    return {"return":url}


def check_output(raw,plan,vm,*,recording=None):
    require(0 < len(raw) <= 360000, "output size")
    try:
        result=json.loads(raw,object_pairs_hook=unique_fields)
    except (ValueError,RecursionError):
        raise Halt("unreadable guest result") from None
    require(type(result) is dict,"result envelope")
    require(result.get("attempt")==plan["token"] and result.get("instance")==vm and
            result.get("kit")==plan["kit"],"unbound result")
    phase=result.get("phase")
    require(type(phase) is str,"guest phase")
    legacy="progressRequired" not in plan
    require(legacy or plan["progressRequired"] is True,"unknown guest protocol")
    observe="observationRequired" in plan
    require(not observe or (not legacy and plan["observationRequired"] is True),"unknown guest protocol")
    runtime="runtimeRequired" in plan
    require(not runtime or (observe and plan["runtimeRequired"] is True),"unknown guest protocol")
    filmed="movieRequired" in plan
    require(not filmed or (runtime and plan["movieRequired"] is True),"unknown guest protocol")
    diagnostic=None
    if "diagnostic" in result:
        diagnostic=result.pop("diagnostic")
        require(valid_diagnostic(phase,diagnostic),"invalid task diagnostic")
        require(not observe or "observation" in diagnostic,"missing launch observation")
        require(not runtime or "runtime" in diagnostic,"missing runtime observation")
    else:
        require(legacy or phase in BEFORE_DISPATCH or phase=="cleanup","missing task diagnostic")
        require(phase not in REQUIRE_DIAGNOSTIC,"missing task diagnostic")
    if result.get("ok") is False:
        fields={"attempt","instance","kit","ok","phase"}
        require(phase in STAGES,"unknown guest failure")
        if legacy and diagnostic is None and phase=="cleanup" and set(result)==fields|{"steps","frames","session"}:
            check_output(json.dumps(dict(result,ok=True,phase="done")).encode(),plan,vm)
        else:
            require(set(result)==fields,"unexpected failure fields")
        raise GuestFailure(phase,diagnostic)
    require(result.get("ok") is True,"invalid guest verdict")
    if filmed:
        video = result.pop("video", None)
    require(set(result)=={"attempt","instance","kit","ok","phase","steps","frames","session"} and
          result["phase"]=="done" and type(result["session"]) is int and result["session"]>0,"guest status")
    frames=check_frames(result["steps"],result["frames"])
    if filmed:
        from wpf_movie import unpack_video
        try:
            clip, movie = unpack_video(video, result["steps"], frames)
        except ValueError:
            raise Halt("invalid recording") from None
        if recording is not None:
            recording.update(clip=clip, movie=movie)
    return frames,result["steps"],result["session"],diagnostic


def check_frames(steps,images):
    keys=["covered","before","invoked","observed","end"]
    require(type(steps) is dict and set(steps)==set(keys),"timing fields")
    ts=[steps[k] for k in keys]
    require(all(type(t) is int and 0<=t<=60000 for t in ts) and ts==sorted(ts),"timing order")
    require(type(images) is list and len(images)==4,"frame count")
    frames=[]
    captions=set()
    for b64 in images:
        require(type(b64) is str and len(b64)<=87384,"frame size")
        try:
            data=base64.b64decode(b64,validate=True)
        except ValueError:
            raise Halt("invalid frame encoding") from None
        require(len(data)<=65536 and data[:24]==bytes.fromhex("89504E470D0A1A0A0000000D4948445200000168000000D8"),"frame header")
        try:
            with Image.open(BytesIO(data),formats=["PNG"]) as image:
                require(image.size==(360,216) and not image.is_animated,"unexpected frame")
                image.verify()
            with Image.open(BytesIO(data),formats=["PNG"]) as image:
                rgb=image.convert("RGB")
        except (OSError,ValueError,SyntaxError):
            raise Halt("unreadable frame") from None
        sample=rgb.crop((0,0,360,180))
        pixels=sample.tobytes()
        require(not any(r>240 and g<30 and b>240 for r,g,b in
                        zip(pixels[::3],pixels[1::3],pixels[2::3],strict=True)),"overlay")
        require(min(rgb.crop((0,76,360,104)).convert("L").getextrema())<130,"blank target")
        captions.add(sha256(rgb.crop((0,180,360,216)).tobytes()).digest())
        frames.append(rgb)
    require(len(captions)==4 and frames[0].crop((0,0,360,180)).tobytes()==
            frames[1].crop((0,0,360,180)).tobytes(),"unconfirmed isolation")
    return frames


class Trial:
    def __init__(self):
        self.p, raw=local()
        self.t=self.p["token"]
        self.f=FOLDER
        self.stack="DG50-"+self.t[:12]
        self.sess,acct=operator(self.p)
        client=lambda svc:self.sess.client(svc,config=SINGLE)
        c=client("cloudformation")
        row,=c.describe_stacks(StackName=self.stack)["Stacks"]
        require(row["StackStatus"] in ("CREATE_COMPLETE","UPDATE_COMPLETE") and
                row["StackId"].startswith("arn:aws:cloudformation:"+REGION+":"+acct+":stack/"+self.stack+"/"),
                "stack not ready")
        applied=c.get_template(StackName=self.stack,TemplateStage="Original")["TemplateBody"]
        if isinstance(applied,str):
            applied=json.loads(applied)
        require(applied==json.loads(raw),"stack content differs")
        out={item["OutputKey"]:item["OutputValue"] for item in row["Outputs"]}
        require(out["Attempt"]==self.t and out["Zone"]==self.p["zone"] and
                out["Bucket"]=="dg50-"+self.t and out["Machine"]=="arn:aws:states:"+REGION+":"+acct+
                ":stateMachine:"+self.stack and out["Ledger"].startswith(self.stack+"-Ledger-"),"stack outputs")
        self.machine=out["Machine"]
        self.table=out["Ledger"]
        self.bucket=out["Bucket"]
        self.states=client("stepfunctions")
        self.db=client("dynamodb")
        self.s3=self.sess.client("s3",config=SINGLE.merge(Config(signature_version="s3v4",
            s3={"addressing_style":"virtual"},request_checksum_calculation="when_required")))
        sm=self.states.describe_state_machine(stateMachineArn=self.machine)
        require(sm["status"]=="ACTIVE" and sm["type"]=="STANDARD","inactive workflow")
        print("OK dedicated identity, role, stack, template, region and workflow",flush=True)

    def row(self,k):
        return self.db.get_item(TableName=self.table,ConsistentRead=True,Key={"k":{"S":k}}).get("Item")

    def objects(self):
        page=self.s3.list_objects_v2(Bucket=self.bucket,MaxKeys=3)
        require(not page.get("IsTruncated"),"unexpected objects")
        keys={r["Key"]:r["Size"] for r in page.get("Contents",[])}
        require(not set(keys)-{"kit.zip","result.json"},"unexpected S3 contents")
        return keys

    def arn(self,name):
        return self.machine.replace(":stateMachine:",":execution:")+":"+name

    def history(self,name):
        token={}
        for _ in range(25):
            page=self.states.get_execution_history(executionArn=self.arn(name),maxResults=1000,**token)
            yield from page["events"]
            if "nextToken" not in page:
                return
            token={"nextToken":page["nextToken"]}
        raise Halt("incomplete history")

    def diagnose(self,name):
        errors=[]
        last=""
        for row in self.history(name):
            if row["type"].endswith("StateEntered"):
                last=row["stateEnteredEventDetails"]["name"]
            if row["type"].endswith(("Failed","TimedOut","Aborted")):
                info=safe_cause(json.dumps(row))
                errors.append((last,row["type"],info))
        print("failure stages",errors[-4:],flush=True)

    def probe(self):
        gate(self.f,"probe")
        require(not self.row("sent") and not self.row("bound") and not self.objects(),"already in use")
        name="probe-"+uuid4().hex
        self.states.start_execution(stateMachineArn=self.machine,name=name,input='{"mode":"probe"}')
        for i in range(50):
            state=self.states.describe_execution(executionArn=self.arn(name))
            if state["status"]!="RUNNING":
                if state["status"]!="SUCCEEDED":
                    self.diagnose(name)
                    raise Halt("probe stopped: "+state["status"])
                result=json.loads(state["output"])
                require(result["ready"]=="clear" and result["check"]=={"dry":"passed"} and
                    not self.row("sent") and not self.objects(),"probe incomplete")
                save(self.f/(name+".json"),dict(at=NOW(),token=self.t,checked=result["check"],
                    template=sha256((self.f/"tokyo.json").read_bytes()).hexdigest()))
                print("PASS inventory empty, recovery role, allow/deny simulation, catalog and both EC2 DryRuns")
                return
            time.sleep(2)
        raise Halt("probe did not finish")

    def status(self):
        print("ledger rows", [k for k in ("sent","bound","verified","terminate","delete") if self.row(k)],
              "S3 keys",self.objects(),flush=True)
        if self.row("sent"):
            result=self.states.describe_execution(executionArn=self.arn(self.t))
            print("run",result["status"],flush=True)
            if result["status"]!="SUCCEEDED":
                self.diagnose(self.t)



    def mark(self,value,initial=False):
        require(value in ("active","stop") and not (initial and value!="active"),"invalid heartbeat")
        params=dict(TableName=self.table,Item={"k":{"S":"beat"},"value":{"S":value},"at":{"N":str(NOW())}})
        if initial:
            params["ConditionExpression"]="attribute_not_exists(k)"
        elif value=="active":
            params.update(ConditionExpression="#state=:active AND #when>:recent",
                          ExpressionAttributeNames={"#state":"value","#when":"at"},
                          ExpressionAttributeValues={":active":{"S":"active"},":recent":{"N":str(NOW()-55)}})
        else:
            params.update(ConditionExpression="attribute_exists(k) AND #state IN (:active,:stopped)",
                          ExpressionAttributeNames={"#state":"value"},
                          ExpressionAttributeValues={":active":{"S":"active"},":stopped":{"S":"stop"}})
        self.db.put_item(**params)

    def submitted(self):
        receipt=json.loads((self.f/"submission.json").read_text(encoding="utf-8"))
        require(receipt["request"]["slot"]==self.t and receipt["request"]["kit"]==self.p["kit"] and
                type(receipt["at"]) is int,"wrong submission")
        return receipt["at"]

    def stop(self):
        self.submitted()
        self.mark("stop")
        print("stop requested; continue observing until recovery is confirmed",flush=True)

    def monitor_recent(self,now):
        page=self.states.get_execution_history(executionArn=self.arn(self.t),reverseOrder=True,maxResults=100)
        for event in page["events"]:
            if event["type"]!="TaskStateExited":
                continue
            exit_info=event["stateExitedEventDetails"]
            if exit_info["name"] not in ("Inspect","Confirm"):
                continue
            state=json.loads(exit_info["output"])["scan"]["state"]
            return state in {"watching","terminating","draining","terminate","delete","pending","empty"} and \
                   -5 <= now-event["timestamp"].timestamp() < 90
        return False

    def slot(self):
        return BASE/"cloud-confirmed-occupied.json"

    def start(self):
        gate(self.f,"start")
        require(not (self.f/"submission.json").exists() and not self.slot().exists(),"trial already reserved")
        request=json.loads((self.f/"owner.json").read_text(encoding="utf-8"))
        self.probe()
        require(not self.row("beat") and not self.slot().exists(),"slot occupied")
        prices=collect()
        reserve=prices["estimate"]["reserved"]
        require(prices["s3"]==self.p["s3"],"S3 address list changed")
        save(self.f/("quote-"+str(prices["issued"])+".json"),prices)
        print("fresh upper estimate",reserve,"JPY",flush=True)
        validate_budget(request,self.p,prices,NOW())
        gate(self.f,"start")
        payload=dict(mode="run",request=dict(issued=prices["issued"],reserved=reserve,
            month=request["month"],committed=request["committed"],slot=self.t,kit=self.p["kit"]))
        metadata=signed_return(self.s3,self.bucket)
        save(self.slot(),dict(month=request["month"],attempt=self.t,issued=prices["issued"],reserved=reserve,
                              status="pending",previous=request["committed"],periods=cost_periods(NOW())))
        data=(self.f/"fixture.zip").read_bytes()
        checksum=base64.b64encode(bytes.fromhex(self.p["kit"])).decode()
        require(sha256(data).hexdigest()==self.p["kit"],"fixture changed")
        gate(self.f,"start")
        self.s3.put_object(Bucket=self.bucket,Key="kit.zip",Body=data,ChecksumSHA256=checksum,IfNoneMatch="*",
                           Metadata=metadata)
        current=self.s3.head_object(Bucket=self.bucket,Key="kit.zip",ChecksumMode="ENABLED")
        require(current.get("ChecksumSHA256")==checksum and current["ContentLength"]==self.p["size"] and
                current.get("Metadata")==metadata,"upload mismatch")
        validate_budget(request,self.p,prices,NOW())
        require(not self.row("sent") and self.objects()=={"kit.zip":self.p["size"]},"nonempty trial")
        gate(self.f,"start")
        self.mark("active",initial=True)
        save(self.f/"submission.json",dict(at=NOW(),request=payload["request"]))
        print("single request committed; no automatic resend",flush=True)
        gate(self.f,"start")
        try:
            self.states.start_execution(stateMachineArn=self.machine,name=self.t,
                                        input=json.dumps(payload,separators=(",",":")))
        except Exception:
            print("workflow receipt unknown; observing only",flush=True)
        self.observe(maintain=True)

    def retrieve(self):
        size=self.objects().get("result.json")
        if size is None:
            return False
        require(0<size<=360000,"oversized result")
        row=self.row("bound")
        if not row:
            return False
        vm=json.loads(row["v"]["S"])["vm"]
        blob=self.s3.get_object(Bucket=self.bucket,Key="result.json")
        with blob["Body"] as body:
            raw=body.read(360001)
        require(len(raw)==size,"partial evidence")
        try:
            frames,steps,session,diagnostic=check_output(raw,self.p,vm)
        except GuestFailure as failure:
            failed=dict(attempt=self.t,kit=self.p["kit"],phase=failure.phase,received=sha256(raw).hexdigest())
            if failure.diagnostic is not None:
                failed["diagnostic"]=failure.diagnostic
            receipt=self.f/"failure.json"
            require(not (self.f/"evidence/proof.json").exists(),"conflicting guest results")
            if not receipt.exists():
                save(receipt,failed)
            require(failed==json.loads(receipt.read_text()),"failure receipt changed")
            raise
        require(not (self.f/"failure.json").exists(),"conflicting guest results")
        out=self.f/"evidence"
        out.mkdir(exist_ok=True)
        index={}
        for i,im in enumerate(frames):
            image=BytesIO()
            im.save(image,format="PNG")
            path=out/(str(i)+".png")
            if not path.exists():
                with path.open("xb") as file:
                    file.write(image.getvalue())
            require(path.read_bytes()==image.getvalue(),"evidence changed")
            index[path.name]=sha256(path.read_bytes()).hexdigest()
        verified=dict(attempt=self.t,kit=self.p["kit"],session=session,action="SaveFixture",
                      expected="InvalidOperationException",steps=steps,images=index,received=sha256(raw).hexdigest())
        if diagnostic is not None:
            verified["diagnostic"]=diagnostic
        proof=out/"proof.json"
        if not proof.exists():
            save(proof,verified)
        require(verified==json.loads(proof.read_text()),"receipt changed")
        return True

    def observe(self,maintain=False):
        start=self.submitted()
        end=time.monotonic()+max(120,1850-(NOW()-start))
        phase="connected"
        last=0
        received=False
        failure=None
        next_inspection=start+90
        alerted=False
        errors=0
        while time.monotonic()<end:
            try:
                if maintain and NOW()-start>=1320:
                    maintain=False
                    self.mark("stop")
                if maintain:
                    self.mark("active")
                status=self.states.describe_execution(executionArn=self.arn(self.t))["status"]
                if status not in ("RUNNING","SUCCEEDED"):
                    self.diagnose(self.t)
                    raise Halt("inspect trial immediately: "+status)
                if status=="RUNNING" and NOW()>=next_inspection and not alerted:
                    if not self.monitor_recent(NOW()):
                        print("ALERT unconfirmed cloud observation; owner must check trial resources",flush=True)
                        alerted=True
                        if maintain:
                            maintain=False
                            self.mark("stop")
                    next_inspection=NOW()+30
                if not received and failure is None:
                    try:
                        received=self.retrieve()
                    except Halt as err:
                        failure=err
                        print("HOLD",err,"; monitoring recovery only",flush=True)
                    if received:
                        print("verified four isolated WPF frames and matching trial",flush=True)
                    if maintain and (received or failure):
                        maintain=False
                        self.mark("stop")
                hold=self.row("terminate")
                if hold and maintain:
                    maintain=False
                if hold:
                    new="reclaiming"
                elif self.row("verified"):
                    new="identified, termination DryRun passed"
                elif self.row("bound"):
                    new="identified"
                elif self.row("sent"):
                    new="searching by token"
                else:
                    new="validating"
                if new!=phase or NOW()-last>=45:
                    last=NOW()
                    phase=new
                    print("elapsed",last-start,"s",status,phase,flush=True)
                if status=="SUCCEEDED":
                    self.audit()
                    require(not alerted,"late or uncertain cloud observation; review recovery")
                    if failure:
                        raise failure
                    require(received,"no valid guest result")
                    return
                errors=0
            except Halt:
                if maintain:
                    self.mark("stop")
                raise
            except Exception as exc:
                errors+=1
                print("monitor issue",type(exc).__name__,safe_cause(str(exc)),flush=True)
                if errors>1:
                    maintain=False
                if errors>=6:
                    raise Halt("connection interrupted: no resubmission, check AWS recovery")
            time.sleep(10)
        raise Halt("time limit reached, verify remaining resources with owner")

    def audit(self):
        run=self.states.describe_execution(executionArn=self.arn(self.t))
        require(run["status"]=="SUCCEEDED","not in terminal success")
        checks=[]
        states=[]
        failed=[]
        for event in self.history(self.t):
            if event["type"]=="TaskStateExited":
                row=event["stateExitedEventDetails"]
                if row["name"] in ("Inspect","Confirm"):
                    exam=json.loads(row["output"])["scan"]
                    states.append(exam["state"])
                    if exam["state"]=="empty":
                        checks.append((row["name"],exam["at"]))
            elif event["type"].endswith(("Failed","TimedOut","Aborted")):
                failed.append((event["type"],safe_cause(json.dumps(event))))
        require(len(checks)>=2 and checks[-2][0]=="Inspect" and checks[-1][0]=="Confirm" and
                checks[-1][1]-checks[-2][1]>=30 and states[-2:]==["empty","empty"],"missing separate inventory reads")
        require(self.row("bound") and self.row("sent"),"missing identity receipt")
        elapsed=(run["stopDate"]-run["startDate"]).total_seconds()
        termination=self.row("terminate")
        reason=(termination or {}).get("reason",{}).get("S")
        record=dict(attempt=self.t,started=run["startDate"].isoformat(),
                    ended=run["stopDate"].isoformat(),elapsed=elapsed,observations=checks,
                    inspection=states,termination=bool(termination),orphan=bool(self.row("delete")),
                    verification=bool(self.row("verified")),failures=failed)
        if reason in ("deadline","stop","invalid","future","expired","unverified"):
            record["terminationReason"]=reason
        if not (self.f/"recovery.json").exists():
            save(self.f/"recovery.json",record)
        print("two empty observations",checks[-1][1]-checks[-2][1],"seconds apart, elapsed",
              round(elapsed,2),"s; failures",len(failed),flush=True)
        require(elapsed<1800,"recovery took 30 minutes or more")

    def clean(self):
        self.audit()
        keys=self.objects()
        if "result.json" in keys:
            try:
                require(self.retrieve(),"no proof")
                receipt=self.f/"evidence/proof.json"
            except GuestFailure:
                receipt=self.f/"failure.json"
                print("verified failure receipt only; trial not passed",flush=True)
        confirmed={}
        for key in keys:
            meta=self.s3.head_object(Bucket=self.bucket,Key=key,ChecksumMode="ENABLED")
            if key=="kit.zip":
                require(meta.get("ChecksumSHA256")==base64.b64encode(bytes.fromhex(self.p["kit"])).decode(),
                        "unidentified kit")
            else:
                stored=json.loads(receipt.read_text())
                result=self.s3.get_object(Bucket=self.bucket,Key=key,IfMatch=meta["ETag"])
                with result["Body"] as body:
                    require(sha256(body.read(360001)).hexdigest()==stored["received"],"unknown result")
            confirmed[key]=meta["ETag"]
        for key,etag in confirmed.items():
            self.s3.delete_object(Bucket=self.bucket,Key=key,IfMatch=etag)
        require(not self.objects(),"trial bucket not empty")
        print("confirmed empty trial bucket; budget remains pending")


def validate_budget(request,plan,prices,now):
    month=datetime.fromtimestamp(now,JST).strftime("%Y-%m")
    require(request.get("attempt")==plan["token"] and request.get("month")==month and
            request.get("free") is True and request.get("onCall") is True and
            type(request.get("confirmed")) is int and 0<=now-request["confirmed"]<3600,
            "missing current owner witness and monthly balance")
    reserve=prices["estimate"]["reserved"]
    require(type(reserve) is int and 1<=reserve<=500 and type(request.get("committed")) is int and
            0<=request["committed"]<=3000-reserve,"insufficient budget")
    require(0<=now-prices["issued"]<720 and datetime.fromtimestamp(now+1900,JST).strftime("%Y-%m")==month and
            datetime.fromisoformat(plan["until"]).timestamp()>now+2100,"budget month or quote window")


if __name__=="__main__":
    try:
        ap=argparse.ArgumentParser()
        ap.add_argument("--bundle",default=FOLDER.name)
        ap.add_argument("action",choices=["probe","status","start","stop","observe","audit","clean","retrieve"],default="probe",nargs="?")
        a=ap.parse_args()
        require(re.fullmatch("50-aws-[a-z0-9-]{1,48}",a.bundle),"unexpected local bundle")
        FOLDER=REPO/"artifacts"/a.bundle
        require(FOLDER.is_dir() and FOLDER.resolve()==FOLDER,"unexpected bundle path")
        gate(FOLDER,a.action)
        trial=Trial()
        getattr(trial,a.action)()
    except Halt as err:
        sys.exit("HOLD "+str(err))
    except ClientError as err:
        sys.exit("HOLD "+err.operation_name+" "+err.response["Error"]["Code"])
    except Exception as err:
        sys.exit("HOLD "+type(err).__name__+" "+str(safe_cause(str(err))))
