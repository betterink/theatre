import contextlib
import hmac
import json
import socket
import sys

from theatre import discovery
from theatre.tablet import USB, save_settings, settings

PORT = 8432
PROTOCOL = 2
PING = 5


class Host:
    """A connection to the theatre host on the tablet. The app it opened closes with it."""

    def __init__(self, address, timeout=5, token=None):
        self.token = token
        host, _, port = address.partition(":")
        self.socket = socket.create_connection((host, int(port or PORT)), timeout)
        self.address = self.socket.getsockname()[0]
        self.replies = self.socket.makefile("rb")

    def ask(self, **request):
        self.socket.sendall(json.dumps({"protocol": PROTOCOL, **request}).encode() + b"\n")
        reply = json.loads(self.replies.readline() or b'{"error": "the host closed the connection"}')
        if error := reply.get("error"):
            sys.exit(f"tablet: {error}")
        return reply

    def closed(self, wait=PING):
        """Tells the host that this side is alive. True once the host has closed the connection."""
        try:
            self.socket.sendall(b"\n")
            self.socket.settimeout(wait)
            return self.socket.recv(4096) == b""
        except TimeoutError:
            return False
        except OSError:
            return True

    def close(self):
        self.replies.close()
        self.socket.close()


def remember(tablet, address, token):
    save_settings(tablets=settings().get("tablets", {}) | {tablet: {"host": address, "token": token}})


def enter_code(host, address, read):
    reply = host.ask(pair=read("Code shown on the tablet: ").strip())
    host.token = reply["token"]
    remember(reply["id"], address, host.token)


def pick(found, read, otherwise):
    """The host that the user picks from a numbered list, or None for an empty answer."""
    saved = settings().get("tablets", {})
    for number, host in enumerate(found, 1):
        state = ["paired" if host["id"] in saved else "new"] + ["in use"] * host["busy"]
        print(f"  {number}. {host['name']}  {host['address']}  {', '.join(state)}", file=sys.stderr)
    answer = read(f"Tablet [1-{len(found)}], or Enter {otherwise}: ").strip()
    if not answer:
        return None
    if not answer.isdigit() or not 1 <= int(answer) <= len(found):
        sys.exit(f"no tablet {answer} in the list")
    return found[int(answer) - 1]


def pair(address, read=input):
    if not address:
        found = discovery.browse()
        chosen = found[0] if len(found) == 1 else pick(found, read, "for the one on USB") if found else None
        address = chosen["address"] if chosen else USB
    try:
        host = Host(address)
    except OSError as error:
        sys.exit(f"no theatre host at {address} ({error}). Start it on the tablet with: theatre host")
    with contextlib.closing(host):
        enter_code(host, address, read)
    print(f"paired with {address}")


def choose(device=None, read=None):
    """A connection to the host that opens the app, or None to run the app without one.

    A paired tablet is used without asking. read asks the user about others; without it nobody is asked.
    """
    if not device and (host := paired_host()):
        return host
    saved = settings().get("tablets", {})
    found = [host for host in discovery.browse() if not device or device in (host["name"], host["id"])]
    paired = [host for host in found if host["id"] in saved]
    if device and not found:
        sys.exit(f"no tablet {device} on this network")
    if len(paired) == 1:
        chosen = paired[0]
    elif len(paired) > 1 and not read:
        sys.exit("several paired tablets; name one with --device: " + ", ".join(host["name"] for host in paired))
    elif device and not read:
        sys.exit(f"{device} is not paired; run: theatre pair {found[0]['address']}")
    elif not found or not read:
        return None
    else:
        print("Tablets on this network:", file=sys.stderr)
        chosen = pick(found, read, "to use ssh")
    if not chosen:
        return None
    try:
        host = Host(chosen["address"], token=saved.get(chosen["id"], {}).get("token"))
    except OSError as error:
        sys.exit(f"cannot reach {chosen['name']} at {chosen['address']} ({error})")
    try:
        if host.token:
            remember(chosen["id"], chosen["address"], host.token)
        else:
            enter_code(host, chosen["address"], read)
    except BaseException:
        host.close()
        raise
    return host


def paired_host():
    """The host of a paired tablet, or None when there is none or none is running."""
    for tablet in settings().get("tablets", {}).values():
        with contextlib.suppress(OSError):
            return Host(tablet["host"], timeout=2, token=tablet["token"])
    return None


def proof(token, nonce, url, session, app):
    message = "\n".join((nonce, url, session, app)).encode()
    return hmac.new(bytes.fromhex(token), message, "sha256").hexdigest()


def open_app(host, url, session, app, offer=False):
    """app: the JSON text that describes the project to the host. offer: list it on the launcher instead."""
    nonce = host.ask(challenge=True)["nonce"]
    host.ask(open=url, session=session, app=app, offer=offer, proof=proof(host.token, nonce, url, session, app))
