"""Create-only transfer of synthetic WPF evidence over a local duplex pipe."""
from hashlib import sha256
from os.path import samestat
import stat
from struct import Struct
from time import monotonic

import azure_wpf


RECEIPT_LIMIT = 4096
OBJECTS = (("movie", b"M", "capture.mp4", azure_wpf.SIZE),
           ("receipt", b"R", "evidence.json", RECEIPT_LIMIT))
HEADER = Struct("!c32s32s32s")
TIMEOUT = 10
ACK_WAIT = 1.5
ACKS = {b"M": b"C", b"R": b"R"}
REJECTED = b"X"


class FixtureError(ValueError):
    """The transfer could not establish a complete, valid archive."""


def _remaining(deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise FixtureError("Evidence transfer timed out")
    return remaining


def _receive_bytes(channel, limit, deadline):
    if not channel.poll(_remaining(deadline)):
        raise FixtureError("Evidence transfer timed out")
    # A readable pipe can still take time to deliver the whole message.
    _remaining(deadline)
    packet = channel.recv_bytes(limit)
    _remaining(deadline)
    return packet


def _digest(data):
    return sha256(data).digest()


def check_pair(archive):
    entry = archive.lstat()
    if (not stat.S_ISDIR(entry.st_mode) or
            getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
            {p.name for p in archive.iterdir()} != {filename for _, _, filename, _ in OBJECTS}):
        raise FixtureError("Unexpected recording archive")


def _discard_partial(archive, directory, created):
    # A colliding file or a replacement directory must never be deleted as part of this attempt.
    if not samestat(directory, archive.lstat()):
        raise FixtureError("Different archive during cleanup")
    for path, entry, digest in created:
        if samestat(entry, path.lstat()) and _digest(azure_wpf.read_file(path, entry.st_size)) == digest:
            path.unlink()
    archive.rmdir()


def _packet(tag, identity, pin, data):
    return HEADER.pack(tag, identity, pin, _digest(data)) + data


def _unpack(packet, tag, identity, pin):
    if len(packet) <= HEADER.size:
        raise FixtureError("Invalid create request")
    stated_tag, stated_identity, stated_pin, stated_hash = HEADER.unpack_from(packet)
    data = packet[HEADER.size:]
    if (stated_tag != tag or stated_identity != identity or stated_hash != _digest(data) or
            (pin is not None and pin != stated_pin)):
        raise FixtureError("Invalid create request")
    return stated_pin, data


def upload(channel, source, binding, pin):
    """Send the two approved files once each and return their acknowledgments."""
    try:
        entry = source.lstat()
        if not stat.S_ISDIR(entry.st_mode) or (
                getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise FixtureError("Invalid evidence source")
        receipt = azure_wpf.read_archive(source, binding, pin, decode=False)
        identity = _digest(azure_wpf.encode(binding))
        movie = azure_wpf.read_file(source / "capture.mp4", azure_wpf.SIZE)
        raw = azure_wpf.read_file(source / "evidence.json", RECEIPT_LIMIT)
        if sha256(movie).hexdigest() != receipt["movie"]["sha256"] or sha256(raw).hexdigest() != pin:
            raise FixtureError("Evidence changed before upload")

        statuses = []
        deadline = monotonic() + TIMEOUT
        for (_, tag, _, _), data in zip(OBJECTS, (movie, raw)):
            packet = _packet(tag, identity, bytes.fromhex(pin), data)
            _remaining(deadline)
            channel.send_bytes(packet)
            # A late confirmation for the movie must never acknowledge the receipt.
            if not channel.poll(min(ACK_WAIT, _remaining(deadline))):
                _remaining(deadline)
                statuses.append("unknown")
                continue
            _remaining(deadline)
            if channel.recv_bytes(1) != ACKS[tag]:
                raise FixtureError("Create request was rejected")
            _remaining(deadline)
            statuses.append("created")
        return statuses
    except (OSError, EOFError, ValueError, TypeError, KeyError, RecursionError):
        raise FixtureError("Synthetic evidence upload failed") from None


def receive(channel, archive, binding, *, lose_ack=None):
    """Create and verify a new archive, returning its receipt pin and acknowledgments."""
    if lose_ack not in (None, "movie", "receipt"):
        raise FixtureError("Invalid acknowledgment simulation")
    directory = None
    created = []
    verified = False
    reply_started = False
    try:
        identity = _digest(azure_wpf.encode(binding))
        deadline = monotonic() + TIMEOUT
        pin = None
        statuses = []
        for name, tag, filename, limit in OBJECTS:
            reply_started = False
            packet = _receive_bytes(channel, HEADER.size + limit, deadline)
            pin, data = _unpack(packet, tag, identity, pin)
            _remaining(deadline)
            if name == "movie":
                if len(data) != limit:
                    raise FixtureError("Invalid movie size")
                archive.mkdir()
                directory = archive.lstat()
            elif _digest(data) != pin:
                raise FixtureError("Invalid receipt pin")
            path = archive / filename
            _remaining(deadline)
            azure_wpf.write_once(path, data)
            created.append((path, path.lstat(), _digest(data)))
            if name == "receipt":
                check_pair(archive)
                azure_wpf.read_archive(archive, binding, pin.hex(), decode=False)
                verified = True
            _remaining(deadline)
            if lose_ack == name:
                statuses.append("unknown")
            else:
                # A failed send may already have delivered its byte. Never follow it with a second answer.
                reply_started = True
                channel.send_bytes(ACKS[tag])
                _remaining(deadline)
                statuses.append("created")
        return pin.hex(), statuses
    except (OSError, EOFError, ValueError, TypeError, KeyError, RecursionError):
        if directory is not None and not verified:
            try:
                _discard_partial(archive, directory, created)
            except (OSError, ValueError):
                if not reply_started:
                    _reject(channel)
                raise FixtureError("Incomplete archive cleanup failed") from None
        if not reply_started:
            _reject(channel)
        raise FixtureError("Synthetic evidence receive failed") from None


def _reject(channel):
    try:
        channel.send_bytes(REJECTED)
    except (OSError, ValueError):
        pass
