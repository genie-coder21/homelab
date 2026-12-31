# VPS front door

A small cloud VM (Oracle Cloud Always Free) acts as the public entrance to a home server.
The home network forwards **no ports at all**: the home server dials *out* to the VPS over
WireGuard, and the VPS reverse-proxies public HTTPS traffic back down that tunnel to a short
list of self-hosted web services. The VPS is also where hostile traffic gets blocked, and it
doubles as the Tailscale subnet router for reaching the home network from personal devices.

## Why

- **No inbound ports at home.** The home router stays closed; the only thing that ever
  arrives from outside is traffic the home server's own outbound tunnel carries.
- **The internet-facing box is disposable.** If the VPS were ever compromised, the tunnel
  only lets it reach the handful of services it fronts, nothing else on the home server.
- **Real visitor IPs survive.** The proxy forwards client addresses, and the home services
  trust the VPS's tunnel address as a proxy, so logs and the IDS see real public IPs.
- **Free.** The whole front door runs inside Oracle's Always Free allowance.

## Architecture

```
                         ┌──────────────────── vps (cloud) ──────────────────────┐
  visitors ──https──────▶│ host firewall (only web + tunnel + mgmt open)         │
                         │ CrowdSec bouncer (nftables drop)  ◀── ban decisions ──┼──┐
                         │ CrowdSec agent (proxy + auth logs) ──── alerts ───────┼─┐│
                         │ reverse proxy (TLS, real-IP headers)                  │ ││
  personal devices ─────▶│ Tailscale subnet router ──▶ SNAT to a dedicated       │ ││
  (tailnet)              │                             tunnel address            │ ││
                         └───────────────────────┬───────────────────────────────┘ ││
                                    WireGuard    │  (dialled OUT from home)        ││
                         ┌───────────────────────▼───────── server (home) ───────┐ ││
                         │ UFW + DOCKER-USER: per-source, per-port allow lists    │ ││
                         │ self-hosted web services (containers)                  │ ││
                         │ CrowdSec local API + database ("the brain") ◀──────────┼─┘│
                         │   decisions ──────────────────────────────────────────┼──┘
                         │ tunnel health check (systemd timer)                    │
                         └────────────────────────────────────────────────────────┘
```

### Who can reach what (by design)

| Source | Reaches | Enforced by |
|---|---|---|
| Internet visitors | only the hostnames the proxy serves | VPS firewall, CrowdSec bouncer, proxy |
| The VPS itself (its tunnel address) | only the fronted services + the CrowdSec API | home UFW + DOCKER-USER, per port |
| Tailnet devices (arrive as a separate tunnel address) | the home network, like a LAN device | home UFW + DOCKER-USER |
| Anything else inbound on the tunnel | nothing | explicit drop |

## Design decisions

### WireGuard, dialled from home
The home side has the VPS as its only peer and routes only the tunnel subnet into it, so
normal home traffic is untouched. `PersistentKeepalive` keeps the NAT mapping open, which
is what lets a box with zero port forwards be reachable at all.

The tunnel also carries a **pre-shared key**, mixed into every handshake on top of the
normal key exchange. WireGuard's handshake rests on an elliptic curve, and traffic recorded
today could be opened by a future quantum computer that breaks that curve. With a 256-bit
symmetric key in the mix, a recording stays sealed. The key is generated on the home server,
kept in its TPM-bound secret store, and written to a root-only file beside the private key
on each end. An Ansible role owns all of it and switches both ends in the same step, without
restarting the tunnel (see [ansible](../ansible/)).

### Reverse proxy on the VPS
The proxy terminates TLS (Let's Encrypt, HTTP-01, auto-renewing) and passes `X-Real-IP`,
`X-Forwarded-For` and `X-Forwarded-Proto`. Each home service is configured to trust the
VPS's tunnel address as a known proxy, so per-user logging and brute-force detection work
on real client addresses. Plain HTTP only redirects to HTTPS. A template is in
`templates/proxy-site.conf.example`.

### CrowdSec split: decide at home, block at the edge
Running CrowdSec only at home doesn't work: every visitor arrives from the VPS's tunnel
address, so home would see one "attacker" and banning it would cut off everyone. Running it
only on the VPS loses the home services' own logs (login failures). So:

- **Home:** the local API + database, plus an agent reading the home services' auth logs.
  It also pulls the community blocklist and holds a central allowlist for trusted
  addresses (an allowlist beats every ban source, including the community list;
  a parser whitelist would not).
- **VPS:** an agent only (its own local API disabled) reading the proxy and SSH logs, plus
  the nftables firewall bouncer. Both report to and pull from the home API **over the
  tunnel**, so attackers are dropped before they reach the proxy or the tunnel.
- Private ranges are always whitelisted, and a small parser whitelist ignores 404s on
  image/artwork endpoints that the apps' own clients generate, which otherwise look like
  scanning and ban real users.
- New bans are pushed to a self-hosted notification service, batched.
- **Ban length escalates for repeat offenders,** based on each address's earlier decisions, and decision history is kept long enough for the count to matter.

If the tunnel or the home box is down, the bouncer keeps the bans it already has and
resumes pulling when the tunnel returns.

### Home firewall: UFW plus DOCKER-USER
Docker publishes container ports **around** UFW, so UFW alone does not protect containers.
The home server uses UFW for host services (default deny inbound) and a block in
`/etc/ufw/after.rules` for the `DOCKER-USER` chain that applies the same policy to
container traffic: established traffic, the LAN and the Docker networks are allowed; from
the tunnel, the VPS address may reach only its specific ports, matched on the *original*
destination port (`conntrack --ctorigdstport`, because DNAT has already rewritten the port
by the time `DOCKER-USER` sees it); everything else arriving on the tunnel or the WAN
interface is dropped. Template: `templates/ufw-after.rules.docker-user.example`.

Risky firewall changes are made behind a dead-man switch: a transient systemd timer that
disables the firewall after a few minutes unless it is cancelled once access is verified.

### Tailscale through the VPS
The home server is not itself a tailnet node; the VPS advertises the home LAN and tunnel
subnets as a subnet router and forwards into WireGuard. Since the move to the bigger
instance, that role lives on the new VPS. Two non-obvious pieces:

1. Traffic from tailnet devices is **SNATed to a dedicated tunnel address** (not the VPS's
   own). Without a rewrite, packets arrive at home from a CGNAT address home has no route
   back to and connections hang. Using a *separate* address lets the home firewall give
   tailnet devices LAN-level access while the VPS's own address stays restricted.
2. **Tailscale's built-in subnet SNAT must be off**, otherwise it rewrites the traffic to
   the VPS's own address before your rule runs, and home treats your phone as the
   restricted VPS.

Keep the client current: Tailscale's self-updater is set to check **and** apply on the VPS
(it is off by default on Linux), so security releases land between the regular patch rounds.
To confirm, compare the running daemon version from the status output with the newest
stable release on Tailscale's package site; the CLI and daemon versions can differ until
the service restarts.

### Mail: a relay at the edge, the alias service at home

The domain's email had been handled by a hosted forwarding service. Incoming mail reached the
personal inbox, but any reply left from that inbox, not from the alias. A self-hosted
email-alias service fixes that, and it is deployed like every other web service here: it
runs at home, and the VPS is the only thing the internet talks to.

- **Inbound.** Postfix on the VPS is the domain's mail exchanger. It keeps no mail: the
  domain is configured as a relay domain, and a transport map passes each message down the
  WireGuard tunnel to the alias service's SMTP handler. Inbound STARTTLS uses a Let's Encrypt
  certificate renewed by the same certbot timer as the web names, with a deploy hook that
  reloads Postfix. Only the tunnel network and the domain itself may relay; anything else is
  refused.
- **Outbound.** The cloud provider blocks outgoing SMTP on the standard port, so the VPS
  cannot deliver to the world by itself. Mail from the alias service travels back up the
  tunnel to Postfix, which submits it to an authenticated external relay on the submission
  port. A per-destination TLS policy requires encryption on the relay leg; the tunnel legs
  need none of their own, since the tunnel is already encrypted.
- **Receiver-side authentication.** SPF, DKIM (signed by the alias service) and DMARC are
  published for the domain.
- **The web UI** is one more reverse-proxied name on the VPS, with the forwarded-protocol
  header set. The app marks its session cookie secure-only when configured with an https
  URL, so testing it over plain http through the tunnel looks like a broken login and isn't.
- **Home firewall.** Two more per-port allows from the VPS's tunnel address (the SMTP
  handler and the web UI), following the same per-source, per-port pattern as the rest.
- **Header rewrite on the relay leg.** The external relay rewrites `From` to the account
  that authenticates, and the mailbox's reply then goes to the `To`. So Postfix rewrites
  each forward on the way out: the real sender is shown inside the display name, the
  alias service's reply address is put into `To`, and the alias the mail arrived on is kept
  in a side header. The `To` rule must match every shape of `To` line (bare address, a
  display name with brackets, several addresses). When it only matched the bare form, mail
  from senders who write a display name kept its original `To` beside the new one, and the
  relay rejected it for carrying two `To` headers.
- **Hold filter for notification noise.** The mailbox copy of each forward passes through a
  small Postfix pipe filter, selected by a `FILTER` action on the mailbox recipient. Mail from
  a person always passes. Mail from a robot sender (no-reply and notification local parts,
  known bulk-mailer domains and bounce addresses) is held unless it carries a genuine next
  step: a scheduling link, a confirmed appointment, an invitation to a specific appointment or
  task, or a reply written by a person. Everything else from a robot is held and tagged by
  kind: one-time codes, acknowledgements in all their shapes, automated declines, and
  unclassified automated mail. Generic boilerplate inside an acknowledgement ("reply to this
  email") does not rescue it, and weaker signals pass a robot mail only when the subject is
  not an acknowledgement. Passed mail is re-injected with the local sendmail, which does not
  pass through the SMTP restrictions again, so there is no loop. It fails open: any error
  passes the mail, and a failed re-injection asks Postfix to retry. Held mail is kept on disk
  with a JSON decision log, and one digest a day lists what was held by kind. A dry-run mode
  logs and keeps copies but still delivers; the filter ran that way for its first nine days
  before it was switched to hold, and for its first week in hold mode it held only codes and
  acknowledgements. Test the rules with a kept copy of a real forward, not a hand-made
  message: the robot-sender rule keys on the alias service's rewritten sender shape, so a
  made-up sender passes as human.
- **A webmail page at home for the archive copy.** The alias service also delivers every mail
  to an internal archive mailbox on the home server. A separate single-user webmail reads that
  archive. It is reachable only from the home network and the VPN, never through the VPS. It
  reads the archive through a read-only mount and a dedicated database role limited to SELECT
  on the fields it displays, inside read-only transactions. Its own small database holds a
  full-text index, read/star/archive flags and the sent copies. Message HTML is shown in a
  sandboxed frame with its own content policy (no scripts, no forms, remote images blocked
  until asked), and attachments always download. Replies leave through the same VPS relay as
  the alias service's mail, signed in the app with the domain's DKIM key so they align with the
  domain's policy, under a daily cap.

### Key-only SSH, management over the tunnel
Both machines use public-key-only SSH with root login disabled and a short auth window,
set in a drop-in rather than the main config (`templates/sshd-hardening.conf.example`).
The drop-in also pins a modern algorithm set (post-quantum hybrid and P-384 key
exchange, AEAD ciphers, encrypt-then-MAC, P-384 and RSA host and login keys only) following the
ssh-audit hardening guide for the distribution, and weak Diffie-Hellman moduli were
filtered out. On the VPS the web server's global TLS default is also limited to TLS 1.2
and 1.3, so no server block can fall back to older protocols. For the key exchange it
offers the ML-KEM post-quantum hybrid group first and the classic curves after it, so
current browsers get a quantum-resistant handshake and older devices connect as before.

### Tunnel health check
`scripts/hl-tunnel-healthcheck` runs from a systemd timer every 5 minutes. It checks the
two things that failed silently once (see traps): the interface still has its address,
and the VPS answers on TCP. If either fails it restarts `wg-quick`. `wg-quick` is
`Type=oneshot`, so a drop-in adds `Restart=on-failure` (permitted for oneshot) so a failed
cold boot retries instead of staying dead. The general monitoring watchdog now covers tunnel
health.

### Keeping a free VM alive
Oracle reclaims Always Free instances that sit idle (CPU utilisation under a threshold over
a week). A low-priority hourly load job keeps the VM above it. A brief burst was enough on
the old micro shape but not on the larger Ampere shape, which needed a longer one.

## Migration to an Ampere A1 instance

The original front door was the small free shape. Measuring each leg
showed the home uplink was several times faster than anything going through the tunnel:
the small shape has a low bandwidth cap shared by all remote users. Average use
was far below that, but the provider's throttle-drop metric showed clients downloading in
bursts that hit the cap on several days.

The free **Ampere A1** shape has far more
network bandwidth, but free A1 capacity is notoriously scarce. Two dead ends worth knowing:

- **Another region doesn't help**: Always Free resources only exist in the tenancy's home
  region, and free accounts can't subscribe to more.
- **Upgrading to pay-as-you-go** usually gets capacity faster. It was planned (with cost
  guard rails) but turned out to be unnecessary.

### The capacity hunter
`scripts/hl-a1-hunt` (with `hl-a1-hunt.service` / `.timer`) retried instance creation
every ~5 minutes until it succeeded, which took about 300 attempts over a day and a half.
Properties that mattered:

- **Never creates a duplicate.** Each run first lists non-terminated instances with the
  target name. If that lookup fails, *or its reply can't be parsed*, the run does nothing.
  (An early version fell through to launching on a parse error; it was harmless that time
  but is now an explicit abort.)
- **Fails fast.** Launches use `--no-retry`, so an "Out of host capacity" answer returns in
  seconds instead of the CLI backing off for minutes and overlapping the next run. Each
  placement option is tried once per round. A `flock` guards against overlap anyway.
- **Confirms before declaring victory.** A successful launch is only reported once a later
  round sees the instance `RUNNING` and an SSH login works. It then writes a result file,
  sends a notification and disables its own timer.
- **Cloud credentials never sit on disk.** `scripts/hl-oci` wraps the OCI CLI: the API key
  lives in an encrypted credential store and is decrypted per call into a private
  directory on tmpfs, then shredded. Each call gets its *own* directory, because a single
  fixed path let nested calls delete each other's key. Under a systemd unit there is no
  per-user runtime dir, so it falls back to `/dev/shm`.

### Building alongside, then cutting over
The new VPS was built **next to** the live one on a **second, separate tunnel** with its
own interface and subnet at home, so nothing live changed during the build: proxy config
and certificates copied over, a CrowdSec agent + bouncer registered with the home API, home
firewall rules added for the new tunnel, the services' known-proxy lists extended. It was
tested end to end against the new address, with DNS overridden only on the test client,
while the old VPS still served everyone: health endpoints, TLS verification, redirect, real client IP in the logs,
and a test ban (a TEST-NET address) reaching the new bouncer within seconds. A real transfer
then measured roughly **5x** the throughput through the new VPS.

Cutover was a DNS change with a short TTL; rollback is the same change in reverse, so the
old VPS and tunnel were kept untouched as a rollback path for a while, then retired.

### Retiring a front-door VPS (checklist)
1. Move the Tailscale subnet router to the new VPS (needs a route approval in the admin
   console; once the old node stops advertising, the tailnet fails over within seconds).
2. **Delete every DNS record that still points at the old public IP before releasing it**:
   the provider will hand that IP to someone else, and a stale record becomes a subdomain
   takeover.
3. Revoke any credentials that lived only on the old VM.
4. Remove the old tunnel interface and its firewall rules at home; point monitoring at the
   new tunnel.
5. Delete the instance and its boot-volume backup.

## Infrastructure as code for the edge

DNS records and the vps's cloud networking are described in Terraform, with state kept out of the repository. Credentials are fetched for one command at a time, guard rails refuse risky operations, and a scheduled plan reports drift.

## Traps and lessons

- **Self-hosted alias service, three things that cost time:** the app's bundled migration
  wrapper did not work in a recent release, so migrations went through the migration tool
  directly, followed by the app's own init script; the DKIM library needs the private key in
  the traditional PKCS#1 encoding and fails without a word when handed PKCS#8; and Compose
  refuses an env file if a value contains a space and is not quoted, which hides nicely in a
  display-name setting.

- **A tunnel can be "up" and carry nothing.** NetworkManager adopted the `wg-quick`
  interface as an assumed connection and later "disconnected" it, which flushed the
  interface address. WireGuard kept handshaking, `systemctl` said active, `wg show` showed
  a fresh handshake, and yet the VPS was unreachable: with the address gone the on-link
  route vanished and a broader route from another VPN interface swallowed the subnet. Fix:
  list the WireGuard interface under NetworkManager's `unmanaged-devices`. This is why the
  health check tests the address and a TCP connection, not the service state.
- **Don't diagnose the tunnel with ping.** The VPS filters ICMP; ping fails while the tunnel
  is fine. Test a TCP port.
- **Testing the subnet router from the VPS itself lies.** Locally generated traffic skips
  Tailscale's SNAT path, so it passes while real tailnet clients fail. Test from a real
  device, or watch the SNAT rule's packet counter climb.
- **Docker bypasses UFW.** Without the `DOCKER-USER` block, published container ports are
  open regardless of UFW. And `iptables-restore` (used by `ufw reload`) rejects a trailing
  `# comment` on a rule line in `after.rules`; comments go on their own line.
- **Too-narrow container allow rules break container-to-host traffic** through the host's
  LAN address (one service calling another). Allow the Docker networks as a source.
- **CrowdSec's machine-registration command writes the credentials to stderr** (1.8.x), not
  stdout, so redirecting its standard output captures an empty file.
- **CrowdSec's stock `profiles.yaml`** has commented-out `notifications:` lines between
  `decisions:` and `on_success:`; add the real block directly above `on_success: break` or
  notifications silently stay disabled.
- **The cloud image's default iptables ends in a REJECT rule**; new allow rules must go
  *above* it and be persisted, or they do nothing.
- **Recovering a VM whose SSH key was lost**: stop it, attach its boot volume to a helper
  instance (or use "replace boot volume"), let cloud-init inject a new key, copy configs
  and certificates off, then move the disk back. Delete the helper and its volume
  afterwards so it doesn't eat the free storage allowance.
- **A relay that rewrites From makes every forward "from me".** The way out is the mailbox
  provider's import API: the filter hands the message to the provider directly, headers intact, scanned and classified like normal delivery, and it does not
  count against the relay's daily allowance. The relay stays as the fallback. The OAuth
  app needs to be *published* ("In production") before you authorize, or the refresh token
  is a seven-day testing token; publishing is greyed out until the consent-screen branding is
  complete, with no hint saying so. The scope to ask for is
  the insert-only one ("add emails to your mailbox"): it can neither read nor send.
- **The mailbox hides a display name that contains an email address** (anti-spoofing) and shows
  the bare address instead, so a "Name (real@address)" rewrite backfires once the headers
  survive. And any header rewrite after the alias service has signed the message breaks
  its DKIM signature; change the alias service's sender format (name only) instead.
- **Measure each leg separately** (home uplink direct, home to VPS through the tunnel, VPS to
  internet) before blaming the backend services.

## Files

| Path | What |
|---|---|
| `scripts/hl-tunnel-healthcheck` + `.service` / `.timer` | tunnel health check |
| `scripts/wg-quick-override.conf` | `Restart=on-failure` drop-in for `wg-quick@` |
| `scripts/hl-a1-hunt` + `.service` / `.timer` | A1 capacity hunter |
| `scripts/hl-oci` | OCI CLI wrapper with per-call ephemeral key |
| `scripts/hl-mailhold-digest`, `hl-mailhold.conf.example`, `hl-mailhold-digest.service` / `.timer` | daily digest for the hold filter (the filter itself is described above and stays site-specific) |
| `scripts/hl_gmail_import.py`, `scripts/hl-mailhold-auth` | upstream mail API import module the hold filter calls for the mailbox copy (headers kept, no relay quota) and the one-time OAuth authorization helper |
| `templates/` | placeholder-only examples: WireGuard (both ends), proxy site, CrowdSec agent/bouncer/acquisition/whitelist, DOCKER-USER rules, NAT rule for the subnet router, SSH hardening |

Everything in `templates/` uses `<PLACEHOLDER>` tokens and RFC 5737 / documentation-range
addresses; no keys or real values are included.
