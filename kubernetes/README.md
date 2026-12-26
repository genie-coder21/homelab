# Kubernetes: a two-node k3s cluster next to a live Docker host

The roadmap's "two-node k3s" item became real on 2026-11-11. The goal: run the worker pods of a browser
automation app on **both** the server and the gaming-pc, with every stateful piece (database, queue, web
UI, files, secrets) staying on the always-on server, and the gaming-pc acting only as extra capacity
that pods can be moved onto and back off again. It had to be built **without stopping the running
Docker Compose deployment** of the same app.

## Shape

| Piece | Where | Notes |
|---|---|---|
| k3s server (control plane) | server, native k3s | bundled Traefik and service load balancer disabled (remote-display sidecars use hostPorts), Secrets encryption at rest on, flannel vxlan over the LAN |
| Database, queue, UI | **still Docker Compose on the server** for now | pods reach them through a small haproxy container that publishes the two ports on the LAN behind a **source allow-list**; the database and queue containers themselves were not touched |
| Worker pods | one Helm release per node, one StatefulSet per worker | pod = app container + display sidecar sharing an X socket; per-worker local volume for browser profiles; shared folders by hostPath on the server and NFS from the other node |
| Gaming-pc node | WSL2 Ubuntu as a k3s **agent** (owner's choice over a Hyper-V VM) | mirrored networking so the distro shares the host's LAN address; systemd on; joined to the server through a **dedicated WireGuard tunnel** (userspace on the WSL side, which initiates), because mirrored mode delivers inbound traffic only to real Linux sockets, never to the overlay's kernel socket or to iptables hostPorts |
| Remote display for that node's workers | a small gateway pod on the server | one port per worker, forwarded over the overlay; the node itself can't publish hostPorts |
| Images | a private registry on the server, TLS with the homelab's own CA, basic auth | both nodes trust the CA through k3s's `registries.yaml`; pods pull with an image-pull Secret. Since 2026-12-25 the image data sits on the bulk storage drive instead of the system disk: it is only read at pull time, pods run from each node's own copy, and every image can be rebuilt, so a slow drive costs nothing there |
| Secrets | the TPM-bound credstore stays the single source of truth | `hl-k3s-secrets` renders Kubernetes Secrets from it straight into `kubectl apply` on stdin, nothing on disk; the other node holds no credstore and no copies |

## Why native k3s on a box that already runs Docker, UFW and a VPN

An earlier k3s lab here used k3d (k3s inside Docker) precisely to keep k3s's iptables and modules away
from the host. A second machine cannot join a k3d cluster, so the real cluster needed a native server.
The host-side effects were measured with a health snapshot taken before and after (every container's
state, DNS resolution from inside three containers, the HTTP endpoints of the main services, the
WireGuard handshake, the VPN's egress, the firewall rule sets hashed) and the diff was clean. What k3s
does change on the host, and what we live with: the bridge-netfilter sysctls go to 1 (Docker's own
default on most systems), and the kubelet sets `kernel.panic`, `panic_on_oops` and
`vm.overcommit_memory` to Kubernetes' defaults. kube-proxy was told to leave the conntrack table size
alone, since Docker, UFW and the VPN share it.

## The trap: a desktop VPN client hijacks pod DNS

The VPN client's split-tunnel feature marks **every forwarded packet** in the mangle table and then, in
the nat table, redirects any marked DNS query to the home router. That is meant for other devices routed
through the box. Pods are forwarded traffic too, and the VPN's jump sits ahead of kube-proxy's in the
nat PREROUTING chain, so a pod's query to CoreDNS would land on the router and fail to resolve any
cluster name. (The k3d lab had shown the same symptom and worked around it per node.)

The fix leaves the VPN's rules alone. A tiny nftables table (`scripts/vpn-unmark.nft`) hooks
**prerouting at priority -120**, between mangle (-150) and nat (-100), and clears the mark on packets
from the pod CIDR. Because hook priority, not rule position, decides the order, it keeps working however
often the VPN client rewrites its chains. A oneshot unit loads it, is required by the k3s unit and
ordered before it, and gets the usual sandbox drop-in from the Ansible role. Proven from a test pod:
cluster names, public names, the notification server on the host and the LLM on the gaming-pc all
reachable. Never unload bridge modules to "clean up" (that once took every Docker bridge down).

### Keeping the real client address for containers

A packet mark set by other software on the host can contain the bit the CNI port-mapping plugin uses to
say "masquerade this packet". The plugin's rule matches on that bit alone, so it would masquerade more
than hostPort traffic. A second chain in the same table, in the **postrouting hook at priority 90** (just
ahead of nat), clears only that bit, and only for packets not headed to the pod CIDR. Routing has already
been decided at that point, so nothing that routes on the mark is affected, and Docker containers on the
same host keep seeing the original client address. Rule changes are applied atomically, without
restarting any unit. Checked with a health snapshot before and after (identical).

## The platform layer: management UI, entry point, GitOps, shared database, storage

Added once the first workloads were stable, as the base for moving the remaining Compose services over.

| Piece | Choice | Why |
|---|---|---|
| Management UI | Rancher, installed with Helm, single replica on the server | the UI used in a lot of real environments; worth learning on a cluster that matters |
| Terminal UI | k9s (release binary, checksum verified) | fast day-to-day view of pods, logs and events |
| Entry point | Traefik on the server's host network, one entry point per service port | the host firewall keeps deciding who reaches each port; a service keeps its address wherever its pod runs |
| TLS | cert-manager with a private CA (self-signed root, CA issuer) | certificates for in-house names and addresses, renewed automatically |
| GitOps | a private repository of manifests, deployed by Rancher Fleet, drift correction on | the cluster is changed by changing a file; a hand edit is put back |
| Updates | pinned image versions; Renovate, self-hosted as a scheduled job in the cluster, opens pull requests | every update is a reviewed commit and a revert away from the old version; no third-party service is given access to the manifests repository |
| Shared database | one PostgreSQL StatefulSet on the server's local disk, reachable only from labelled namespaces (NetworkPolicy), nightly dump into the existing backup | apps that support PostgreSQL keep their state there, so the app pod itself holds nothing that must stay on one node |
| Shared files | two NFS exports from the server to the second node, carried inside the node tunnel | config folders and the data drive look the same from either node |
| Boot order | k3s waits for the data drive's mount unit | pods never start against an empty mountpoint |

**Movable apps.** The server stays the control plane and the home of all data. An app whose database is in
PostgreSQL and whose files are on NFS can run on either node: it can be moved by hand, rebalanced by a
descheduler when one node is under load, and it restarts on the server if the second node goes away. Apps
that only support an embedded file database stay pinned to the server, because that kind of database does
not belong on a network filesystem.

**Why Traefik sits on the host network.** A proxy on the host network is an ordinary listening socket, so
the host firewall rules that protect everything else apply to it unchanged. The cost is that the proxy is
pinned to one node, which is fine here: so is the data.

**How a movable app is put together.** One replica with a recreate strategy, so two copies never run at
once. Its volumes are host paths that exist under the same names on both nodes: real disks on the server,
the NFS exports mounted at the same paths on the second node, so one manifest fits either node and the
server keeps native disk speed. An init container checks for a marker file in each volume and refuses to
start the app on an empty mountpoint. Short tolerations for an unreachable node bring the app back on the
server about a minute after the second node disappears, and a small DaemonSet keeps every movable app's
image on both nodes so a move never waits for a download. Moving one by hand is a cordon, a rollout restart,
and an uncordon; the service address does not change.

**Rebalancing.** The descheduler runs every few minutes on real usage from metrics-server. When one node is
above its CPU or memory target and the other is well below, it evicts a single labelled pod from the busy
node; priority classes decide which apps go first, and a minimum pod age stops anything from bouncing
back and forth. Pods without the label are never touched.

### Traps

- **A memory limit without a request reserves the whole limit.** On a node whose memory is already
  reserved on paper, such a pod never schedules, however idle the node really is. Give small pods an
  explicit small request.
- **Copying a file into a new directory with a file mode sets that mode on the directory too.** Create
  the directory first, or a non-root process cannot enter it.

- **An HTTP route changes what an app sees of its clients.** A proxy adds forwarding headers, and apps
  that make decisions from the client address behave differently behind it. Test the app's own access
  rules through the new route before switching.
- **Hand-written EndpointSlices need explicit endpoint conditions.** Otherwise the API server adds an
  empty value, the GitOps controller sees drift, and the bundle is redeployed forever. Check that every
  bundle settles after a change.
- **A pod's source address depends on the node it runs on.** Test address-based rules from every node
  the app may run on.
- **Rehearse a data conversion on an isolated copy.** Give the copy no outbound network and read-only
  data, so a rehearsal can never change anything real.

- **A NetworkPolicy lags a brand-new pod.** The policy controller adds a new pod's address to the allow-set
  a moment after the pod starts. A short job that connects to the database in its first second is refused.
  The backup job now waits for the database to answer before dumping; any short-lived client must retry.
- **Chart defaults that collide on a host network.** A proxy on the host network binds its internal ports
  on the host too. The health and metrics entry points were moved or switched off where they clashed with
  ports already in use.
- **Rendering a chart offline can fail a version check the real install passes.** The Helm client assumes
  its own Kubernetes version when templating; pass the cluster's version explicitly.
- **The management UI's first minutes look worse than they are.** Its GitOps component is installed by
  helper pods; the first attempts can fail on a hook that races the custom resource definitions, and the
  retry succeeds on its own.
- **Mount propagation and WSL2.** A volume that asks for host-to-container mount propagation will not
  start on the WSL2 node, because its mounts are private. The marker-file check does the job instead.
- **Converting an embedded database.** The loader needs a writable copy of a database file that is in
  write-ahead-log mode; a read-only mount of the original fails to open.
- **Leave nothing half-migrated on the Compose side.** A helper that restarts stopped containers after
  backups will happily restart the old copy; remove the old container and park its compose file.
- **Drift correction is real.** An object changed by hand during debugging was put back within half a
  minute. Debug with that in mind.

## Add-ons around the cluster

Six small tools, each one a GitOps bundle with a pinned chart version. The long-running parts all sit on
the server and run as ordinary users; the benchmark scanner is the one exception, starting a short-lived
worker on each node for the length of a scan. Together they use roughly a tenth of a gigabyte of memory
when idle. None of them opened a
new port.

| Add-on | Choice | Why |
|---|---|---|
| Cluster state as metrics | kube-state-metrics, scraped by the one existing Prometheus (outside the cluster at first; since 2026-12-25 the whole monitoring stack runs as pods, as do the intrusion-detection engine, the mail-alias service, the notification server and the remote-desktop gateway: same addresses, same data folders, each switched in seconds to a few minutes with a queued-mail and a test-ban check); one Grafana dashboard | pending pods, stuck containers, restarts, short deployments and failed jobs on one page, without a second monitoring stack inside the cluster |
| Pod logs | the existing log collector reads every pod's log through the Kubernetes API and ships it to the existing log store | one search box for hosts, containers and pods on both nodes; nothing has to run on the second node for it |
| Backup of the management layer | Rancher Backup operator, a nightly archive with short retention, included in the normal nightly backup | the management layer's configuration no longer exists only inside the running cluster; application data is backed up separately |
| Benchmark scans | Rancher's compliance operator with the CIS profile for k3s | a repeatable measurement of the cluster's configuration; a scan only reads |
| Restart on config change | Reloader, opt-in per workload, restricted to GitOps-owned namespaces, ConfigMaps only | Kubernetes does not restart an app when its ConfigMap changes |
| CPU and memory per pod | the existing Prometheus reads each node's kubelet directly; one Grafana dashboard | every pod's usage by namespace and node in one place; the permission is the narrow `nodes/metrics` one, not `nodes/proxy`, which would also open the kubelet's exec endpoints; only the three series the dashboard draws are kept |
| Right-sizing | Goldilocks with the VPA recommender only | suggested CPU and memory requests from real usage; nothing is resized automatically |

**Why not the bundled monitoring chart.** It would be a second Prometheus and Grafana next to the ones
already running, for well over a gigabyte of memory. Pointing the existing Prometheus at one small
exporter gives the same answers.

**The log collector's identity.** It has its own service account that can list pods and read pod logs and
nothing else. That was checked with the API's own permission check before use: no access to secrets, no
delete, no exec. Its token is kept in the server's encrypted credential store and handed to the collector
at start.

**The management backup's secrets are encrypted.** They are encrypted inside the archive with a key held
in the server's encrypted credential store. The first archive was checked by decrypting every secret in
it with that key.

**Reloader and GitOps drift correction have to be introduced to each other.** Reloader triggers a restart
by writing an annotation into the pod template. Drift correction sees a field that is not in git, puts it
back, and the app restarts a second time. Each workload that opts in gets a rule telling the GitOps tool
to ignore that one annotation. Tested with a throwaway app deployed through git: one ConfigMap change, one
restart, bundle still in sync.

**Recommender only.** The VPA updater and admission webhook are switched off. The recommender watches
usage and writes suggestions; a person decides what to do with them.

## Hardening the cluster against a benchmark

Hardening steps taken after the benchmark scan. The API server settings live in a
configuration-management role, like every other hardening setting on the host.

| Control | How it is done here |
|---|---|
| API audit log | A policy file plus rotation, retention and compression flags, added through a k3s configuration drop-in so the installer's own config file is never edited |
| Audit log off the server | A small dedicated forwarder follows the audit log and sends each line over the existing log-shipping path to the second machine, buffering on disk so nothing is lost in transit. It runs sandboxed and keeps no second copy on the server |
| Process limit per pod | A per-pod process limit set in each node's kubelet configuration, so one runaway pod cannot exhaust a node |
| What the audit policy records | Access to secrets, config maps and tokens is recorded as who, what and when, never the content; so are shells, port-forwards and proxies into pods; changes are recorded, with the request body where that helps to see what was changed |
| Service-account tokens | Expire when they say they do; the server's silent extension is switched off |
| Pod Security Standards | Pod Security admission, with the namespace labels kept in git. Enforcement at the strictest level was tested by confirming that a privileged pod is refused |
| Network policies | Namespace-scoped ingress policies kept in git: pods of the same namespace may talk to each other, pods of other namespaces may not. Any other source needs its own rule with a port |

**Try the audit policy somewhere disposable first.** A policy the API server does not accept stops it
from starting. The policy and the flags were first mounted into a throwaway single-process cluster of the
same version in a container: it started, a created secret was logged without its value, and a change by an
admin user was logged with its body. Only then the real restart.

**Restarting the control plane without touching the workloads.** A list of every pod with its restart
count and unique id was saved before the restart and compared after: identical. The API was away for a
few seconds; running containers are not children of the service and were not affected.

**Check the token change before making it.** The API server counts how often a token is used past its
real expiry. That counter was zero, so nothing was relying on the extension.

**Network policies were measured in, not guessed.** Throwaway pods on both nodes and in two namespaces
were tested from every kind of source: the local node, the other node, a container outside the cluster,
the same namespace, another namespace. Applying deny-by-default to the test namespace first showed what a
pod actually sees as the source in each case. The connection-tracking table was then read to confirm who really
connects to the app pods. Low-risk namespaces went first. After each step, the paths that must work and
the paths that must now be refused were both tested.

## Sleep when idle: scale to zero on owned hardware

In a cloud, scaling to zero saves money. On hardware you already own it saves memory and nothing else,
so it is only worth doing for pods that are heavy and rarely used. Two mechanisms cover the two kinds
of pod, and both wake a pod without anyone starting it by hand.

| Kind of pod | What wakes it | Tool |
|---|---|---|
| A web app someone opens now and then | the first request | a wake-on-request service plus a plugin in the Traefik entry point |
| A worker driven by events | work waiting for it | KEDA, an event-driven autoscaler |

**Web apps.** The entry point asks the wake-on-request service before it forwards a request. If the app
is asleep, a person in a browser gets a small waiting page, and anything that is not a page load (an
API call, a webhook, a script) is simply held until the app answers, so callers never receive HTML they
did not ask for. The waiting page is one self-contained file: no external fonts or scripts, a progress
bar that runs a little longer than the measured start time so it finishes early instead of late, and it
respects the reduced-motion setting. After thirty idle minutes the app goes back to zero.

What made it reliable:

- **Measure the start, then fix the probe.** An app can answer seconds before it is marked ready, when
  its startup probe only looks every few seconds. Probing every second made the wait follow the app.
- **Ready means routable.** The service reports an app ready only when the cluster actually routes to
  it, and a short retry at the entry point covers the moment before the network rules catch up.
- **In-cluster callers go through the entry point too.** A Service that other pods call by name was
  pointed at the entry point, otherwise a call from inside the cluster would hit a sleeping app and fail.
- **Keep-alive for busy apps.** An app that is working without incoming requests can renew its own stay
  by telling the wake-on-request service to keep it up.
- **Monitoring must not wake things.** The outside availability check is recognised and answered without
  starting the app.
- **The plugin is pinned in git.** Its source is generated into the repository at a fixed commit, so the
  entry point downloads nothing when it starts.

**Event-driven workers.** KEDA runs in its own namespace with the strict Pod Security level, a same-namespace
network policy, and memory limits set from measured peaks. It may read Secrets only in its own
namespace, so trigger credentials go through one cluster-wide authentication object instead of being
copied around. It was verified with a throwaway workload that went from zero to one and back on a
database trigger. Triggers are written to fail safe: an explicit stop is checked first and
always reads as "no work", and a failed query changes nothing.

**GitOps and scale to zero fight unless told not to.** Three things had to be settled:

- A manifest that pins a replica count undoes every sleep at the next sync. The count was removed from
  the manifests and the GitOps tool was told to ignore that field.
- The autoscaler writes a certificate into two cluster objects at run time. The GitOps tool was told to
  leave those fields alone, otherwise it would strip them and break the metrics API.
- A chart with a fixed replica count wakes every sleeping worker on each upgrade.

## Deploying

A deploy script runs the test suite as a gate, builds and pushes the images tagged with the git commit,
pauses the release's workers through the app's own pause mechanism and waits for each to reach a safe
point, runs `helm upgrade --install` so **every worker of that release recreates at once** (the owner's
rule), waits for fresh heartbeats, resumes what it paused and restores any per-worker holds exactly as
they were. Helm's rollback gives the previous images back in one command.

## Traps found on day one

- A fresh worker is **not idle**: it picks up queued work within a minute. Pause first, or assign work, before the first install.
- Pods on the server node reach a Docker-published port masqueraded as the Compose network's gateway, so the proxy's allow-list had to account for that masquerade, or the TCP handshake succeeded and the next packet was dropped.
- Docker Compose does not recreate a service when only an inline `configs:` content changes; force it.
- Never give a pod a hostPort that Docker already publishes on the same host; the two DNAT chains fight. The k3s sidecars got their own port range.
- Helm's `index` on a nil map fails; guard optional maps with a default. And `default` treats `false` as empty, so a boolean switch must be tested directly.
- WSL 2 mirrored mode: only userspace listening sockets receive inbound traffic; interface names change across restarts; the host's own address is the distro from inside. A tunnel the distro initiates sidesteps all three for the cluster.
- NFSv4: nested exports on one filesystem inherit the parent's options; export separate bind mountpoints.
- Changing a node's IP after registration: delete the node object and re-register, or the kubelet cert no longer matches.


## A third node, and apps that float across three (2026-12-12)

A spare laptop joined as a third node (how it was installed and prepared is in [network-install](../network-install/)). It reaches the server through the same WireGuard tunnel as the gaming-pc node, as a second peer, so flannel, the kubelet and NFS all ride inside it and the node keeps one cluster address on wire or Wi-Fi.

- **Tainted on purpose.** Nothing is scheduled there unless its manifest tolerates the taint. Apps chosen for it also carry a preferred node affinity, so the laptop is their home and any later restart brings them back by themselves. If the node drops out they restart on the server, and a descheduler profile evicts them once the node is ready again, one at a time and never a pod younger than twenty minutes, so they return home without anyone moving them.
- **What went there:** the cluster's management UI and a few light web apps whose state is in the shared PostgreSQL. The big data drive was left off the node at first and added the same day, once the wired link had shown itself steady; apps that only read a little from it may now run there too, while apps that move large files keep floating between the server and the gaming-pc only.
- **An order of preference, and what must never float (2026-12-25).** Two stateless helpers (the resource-sizing recommender and its dashboard) now float too, with two weighted preferences so the order is laptop first, then the gaming-pc node, then the server. Three apps that looked like easy candidates stayed pinned to the server: each keeps an embedded database that is written all the time, and on the other nodes that folder is a network mount. An embedded database on a network mount corrupts, so the pin is written into each manifest together with the reason.
- **Addresses never change.** Every app is reached through the one Traefik entry point on the server, which follows the pod to whichever node it runs on.
- **Config folders by NFS at the same path.** The server exports the apps' config folder to the node inside the tunnel and the node mounts it at the path the server uses, so one hostPath manifest works on all three nodes. A guard init container refuses to start on an empty mountpoint.
- **Measured.** With the laptop cut out of the cluster abruptly, the apps were back on the server after 81 to 96 seconds, at the same addresses. One command moves an app to a named node: it closes every other node for new pods for the seconds the restart takes, then reopens them.
- **Three-way pod traffic** needed the gaming-pc node's tunnel range widened to include the new peer; that was done live, without restarting the tunnel.

**Trap: one bad chart reference stalls every GitOps update.** The first push that day changed nothing. Fleet reported the repository as stalled: an upstream Helm chart index had started redirecting to an OCI registry with a tag format Fleet rejects, and Fleet processes all bundles of a repository or none. The bundle list still showed everything as ready, from the last good commit. Pointing those charts straight at the OCI registry fixed it. After a push, check the repository's stalled condition, not just the bundles.
