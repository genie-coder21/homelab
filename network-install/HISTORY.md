# History

**2026-12-12: built and tested on virtual machines.** The goal was to add spare machines to the k3s cluster without installing each by hand. The first idea was that a network boot needs a second DHCP server, which a home network cannot have; proxy DHCP removes that problem, because the router keeps the addresses and the server only names the boot file.

The server was written as an Ansible role: dnsmasq for proxy DHCP and TFTP, signed shim and GRUB for UEFI, a GRUB network image for BIOS, and a small Python web server for the installer files and the per-machine answers. Everything was tested on a private bridge with a pretend router in a network namespace and a virtual machine, never on the home network.

What broke, in order. TFTP transfers failed in dnsmasq's single-port mode, and a port range fixed it. The newest install image did not fit in the memory of an 8 GB machine, because the installer loads the whole image; an earlier, smaller point release did. The hardened dnsmasq unit failed to start because its writable folder did not exist yet; it became the unit's runtime directory. The BIOS boot loader asked the pretend router instead of the server for its files and ignored a built-in prefix; a built-in config naming the server fixed it.

Results: an unarmed machine was ignored; a UEFI machine with Secure Boot on installed in about four minutes, rebooted, was told it was no longer armed and started from its disk, and accepted SSH; a BIOS machine did the same against the sandboxed units. On the home network the server was only switched on briefly with nothing armed, to confirm it listens and that the firewall opening appears and disappears with it.
