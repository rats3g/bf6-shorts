"""The home page with phone access that stays on this PC, for the tests and for trying the phone page in a
browser made as small as a phone: "Use my phone" then makes its server at 127.0.0.1 instead of a home
network address, so no firewall asks and nobody else can reach it.

    BF6_ROOT=<sandbox> python dev/phone_here.py [port [phone's port]]
"""
from __future__ import annotations

import ipaddress
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bf6 import home, phone  # noqa: E402


def here():
    phone.addresses = lambda: ["127.0.0.1"]
    phone.HOME_NETS = [ipaddress.ip_network("127.0.0.0/8")]


if __name__ == "__main__":
    here()
    if len(sys.argv) > 2:
        phone.PORT = int(sys.argv[2])
    home.serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8780, open_browser=False, analyse=False)
