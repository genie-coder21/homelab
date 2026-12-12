# Homelab

A small self-hosted infrastructure built and run at home: one always-on Ubuntu server, one Windows 11 gaming PC, and a free-tier cloud VPS as the public front door. Each folder is a self-contained project with its design notes, the lessons learned along the way, a dated history of changes, and sanitized copies of the scripts that run it.

```
                 internet
                    |
             +-------------+        WireGuard tunnel        +-------------------+
             |     vps     | <----------------------------> |      server       |
             | reverse     |   (home exposes no ports)      | Ubuntu LTS        |
             | proxy +     |                                | Docker, restic,   |
             | CrowdSec    |                                | orchestration,    |
             | bouncer     |                                | ntfy, watchdogs   |
             +-------------+                                +-------------------+
                                                                |   wake-on-LAN,
                                                                |   SSH + PowerShell
                                                                v
                                                       +-------------------+
                                                       |    gaming-pc      |
                                                       | Windows 11 Pro    |
                                                       | Hyper-V kids VMs, |
                                                       | backup target,    |
                                                       | local LLM (GPU)   |
                                                       +-------------------+
```

## Projects

| Folder | What it is |
|---|---|
| [backups](backups/) | Nightly restic backups to the gaming PC (woken on demand), an off-site Git mirror with pre-push secret scanning, and a boot-order guard for Docker |
| [kids-gaming-vms](kids-gaming-vms/) | Windows game VMs for the kids in Hyper-V, launched from a web page, streamed with Sunshine/Moonlight, managed and put to sleep by the server |
| [vps-front-door](vps-front-door/) | A small cloud VPS as the only public entry point, WireGuard back home, CrowdSec, layered firewalling, and the migration to a faster instance |
| [notifications-monitoring](notifications-monitoring/) | Self-hosted ntfy push notifications, a server watchdog, Windows toast notifications, and central log search |
| [secrets-and-hardening](secrets-and-hardening/) | TPM-bound secrets with systemd-creds, a compose wrapper that injects them, host hardening, sandboxed services, remote logging, and the standard every new service follows |
| [local-llm](local-llm/) | An Ollama model on the gaming PC's GPU, woken on demand by the server |
| [windows-power](windows-power/) | Power-plan switching scripts and shortcuts for the gaming PC |
| [ansible](ansible/) | The server as an Ansible control node for itself, the VPS and the gaming PC (the Windows side over OpenSSH), and the host hardening of both Linux machines as roles |
| [kubernetes](kubernetes/) | A k3s cluster (two nodes, three since a spare laptop joined; apps float between them behind one entry point) built live next to the Docker host: native server, WSL2 agent on the gaming-pc, private registry, credstore-to-Secrets bridge, the VPN DNS trap, the platform layer (Rancher, Traefik entry point, Fleet GitOps, shared PostgreSQL, NFS), and pods that sleep when idle and wake on the first request |
| [network-install](network-install/) | An install server that is off by default: new machines boot from the network once and install Ubuntu Server unattended, through proxy DHCP beside the home router, for UEFI with Secure Boot and old BIOS; plus the role that turns a fresh install into a tainted, hardened k3s node with a wire-first, Wi-Fi-fallback network |
| [roadmap](roadmap/) | Design notes for planned work: a ZFS rebuild, an Ansible rebuild, a two-node k3s cluster |

## Conventions

- **Roles, not names.** "server", "gaming-pc" and "vps" stand in for the real machines. Addresses use the RFC 5737 documentation ranges or `<PLACEHOLDER>` values.
- **Every script is a template.** Site-specific values sit in a config block at the top and must be filled in before use.
- **Secrets never live in this repo.** Scripts read them at runtime from the host's encrypted credential store.
- **Each HISTORY.md is the engineering log.** It records what was built, what broke, why, and how it was fixed.

## CI

Every push and pull request runs static checks in GitHub Actions: ShellCheck on the shell scripts, PSScriptAnalyzer on the PowerShell, yamllint on the YAML, an offline check of relative Markdown links, and gitleaks over the full history. The workflow uses read-only permissions and no secrets, pins its action to a full commit hash and its tools to exact versions, and verifies the checksum of the binaries it downloads.
