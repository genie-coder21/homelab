#!/usr/bin/env python3
"""Read dnsmasq's DHCP log lines on stdin and list the machines that asked for a network boot."""
import re, sys
ARCH = {"0": "old BIOS", "6": "UEFI 32-bit", "7": "UEFI", "9": "UEFI", "10": "ARM 32-bit UEFI", "11": "ARM 64-bit UEFI"}
xid_mac, pxe, arch, order = {}, set(), {}, []
for line in sys.stdin:
    m = re.search(r"^dnsmasq-dhcp\[\d+\]: (\d+) ", line)
    if not m:
        continue
    x = m.group(1)
    d = re.search(r"(?:DHCPDISCOVER|DHCPREQUEST|PXE)\(\S+\) (?:\S+ )?([0-9a-f:]{17})", line)
    if d:
        xid_mac[x] = d.group(1)
    if "PXEClient" in line:
        pxe.add(x)
        a = re.search(r"PXEClient:Arch:0*(\d+)", line)
        if a:
            arch[x] = a.group(1)
for x in pxe:
    mac = xid_mac.get(x)
    if mac and mac not in order:
        order.append(mac)
        print(f"{mac}  {ARCH.get(arch.get(x, ''), 'firmware type ' + arch.get(x, '?'))}")
if not order:
    print("no machine has asked for a network boot yet")
