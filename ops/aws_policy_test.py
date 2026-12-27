"""Local invariants for the unbound policy drafts, not an IAM simulator."""
import json
from pathlib import Path
import unittest

IAM = Path(__file__).resolve().parents[1]/"docs/design/aws-iam"
ARN = "arn:aws:ec2:REGION:ACCOUNT_ID:"
TAGS = ["Project","Run","Attempt","Expires"]


def load(name):
    policy = json.loads((IAM/name).read_text(encoding="utf8"))
    rows = policy["Statement"]
    by_id = {row["Sid"]: row for row in rows}
    if len(rows) != len(by_id) or any(set(row)!={"Sid","Effect","Action","Resource","Condition"}
                                      or row["Effect"]!="Allow" for row in rows):
        raise ValueError(name)
    return by_id


class Boundaries(unittest.TestCase):
    def test_launch(self):
        launch = load("launch-policy.draft.json")
        self.assertEqual(set(launch),{"PinnedDependencies","TrialInstance","PrivateInterface",
                                      "BoundedRootDisk","TagAtCreationOnly"})
        self.assertEqual(set(launch["PinnedDependencies"]["Resource"]),
                         {"arn:aws:ec2:REGION::image/AMI_ID",ARN+"subnet/SUBNET_ID",ARN+"security-group/SG_ID"})
        for name, row in launch.items():
            cond = row["Condition"]
            eq = cond["StringEquals"]
            self.assertEqual(eq["aws:RequestedRegion"],"REGION")
            self.assertEqual(cond["DateLessThan"]["aws:CurrentTime"],"CREATE_UNTIL_UTC")
            if name=="TagAtCreationOnly":
                self.assertEqual(row["Action"],"ec2:CreateTags")
                self.assertEqual(eq["ec2:CreateAction"],"RunInstances")
            else:
                self.assertEqual(row["Action"],"ec2:RunInstances")
            if name!="PinnedDependencies":
                self.assertEqual(cond["ForAllValues:StringEquals"]["aws:TagKeys"],TAGS)
                for tag in TAGS:
                    self.assertEqual(eq["aws:RequestTag/"+tag],tag.upper()+"_VALUE")
        instance = launch["TrialInstance"]["Condition"]["StringEquals"]
        self.assertEqual(instance["ec2:InstanceMarketType"],"on-demand")
        self.assertEqual(instance["ec2:MetadataHttpTokens"],"required")
        self.assertEqual(launch["PrivateInterface"]["Condition"]["Bool"]["ec2:AssociatePublicIpAddress"],"false")
        disk = launch["BoundedRootDisk"]["Condition"]
        self.assertEqual(disk["NumericEquals"]["ec2:VolumeSize"],50)
        self.assertEqual(disk["Bool"]["ec2:Encrypted"],"true")

    def test_cleanup(self):
        recovery = load("recovery-policy.draft.json")
        inspect = recovery.pop("InspectRegion")
        self.assertEqual(set(inspect["Action"]),{"ec2:Describe"+name for name in
                         ["Instances","Volumes","Addresses","NetworkInterfaces","Snapshots"]})
        self.assertEqual(len(recovery),2)
        for name,action,resource in [("BoundInstanceOnly","TerminateInstances","instance/INSTANCE_ID"),
                                     ("OrphanedRootOnly","DeleteVolume","volume/ROOT_VOLUME_ID")]:
            row = recovery[name]
            self.assertEqual(row["Action"],"ec2:"+action)
            self.assertEqual(row["Resource"],ARN+resource)
            eq = row["Condition"]["StringEquals"]
            self.assertEqual(eq["aws:RequestedRegion"],"REGION")
            for tag in TAGS:
                self.assertEqual(eq["aws:ResourceTag/"+tag],tag.upper()+"_VALUE")

    def test_existing_role_is_catalog_only(self):
        catalog, = load("preflight-policy.json").values()
        self.assertEqual(set(catalog["Action"]),{"ec2:DescribeInstanceTypes","ec2:DescribeInstanceTypeOfferings"})


if __name__=="__main__":
    unittest.main()
