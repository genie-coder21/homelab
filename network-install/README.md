# Network install server

New machines on the home network install themselves. A machine is cabled in and told to boot from the network once; it then installs Ubuntu Server unattended, reboots into its own disk and accepts key-only SSH from the server. No USB stick and no questions on the screen. It was built so that spare hardware can be added to the k3s cluster without anyone sitting in front of it.

The install server runs on the `server` and is **off unless switched on by hand**.

## Design

- **Proxy DHCP, not a second DHCP server.** The home router keeps handing out addresses. The server only adds the answer to "where is my boot file", so the two never compete.
- **Three small parts.** dnsmasq provides the proxy DHCP answer and TFTP for the first boot files. GRUB (signed shim and GRUB for UEFI, a GRUB network image for old BIOS machines) is the boot loader. A small Python web server hands out the installer kernel, the install image and, per machine, the answers for Ubuntu's unattended installer.
- **One menu for every machine.** The first GRUB menu asks the web server whether this machine's network address is armed. If it is, GRUB receives the install menu. If it is not, the request fails, GRUB exits, and the firmware carries on to the machine's own disk.
- **What an installed machine looks like.** A given hostname, one admin user with key-only SSH and passwordless sudo, the whole disk as LVM, security updates applied, and lid-close ignored so that a laptop keeps running when shut. Hardening and joining the cluster happen afterwards through Ansible over SSH.

## Safety

An unattended installer wipes disks, so the server is built to do nothing by default.

- The two services cannot be enabled at boot, and they stop by themselves after a few hours.
- The firewall opening that a machine without an address needs exists only while the server runs. The service adds it at start and removes it at stop, whichever way it stops.
- Only a machine whose network address was armed by hand gets an answer. Every other network-booting machine is ignored and boots normally.
- One arming is one install. The installer's last step disarms the machine, and a machine that asks for the menu again after its install began is disarmed as well, so a machine left on "network boot first" does not reinstall itself.
- The server refuses to arm its own network cards.
- The per-machine answers hold only public SSH keys and a random password hash that nobody knows. Cluster credentials never travel this way.
- Both services run in systemd sandboxes; the web server runs as a throwaway user and may talk to the home network only.

## Files

| File | What it is |
|---|---|
| `scripts/hl-pxe` | The control command: on, off, list machines that asked to network-boot, arm one, cancel, status, progress log |
| `scripts/httpd.py` | The web server: install menu, installer files, per-machine answers, progress events, disarming |
| `scripts/seen.py` | Reads the DHCP log and lists machines that asked for a network boot, with their firmware type |
| `scripts/hl-pxe.service`, `scripts/hl-pxe-http.service` | The two units, without an install section on purpose |
| `scripts/grub.cfg.tmpl` | The first boot menu, shared by BIOS and UEFI |

Site values (interface, addresses, port, user, timezone) live in one settings file; the placeholders are listed at the top of `hl-pxe`.

## Traps

- **The installer keeps the whole install image in memory.** The newest point release of the image was too large for a machine with 8 GB of memory and failed with "no space left" before the installer even started. An earlier, smaller point release of the same LTS works, and security updates are applied during the install anyway. Very small machines need a different way to reach the image.
- **dnsmasq's single-port TFTP mode did not work here.** Transfers failed to send and the firmware timed out. A small port range works.
- **Old-BIOS GRUB asks the router for its files.** Behind a proxy DHCP it reads the router's answer, not the proxy's, and stops because the router has no boot files. Building the server's address into the image as a prefix was not enough, because GRUB resets it at start; a small built-in config that sets the server and loads the menu fixed it.
- **A sandbox that names a writable folder under the runtime directory fails if the folder does not exist yet.** Letting systemd create it as the unit's runtime directory solved that.
- **Test with virtual machines on a private bridge.** A bridge with a pretend router in its own network namespace gives a full proxy-DHCP test without touching the real network. UEFI with Secure Boot and old BIOS were both installed this way before any real machine.


## After the install: from fresh machine to cluster node

A second Ansible role takes a machine this server installed and makes it a k3s agent node.

- **One cluster address:** the node dials a WireGuard tunnel to the server and uses the tunnel address as its node address. Whichever network card is up, the cluster sees the same node.
- **Wire first, Wi-Fi as fallback:** `scripts/hl-net-failover` checks that the wired link is up and that the router or the server answers through it. Three misses bring up Wi-Fi; the wire is retried every five minutes and the radio goes off again when it works. A flag file simulates a dead wire, so the whole path can be tested without touching a cable.
- **Nothing lands there by accident:** the node is tainted. A pod runs on it only with a matching toleration and node selector.
- **Laptop as a server:** `scripts/hl-node-power` applies low-power settings at boot; sleep is masked and the lid switch is ignored.
- **Same hardening as the server:** the hardening roles read a shared set of files for every host in the nodes group.
- **When firmware will not network-boot:** the installer can be started from a running Linux with kexec, using the kernel, ramdisk and command line the install server serves. See HISTORY.
