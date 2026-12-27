"""Dedicated, independently retained witness for a single immutable AWS trial."""
from contextlib import closing
import hashlib
import http.client
import json
import ssl

from dispatch_witness import ZERO, initialize, lookup


def head(lease, phase):
    payload = json.dumps(["aws-recovery-v1", lease, phase], sort_keys=True, allow_nan=False,
                         separators=(",", ":")).encode("ascii")
    return hashlib.sha256(payload).hexdigest().upper().encode("ascii")


def provision(folder, lease):
    """Run once on the witness host before first use. Never provision on restore."""
    path = folder / "history.db"
    initialize(path)
    initial = head(lease, "bound")
    if lookup(path, ZERO.encode()+initial) != initial:
        raise RuntimeError("witness not bound")


class ReclaimWitness:
    def __init__(self, host, port, identity, peer):
        self.host, self.port = host, port
        public = peer.read_text(encoding="ascii")
        self.pin = ssl.PEM_cert_to_DER_cert(public)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.load_verify_locations(cadata=public)
        self.context.load_cert_chain(identity)

    def request(self, packet=None):
        with closing(http.client.HTTPSConnection(self.host, self.port, timeout=3, context=self.context)) as conn:
            conn.connect()
            if conn.sock.getpeercert(binary_form=True) != self.pin:
                raise ValueError("unexpected witness")
            if packet is None:
                conn.request("GET", "/v1/head")
            else:
                conn.request("POST", "/v1/advance", body=packet)
            with conn.getresponse() as response:
                if response.status == 409 and packet is not None:
                    return None
                if (response.status != (200 if packet is None else 201)
                        or response.getheader("Content-Length") != "64" or response.chunked):
                    raise ValueError("invalid witness receipt")
                return response.read(64)


class WitnessPair:
    """One reservation must be durably accepted in both independent restore domains."""
    phases = ("bound", "Terminate", "DeleteDisk")

    def __init__(self, first, second):
        if first.pin == second.pin or (first.host, first.port) == (second.host, second.port):
            raise ValueError("distinct witnesses required")
        self.first, self.second = first, second

    def inspect(self, lease):
        phases = {head(lease, phase):phase for phase in self.phases}
        return tuple(phases.get(peer.request()) for peer in (self.first, self.second))

    def claim(self, lease, action):
        if action not in ("Terminate", "DeleteDisk"):
            raise ValueError("unknown recovery operation")
        first, second = self.inspect(lease)
        if first != second or first is None or self.phases.index(first) >= self.phases.index(action):
            return False
        target = head(lease, action)
        change = head(lease, first) + target
        # A partial reservation blocks new sends, including retries from an older backup.
        if self.first.request(change) != target or self.second.request(change) != target:
            return False
        return self.inspect(lease) == (action, action)

    def reconcile(self, lease):
        """Explicit maintenance only. Consume the missing reservation without granting a send."""
        first, second = self.inspect(lease)
        if first is None or second is None:
            raise ValueError("unrecognized lease history")
        if first == second:
            return first
        if self.phases.index(first) < self.phases.index(second):
            lagging, old, new = self.first, first, second
        else:
            lagging, old, new = self.second, second, first
        target = head(lease, new)
        if lagging.request(head(lease, old)+target) != target or self.inspect(lease) != (new, new):
            raise RuntimeError("history changed during reconciliation")
        return new
