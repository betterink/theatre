import json
import socket
import sys

from theatre.tablet import USB, save_settings, settings

PORT = 8432
PROTOCOL = 1
PING = 5


class Host:
    """A connection to the theatre host on the tablet. The app it opened closes with it."""

    def __init__(self, address, timeout=5):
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
        """Tells the host that this side is alive. True once the app has closed."""
        try:
            self.socket.sendall(b"\n")
            self.socket.settimeout(wait)
            return self.socket.recv(1, socket.MSG_PEEK) == b""
        except TimeoutError:
            return False
        except OSError:
            return True

    def close(self):
        self.replies.close()
        self.socket.close()


def pair(address, read=input):
    address = address or USB
    try:
        host = Host(address)
    except OSError as error:
        sys.exit(f"no theatre host at {address} ({error}). Start it on the tablet with: theatre host")
    try:
        token = host.ask(pair=read("Code shown on the tablet: ").strip())["token"]
    finally:
        host.close()
    save_settings(host=address, token=token)
    print(f"paired with {address}")


def paired_host():
    """The paired tablet's host, or None when there is none or it is not running."""
    saved = settings()
    if "token" not in saved:
        return None
    try:
        return Host(saved["host"], timeout=2)
    except OSError:
        return None


def open_app(host, url, session):
    host.ask(token=settings()["token"], open=url, session=session)
