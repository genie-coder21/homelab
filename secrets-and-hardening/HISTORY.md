# History

## 2026-09-20: the base build

The server was rebuilt from a wiped SSD, and remote access was hardened first, in a deliberate order:
1. Install the SSH server.
2. Add the admin workstation's public key and **prove a key login works**.
3. Only then turn off password authentication and root login.

Doing it the other way round is how people lock themselves out. The settings went into a drop-in file rather than the distribution's main config, so package upgrades merge cleanly. The host key fingerprints were written down so any new client could verify the server on first connect.

Docker was installed from the vendor's repository with the compose plugin. The layout convention was set on day one: one folder per stack under `/opt`, compose file plus a `config/` folder, a single external network so containers find each other by name, restart-unless-stopped, an explicit timezone, and the unprivileged service UID for every container.

## 2026-09-22: the firewall, and Docker's way around it

The host firewall went on with a default-deny inbound policy and narrow allowances: the LAN, plus the VPN tunnel from the VPS reaching only the fronted services.

The catch with Docker is that published container ports are wired in through Docker's own iptables rules, which **bypass the host firewall**. A published port would be reachable no matter what the firewall said. The fix was explicit rules in the `DOCKER-USER` chain, the hook Docker provides for exactly this.

Locking yourself out of a remote box with a firewall change is easy, so the new rule set was enabled behind a **timed auto-disable guard** that would revert it after five minutes unless cancelled. Every path was tested (LAN, tunnel, container-to-host) before the guard was cancelled.

## 2026-09-23: the secret store

The problem was that backup credentials (the network share password and the backup repository key) sat in a plaintext file. Three options were weighed: tighter file permissions, an external password manager, or the TPM. The server has a TPM 2.0 chip, and `systemd-creds` can encrypt to it, so the result is ciphertext that only this machine can decrypt. A stolen disk or a copied file is worthless. That was the chosen option.

Two tools came out of it:
- **`hl-secret`**, a small CLI over `systemd-creds` with set (from stdin, never argv), new (generate and print once), get, list and rm.
- **`hl-compose`**, a wrapper that renders a stack's `.env` from `@secret:` placeholders, runs compose and shreds the file afterwards.

The backup's credentials were moved into the store and loaded by the backup unit with `LoadCredentialEncrypted=`. The old plaintext file was shredded. A restore test confirmed the backup still worked end to end.

The same day the question came up whether the TPM store could hold credentials that some apps keep for talking to *other* services. It can't. Those apps persist credentials in their own databases and accept no external secret source, and handing them a decrypted value just makes them write it out again. The conclusion, recorded so it isn't re-litigated: **the TPM protects what we hand to a program at start time; for anything an app persists itself, the real fix is to stop needing the credential.** Where that was done, the old stored values were deleted and the app databases vacuumed, so the deleted values didn't linger in free pages.

## 2026-09-24: two bugs in the wrapper

While putting a new container behind the wrapper, it turned out the wrapper had **never done anything**. The script had no `__main__` entry point, so it imported, exited 0 and printed nothing. As a result, one app had kept its default admin password since day one. The fix was the missing line and a real password for that app. The lesson was to verify security tooling by its *effect*, not its exit status.

The second bug was in the compose guard. The `${VAR:?message}` guard had a message containing a colon followed by a space, so YAML parsed the whole environment entry as a mapping. The fix was to quote the entry and keep colon-space out of guard messages.

## 2026-09-25: the guard bites the backup

Backup quiesce now selects containers by compose project label, which needs no file parsing.

## 2026-09-29: credentials in units, not wrappers

A new service needed a TPM-held secret. The first approach was a small wrapper calling `systemd-run` to decrypt it, which failed for a non-root service with "Interactive authentication required". The fix was simpler and tighter: the unit carries `LoadCredentialEncrypted=` itself, and the value appears in the unit's private credentials directory.

The same day, a newly deployed web app's default admin password was replaced right away with a store-generated secret. That went through the app's own REST API instead of hand-computing its salted hash format, and a follow-up test confirmed the old default was rejected.

## 2026-09-30: Docker beat the disk

After a reboot, Docker started before the data disk's mount and every container bound the empty mountpoint. They ran "healthy" and blind for hours. The permanent fix was a Docker drop-in with `RequiresMountsFor=` on the data mount. That adds both an ordering and a hard requirement, which is a conscious trade-off: if the disk is dead, Docker now refuses to start rather than running blind, the safer and more noticeable failure. The watchdog also got a check for the symptom (see `../notifications-monitoring`).

## 2026-10-04: more consumers of the store

- **A cloud provider's CLI API key** was moved into the store and the plaintext key file shredded. A wrapper decrypts it to a per-user tmpfs for one invocation and removes it afterwards.
- **The notification hub's tokens** went in too. The intrusion-prevention container gets its notification token through `hl-compose`, and the Windows gaming-pc fetched its token over SSH once and re-wrapped it with DPAPI on its side.

## 2026-10-07: guarding what leaves the box

Configuration was set to be mirrored to a private git remote on a schedule. Each repository got its own deploy key, held in the store, and a **secret scan runs before every push and blocks it on any hit**.

## 2026-10-08: the build cache

Repeated image rebuilds had left about 255 GB of stale build-cache layers and pushed the system disk to 71 %. A one-off trim to 30 GB freed 225 GB. To stop it recurring, `hl-compose` now trims the build cache after any build. It never fails the build and prints what it freed. A daily timer, scheduled after the nightly backup, is the backstop. Recent layers are kept, so builds stay fast.

## 2026-10-13: the public version

For this repository:
- Scripts were renamed and stripped of site details.
- The wrappers gained a root check, stack-name validation and a restrictive umask when writing `.env`.
- The examples folder shows each pattern (template, guard, unit credential, mount dependency, SSH drop-in) as a standalone file.

## 2026-10-28: A code-audit skill for the coding agent

Cloudflare published an open-source security-audit skill for coding agents: a folder of
Markdown guidance plus two small validators, no scanner binary. It was installed as a
user-level skill by copying the folder from the official repository rather than through a
third-party installer, and its validator self-tests were run first. In full audit mode it
drives parallel hunter and verifier sub-agents over a codebase, writes structured findings
checked against a schema, and refuses to execute target code outside an OS-enforced
sandbox, reporting those checks as needing validation instead. It is meant for reviewing
the lab's own scripts before they are published here.

## 2026-10-28: A baseline host audit

The Linux hosts got a baseline audit pass with vendor-maintained tools: Lynis for the OS,
Trivy for container images, ssh-audit for the SSH daemons, Docker Bench for Security for
the container runtime, and nmap from each side of the tunnel to confirm what is actually
reachable. It was a read-only pass to establish a baseline; follow-up hardening is recorded
here as it lands. The external view came back as expected: the home connection answers on
nothing, and the VPS side answers only on the services it fronts.

## 2026-10-28: Acting on the audit, without breaking anything

The baseline audit's follow-ups were done the same night. They were split into four scoped
work streams (VPS, host settings, container images, runtime permissions), and each was
checked independently.

The rule that made it safe: a health baseline before anything else, then a re-check after
every single change, with an immediate rollback on any difference. Every change kept a
dated backup and a one-line rollback. Restarts were scheduled for quiet periods.

What landed:

- package updates;
- SSH algorithm hardening on the server and the VPS;
- the audit daemon, file integrity, rootkit and package-integrity checks;
- kernel and login defaults;
- updated container images, with locally built images rebuilt on current bases;
- the runtime daemon config, plus `no-new-privileges` and resource limits on every service.

The README sections above describe the end state.

Lessons:

- **`compose run` recreates dependencies whose image or config changed, even with
  `--no-deps`.** Don't pull or edit shared dependencies of a live stack outside a deploy
  window.
- **A memory limit sized from recent peaks can be hit by a rarer, larger workload.** Leave
  headroom, and announce live changes.

## 2026-10-29: A second hardening pass, and all of it as code

This pass followed the same rule as the first: a health baseline first, a re-check after every single
change, an immediate rollback on any difference, and no restarts of sshd, docker or the tunnel. The work
was split into scoped streams that ran side by side, each logging every change before making it and
keeping a dated backup and a one-line rollback for it. Everything went in through an Ansible role and was
dry-run first (see `../ansible`).

**What landed** (design notes in the README):

- process accounting, compilers restricted to a group, a stricter default umask, SysRq off, and a
  boot-loader password that guards editing and recovery but not a normal boot;
- sandbox drop-ins for every service we wrote, generated from one dictionary;
- remote log shipping from the VPS to the server to the gaming PC, with a size-capped disk queue on both
  hops and a small PowerShell receiver on the PC;
- file integrity on the VPS with a verdict the server pulls, so no notification token lives on the VPS;
- password quality rules, one shared TLS policy for every site, and system mail kept local and
  collected into notifications;
- the earlier pass's settings captured as roles, and a written standard that every new service follows.

**How the boot-loader password was made safe.** A boot password must never block an unattended boot. Instead of trusting the menu generator, the role builds a candidate config in a
scratch location, a verify script checks it
(policy and syntax), and only a passing candidate leads to regenerating the real config. The
verify then runs again on the live file. The stat override that keeps the stock generator from running
twice was proven to survive a package upgrade with a throw-away package.

**How the sandboxes were tested.** Every option set ran first as a transient unit through `systemd-run`,
with the unit's real command or a harmless equivalent, and the output was compared with an unsandboxed
run. That included a real share mount for the backup job. Each daemon was then restarted once and its
function checked.

**What broke, and how it was fixed:**

- **No-new-privileges and privileged helpers.** Testing under `systemd-run` showed that the strictest
  profile breaks units that rely on a privileged helper; those got a profile without it.
- **Mounts that vanished.** Mount-namespace options would have hidden the backup job's share mount from the
  rest of the host; units that mount things now use a profile without any of those options.
- **rsyslog validation under AppArmor.** Validating the rendered file from Ansible's temporary path failed
  because AppArmor confines rsyslog's reads. The role now writes the file, validates the live config tree,
  and stops before the restart on a failure. Stopping rsyslog for a test also needed its socket unit
  stopped, or socket activation started it again at once.
- **A root-only log file.** The log shipper runs unprivileged and couldn't read the intrusion detection
  agent's own log, so that agent was switched to journald and rsyslog now writes the file itself.

At the end the health checks matched the baseline on both hosts, and a full dry run of the hardening
playbook reported `changed=0` on both Linux hosts and on the gaming PC.

## 2026-11-01: static checks in CI

The repository gained a GitHub Actions workflow that runs on every push and pull request. It lints the shell
scripts, the PowerShell and the YAML, checks relative Markdown links offline, and runs a secret scanner over
the full history. The workflow only has read access to the repository and uses no secrets. Its one action is
pinned to a commit hash, and the binaries it downloads are pinned to a version and checked against a hash.

**Decisions from the first run:**

- **Template placeholders that didn't parse.** Two backup scripts had unquoted placeholders in their config
  blocks, which is a shell syntax error and also stopped the linter from reading the rest of each file. They
  are quoted now. Quoting them also let the linter check the rest of each file, and its findings were fixed.
- **Single quotes on purpose.** A few scripts hand literal text to another interpreter (`sed`, a query
  language, a script running inside a transient unit). Those lines carry an inline exception with the reason,
  so the rule still applies everywhere else.
- **PowerShell thresholds.** Errors and parse errors fail the check; warnings and informational advice are
  printed for review. These scripts target Windows and can't run on the Linux runner. The single error was a
  false positive, a random value converted only to be stored encrypted, and it is suppressed in that one
  script with a written justification.
- **YAML strictness.** The check runs in strict mode on a relaxed base, with line length and aligned columns
  after commas allowed. Syntax errors, duplicate keys and indentation problems still fail it.

## 2026-11-01: a benchmark scanner and a Kubernetes lab

**Scanning.** The first sandbox for the scan gave wrong answers because it changed the mounts the checks inspect. It was adjusted until a sandboxed run matched an unsandboxed one rule for rule.

**A Kubernetes lab.** A small k3s cluster runs in containers, managed with Helm and Kustomize, to learn on without changing real services. It is not reachable from the internet and holds only demo workloads.

**A lesson from the lab.** A rollback test unloaded a kernel module that other networking relied on. Kernel networking modules can depend on each other in ways the module tools don't show, so unloading one can remove another. The hardening standard now forbids unloading the modules container networking depends on, and health checks are read unfiltered when testing a change.

## 2026-11-01: tuning from the benchmark scans

A round of items from the scans went in across several Ansible roles, split so no two changes touched the same role at once. New audit rules were measured per key before being kept. One trap: removing a metapackage would have left many packages as autoremove candidates, including some still in use, so the role now marks them as manually installed first. A health check, a role drift check and a rescan closed out the work.

## 2026-11-11: the build cache, again

The system disk was filling up. Most of it turned out to be application data unrelated to the lab, plus 48 GB of Docker build cache that the daily trim should have removed. The trim had been running every night and reporting nothing to do: a recent Docker release had renamed the flag that sets the cache size, and the old name was accepted silently and ignored. Both the after-build trim in `hl-compose` and the daily timer now use the new flag, and the timer also prunes dangling images. The AIDE baseline was refreshed after the unit edit. Lesson: a maintenance job that always reports zero bytes reclaimed deserves a look, even when it exits cleanly.

## 2026-11-17: the integrity check meets a large update

A large package update made the VPS's integrity check run longer than its time limit; the stale-verdict alert on the server caught it. The upgrade-explaining step looked up and re-verified packages once per changed file, and a large update changes tens of thousands of files. The step was rewritten to build one file-to-package map and verify each package once, which brought the run down to a couple of minutes. A second bug showed up during testing: on a merged-`/usr` system the package database and the scanner spell the same path differently, so both spellings are now compared. A killed run now records an error verdict. A few noisy, self-rewriting state paths were tuned so the report stays readable. Every change went through the role: dry run, apply, re-run with `changed=0`. The new version was first tested against a real report before it was deployed.

## 2026-11-27: the system disk, a third time

The system disk filled up again. The build cache was within its cap this time; the growth was everything around it. Frequent application deploys had left many old image tags in the local image store and in the cluster's own store, and one application kept many separate browser profile directories, each holding components the browser downloads again on demand. A manual pass over those freed a large amount of space.

To stop it recurring, a new job, `hl-disk-clean`, runs from a timer every half hour. It reads free space and normally exits at once. It cleans when free space is under a limit, when the disk has grown by a set number of gigabytes since its last clean, or when a week has passed, so a burst of deploys triggers a clean within the half hour instead of waiting for a nightly run. A clean trims application caches through a hook (only for data directories that are not open), removes image tags older than the newest few builds that no container uses, prunes dangling images, caps the build cache and removes unused images from the cluster store. It records the disk level afterwards and warns in the journal if the disk is still under the limit, which would mean something else is growing.

The unit went through the standard for new services: the script was first run inside a transient unit with the planned sandbox options, measure-only and then a forced clean, before anything was installed. The first sandbox attempt was too strict for the cleanup to reach its target folders; the unit keeps the strict profile with a minimal, narrowly scoped permission grant. Exposure dropped sharply. The role was dry-run, applied and re-run to no changes, the health snapshot of containers and pods was identical before and after, and the integrity baseline was refreshed.

Lesson: cap the disk, not one kind of file. Each earlier fix capped the artefact that had caused that incident, and the next incident came from the next artefact.

## 2026-12-11: the cleanup that deleted a sleeping app

A small internal web app wouldn't start: its pod reported that its image was missing, and its pull policy forbids fetching one. The image had been built locally and imported straight into the cluster's image store, so there is no registry to pull it back from. The cause was `hl-disk-clean`'s last step. It used the container runtime's "remove every unused image" prune, and the app sleeps at zero replicas when nobody is using it. While it slept, its image counted as unused. With the disk below the free-space limit the clean was running every half hour, so any idle stretch was enough.

The prune was replaced with an explicit loop that keeps three kinds of image: locally imported ones (identified by the default-library name prefix, which also covers official images), pinned images such as the pod sandbox image, and anything a container still uses. Everything else is removed as before, because it can be pulled again. A regex setting adds extra keeps. Asking the cluster API which images the workloads name would be more precise, but the job runs with no network access by design, so it uses a rule based on image names. A dry run inside the same sandbox confirmed that no local image would be touched; then the app's image was re-imported and the pod recreated.

## 2026-12-14: AppArmor profiles for the proxy and the mail daemon

A question from the owner started this: if a new flaw is found in one of the services, how far does an attacker get? The answer for containers and cluster pods was already "inside a confined process". The two internet-facing daemons on the VPS now each have an AppArmor profile in addition to the systemd sandbox.

Both profiles were written from an inventory of what the daemons really touch: the proxy's full configuration dump, its open files and temporary directories; the mail daemon's settings, lookup tables, queue layout, chroot and service table. They went into the VPS hardening role as templates with a mode variable per daemon, plus tasks that syntax-check, load and (for a rollback) unload them.

The rollout followed the standard: a health baseline first, a dry run, the apply, then one planned restart of each daemon at a quiet moment so the profiles could attach. The health check matched the baseline afterwards. The daemons were then exercised: every public site, a config test, reloads, an encrypted session on the mail port and local deliveries. The staged rollout found one missing rule, the machine identifier that every mail daemon reads for logging. After adding it the log stayed empty, a re-run of the role changed nothing, and the integrity baseline on the VPS was refreshed.

One thing went wrong on the way: the audit search tool hung when run through a remote shell, because without a terminal it waits on standard input. Reading the log file directly avoids it.

Lesson: write the profile from the daemon's real inventory, then let log-only mode find what the inventory missed. It is quicker than starting from a generic profile and loosening it, and it ends tighter.

## 2026-12-14, later: both profiles enforcing

With the log clean, both profiles were switched to enforce the same day. The order mattered: a real message was sent through the whole mail path while the profiles were still in the first stage, so a missing rule would have been logged instead of blocking mail. Nothing was logged. The mode variable was then changed, dry-run and applied. No restart was needed: every running process of both daemons reported the enforcing profile at once.

A second message then travelled the same path under enforcement, the config test and reloads of both daemons worked, and the health check matched the baseline again. The blocking was proven directly, by starting a command under each profile as root: reading the system's password hashes under the proxy profile and running an ordinary tool from a shell under the mail profile were both refused by the kernel. A re-run of the role changed nothing, and the integrity baseline was refreshed.

Lesson: test the real path before switching a profile to enforce, and prove the refusal afterwards. A profile that has never refused anything has not been tested.

## 2026-12-14, later still: a kernel-call filter on the same two daemons

The owner's follow-up question was what else stands between a hijacked daemon and the rest of the machine. The answer was a kernel-call allow-list and a ban on memory that is both writable and executable, added to the web proxy's sandbox entry in the role.

Reading the units first changed the plan. The mail daemon's packaged unit already carried both settings, so the work there shrank to a small addition. The second surprise came from a probe: the broad "ordinary service" group of calls still includes the newer asynchronous I/O interface on this version of the init system, and there is no named group for it. Those calls, the kernel keyring and the cross-process memory calls were subtracted by name for both daemons.

One detail needed a test to settle. Added to the mail daemon's packaged allow-list, a plain subtraction kills the process that makes the call, because that is the unit's default action. The same subtraction with an error code attached refuses the call and lets the program carry on. Both forms were tried in a throwaway unit before either went near the real one.

The rollout followed the standard: health baseline, options tried in a throwaway unit, dry run, apply, then one restart of each daemon at a quiet moment with an empty mail queue. Afterwards the health check matched the baseline, both daemons reloaded cleanly, encrypted sessions worked on the web and mail ports, local delivery worked, and two real messages travelled the whole mail path. A re-run of the role changed nothing and the integrity baseline was refreshed.

Lesson: check what a group name really contains on the version you run. The name promised less than the list delivered.

## 2026-12-14: a second thing that deletes unused images

Three days later the same app lost its image again, with the fixed cleanup job reporting nothing removed. The cluster's node agent has its own image garbage collector. When the disk holding the image store passes a high-water mark (85% by default), it deletes images that no container is using until usage drops back to a low-water mark, and a scaled-to-zero app has no container. The lasting fix works at the container runtime level: locally built images are now **pinned**, a label the runtime reports to the node agent, whose garbage collector always skips pinned images. The app's deploy script pins every new build, and the other locally imported app was pinned too. Lesson: image-store pressure makes every unused image fair game, so keep the image-store disk well below the garbage-collector threshold.

## 2026-12-21: an encrypted folder for personal documents

The secret store covers credentials, but personal documents are not credentials and no service needs them. They got their own tool: an encrypted folder built on gocryptfs with a small wrapper, `hl-vault`, for create, open, close and status. The package went in through the same Ansible role as the other command-line tools, with a dry run first and a second run that reported no changes.

The design question was where the key lives. Since nothing automated needs these files, the answer was nowhere: the passphrase is typed on open, never stored, and the folder locks itself after ten idle minutes.

Before trusting it, a throwaway folder with a test passphrase went through the whole cycle: create, open, write a file, search the encrypted side for the plaintext (not found), read the open file from another account with elevated rights (refused), close, and wait out a shortened idle timer to watch it lock by itself. The file-integrity baseline was refreshed after the install.

Lesson: sort data by who needs it. If no service does, the best key store is none.

## 2026-12-24: the assistant's remote session server becomes a boot-time service

The AI coding assistant can serve its sessions to the vendor's web and phone apps, which until now only worked while someone had started it in a terminal on the server. After a power cut that meant logging in to the server first. It is now a system service that starts at boot under the ordinary user account and restarts itself if it stops. It makes outbound connections only, opens no port, and is reached through the account sign-in.

Two details took some thought. The per-user runtime folder exists only while that user is logged in, so a service that must work straight after a boot cannot rely on it; the unit gets a private runtime folder of its own instead of keeping a user manager alive from boot, which can interfere with other session handling on the server. And only one such server may serve a folder at a time, so the unit was enabled but left stopped while a terminal copy was still in use.

Before installing it, the same command ran as a throwaway unit with the same settings and no login environment, in a test folder, and connected. Its sandbox entry went in through the same Ansible role as every other unit, with a dry run first and a second run that reported no changes, and the file-integrity baseline was refreshed.

Lesson: test a boot-time service the way boot will run it, without the environment a logged-in terminal quietly provides.

**2026-12-25: the cleaner covers every unused image.** The disk cleaner only knew the image names of one application, so images left behind by every other build kept piling up: about a hundred unused tags by the time anyone looked. The cleaner now also removes any image tag that no container uses once it is two weeks old. Two kinds are kept on purpose: base images, because they make rebuilds fast, and the local copy of any image that was imported straight into the cluster, because that copy is the only source if the cluster ever loses it. A lesson about reading the numbers: the build cache looked twice its limit while the trim reported nothing to free. The total counts layers that are shared with existing images a second time; only the private part is real cache, and that part was at its limit all along.

## 2026-12-29: a longer idle timer for the encrypted folder

The encrypted folder's idle lock went from ten minutes to one hour. Ten minutes turned out to be shorter than a normal working session: the folder would lock between two steps of the same task, and the passphrase had to be typed again each time. The wrapper's default was changed, and a single open can still ask for a different timer through an environment variable.

One thing to know: the timer is fixed at the moment the folder is opened. A folder that is already open keeps the timer it started with, and the new default applies from the next open. Closing by hand still locks it immediately.


## Late December 2026: certificate renewal under the web proxy's AppArmor profile

Certificate renewals under the web proxy's enforced profile turned out not to go through. The certificate tool proves control of a name by writing a small temporary configuration file outside the proxy's own configuration folder and asking the proxy to test and reload with it included. The profile had no rule for that one file, so the proxy's configuration test was refused and the tool gave up. The kernel's audit log named the exact file, which made the cause a matter of reading one line.

The fix was a single read rule for that file in the profile template, loaded in place through the hardening role with no restart of the proxy. The real renewal path was then checked end to end: the renewals went through, the daemons picked them up, the audit log showed no new refusals, the public sites answered exactly as before, and a second run of the role reported no changes. The file-integrity baseline was refreshed afterwards.

In the same session a leftover log-rotation rule from the operating-system upgrade was removed through the role. The upgrade split one package in two and left the old rule file behind beside the new one; both named the same logs, so the nightly rotation ended with an error although the other logs were rotated. The role now removes the old file only when the new one is present.

Lesson: enforce mode is only proven for the things that have run under it. Anything that runs monthly or on a long timer, such as a certificate renewal, should be run once for real straight after a profile is enforced, with the audit log open.

## 2026-12-31: SSH keys to P-384, a pre-shared key on every tunnel, the mail hybrid

At the end of 2026 US government agencies published guidance to move off elliptic curves smaller than 384 bits on a faster schedule, naming both P-256 and Ed25519. Nothing in the most urgent group of that guidance was in use here. The curves in the slower group were: every SSH host key and login key was Ed25519.

OpenSSH has no post-quantum signature keys yet, so the available step was ECDSA P-384 with RSA as the second choice. Every SSH server now has a P-384 host key and accepts only P-384 or RSA login keys, and every client key was replaced. Key exchange keeps the post-quantum hybrid first; the plain curve25519 exchange was removed, with P-384 and two large Diffie-Hellman groups left as fallbacks for older clients.

The order mattered more than the settings, because the machines being changed are reached over the same SSH they were changing. For each server: open a second standing session first; add the new host key and offer it beside the old one; reload, never restart, and test a brand-new connection; add the new login key beside the old one and test with only that key; switch the client configuration and test every route to the server; and only then remove the old key and the old algorithms. Afterwards the services that use SSH were run for real and the journal was searched for key and host-key failures.

What was learned along the way:

- A client keeps preferring the host key type it already trusts. Offering a new key beside the old one teaches the client the new key, but it goes on using the old one until the server stops offering it. The old key has to be removed on the server to finish the move.
- Read a server's new host key over the session that is already trusted, and add it to the client's list before removing the old entry. Removing first leaves no trusted path for a moment.
- A script that names a key file by its old name keeps working if the old name becomes a link to the new key. That turns "find every reference" from a precondition into a cleanup.
- The installer that sets up new machines carries its own list of login keys. It had to be rebuilt too, or the next new machine would have been given keys the servers refuse.

In the same pass the last tunnel without a pre-shared key got one per node, switched on all ends in a single run while workloads kept running, and the mail daemon on the VPS was set to offer the post-quantum hybrid group first, with the classical groups kept behind it for other mail servers. The VPS was then brought up to date; its firewall rules and listening ports were compared before and after and matched.

## 2026-12-31: the server moves to the next long-term release

The server was upgraded in place to the next Ubuntu long-term release, the same step the VPS took earlier in the month. The reason is cryptography: the new release ships the SSH and TLS libraries that carry the standardised post-quantum key exchange, which the old release will never receive through updates.

**Preparation.** A written runbook, a fresh backup, and a small script that records an inventory before and after (enabled units, timers, listening ports, firewall rules, mounts, exports, tunnels, kernel settings, cluster workloads, public status codes) so the two can be compared line by line. The upgrade was kept to one kind of change at a time, so that secrets sealed to the machine would still open afterwards.

**What went wrong during the upgrade, and the fixes.**
- The upgrader stopped early with "operation not permitted" while unpacking a package that ships a set-user-ID program. The cause was inheritance: the upgrade had been started from inside a sandboxed service whose hardening forbids creating set-user-ID files, and every child process inherits that filter. Package work is now always started as a transient unit by the service manager itself, so it inherits nothing.
- A newer build of the target release's Python, installed earlier from a third-party archive, owned files the distribution's own package wanted. Those packages were removed and the upgrade resumed.
- While the privilege-escalation tool was being replaced there was a short period with no working copy of it. A temporary root timer, set up beforehand for exactly this case, ran the repair and was removed afterwards.

**What the new release changed at first boot, and the fixes.**
- **Mandatory access control and the cluster's containers.** Containers that run with no-new-privileges now carry a two-part security label, and the container runtime's stock profile only allows signals and tracing between processes with the plain one. Signals inside a container were refused: a privilege-dropping helper spun forever and one database pod never started, and language runtimes that signal their own threads were degraded. The fix is an own copy of the runtime's profile with two added rules for the new label, loaded before the cluster starts (the runtime keeps a profile that is already loaded). The refusals are written to the audit log, not the kernel log, which is where to look first.
- **Mandatory access control and the tunnel helper.** The release confines the tunnel start-up tool. A tunnel whose configuration calls one of our own hook scripts failed to start until that script was named in the profile's local override file.
- **Audit rules load earlier in boot.** One watched path does not exist that early, and a single failing rule failed the whole unit. The rules file now tells the loader to continue past such a rule.
- Package defaults came back for one accounting setting; the hardening playbook's dry run showed it and the role put it back.

**Result.** The before and after inventories match where they should (firewall, exports, tunnels, kernel settings, sealed secrets, boot measurement, cluster nodes, public status codes). The server's SSH now offers the standardised post-quantum hybrid first, with the older hybrid kept for clients that need it, proven with real connections. The file-integrity baseline was rebuilt for the new release.

**Remote desktop after the upgrade.** The desktop environment on the new release has no X11 session any more, and the remote-desktop server used until now can only start X11 sessions: the login succeeded and the desktop ended at once. It was switched off and replaced by the desktop's own remote-desktop server in its system-wide "remote login" mode, which shows the normal login screen over the connection and then a headless Wayland session. It has its own P-384 certificate and a separate connection credential that lives in the secret store. One thing to check after setting that credential: the tool wrote its credentials file readable by everyone, so the mode was tightened to owner-only straight away.

## 2027-01-01: service keys follow the login keys to P-384

The day before, every machine login key and host key had moved to ECDSA P-384. That left the keys that are not logins: the per-repository deploy keys the nightly Git backup pushes with, the read-only deploy key the GitOps controller pulls with, and the key pair of one internal worker that accepts a single forced command over SSH.

All of them were replaced with P-384 keys, each with the same overlap method so nothing stopped working in between:

1. Add the new public key next to the old one.
2. Switch the private half in the TPM-sealed secret store (and, for the GitOps controller, in its cluster secret).
3. Prove the new key with a real run: a backup run, two controller polls, a real job on the worker.
4. Only then remove the old public key, and prove it again.

**What went wrong:** a small watchdog service reads its key once, when it starts. It kept using the old key from memory, so it worked right up to the moment the old public key was removed, then reported the worker as unreachable. Restarting that service fixed it. The lesson is now in the runbook: after replacing a key, restart every long-running service that loads it, before removing the old one, and check the server's log for which key each client really used.

**Key file names were left alone.** Some files still carry the old key type in their name. The names are baked into an image and several configs, and SSH does not care what a key file is called, so renaming them was judged not worth a rebuild.

## 2027-01-01: a firmware update on a headless server, and what it does to sealed secrets

The server's firmware was brought up to the current release from inside the operating system, using the standard Linux firmware update service.

**The worry beforehand** was the TPM. The server's secrets are sealed to it, and a firmware update can change what the TPM measures. So a temporary root-only copy of the secrets was made first, with a script that can re-seal them from it. After the update every secret opened, each was compared against the copy, and the copy was destroyed the same hour.

**What went wrong:** the first attempt did nothing. The update service normally queues the flash by adding a one-time boot entry, and on this machine that entry did not survive the restart, so it simply started the operating system again on the old firmware. The fix was the service's other mode, where the boot loader starts the updater for one boot, with no extra boot entry.

**The trap in that mode:** the boot loader here is password-protected, with only the normal operating-system entries allowed to start unattended. The updater's menu entry is created protected, so on a server with no keyboard it would have waited at a password prompt forever. It was marked to start unattended for that one boot, and the mode was switched off again afterwards.

Also learned: compare against the firmware's own version string before deciding how far behind a machine is.

The same day the packages left over from the release upgrade were removed, after checking the list by hand that both kernels and everything in use stayed.

## 2027-01-01: cleaning up after the release upgrade

With the new release settled, the server was tidied. The old remote desktop server, replaced by the desktop's built-in remote login the day before, was uninstalled along with its configuration (a copy of the configuration is kept for a week). Configuration left behind by packages that no longer exist was purged, the package download cache was emptied, and old inactive application revisions were removed. About 4 GB came back.

The work ran as its own system job, outside the assistant's sandboxed session, for the reason learned during the upgrade. Afterwards the remote login (with a live session open throughout), file shares, containers, cluster and SSH were checked, and the automation comments that still named the old remote desktop server were reworded.
