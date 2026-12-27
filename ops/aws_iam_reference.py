"""Check draft resource and condition support against the public EC2 reference."""
import requests
from aws_policy_test import load

URL = "https://servicereference.us-east-1.amazonaws.com/v1/ec2/ec2.json"


def many(value):
    return value if isinstance(value, list) else [value]


def check(reference, statements):
    actions = {"ec2:"+a["Name"]: a for a in reference["Actions"]}
    count = 0
    for sid, statement in statements.items():
        for name in many(statement["Action"]):
            action = actions[name]
            types = {r["Name"]: r for r in action.get("Resources", [])}
            for arn in many(statement["Resource"]):
                keys = set(action.get("ActionConditionKeys", [])) | {"aws:RequestedRegion", "aws:CurrentTime"}
                if arn == "*":
                    if types:
                        raise ValueError((sid, "scope required"))
                else:
                    resource = arn.split(":")[-1].split("/")[0]
                    keys.update(types[resource].get("ConditionKeys", []))
                for condition in statement["Condition"].values():
                    for key in condition:
                        if key.startswith(("aws:ResourceTag/", "aws:RequestTag/")):
                            key = key.split("/")[0]+"/${TagKey}"
                        if key not in keys:
                            raise ValueError((sid, name, arn, key))
                count += 1
    return count


if __name__ == "__main__":
    with requests.Session() as session:
        session.trust_env = False
        response = session.get(URL, timeout=20)
        response.raise_for_status()
        reference = response.json()
    print("EC2", reference["Version"], "schema only, no authorization decision")
    for file in ("preflight-policy.json", "launch-policy.draft.json", "recovery-policy.draft.json"):
        print(file, check(reference, load(file)))

