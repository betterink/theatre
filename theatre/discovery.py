import socket
import struct
import time

MDNS = "224.0.0.251", 5353
SERVICE = "_theatre._tcp.local"
PTR, TXT, SRV = 12, 16, 33
JUMPS = 16


def encode(name):
    return b"".join(bytes([len(label)]) + label.encode() for label in name.split(".")) + b"\0"


def read_name(packet, offset):
    """The name at offset, and the offset after it."""
    labels, after = [], None
    for _ in range(JUMPS + 255):
        length = packet[offset]
        if length & 0xC0 == 0xC0:
            after = after or offset + 2
            offset = (length & 0x3F) << 8 | packet[offset + 1]
        elif length == 0:
            return ".".join(labels), after or offset + 1
        else:
            labels.append(packet[offset + 1 : offset + 1 + length].decode())
            offset += 1 + length
    raise ValueError("a name that does not end")


def parse(packet):
    """The name, port, id and busy that a host's answer carries."""
    questions, *counts = struct.unpack_from("!4H", packet, 4)
    offset = 12
    for _ in range(questions):
        offset = read_name(packet, offset)[1] + 4
    found = {}
    for _ in range(sum(counts)):
        owner, offset = read_name(packet, offset)
        kind, _, _, length = struct.unpack_from("!2HIH", packet, offset)
        offset += 10
        data = packet[offset : offset + length]
        if kind == PTR and owner.lower() == SERVICE:
            found["name"] = read_name(packet, offset)[0][: -len(SERVICE) - 1]
        elif kind == SRV:
            found["port"] = struct.unpack_from("!H", data, 4)[0]
        elif kind == TXT:
            while data:
                key, _, value = data[1 : 1 + data[0]].decode().partition("=")
                found[key], data = value, data[1 + data[0] :]
        offset += length
    return {"name": found["name"], "port": found["port"], "id": found["id"], "busy": found["busy"] == "1"}


def browse(wait=1, target=MDNS):
    """The theatre hosts that answer within wait seconds, each with its id, name, address and busy."""
    query = struct.pack("!6H", 0, 0, 1, 0, 0, 0) + encode(SERVICE) + struct.pack("!2H", PTR, 1)
    hosts = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as asking:
        try:
            asking.sendto(query, target)
        except OSError:
            return []
        deadline = time.monotonic() + wait
        while (left := deadline - time.monotonic()) > 0:
            asking.settimeout(left)
            try:
                packet, (address, _) = asking.recvfrom(9000)
                host = parse(packet)
            except TimeoutError:
                break
            except (LookupError, ValueError, struct.error):
                continue
            hosts[host["id"]] = host | {"address": f"{address}:{host.pop('port')}"}
    return list(hosts.values())
