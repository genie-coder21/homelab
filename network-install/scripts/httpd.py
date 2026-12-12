#!/usr/bin/env python3
"""hl-pxe-http: the HTTP half of the network install server.

  GET  /grub/<mac>            the boot menu for an ARMED machine (404 for everyone else -> that machine boots its disk)
  GET  /boot/vmlinuz|initrd   the installer's kernel and initrd (from the Ubuntu Server image)
  GET  /iso/ubuntu.iso        the install image
  GET  /ci/<mac>/user-data    the unattended-install answers for that machine (hostname, SSH keys, disk wipe)
  POST /report/<mac>          the installer's progress events (written to the journal)
  GET  /done/<mac>            the installer's last step: the machine is disarmed (one install per arming)

Armed machines are files in RUN/armed/<mac-with-dashes> written by `hl-pxe install`. A machine whose installer
already started is never given the install menu a second time, even if the "done" call was lost.
Only clients inside PXE_NET are served. No secret is ever served: the cluster join happens later, over SSH.
"""
import http.server, ipaddress, json, os, re, shutil, sys, time

E = os.environ
IP, PORT = E["PXE_IP"], int(E["PXE_PORT"])
NET = ipaddress.ip_network(f'{E["PXE_NET"]}/{E["PXE_MASK"]}')
ROOT = "/srv/hl-pxe/http"
RUN = os.path.join(E.get("RUNTIME_DIRECTORY", "/run/hl-pxe").split(":")[0], "armed")
KEYS = "/etc/hl-pxe/authorized_keys"
EXTRA = E.get("PXE_KERNEL_ARGS", "")
REBOOT_GAP = 300      # a second menu request this long after the first = the machine rebooted after its install began
BASE = f"http://{IP}:{PORT}"
MAC = r"([0-9a-f]{2}(?::[0-9a-f]{2}){5})"
STATIC = {"/boot/vmlinuz": "boot/vmlinuz", "/boot/initrd": "boot/initrd", "/iso/ubuntu.iso": "iso/ubuntu.iso"}


def log(msg):
    print(msg, flush=True)


def armed(mac):
    try:
        return json.load(open(os.path.join(RUN, mac.replace(":", "-"))))
    except (OSError, ValueError):
        return None


def save(d):
    p = os.path.join(RUN, d["mac"].replace(":", "-"))
    with open(p + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(p + ".tmp", p)


def disarm(mac, why):
    try:
        os.unlink(os.path.join(RUN, mac.replace(":", "-")))
        log(f"{mac}: DISARMED ({why})")
    except OSError:
        pass


def menu(d):
    return f'''set timeout=5
menuentry "Install Ubuntu Server on {d['hostname']} (THIS WIPES THE DISK)" {{
    echo "hl-pxe: loading the installer for {d['hostname']} ..."
    linux (http,{IP}:{PORT})/boot/vmlinuz ip=dhcp url={BASE}/iso/ubuntu.iso autoinstall "ds=nocloud-net;s={BASE}/ci/{d['mac']}/" cloud-config-url=/dev/null {EXTRA} ---
    initrd (http,{IP}:{PORT})/boot/initrd
}}
'''


def user_data(d):
    keys = [l.strip() for l in open(KEYS) if l.strip() and not l.startswith("#")]
    lid = "[Login]\\nHandleLidSwitch=ignore\\nHandleLidSwitchExternalPower=ignore\\nHandleLidSwitchDocked=ignore\\n"
    doc = {"autoinstall": {
        "version": 1,
        "locale": "en_US.UTF-8",
        "keyboard": {"layout": "us"},
        "timezone": E.get("PXE_TIMEZONE", "<TIMEZONE>"),
        "identity": {"hostname": d["hostname"], "username": E.get("PXE_USER", "<ADMIN_USER>"), "password": d["password_hash"]},
        "ssh": {"install-server": True, "allow-pw": False, "authorized-keys": keys},
        "storage": {"layout": {"name": "lvm", "sizing-policy": "all"}},
        "apt": {"fallback": "offline-install"},
        "updates": "security",
        "shutdown": "reboot",
        "reporting": {"hl": {"type": "webhook", "endpoint": f"{BASE}/report/{d['mac']}", "level": "INFO"}},
        "late-commands": [
            # key-only SSH and a password nobody knows: the user needs sudo without one (same as the other machines)
            f"echo '{E.get('PXE_USER', '<ADMIN_USER>')} ALL=(ALL) NOPASSWD:ALL' > /target/etc/sudoers.d/90-pxe-user && chmod 0440 /target/etc/sudoers.d/90-pxe-user",
            # a laptop used as a server keeps running with the lid closed
            f"mkdir -p /target/etc/systemd/logind.conf.d && printf '{lid}' > /target/etc/systemd/logind.conf.d/50-lid.conf",
            f"curl -fsS -m 10 {BASE}/done/{d['mac']} || wget -q -T 10 -O- {BASE}/done/{d['mac']} || true",
        ],
    }}
    return "#cloud-config\n" + json.dumps(doc, indent=1) + "\n"      # JSON is valid YAML


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "hl-pxe"
    sys_version = ""

    def log_message(self, *a):
        pass

    def text(self, code, body, ctype="text/plain"):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def allowed(self):
        if ipaddress.ip_address(self.client_address[0]) in NET:
            return True
        self.text(403, "no\n")
        return False

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.allowed():
            return
        path, who = self.path.split("?")[0], self.client_address[0]
        if path in STATIC:
            return self.static(os.path.join(ROOT, STATIC[path]), who)
        m = re.fullmatch(rf"/grub/{MAC}", path)
        if m:
            d = armed(m.group(1))
            if d and d["first_boot"] and time.time() - d["first_boot"] > REBOOT_GAP:
                disarm(d["mac"], "it asked for the menu again after its install had started")
                d = None
            if not d:
                log(f"{m.group(1)} ({who}): not armed -> boots its own disk")
                return self.text(404, "not armed\n")
            if not d["first_boot"]:
                d["first_boot"] = time.time()
                save(d)
            log(f"{d['mac']} ({who}): INSTALL MENU sent, hostname {d['hostname']}")
            return self.text(200, menu(d))
        m = re.fullmatch(rf"/ci/{MAC}/(user-data|meta-data|vendor-data)", path)
        if m:
            d = armed(m.group(1))
            if not d:
                return self.text(404, "not armed\n")
            if m.group(2) == "user-data":
                log(f"{d['mac']} ({who}): install answers sent")
                return self.text(200, user_data(d))
            return self.text(200, f"instance-id: pxe-{d['hostname']}\n" if m.group(2) == "meta-data" else "")
        m = re.fullmatch(rf"/done/{MAC}", path)
        if m:
            if armed(m.group(1)):
                log(f"{m.group(1)} ({who}): INSTALL FINISHED, the machine reboots into its new system")
                disarm(m.group(1), "installed")
            return self.text(200, "ok\n")
        self.text(404, "not found\n")

    def do_POST(self):
        if not self.allowed():
            return
        m = re.fullmatch(rf"/report/{MAC}", self.path.split("?")[0])
        n = min(int(self.headers.get("Content-Length") or 0), 65536)
        body = self.rfile.read(n) if n else b""
        if not m or not armed(m.group(1)):
            return self.text(404, "no\n")
        try:
            ev = json.loads(body)
            if str(ev.get("name", "")).startswith("subiquity/Meta"):
                pass        # the installer polling itself: noise
            elif ev.get("event_type") == "finish" or ev.get("result") not in (None, "SUCCESS"):
                name = re.sub(r"[^\w/. :-]", "", str(ev.get("name", "")))[:80]
                desc = re.sub(r"[^\w/. :,()-]", "", str(ev.get("description", "")))[:120]
                log(f"{m.group(1)}: {ev.get('result', '')} {name} {desc}".rstrip())
        except ValueError:
            pass
        self.text(200, "ok\n")

    def static(self, f, who):
        try:
            size = os.path.getsize(f)
            fh = open(f, "rb")
        except OSError:
            return self.text(404, "missing\n")
        with fh:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            if self.command == "HEAD":
                return
            t = time.time()
            try:
                shutil.copyfileobj(fh, self.wfile, 1 << 20)
                log(f"{who}: {os.path.basename(f)} sent ({size >> 20} MB in {time.time() - t:.0f} s)")
            except OSError as e:
                log(f"{who}: {os.path.basename(f)} broken off ({e})")


if __name__ == "__main__":
    os.makedirs(RUN, mode=0o750, exist_ok=True)
    srv = http.server.ThreadingHTTPServer((IP, PORT), H)
    srv.daemon_threads = True
    log(f"listening on {BASE}, serving {NET} only")
    srv.serve_forever()
