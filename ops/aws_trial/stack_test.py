"""Single-use trial tests. The SDK cannot contact an endpoint or source real credentials."""
import base64
from datetime import datetime, timezone
from io import BytesIO
import json
import os
import random
import socket
from types import SimpleNamespace
import time
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs
from zipfile import ZipFile

import boto3
import yaml
from botocore.exceptions import ClientError
from botocore.handlers import base64_encode_user_data
from botocore.validate import validate_parameters

import build_stack
import launch
import watch

PLAN = dict(project="1"*32,run="2"*32,token="3"*32,kit="4"*64,size=60000000,
            zone="ap-northeast-1a",until="2027-01-01T15:00:00Z",s3=["52.219.0.0/20"])
VPC, SUB, SG, AMI = (a+"-"+"0"*17 for a in ("vpc","subnet","sg","ami"))
VM, DISK, NIC = (a+"-"+"1"*17 for a in ("i","vol","eni"))
OWNER, EP = "000000000000", "vpce-"+"2"*17
NOW = 1798749000
EXPIRES = NOW+1800
ENV = dict(ATTEMPT=PLAN["token"], RUN=PLAN["run"], PROJECT=PLAN["project"], VPC=VPC, SUBNET=SUB, GROUP=SG,
           ENDPOINT=EP, AMI=AMI, ADDRESS=build_stack.ADDRESS, ACCOUNT=OWNER, ZONE=PLAN["zone"], LIMIT=str(NOW+600),
           AWS_REGION=build_stack.REGION, BUCKET="dg50-"+PLAN["token"], DIGEST=PLAN["kit"], SIZE=str(PLAN["size"]),
           RANGES=PLAN["s3"][0], TABLE="trial", REAPER="arn:aws:iam::000000000000:role/recovery",
           AWS_EC2_METADATA_DISABLED="true", AWS_CONFIG_FILE=os.devnull,AWS_SHARED_CREDENTIALS_FILE=os.devnull)
CLOCK = datetime.fromtimestamp(NOW,timezone.utc)
REQUEST = dict(issued=NOW, reserved=100, committed=2900, month="2027-01", slot=PLAN["token"],kit=PLAN["kit"])
EVENT = dict(mode="run",name=PLAN["token"],start=CLOCK.isoformat(),ready="clear",request=REQUEST)
CONTEXT = SimpleNamespace(get_remaining_time_in_millis=lambda:25000)


def fault(code):
    return ClientError({"Error":{"Code":code}}, "trial")


def unpack_user_data(raw):
    with ZipFile(BytesIO(raw)) as archive:
        if archive.namelist() != ["user-data.yml"]:
            raise AssertionError("unexpected EC2Launch files")
        return archive.read("user-data.yml").decode("ascii")


def sdk_parameters(args):
    # EC2's registered handler converts bytes to a string before service-model validation.
    wire = args.copy()
    base64_encode_user_data(wire)
    return wire


class Stack(unittest.TestCase):
    def setUp(self):
        self.r = build_stack.make(PLAN)["Resources"]

    def test_no_start_on_apply_no_inbound_and_no_credentials(self):
        blocked = {"EC2::Instance","EC2::EIP","EC2::InternetGateway","EC2::NatGateway","EC2::Route",
                   "Events::Rule","IAM::AccessKey","IAM::User","IAM::InstanceProfile","Lambda::Permission"}
        self.assertFalse(blocked.intersection(r["Type"][5:] for r in self.r.values()))
        self.assertFalse(self.r["Subnet"]["Properties"]["MapPublicIpOnLaunch"])
        group = self.r["Group"]["Properties"]
        self.assertFalse(group.get("SecurityGroupIngress"))
        self.assertEqual([r["CidrIp"] for r in group["SecurityGroupEgress"]],PLAN["s3"])
        self.assertTrue(all(self.r["Kit"]["Properties"]["PublicAccessBlockConfiguration"].values()))
        for policy in self.r["PrivateOnly"]["Properties"]["PolicyDocument"]["Statement"]:
            if policy["Effect"] == "Allow":
                self.assertEqual(policy["Condition"]["StringEquals"]["aws:SourceVpce"],{"Ref":"Gateway"})
                self.assertEqual(policy["Condition"]["IpAddress"]["aws:VpcSourceIp"], ENV["ADDRESS"]+"/32")
                self.assertNotIn("*", policy["Resource"])
                if policy["Action"]=="s3:PutObject":
                    conditions=policy["Condition"]
                    self.assertTrue(policy["Resource"].endswith("/result.json"))
                    self.assertEqual(conditions["StringEquals"]["s3:authType"],"REST-QUERY-STRING")
                    self.assertEqual(conditions["Null"],{"s3:if-none-match":"false"})
                    self.assertEqual(conditions["ArnEquals"]["aws:PrincipalArn"]["Fn::Sub"],
                                     "arn:aws:iam::${AWS::AccountId}:role/"+self.r["Operator"]["Properties"]["RoleName"])
        self.assertLess(len(build_stack.encode(PLAN)),51200)
        with self.assertRaises(ValueError):
            build_stack.make(dict(PLAN,s3=["0.0.0.0/0"]))

    def test_permissions_separated(self):
        for ref in ("Operator","LaunchRole","MonitorRole","ReclaimRole","FlowRole"):
            role = json.dumps(self.r[ref]["Properties"]["Policies"])
            self.assertEqual("ec2:RunInstances" in role,ref=="LaunchRole")
            self.assertEqual("ec2:TerminateInstances" in role,ref=="ReclaimRole")
            self.assertEqual("ec2:DeleteVolume" in role,ref=="ReclaimRole")
            self.assertEqual("lambda:InvokeFunction" in role,ref=="FlowRole")
            self.assertNotIn("iam:PassRole",role)
            self.assertNotIn("states:StopExecution",role)
            self.assertNotIn("states:RedriveExecution",role)
        self.assertNotIn("ec2:",json.dumps(self.r["Operator"]))
        self.assertIn("user/demiglace-login",json.dumps(self.r["Operator"]))
        self.assertEqual("STANDARD",self.r["Flow"]["Properties"]["StateMachineType"])

    def test_cloudformation_has_no_nulls_but_asl_discards_errors_without_losing_input(self):
        stack=json.loads(build_stack.encode(PLAN))
        build_stack.check_values(stack)
        props=stack["Resources"]["Flow"]["Properties"]
        self.assertNotIn("Definition",props)
        raw=props["DefinitionString"]
        targets={"Preflight":"Observer","Probe":"Sender","Send":"Sender","Inspect":"Observer","Confirm":"Observer"}
        for component in ("Sender","Observer"):
            key=component+"Arn"
            self.assertEqual(props["DefinitionSubstitutions"][key],{"Fn::GetAtt":[component,"Arn"]})
            raw=raw.replace("${"+key+"}","arn:aws:lambda:ap-northeast-1:000000000000:function:"+component)
        self.assertNotIn("${",raw)
        flow=json.loads(raw)
        for stage,component in targets.items():
            task=flow["States"][stage]
            self.assertEqual(task["Resource"],"arn:aws:lambda:ap-northeast-1:000000000000:function:"+component)
            self.assertEqual(task["Parameters"]["name.$"],"$$.Execution.Name")
            self.assertEqual(task["Parameters"]["start.$"],"$$.Execution.StartTime")
            if stage in {"Send","Inspect","Confirm"}:
                self.assertEqual(task["Catch"],[dict(ErrorEquals=["States.ALL"],ResultPath=None,Next="Pause")])
        with self.assertRaisesRegex(ValueError,"Send/Catch/0/ResultPath"):
            build_stack.check_values({"Definition":flow})

    def test_g5_inline_source_must_preserve_indentation_inside_string_literals(self):
        with self.assertRaisesRegex(ValueError, "unsafe inline indentation"):
            build_stack.inline_handler('body = """first\n    second"""')

    def test_single_use_template_fits_the_full_range_list_and_preserves_guest_bytes(self):
        ranges = [f"123.123.123.{100+n}/32" for n in range(48)]
        raw = build_stack.encode(dict(PLAN, s3=ranges))
        self.assertLessEqual(len(raw), 51200)
        resources = json.loads(raw)["Resources"]
        self.assertEqual([r["CidrIp"] for r in resources["Group"]["Properties"]["SecurityGroupEgress"]], ranges)
        code = resources["Sender"]["Properties"]["Code"]["ZipFile"]
        ns = {}
        exec(compile(code, "sender.py", "exec"), ns)
        script = (build_stack.HERE/"guest.ps1").read_text(encoding="ascii")
        self.assertEqual(ns["GUEST"], script)
        payload = ns["parameters"](EXPIRES, ENV)
        self.assertEqual(payload, launch.parameters(EXPIRES, ENV, script))
        self.assertLess(len(payload["UserData"]), 16384)
        body=yaml.safe_load(unpack_user_data(payload["UserData"]))["tasks"][0]["inputs"][0]["content"]
        expected=script.replace("@DEADLINE@",str(EXPIRES))
        for name in ("ATTEMPT","DIGEST","BUCKET","AMI","ADDRESS"):
            expected=expected.replace("@"+name+"@",ENV[name])
        self.assertEqual(body,expected)

    def test_no_relaunch_on_unknown_and_two_clean_reads(self):
        flow = json.loads(self.r["Flow"]["Properties"]["DefinitionString"])
        states = flow["States"]
        self.assertEqual(flow["TimeoutSeconds"],1800)
        self.assertEqual(states["Select"]["Choices"][1]["And"][1]["StringEquals"],PLAN["token"])
        self.assertNotIn("Retry",states["Send"])
        self.assertEqual(states["Send"]["Catch"][0]["Next"],"Pause")
        self.assertEqual(states["Confirm"]["Catch"][0]["Next"],"Pause")
        self.assertGreaterEqual(states["WaitAgain"]["Seconds"],30)
        self.assertEqual(states["First"]["Choices"][0]["Next"],"WaitAgain")
        self.assertEqual(states["Second"]["Choices"][0]["Next"],"Recovered")
        self.assertNotIn('"Next": "Send"',json.dumps({k:v for k,v in states.items() if k!="Select"}))


class Contract(unittest.TestCase):
    def setUp(self):
        for p in (patch.dict(os.environ,ENV,clear=True), patch.object(time,"time",return_value=NOW+2),
                  patch.object(socket.socket,"connect",side_effect=AssertionError("offline"))):
            p.start()
            self.addCleanup(p.stop)
        ns = {}
        code = build_stack.make(PLAN)["Resources"]["Sender"]["Properties"]["Code"]["ZipFile"]
        exec(compile(code,"sender.py","exec"),ns)
        guest = patch.object(launch,"GUEST",ns["GUEST"])
        guest.start()
        self.addCleanup(guest.stop)
        self.sdk = boto3.Session(aws_access_key_id="fixture",aws_secret_access_key="fixture",
                                 aws_session_token="fixture",region_name=build_stack.REGION)

    def test_sdk_accepts_only_one_pinned_window(self):
        args = launch.parameters(EXPIRES)
        shape = self.sdk._session.get_service_model("ec2").operation_model("RunInstances").input_shape
        validate_parameters(sdk_parameters(args),shape)
        self.assertEqual(args["MinCount"],1)
        self.assertEqual(args["MaxCount"],1)
        self.assertEqual(args["ClientToken"],PLAN["token"])
        self.assertEqual(args["CreditSpecification"],{"CpuCredits":"standard"})
        self.assertNotIn("InstanceMarketOptions",args)
        self.assertNotIn("KeyName",args)
        self.assertNotIn("IamInstanceProfile",args)
        self.assertFalse(args["NetworkInterfaces"][0]["AssociatePublicIpAddress"])
        self.assertTrue(args["BlockDeviceMappings"][0]["Ebs"]["DeleteOnTermination"])
        self.assertTrue(args["BlockDeviceMappings"][0]["Ebs"]["Encrypted"])
        data=unpack_user_data(args["UserData"])
        self.assertIn(PLAN["kit"],data)
        for marker in ("@DEADLINE@", "@ADDRESS@", "@BUCKET@", "@AMI@", "@DIGEST@", "@ATTEMPT@", "<persist>"):
            self.assertNotIn(marker,data)
        self.assertLess(len(args["UserData"]),16384)
        task,=yaml.safe_load(data)["tasks"]
        self.assertEqual(task["task"],"executeScript")
        script,=task["inputs"]
        self.assertEqual((script["runAs"],script["frequency"],script["type"]),("localSystem","once","powershell"))
        self.assertNotIn("X-Amz-Signature",script["content"])
        self.assertIn("x-amz-meta-return",script["content"])
        self.assertIn("Headers.Add('If-None-Match','*')",script["content"])
        self.assertIn("$put.AllowAutoRedirect=$false",script["content"])

    def test_sdk_encodes_exactly_one_deterministic_zip_without_sending_any_request(self):
        client=self.sdk.client("ec2")
        args=launch.parameters(EXPIRES)
        self.assertEqual(args,launch.parameters(EXPIRES))
        def inspect(request,**kwargs):
            body=request.body if isinstance(request.body,str) else request.body.decode("ascii")
            encoded,=parse_qs(body)["UserData"]
            self.assertEqual(base64.b64decode(encoded,validate=True),args["UserData"])
            raise RuntimeError("offline interception")
        client.meta.events.register("before-send.ec2.RunInstances",inspect)
        with self.assertRaisesRegex(RuntimeError,"offline interception"):
            client.run_instances(DryRun=True,**args)

    def test_oversized_compressed_guest_is_rejected_before_the_probe(self):
        noise = random.Random(50).randbytes(20000).hex()
        with self.assertRaisesRegex(ValueError, "preflight"):
            launch.parameters(EXPIRES, ENV, noise)

    def test_cap_expiry_budget_and_month(self):
        launch.fresh(REQUEST,NOW+899)
        launch.fresh(dict(REQUEST,reserved=500,committed=2500),NOW)
        for change in [dict(issued=NOW-900),dict(issued=NOW+1),dict(reserved=501),dict(reserved=0),
                       dict(reserved=True),dict(committed=2901),dict(committed=-1),dict(kit="wrong"),
                       dict(slot="anything"),dict(month="2026-12")]:
            with self.assertRaises(ValueError):
                launch.fresh(dict(REQUEST,**change),NOW)
        end = int(datetime(2027,1,31,14,50,tzinfo=timezone.utc).timestamp())
        with self.assertRaises(ValueError):
            launch.fresh(dict(REQUEST,issued=end),end)

    def test_image_license_isolation_and_route_drift(self):
        ec=MagicMock()
        image=dict(ImageId=AMI,State="available",Public=True,Platform="windows",
                   UsageOperation="RunInstances:0002",Architecture="x86_64",VirtualizationType="hvm",
                   Name="Windows_Server-2022-Japanese-Full-Base-2026.12.15",ImageType="machine",
                   PlatformDetails="Windows",RootDeviceName="/dev/sda1",RootDeviceType="ebs",EnaSupport=True,
                   DeprecationTime="2028-12-31T00:00:00.000Z",
                   BlockDeviceMappings=[dict(DeviceName="/dev/sda1",Ebs={"VolumeSize":30,"SnapshotId":"snap-0123"})])
        net=dict(OwnerId=OWNER,AvailabilityZone=PLAN["zone"],State="available",VpcId=VPC,
                 MapPublicIpOnLaunch=False,AssignIpv6AddressOnCreation=False,AvailableIpAddressCount=9)
        group=dict(OwnerId=OWNER,VpcId=VPC,IpPermissions=[],IpPermissionsEgress=[dict(IpProtocol="tcp",
                   FromPort=443,ToPort=443,IpRanges=[{"CidrIp":ENV["RANGES"]}])])
        routes=dict(VpcId=VPC,RouteTableId="rtb-demo",
                    Routes=[dict(GatewayId=g,State="active") for g in ["local",EP]])
        endpoint=dict(State="available",VpcId=VPC,VpcEndpointType="Gateway",
                      ServiceName="com.amazonaws.ap-northeast-1.s3",RouteTableIds=["rtb-demo"])
        ec.describe_images.return_value={"Images":[image]}
        ec.describe_subnets.return_value={"Subnets":[net]}
        ec.describe_security_groups.return_value={"SecurityGroups":[group]}
        ec.describe_route_tables.return_value={"RouteTables":[routes]}
        ec.describe_vpc_endpoints.return_value={"VpcEndpoints":[endpoint]}
        ec.describe_instance_type_offerings.return_value={"InstanceTypeOfferings":[{}]}
        launch.check_catalog(ec)
        for row,key,bad in [(image,"Name","Windows_Server-2022-Japanese-Core-Base-2026.12.15"),
                (image,"DeprecationTime",CLOCK.isoformat()),(image,"PlatformDetails","Windows with SQL Server"),
                (image,"BlockDeviceMappings",2*image["BlockDeviceMappings"]),
                (image["BlockDeviceMappings"][0]["Ebs"],"VolumeSize",51),
                (net,"VpcId","other"),(net,"MapPublicIpOnLaunch",True),(group,"IpPermissions",[{}]),
                (group["IpPermissionsEgress"][0],"IpRanges",[{"CidrIp":"0.0.0.0/0"}]),
                (routes,"Routes",routes["Routes"]+[{"GatewayId":"igw","State":"active"}]),
                (endpoint,"State","failed"),(endpoint,"RouteTableIds",["rtb-other"])]:
            with patch.dict(row,{key:bad}),self.assertRaises(ValueError):
                launch.check_catalog(ec)
        service=self.sdk._session.get_service_model("ec2")
        for call in ec.method_calls:
            operation="".join(part.title() for part in call[0].split("_"))
            validate_parameters(call.kwargs,service.operation_model(operation).input_shape)
            validate_parameters(getattr(ec,call[0]).return_value,service.operation_model(operation).output_shape)

    def test_recovery_policy_simulation_and_exact_session_targets(self):
        iam,sts=MagicMock(),MagicMock()
        def simulate(**values):
            context={v["ContextKeyName"]:v["ContextKeyValues"][0] for v in values["ContextEntries"]}
            verdict="allowed" if context["aws:ResourceTag/Attempt"]==PLAN["token"] else "implicitDeny"
            return dict(EvaluationResults=[dict(EvalDecision=verdict)])
        iam.simulate_principal_policy.side_effect=simulate
        sts.assume_role.return_value={"Credentials":dict(AccessKeyId="fixture",SecretAccessKey="fixture",SessionToken="fixture")}
        with patch.object(boto3,"client",side_effect=lambda svc,**kw:{"iam":iam,"sts":sts,"ec2":MagicMock()}[svc]):
            watch.inspect_access(EXPIRES)
        self.assertEqual(iam.simulate_principal_policy.call_count,4)
        for simulation in iam.simulate_principal_policy.call_args_list:
            self.assertEqual(simulation.kwargs["PolicySourceArn"],ENV["REAPER"])
            validate_parameters(simulation.kwargs,
                self.sdk._session.get_service_model("iam").operation_model("SimulatePrincipalPolicy").input_shape)
        role=sts.assume_role.call_args.kwargs
        validate_parameters(role,self.sdk._session.get_service_model("sts").operation_model("AssumeRole").input_shape)
        self.assertNotIn("*",role["Policy"])
        self.assertEqual(role["DurationSeconds"],900)
        self.assertEqual(role["RoleArn"],ENV["REAPER"])

    def test_tag_query_requires_all_pages(self):
        ec=MagicMock()
        ec.describe_volumes.side_effect=[dict(Volumes=[],NextToken="part2"),dict(Volumes=[dict(VolumeId=DISK)])]
        self.assertEqual(watch.matches(ec.describe_volumes,"Volumes","tag:Attempt",PLAN["token"]),[{"VolumeId":DISK}])
        ec.describe_volumes.side_effect=None
        ec.describe_volumes.return_value={"Volumes":[],"NextToken":"same"}
        with self.assertRaises(ValueError):
            watch.matches(ec.describe_volumes,"Volumes","tag:Attempt",PLAN["token"])

    def test_probe_denial_and_dropped_launch_response(self):
        for mode in ("probe","wrong role","wrong name","stale heartbeat","lost response","second execution"):
            with self.subTest(mode=mode):
                ec,db,s3 = MagicMock(),MagicMock(),MagicMock()
                codes = [fault("DryRunOperation"),fault("UnauthorizedOperation"),TimeoutError()]
                if mode == "wrong role":
                    codes[0] = fault("UnauthorizedOperation")
                if mode == "second execution":
                    db.put_item.side_effect = fault("ConditionalCheckFailedException")
                ec.run_instances.side_effect = codes
                s3.head_object.return_value = dict(ContentLength=PLAN["size"],
                    ChecksumSHA256=base64.b64encode(bytes.fromhex(PLAN["kit"])).decode())
                db.get_item.return_value = {"Item":{"value":{"S":"active"},
                    "at":{"N":str(NOW-61 if mode=="stale heartbeat" else NOW)}}}
                event = dict(EVENT, name="bad" if mode=="wrong name" else PLAN["token"],
                             mode="probe" if mode=="probe" else "run")
                with patch.object(launch,"check_catalog"),patch.object(boto3,"client",
                        side_effect=lambda svc,**_:{"ec2":ec,"dynamodb":db,"s3":s3}[svc]):
                    if mode=="probe":
                        self.assertEqual(launch.handle(event,CONTEXT),{"dry":"passed"})
                        db.put_item.assert_not_called()
                    else:
                        with self.assertRaises((ValueError, ClientError, TimeoutError)):
                            launch.handle(event,CONTEXT)
                actual = [call for call in ec.run_instances.call_args_list if not call.kwargs.get("DryRun")]
                self.assertEqual(len(actual),int(mode=="lost response"))
                if actual:
                    self.assertEqual(db.put_item.call_args.kwargs["ConditionExpression"],"attribute_not_exists(k)")

    def inventory(self):
        tags = launch.parameters(EXPIRES)["TagSpecifications"][0]["Tags"]
        ids = {"vm":VM,"disk":DISK,"nic":NIC}
        vm = dict(InstanceId=VM,ClientToken=PLAN["token"],ImageId=AMI,InstanceType="t3.medium",
            Placement=dict(AvailabilityZone=PLAN["zone"]),Platform="windows",State=dict(Name="running"),
            SubnetId=SUB,VpcId=VPC,PrivateIpAddress=ENV["ADDRESS"],MetadataOptions=dict(HttpTokens="required"),
            UsageOperation="RunInstances:0002",RootDeviceName="/dev/sda1",NetworkInterfaces=[dict(NetworkInterfaceId=NIC)],
            BlockDeviceMappings=[dict(DeviceName="/dev/sda1",Ebs=dict(VolumeId=DISK,DeleteOnTermination=True))],Tags=tags)
        disk = dict(Tags=tags,Encrypted=True,VolumeId=DISK,VolumeType="gp3",Size=50,Iops=3000,Throughput=125,
            AvailabilityZone=PLAN["zone"],Attachments=[dict(VolumeId=DISK,InstanceId=VM,DeleteOnTermination=True)])
        nic = dict(TagSet=tags,NetworkInterfaceId=NIC,SubnetId=SUB,VpcId=VPC,OwnerId=OWNER,PrivateIpAddresses=[{}],
            Groups=[dict(GroupId=SG)],PrivateIpAddress=ENV["ADDRESS"],
            Attachment=dict(DeviceIndex=0,InstanceId=VM,DeleteOnTermination=True))
        ec = MagicMock()
        ec.describe_instances.return_value = dict(Reservations=[dict(OwnerId=OWNER,Instances=[vm])])
        ec.describe_volumes.return_value = dict(Volumes=[disk])
        ec.describe_network_interfaces.return_value = dict(NetworkInterfaces=[nic])
        ec.describe_addresses.return_value = dict(Addresses=[])
        ec.describe_snapshots.return_value = dict(Snapshots=[])
        return ec,vm,disk,nic,ids

    def test_ec2_inventory_matches_sdk_and_enforces_network_interface_tag_set(self):
        ec,vm,disk,nic,ids = self.inventory()
        self.assertEqual(watch.scan(ec,EXPIRES,None),("live",ids))
        self.assertEqual(watch.scan(ec,EXPIRES,ids),("live",ids))
        service=self.sdk._session.get_service_model("ec2")
        for call in ec.method_calls:
            operation="".join(part.title() for part in call[0].split("_"))
            model=service.operation_model(operation)
            validate_parameters(call.kwargs,model.input_shape)
            validate_parameters(getattr(ec,call[0]).return_value,model.output_shape)
        tags=nic.pop("TagSet")
        for changes in ({"Tags":tags},{"TagSet":[]},{"TagSet":tags+[tags[0]]},
                        {"TagSet":[dict(t,Value="other") if t["Key"]=="Attempt" else t for t in tags]}):
            with self.subTest(changes=changes),patch.dict(nic,changes),self.assertRaises(ValueError):
                watch.scan(ec,EXPIRES,ids)

    def test_only_tagged_ids_and_observed_termination(self):
        ec,vm,disk,nic,ids = self.inventory()
        self.assertEqual(watch.scan(ec,EXPIRES,None),("live",ids))
        self.assertEqual(watch.scan(ec,EXPIRES,ids),("live",ids))
        for row,key,bad in [(vm,"ClientToken","different"),(vm,"PublicIpAddress","203.0.113.5"),
                (vm,"ImageId","other"),(disk,"Tags",[]),(disk,"VolumeId","other"),(nic,"Groups",[]),
                (ids,"nic","eni-other"),(nic["Attachment"],"DeviceIndex",1)]:
            with patch.dict(row,{key:bad}),self.assertRaises(ValueError):
                watch.scan(ec,EXPIRES,ids)
        vm["State"]["Name"]="terminated"
        disk.update(State="available",Attachments=[])
        ec.describe_network_interfaces.return_value={"NetworkInterfaces":[]}
        self.assertEqual(watch.scan(ec,EXPIRES,ids),("orphan",ids))
        ec.describe_volumes.return_value={"Volumes":[]}
        self.assertEqual(watch.scan(ec,EXPIRES,ids),("empty",ids))
        ec.describe_instances.return_value={"Reservations":[]}
        self.assertEqual(watch.scan(ec,EXPIRES,ids),("unconfirmed",ids))
        self.assertEqual(watch.scan(ec,EXPIRES,None),("absent",None))

    def check_heartbeat(self, begun, fetched, signal, state="active", verified=True):
        _,_,_,_,ids=self.inventory()
        rows={"sent":{"at":{"N":str(NOW)}},"bound":{"v":{"S":json.dumps(ids)}}}
        if verified:
            rows["verified"]={"v":{"S":"true"}}
        db,kill=MagicMock(),MagicMock()
        instant=NOW+begun
        def get(Key,ConsistentRead,**_):
            nonlocal instant
            self.assertTrue(ConsistentRead)
            key=Key["k"]["S"]
            if key=="beat":
                instant=NOW+fetched
                if signal is not None:
                    rows[key]={"value":{"S":state},"at":{"N":str(NOW+signal)}}
            return {"Item":rows.get(key,{})}
        db.get_item.side_effect=get
        db.put_item.side_effect=lambda Item,**_:rows.update({Item["k"]["S"]:Item})
        kill.terminate_instances.side_effect=[fault("DryRunOperation"),{}]
        clock=SimpleNamespace(time=lambda:instant)
        with patch.object(watch,"time",clock),patch.object(watch,"scan",return_value=("live",ids)), \
             patch.object(watch,"narrow",return_value=kill), \
             patch.object(boto3,"client",side_effect=lambda svc,**_:{"ec2":None,"dynamodb":db}[svc]):
            outcome=watch.handle(dict(EVENT,check=False),CONTEXT)["state"]
        self.assertEqual(kill.terminate_instances.call_count,2 if outcome=="terminate" else 0)
        return outcome,rows.get("terminate")

    def test_signal_arriving_during_inventory_keeps_the_bound_trial_alive(self):
        for signal in (177,178,179):
            with self.subTest(signal=signal):
                self.assertEqual(self.check_heartbeat(177,179,signal),("watching",None))
        self.assertEqual(self.check_heartbeat(177,179,120),("watching",None))

    def test_inventory_delay_cannot_extend_the_lease_or_cancel_a_stop(self):
        for args,reason in [((177,179,119),"expired"),((177,179,180),"future"),
                            ((177,179,178,"stop"),"stop"),((177,179,None),"invalid"),
                            ((177,179,178,"active",False),"unverified"),
                            ((1469,1470,1469),"deadline")]:
            with self.subTest(args=args):
                outcome,record=self.check_heartbeat(*args)
                self.assertEqual(outcome,"terminate")
                self.assertEqual(record["reason"]["S"],reason)
                self.assertEqual(int(record["at"]["N"]),NOW+args[1])

    def test_controller_disappears_no_second_termination_after_restart(self):
        _,_,_,_,ids = self.inventory()
        db,kill = MagicMock(),MagicMock()
        rows = dict(sent={"at":{"N":str(NOW)}},bound={"v":{"S":json.dumps(ids)}},verified={"v":{"S":"true"}},
                    beat={"at":{"N":str(NOW)},"value":{"S":"active"}})
        db.get_item.side_effect=lambda Key,**_:{"Item":rows.get(Key["k"]["S"],{})}
        db.put_item.side_effect=lambda Item,**_: rows.update({Item["k"]["S"]:Item})
        kill.terminate_instances.side_effect=[fault("DryRunOperation"),TimeoutError()]
        ev=dict(EVENT,check=False)
        with patch.object(watch,"scan",return_value=("live",ids)), patch.object(watch,"narrow",return_value=kill), \
             patch.object(boto3,"client",side_effect=lambda svc,**_:db if svc=="dynamodb" else None):
            self.assertEqual(watch.handle(ev,CONTEXT)["state"],"watching")
            rows["beat"]["at"]["N"]=str(NOW-59)
            with self.assertRaises(TimeoutError):
                watch.handle(ev,CONTEXT)
            self.assertEqual(watch.handle(ev,CONTEXT)["state"],"pending")
            self.assertEqual(kill.terminate_instances.call_count,2)
            self.assertEqual(kill.terminate_instances.call_args.kwargs,{"InstanceIds":[VM]})

    def test_lost_creation_then_new_observer_and_detached_disk(self):
        """The actual sender and observer must cooperate using only the persisted ledger."""
        ec,vm,disk,nic,ids=self.inventory()
        db,s3,reaper=MagicMock(),MagicMock(),MagicMock()
        rows={"beat":{"at":{"N":str(NOW)},"value":{"S":"active"}}}
        def record(TableName,Item,ConditionExpression):
            self.assertEqual(TableName,ENV["TABLE"])
            self.assertEqual(ConditionExpression,"attribute_not_exists(k)")
            key=Item["k"]["S"]
            if key in rows:
                raise fault("ConditionalCheckFailedException")
            rows[key]=json.loads(json.dumps(Item))
        db.put_item.side_effect=record
        db.get_item.side_effect=lambda Key,**_:{"Item":rows.get(Key["k"]["S"],{})}
        s3.head_object.return_value=dict(ContentLength=PLAN["size"],
            ChecksumSHA256=base64.b64encode(bytes.fromhex(PLAN["kit"])).decode())
        ec.run_instances.side_effect=[fault("DryRunOperation"),fault("UnauthorizedOperation"),TimeoutError()]
        reaper.terminate_instances.side_effect=[fault("DryRunOperation"),fault("DryRunOperation"),TimeoutError()]
        reaper.delete_volume.side_effect=[fault("DryRunOperation"),{}]
        step=dict(check=False,name=PLAN["token"],start=EVENT["start"])
        def inspect(second):
            with patch.object(time,"time",return_value=NOW+second):
                return watch.handle(step,CONTEXT)
        with patch.object(launch,"check_catalog"),patch.object(watch,"narrow",return_value=reaper), \
             patch.object(boto3,"client",side_effect=lambda svc,**_:{"dynamodb":db,"s3":s3,"ec2":ec}[svc]):
            with self.assertRaises(TimeoutError):
                launch.handle(EVENT,CONTEXT)
            self.assertEqual(set(rows),{"beat","sent"})
            self.assertEqual(inspect(15),{"state":"watching"})
            self.assertEqual(json.loads(rows["bound"]["v"]["S"]),ids)
            self.assertIn("verified",rows)
            self.assertEqual(inspect(59),{"state":"watching"})
            with self.assertRaises(TimeoutError):
                inspect(60)
            self.assertEqual(inspect(73),{"state":"pending"})
            vm["State"]["Name"]="terminated"
            disk.update(State="available",Attachments=[])
            ec.describe_network_interfaces.return_value={"NetworkInterfaces":[]}
            self.assertEqual(inspect(85),{"state":"delete"})
            self.assertEqual(inspect(98),{"state":"pending"})
            ec.describe_volumes.return_value={"Volumes":[]}
            self.assertEqual(inspect(112),{"state":"empty","at":NOW+112})
            self.assertEqual(inspect(143),{"state":"empty","at":NOW+143})
        self.assertEqual(set(rows),{"beat","sent","bound","verified","terminate","delete"})
        for mock in (ec.run_instances,reaper.terminate_instances,reaper.delete_volume):
            self.assertEqual(sum(not c.kwargs.get("DryRun",False) for c in mock.call_args_list),1)
        self.assertEqual(reaper.terminate_instances.call_args.kwargs,{"InstanceIds":[VM]})
        self.assertEqual(reaper.delete_volume.call_args.kwargs,{"VolumeId":DISK})


if __name__ == "__main__":
    unittest.main()
