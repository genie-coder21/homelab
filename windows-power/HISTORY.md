# History

**2026-09-24: shortcuts built.** The goal was one-click switching between Power Saver, Balanced and Ultimate Performance. High Performance was left out on request because it overlaps with Ultimate. The switcher was written to look plans up by name, since Ultimate Performance has a per-machine GUID. The installer draws its own icons, so nothing has to be downloaded. All three shortcuts were tested switching, and the PC was left on Balanced. While checking the plans, it turned out Balanced now slept after 120 minutes rather than the 15 minutes older notes assumed, and the notes were corrected.

**2026-09-25: the wake-reporting lie.** During Wake-on-LAN testing for the nightly backup, the system's last-wake report kept saying "power button" for genuine network wakes. Timing the wakes showed the packet was doing the work, because the firmware reports PCIe wake through the power-button event. From then on, wake problems were diagnosed by timing.

**2026-10-03: the PC that wouldn't sleep.** The PC stayed awake all night. Reading the logs showed two separate causes. Until shortly after midnight it was on Ultimate Performance, which never sleeps. After a shortcut switched it to Power Saver, it still never even *attempted* to sleep. The power-request list showed a system-required request from a USB headset's audio driver: chat, wallpaper and launcher apps kept an audio stream open. The owner chose a per-driver override so Windows ignores that device's audio stream for sleep, accepting that the PC can now sleep mid-music without input. A second, legacy kernel request was noted as the next candidate if the problem returned.

**2026-10-13: public version.** User-specific install paths and documentation pointers were removed. The scripts are otherwise unchanged.

**2026-11-03: gaming-pc notes.** The phone-sync apps were reinstalled through the package manager. Separately, phone sync turned out to be reliable only on the CPU-attached USB ports, not the chipset ports.

**2026-12-05: gaming-pc notes.** A game-streaming host was installed on the PC itself, so its desktop can be viewed from other devices on the home network. The memory profile was enabled in firmware so the RAM runs at its rated speed; a hardware stress-test tool was installed to check it, and a one-hour memory test passed with no errors.

**2026-12-06: gaming-pc notes.** The code editor was set up for Python and for cloud labs: language server, basic type checking, a cloud provider toolkit and SDK, and infrastructure-as-code editor support. A text-obfuscation Python library was installed for experiments.

**2026-12-15: gaming-pc notes.** The AI coding assistant's terminal gained a small side panel that lists the assistant sessions open on the gaming-pc and the server, refreshes while it is open, and says when one finishes. A set of community interface add-ons was installed after their code was checked, plus a desktop theme and a shortcut to the assistant's desktop app on the gaming-pc. The server got the same panel and add-ons.

**2026-12-15: gaming-pc notes, later.** The AI coding assistant's background service got stuck after a self-update, so sessions sent to the background could not be reopened. Restarting the service fixed it.

**2026-12-19: gaming-pc notes.** The mapped drive to the server dropped because the server's name was being answered with IPv6 addresses only. The name is now pinned to its IPv4 address in the hosts file, and the drive is back.

**2026-12-24: gaming-pc notes.** The AI coding assistant's remote-access server now starts at boot as a scheduled task with a restart loop, with prefixed session names. It is the twin of the server's unit.

