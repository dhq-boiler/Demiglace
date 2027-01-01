"""Make one reviewable, owner-applied stack. Generation and linting are entirely offline."""
import argparse
import ast
import base64
import ipaddress
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import uuid4
import zlib

HERE = Path(__file__).resolve().parent
DRAFTS = HERE.parents[1]/"docs/design/aws-iam"
REGION = "ap-northeast-1"
ADDRESS = "10.250.50.10"
AMI = "/aws/service/ami-windows-latest/Windows_Server-2022-Japanese-Full-Base"


def ref(key):
    return {"Ref":key}


def att(key, field="Arn"):
    return {"Fn::GetAtt":[key,field]}


def sub(value, **args):
    return {"Fn::Sub":[value,args] if args else value}


def resource(kind, **props):
    return dict(Type="AWS::"+kind, Properties=props)


def rule(action, target, **conditions):
    item = dict(Effect="Allow",Action=action,Resource=target)
    if conditions:
        item["Condition"] = conditions
    return item


def policy(*items):
    return dict(Version="2012-10-17", Statement=list(items))


def role(principal, statements, trust=None, **extra):
    assume = dict(Effect="Allow",Action="sts:AssumeRole",Principal=principal)
    if trust:
        assume["Condition"] = trust
    return resource("IAM::Role", AssumeRolePolicyDocument=policy(assume),
                    Policies=[dict(PolicyName="TrialOnly",PolicyDocument=policy(*statements))], **extra)


def inline_handler(source):
    # Keep the handlers readable in the 51,200-byte template without an executable archive.
    compact = re.sub(r"(?m)^ +", lambda m: " " * ((len(m[0]) + 3) // 4), source)
    if ast.dump(ast.parse(compact)) != ast.dump(ast.parse(source)):
        raise ValueError("unsafe inline indentation")
    return compact


def workflow(token):
    def call(target, args, dest, then, recover=False):
        state = dict(Type="Task", Resource="${"+target+"Arn}", Parameters=args,
                     ResultPath=dest, TimeoutSeconds=40, Next=then)
        if recover:
            state["Catch"] = [{"ErrorEquals":["States.ALL"],"ResultPath":None,"Next":"Pause"}]
        return state

    context = {"name.$":"$$.Execution.Name","start.$":"$$.Execution.StartTime"}
    valid = {"And":[{"Variable":"$.mode","StringEquals":"run"},
                    {"Variable":"$$.Execution.Name","StringEquals":token}],"Next":"Send"}
    states = {
        "Preflight": call("Observer",dict(context,check=True),"$.ready","Select"),
        "Select":dict(Type="Choice",Choices=[
            {"Variable":"$.mode","StringEquals":"probe","Next":"Probe"},valid], Default="Deny"),
        "Probe":call("Sender",dict(context,mode="probe"),"$.check","EndProbe"),
        "EndProbe":dict(Type="Succeed"),
        "Send":call("Sender",{**context,"mode":"run","request.$":"$.request","ready.$":"$.ready"},
                    "$.receipt","Pause",True),
        "Pause":dict(Type="Wait",Seconds=12,Next="Inspect"),
        "WaitAgain":dict(Type="Wait",Seconds=31,Next="Confirm"),
        "Recovered":dict(Type="Succeed"), "Deny":dict(Type="Fail",Error="Refused")}
    for name, which, then in [("Inspect","First","WaitAgain"),("Confirm","Second","Recovered")]:
        states[name] = call("Observer",dict(context,check=False),"$.scan",which,True)
        states[which] = dict(Type="Choice",Choices=[
            {"Variable":"$.scan.state","StringEquals":"empty","Next":then},
            {"Variable":"$.scan.state","StringEquals":"not-sent","Next":"Deny"}],Default="Pause")
    return dict(StartAt="Preflight",TimeoutSeconds=1800,States=states)


def ec2_policy(name, plan):
    # Pin dependencies at stack creation. Unknown VM/EBS IDs are narrowed by a session policy at reclaim.
    draft = (DRAFTS / (name+"-policy.draft.json")).read_text(encoding="utf-8")
    values = {"REGION":REGION,"ACCOUNT_ID":"$"+"{AWS::AccountId}","AMI_ID":"$"+"{Image}",
              "SUBNET_ID":"$"+"{Subnet}","SG_ID":"$"+"{Group.GroupId}","INSTANCE_ID":"*","ROOT_VOLUME_ID":"*",
              "INSTANCE_TYPE":"t3.medium","CREATE_UNTIL_UTC":plan["until"],"PROJECT_VALUE":plan["project"],
              "RUN_VALUE":plan["run"],"ATTEMPT_VALUE":plan["token"]}
    for key, value in values.items():
        draft = draft.replace(key,value)
    statements = json.loads(draft)["Statement"]
    for item in statements:
        cond = item["Condition"]
        for key, value in list(cond["StringEquals"].items()):
            if "$" in value:
                cond["StringEquals"][key] = sub(value)
            elif value == "EXPIRES_VALUE":
                del cond["StringEquals"][key]
                cond["StringLike"] = {key:"??????????"}
        def bind(arn):
            return sub(arn) if "$" in arn else arn
        res = item["Resource"]
        item["Resource"] = [bind(s) for s in res] if isinstance(res,list) else bind(res)
    return statements


def sandbox(plan, signer):
    token = plan["token"]
    bucket = "dg50-"+token
    s3arn = "arn:aws:s3:::"+bucket+"/"
    secure = {"Bool":{"aws:SecureTransport":"true"}}
    resources = {}
    resources["Network"] = resource("EC2::VPC",CidrBlock={"Fn::FindInMap":["Regions",ref("AWS::Region"),"Cidr"]},
                                    EnableDnsSupport=True,EnableDnsHostnames=True)
    resources["Subnet"] = resource("EC2::Subnet",VpcId=ref("Network"),CidrBlock="10.250.50.0/28",
                                   AvailabilityZone=ref("Zone"), MapPublicIpOnLaunch=False)
    resources["TableRoutes"] = resource("EC2::RouteTable",VpcId=ref("Network"))
    resources["Attach"] = resource("EC2::SubnetRouteTableAssociation",
                                    SubnetId=ref("Subnet"),RouteTableId=ref("TableRoutes"))
    nets = [ipaddress.IPv4Network(x) for x in plan["s3"]]
    if not 1 <= len(nets) <= 48 or not all(n.is_global and n.prefixlen >= 12 for n in nets):
        raise ValueError("S3 address list")
    resources["Group"] = resource("EC2::SecurityGroup",VpcId=ref("Network"),
        GroupDescription="No ingress, HTTPS through dedicated S3 gateway only",
        SecurityGroupEgress=[dict(IpProtocol="tcp",FromPort=443,ToPort=443,CidrIp=str(n)) for n in nets])
    resources["Kit"] = resource("S3::Bucket",BucketName=bucket,
        PublicAccessBlockConfiguration=dict(BlockPublicAcls=True,BlockPublicPolicy=True,IgnorePublicAcls=True,
                                            RestrictPublicBuckets=True),
        OwnershipControls=dict(Rules=[dict(ObjectOwnership="BucketOwnerEnforced")]),
        BucketEncryption=dict(ServerSideEncryptionConfiguration=[
            {"ServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]),
        LifecycleConfiguration=dict(Rules=[dict(Id="Expire",Status="Enabled",ExpirationInDays=1,
                                               ObjectSizeGreaterThan=0)]))
    io = [("s3:GetObject","kit.zip"),("s3:PutObject","result.json")]
    resources["Gateway"] = resource("EC2::VPCEndpoint",VpcId=ref("Network"), VpcEndpointType="Gateway",
        ServiceName="com.amazonaws."+REGION+".s3", RouteTableIds=[ref("TableRoutes")],
        PolicyDocument=policy(*[dict(rule(action,s3arn+key),Principal="*") for action,key in io]))
    private = dict(secure, StringEquals={"aws:SourceVpce":ref("Gateway")},
                   IpAddress={"aws:VpcSourceIp":ADDRESS+"/32"})
    policies = [dict(rule(a,s3arn+k,**private),Principal="*") for a,k in io]
    # Conditional PUT requires SigV4. A signed URL must still be useless outside this guest.
    policies[1]["Condition"]["ArnEquals"] = {"aws:PrincipalArn":signer}
    policies[1]["Condition"]["StringEquals"] = dict(private["StringEquals"],**{"s3:authType":"REST-QUERY-STRING"})
    policies[1]["Condition"]["Null"] = {"s3:if-none-match":"false"}
    resources["PrivateOnly"] = resource("S3::BucketPolicy",Bucket=ref("Kit"),
        PolicyDocument=policy(*policies,dict(Effect="Deny",Principal="*",Action="s3:*",
            Resource=[s3arn[:-1],s3arn+"*"],Condition={"Bool":{"aws:SecureTransport":"false"}})))
    return resources


def make(plan):
    token = plan["token"]
    prefix = "DG50-"+token[:12]
    bucket = "dg50-"+token
    s3arn = "arn:aws:s3:::"+bucket+"/"
    arn = "arn:aws:"
    acct = "$"+"{AWS::AccountId}"
    region = dict(StringEquals={"aws:RequestedRegion":REGION})
    expiry = {"DateLessThan":{"aws:CurrentTime":plan["until"]}}
    secure = {"Bool":{"aws:SecureTransport":"true"}}
    resources = sandbox(plan, sub(arn+"iam::"+acct+":role/"+prefix+"-Operator"))
    resources["Ledger"] = resource("DynamoDB::Table",BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[dict(AttributeName="k",AttributeType="S")],
        KeySchema=[dict(AttributeName="k",KeyType="HASH")])

    def write(*keys):
        return rule("dynamodb:PutItem",att("Ledger"),**{"ForAllValues:StringEquals":{"dynamodb:LeadingKeys":list(keys)}})

    read = rule("dynamodb:GetItem",att("Ledger"))
    fn = {"Service":"lambda.amazonaws.com"}
    checks = ["Images","Subnets","SecurityGroups","RouteTables","VpcEndpoints","InstanceTypeOfferings"]
    resources["LaunchRole"] = role(fn,ec2_policy("launch",plan)+[
        rule(["ec2:Describe"+c for c in checks],"*",**region),
        rule("s3:GetObject",s3arn+"kit.zip",**secure),read,write("sent")])
    resources["LaunchRole"]["DependsOn"] = "Network"
    inventory, *destroy = ec2_policy("recovery",plan)
    resources["MonitorRole"] = role(fn,[inventory,read,write("bound","verified","terminate","delete")])
    resources["ReclaimRole"] = role({"AWS":att("MonitorRole")},destroy,
                                      {"StringEquals":{"sts:RoleSessionName":"reclaim-"+token}})
    resources["Delegate"] = resource("IAM::Policy", Roles=[ref("MonitorRole")],PolicyName="Narrow",
        PolicyDocument=policy(rule(["sts:AssumeRole","iam:SimulatePrincipalPolicy"],att("ReclaimRole"))))
    values = {"BUCKET":ref("Kit"),"TABLE":ref("Ledger"),"VPC":ref("Network"),"GROUP":att("Group","GroupId"),
              "SUBNET":ref("Subnet"),"ENDPOINT":ref("Gateway"),"ZONE":ref("Zone"),"ADDRESS":ADDRESS,
              "ACCOUNT":ref("AWS::AccountId"),"AMI":ref("Image"),"PROJECT":plan["project"],"RUN":plan["run"],
              "ATTEMPT":token,"LIMIT":str(int(datetime.fromisoformat(plan["until"]).timestamp())),
              "SIZE":str(plan["size"]),"DIGEST":plan["kit"]}
    script = (HERE/"guest.ps1").read_text(encoding="ascii")
    # Inlining the plain script exceeds the template limit with a full S3 range list.
    packed = base64.b85encode(zlib.compress(script.encode("ascii"), 9)).decode("ascii")
    launch = (HERE/"launch.py").read_text(encoding="utf8").replace(
        "GUEST = None  # replaced by build_stack.py",
        f"import zlib\nGUEST = zlib.decompress(base64.b85decode({packed!r})).decode('ascii')")
    observer = (HERE/"watch.py").read_text(encoding="utf8")
    for key, handler, role_name, env in [
        ("Observer",observer,"MonitorRole",dict(values,REAPER=att("ReclaimRole"))),
        ("Sender",launch,"LaunchRole",dict(values,RANGES=",".join(plan["s3"])))]:
        resources[key] = resource("Lambda::Function",Runtime="python3.13",Handler="index.handle",
            Role=att(role_name),MemorySize=256,Timeout=35,Code={"ZipFile":inline_handler(handler)},
            Environment={"Variables":env})
    machine = "arn:aws:states:"+REGION+":"+acct+":stateMachine:"+prefix
    resources["FlowRole"] = role({"Service":"states.amazonaws.com"},[
        rule("lambda:InvokeFunction",[att("Sender"),att("Observer")])],
        {"StringEquals":{"aws:SourceAccount":ref("AWS::AccountId")},"ArnEquals":{"aws:SourceArn":sub(machine)}})
    # CloudFormation rejects literal nulls in structured Definition, but ASL Catch needs
    # ResultPath: null to retain the original input when the creation response is lost.
    resources["Flow"] = resource("StepFunctions::StateMachine",StateMachineName=prefix,StateMachineType="STANDARD",
        RoleArn=att("FlowRole"),DefinitionString=json.dumps(workflow(token),separators=(",",":")),
        DefinitionSubstitutions={"SenderArn":att("Sender"),"ObserverArn":att("Observer")})
    resources["Flow"]["DependsOn"] = ["Attach","PrivateOnly","Delegate"]
    stack = sub("arn:aws:cloudformation:"+REGION+":"+acct+":stack/"+prefix+"/*")
    results = [s3arn+"kit.zip",s3arn+"result.json"]
    operator = [
        rule(["cloudformation:DescribeStacks","cloudformation:GetTemplate"],stack),
        rule(["states:StartExecution","states:DescribeStateMachine"],ref("Flow"),**expiry),
        rule(["states:DescribeExecution","states:GetExecutionHistory"],
             sub("arn:aws:states:"+REGION+":"+acct+":execution:"+prefix+":*")),
        rule("s3:ListBucket",s3arn[:-1],**secure),rule(["s3:GetObject","s3:DeleteObject"],results,**secure),
        rule("s3:PutObject",results[0],Null={"s3:if-none-match":"false"},**secure,**expiry),
        read,write("beat")]
    resources["Operator"] = role({"AWS":sub(arn+"iam::"+acct+":user/demiglace-login")},operator,
        dict(expiry,StringEquals={"sts:RoleSessionName":"dg50-"+token[:12]}),RoleName=prefix+"-Operator",
        MaxSessionDuration=3600)
    return dict(AWSTemplateFormatVersion="2010-09-09",
        Description="Demiglace 50 / Tokyo single test. No launch on creation. Owner deletes stack after recovery.",
        Parameters={"Zone":{"Type":"String","Default":plan["zone"],"AllowedValues":[plan["zone"]]},
                    "Image":{"Type":"AWS::SSM::Parameter::Value<AWS::EC2::Image::Id>","Default":AMI,
                             "AllowedValues":[AMI]}},
        Mappings={"Regions":{REGION:{"Cidr":"10.250.50.0/24"}}}, Resources=resources,
        Outputs={k:{"Value":v} for k,v in dict(Operator=att("Operator"),Machine=ref("Flow"),Ledger=ref("Ledger"),
            Bucket=ref("Kit"),Zone=plan["zone"],Attempt=token,SendBefore=plan["until"]).items()})


def check_values(obj,path=""):
    if obj is None:
        raise ValueError("null in CloudFormation template at "+path)
    if isinstance(obj,(dict,list)):
        for name,value in (obj.items() if isinstance(obj,dict) else enumerate(obj)):
            check_values(value,path+"/"+str(name))


def encode(plan):
    template=make(plan)
    check_values(template)
    result = json.dumps(template,separators=(",",":")).encode("ascii")
    if len(result) > 51200:
        raise ValueError(f"Template too large: {len(result)}")
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--until",required=True)
    p.add_argument("--zone",required=True)
    args = p.parse_args()
    until = datetime.fromisoformat(args.until)
    if not (re.fullmatch(r"ap-northeast-1[a-z]",args.zone) and args.until.endswith("Z") and
            3600 < (until-datetime.now(timezone.utc)).total_seconds() <= 86400):
        raise ValueError("Select a Tokyo zone and a short UTC window")
    payload = (args.folder/"fixture.zip").read_bytes()
    ranges = json.loads((args.folder/"s3.json").read_text(encoding="utf8"))
    plan = dict(kit=sha256(payload).hexdigest(),size=len(payload),zone=args.zone,until=args.until,s3=ranges,
                token=uuid4().hex,project=uuid4().hex,run=uuid4().hex,progressRequired=True,observationRequired=True,
                runtimeRequired=True)
    raw = encode(plan)
    with (args.folder/"plan.json").open("x",encoding="utf8") as out:
        json.dump(plan,out,indent=2)
    with (args.folder/"tokyo.json").open("xb") as out:
        out.write(raw)
    print("DG50-"+plan["token"][:12],len(raw),sha256(raw).hexdigest())
