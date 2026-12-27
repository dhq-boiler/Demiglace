"""Stage the local lab kit only after a matching host-only probe."""
from hashlib import file_digest
from pathlib import Path
import re


def checked_transfer(archive: Path, digest, probe_digest, transfer, inspect, *, temporary_batch=False):
    if not isinstance(probe_digest,str) or not re.fullmatch("[0-9a-f]{64}",probe_digest):
        raise ValueError("Invalid probe pin")
    probe=archive.with_name(archive.stem+"-probe-"+probe_digest[:12]+".ps1")
    if not probe.exists():
        probe=archive.with_name(archive.stem+"-probe.ps1")
    if archive.name!=f"session-lab-{digest[:12]}.zip":
        raise ValueError("Wrong lab kit")
    with probe.open("rb") as stream:
        if file_digest(stream,"sha256").hexdigest()!=probe_digest:
            raise ValueError("Probe mismatch")
    transfer(probe)
    host=inspect(probe.name,probe_digest,True)

    def validate(result,full):
        if (not isinstance(result,dict) or not isinstance(result.get("LogonBinding"),str) or
            not re.fullmatch("[0-9a-f]{64}",result["LogonBinding"]) or
            result.get("KitSpace")!="sufficient" or result.get("ReplaySpace")!="sufficient" or
            result.get("Kit")!=digest[:12] or result.get("KitChecked") is not full or
            result.get("DesktopOwner") is not True or result.get("StandardUser") is not True or
            result.get("RegistrationAttempted") is not False or result.get("Ready") is not full or
            type(result.get("Session")) is not int or result["Session"]<=0 or
            not result.get("WindowsUser") or (full and result.get("Missing")!=[]) or
            result.get("RootAddFile")!="allowed"):
            raise ValueError("Host or kit preflight failed")
        # A separately authorized scope rechecks the actual policy before its temporary grant.
        if temporary_batch is True:
            if (result.get("HostCheck") not in ("batch-not-assigned","rights-unknown") or
                result.get("BatchAllow") not in ("none","unknown-C0000022") or
                result.get("BatchDeny") not in ("none","unknown-C0000022")):
                raise ValueError("Temporary grant precondition changed")
        elif (result.get("HostCheck")!="prerequisites-observed" or
              result.get("BatchAllow")!="matched" or result.get("BatchDeny")!="none"):
            raise ValueError("Check batch policy before transfer")

    validate(host,False)
    with archive.open("rb") as stream:
        if file_digest(stream,"sha256").hexdigest()!=digest:
            raise ValueError("Wrong lab archive")
    transfer(archive)
    result=inspect(probe.name,probe_digest,False)
    validate(result,True)
    for field in ("Session","WindowsUser","LogonBinding","HostCheck","BatchAllow","BatchDeny"):
        if not host.get(field) or result.get(field)!=host[field]:
            raise ValueError("Host changed during staging")
    return result
