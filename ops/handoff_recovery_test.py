"""Exercise a private copy of an existing synthetic loopback supervisor record."""
import hashlib
import json
import sys
from uuid import UUID

from handoff_supervisor import private_store, recover, roots


def check_copy(store):
    original, receipt = roots(store)
    raw = (original/"context.json").read_bytes()
    assert hashlib.sha256(raw).digest()==(receipt/"context.sha256").read_bytes()
    ctx = json.loads(raw)
    binding = dict(project=ctx["Project"],attempt=ctx["Attempt"],run=ctx["Run"],
                   rehearsalQuote=ctx["Quote"],provider=ctx["Provider"])
    stem = UUID(ctx["Attempt"]).hex
    with private_store() as copy:
        folder, proof = roots(copy)
        ctx["Store"] = copy
        descriptor = json.dumps(ctx).encode()
        (folder/"context.json").write_bytes(descriptor)
        (proof/"context.sha256").write_bytes(hashlib.sha256(descriptor).digest())
        for suffix in (".json", ".json.once"):
            (folder/(stem+suffix)).write_bytes((original/(stem+suffix)).read_bytes())
        (proof/(stem+".sha256")).write_bytes((receipt/(stem+".sha256")).read_bytes())
        expected = recover(copy,binding)
        assert expected
        for path in (folder/"context.json",proof/"context.sha256",folder/(stem+".json"),
                     proof/(stem+".sha256"),folder/(stem+".json.once")):
            content = path.read_bytes()
            path.unlink()
            assert recover(copy,binding) is None, path.suffix
            path.write_bytes(content)
            assert recover(copy,binding)==expected
        for path in (folder/"context.json",folder/(stem+".json")):
            content = path.read_bytes()
            path.write_bytes(content+b" ")
            assert recover(copy,binding) is None
            path.write_bytes(content)
        assert recover(copy,binding)==expected
        print("PASS",ctx["Provider"],"five missing files, two altered files and repeat recovery")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    check_copy(sys.argv[1])
