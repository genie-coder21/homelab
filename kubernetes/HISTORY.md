# History

## 2026-11-22 (later still): an off-host copy of the audit log

The audit log is forwarded to the second machine, where the receiver that already takes the hosts' logs
files it in a folder of its own.

How: the audit log is readable by root only, and the host's normal log daemon deliberately does not run
as root. Instead of loosening either, a second, single-purpose instance of the same log daemon runs as
its own sandboxed service: one input (the audit log), one output (the forwarder with a disk queue), no
local files. It remembers how far it has read, so a restart neither loses nor repeats lines. That was
tested by counting lines on both sides before and after a restart.

What broke: with every capability removed, the forwarder could not save its read position. Root without
capabilities is stopped by ordinary file permissions like anyone else. The sandbox was adjusted
minimally until the real paths worked. Lesson: "root with no capabilities" is a much smaller thing than root, which is the point, and it has to
be tested with the real paths.

Also new: a written inventory of everything the server ships to other machines, with size, growth,
retention and where each destination is configured, and a rule that anything new gets a row.

## 2026-11-22 (later): audit log, Pod Security levels, network policies

Hardening after the benchmark scan: an API audit log with a policy, token expiry, Pod Security levels
and namespace network policies. The README has the design and how each step was
tested.

What broke, and how it was fixed:

- **The first audit policy was too loud.** One controller's routine chatter made up half of the log. The
  policy was tuned to drop that noise. The policy file is only read when the API server starts, so the
  fix cost a second restart. Lesson: measure the policy's volume in the disposable cluster too, not
  only that it loads.
- **A namespace label set in two places made the GitOps tool redeploy one bundle every few seconds.**
  The bundle ships its own namespace object, and the same label was also given through the bundle's
  namespace-labels option. The object was applied without the label, the label was added, that counted
  as drift, and round it went. Nothing restarted, but the new audit log filled with it, which is how it
  was noticed within minutes. The label now lives in one place. Rule: the namespace-labels option is
  only for bundles that do not define their namespace themselves.
- **Containers outside the cluster are not hidden behind the node's address.** Under a deny-by-default
  policy their traffic arrives with its own source address, so it is refused unless a rule allows it.
  Lesson: test every kind of source before applying a policy to a real namespace.

## 2026-11-22: six add-ons, and a first benchmark scan

Added in one sitting, each as its own GitOps bundle: cluster-state metrics with a dashboard, pod logs
into the existing log store, a nightly backup of the management layer, a benchmark scanner, a
restart-on-config-change controller, and a right-sizing recommender. The reasoning for each is in the
README.

How it was checked: a list of every pod with its restart count was saved before and compared after, and
no pod that existed before had restarted. Every query on the new dashboard was run against Prometheus
before the dashboard went in. The log reader's permissions were tested, including what it must not be
able to do. The first backup archive was opened and every secret in it decrypted with the stored key.

What broke, and how it was fixed:

- **A collector option that exists for one source does not exist for the other.** An option valid on the
  collector's Docker source is not accepted on its Kubernetes source; a relabel rule does the same job.
  Lesson: a validation step must stop the rollout when it fails.
- **A backup operator and its volume waited for each other.** The operator's pod needs the volume; the
  bundle holding the volume had been told to wait for the operator. The volume bundle now waits for the
  custom resource definitions only.
- **The backup schedule is in UTC**, and the operator did not pick up a changed schedule until the backup
  object was recreated. The time was chosen so the archive is always ready before the nightly backup
  picks it up.
- **Drift correction undid the restart controller's work.** Described in the README; solved with an
  ignore rule per workload and proven with a throwaway app.
- **The benchmark scan could not finish by itself.** The scanner starts one worker per node on the host
  network and each worker hands its result to a collector through a cluster service address. On the
  second node (WSL2, mirrored networking) a host-network pod cannot reach cluster service addresses.
  Ordinary pods on that node are unaffected. The worker had finished its checks, so its result was
  delivered to the collector from the server instead, and the scan completed in seconds.

## 2026-11-20: the GPU worker goes into use, with an automatic fallback

The worker from the entry below is now used for real. A job is prepared for one machine or the other,
so one setting decides where new jobs go, and a small service on the server keeps that setting right:
it checks the worker regularly. Several good answers in a row send new jobs to the gaming-pc; a single
bad answer (PC busy, off, or the pod gone) sends them back to the server at once. Work already in
progress is not interrupted.

Tested with real jobs in both directions, including a forced "busy" while idle: the fallback and the
return both happened promptly.

What broke: one kind of job depended on files only the server could see. They now live on storage both
sides share. Lesson: a remote worker needs the same view of the data as the machine that sends the
work.

Also changed: the worker's handling of incoming jobs was tightened, and stopping a job on the server
now stops it on the worker too.

## 2026-11-20: a GPU worker pod on the gaming-pc's node

The gaming-pc's graphics card is far faster than the server for some work and is often free, so the
cluster got a worker pod that can use it for GPU jobs sent from the server.

How it is put together:

- The gaming-pc reports whether it is busy. The worker checks before every job and refuses unless the
  PC is clearly free. The people at the PC always win.
- A pod on the gaming-pc's node is given access to the card.
- The worker accepts jobs only from the server, over an authenticated channel limited to the one task
  it exists for. It runs as an ordinary user on a read-only filesystem and is not reachable from
  outside the cluster.

Tested before anything depends on it: the card is visible in the pod, a real job finishes much faster
than on the server, anything outside the worker's one task is refused, and a busy, stale or missing
status is refused.

What broke on the first start: a file-copy step in the image build gave a new directory the file's
mode, so the worker could not read its own configuration; and a stored credential came back without
its final line break, the same trap already noted in backups. Both fixed.

## 2026-11-19 (later still): a second app moved, with a rehearsal first

A second, larger app was moved to the cluster and its state moved into the shared PostgreSQL. The
conversion was rehearsed first on an isolated copy in its own namespace, compared with the running app,
and removed. The real move followed the same steps, with data compared before and after. Downtime was a
few minutes.

Services on both sides keep reaching each other under their existing names while the move is in
progress. No setting in any app had to change.

What broke: a hand-written EndpointSlice without explicit endpoint conditions made the GitOps controller
redeploy its bundle in a loop, because the API server fills in an empty value that then counts as drift.
Fixed through git.

## 2026-11-19 (later): the first movable app, and the descheduler

One small service was moved from Compose to the cluster as the pattern for the rest: image pinned to the
version that was running, its state moved into the shared PostgreSQL (row counts compared), the old address kept through a new entry point on the proxy, and
the old container removed with its compose file parked for rollback.

Then the point of the exercise: the app was moved to the second node and back by hand. Both moves took
well under a minute, the address never changed, and from the second node everything
the app depends on was reachable.

What broke: the first move left the container unable to start on the second node, because the volume
asked for mount propagation that a WSL2 node cannot give. Removed through git; the next move worked. The data migration also needed a scratch copy of the old data and not a read-only one.

The descheduler went in the same day, deployed from the manifests repository, reading real usage.

## 2026-11-19: the platform layer (management UI, entry point, GitOps, database, NFS)

The owner decided to move more of the server's services to the cluster, wanted Rancher as the management
UI, and wanted apps to be able to run on either node. That needs a base first.

Built in one sitting, with a health snapshot before and after (identical apart from the new pods):

1. cert-manager and a private CA; Traefik on the server's host network as the single entry point;
   Rancher behind it; k9s for the terminal.
2. A private manifests repository, a read-only deploy key held in the TPM-bound secret store, and a Fleet
   GitRepo pointing at it. First bundle: the namespaces. Renovate configuration added.
3. A shared PostgreSQL deployed through that pipeline (so the pipeline was proven by something real),
   a NetworkPolicy in front of it, and a nightly dump job. Two NFS exports to the second node through the
   node tunnel. A systemd drop-in so k3s waits for the data drive.

What broke: the first dump job was refused by the database. The policy was correct (a pod in an unlisted
namespace was refused, as intended), but a pod is outside the allow-set for its first seconds; the job
connected immediately. Fixed with a wait loop, pushed through git, and the fix arrived by itself. While
testing, a hand edit to a deployed object showed drift correction working: it was put back in about thirty
seconds.

Later the same day the owner chose to run Renovate self-hosted instead of using a hosted service: a
scheduled job in its own namespace, non-root with a read-only root filesystem, with access limited to the
single repository it maintains, and outside the set of namespaces allowed to reach the database.

Measured from a pod on the second node: file operations on the shared drive behave as on a local disk,
and throughput through the tunnel is well above what the workloads need.

## 2026-11-11: the cluster goes live next to Compose

The owner asked for the k3s migration to start while the app kept running, with the server as the main
machine and the gaming-pc as a place worker pods can be moved to. The gaming-pc side was prepared separately: a WSL2 Ubuntu with systemd and mirrored networking, host
firewall rules limited to the server's address, a keep-alive task, SSH into the distro, and host facts.

On the server, in order: a health snapshot; the k3s server config written to the repo and installed
(binary checksum verified by the installer); the VPN DNS trap analysed from the live rule set and the
nftables unmark table written before k3s was started; k3s started; snapshot diffed (clean); DNS and
reachability proven from a pod. Then the registry with its own CA and basic auth, the credstore-to-Secrets
bridge, the haproxy LAN proxy for the database and queue with a source allow-list, the Helm chart (one
release per node, one StatefulSet per worker), and the deploy script.

What broke: the first pod could open a TCP connection to the proxy but died at the TLS handshake,
because its source address was the Compose network gateway, which the proxy was not expecting. The
deploy script timed out waiting for the heartbeat and correctly put every hold back as it had found it.
After the allow-list fix the proxy did not pick up the new config until forced to recreate. The first
template render also failed on an optional map being null. All three fixed the same evening.

The first pod ran, heartbeated into the shared queue beside the Compose workers, and picked up queued work
at once, which was not the plan for a smoke test; it was paused through the app's pause mechanism until
the owner decides what it should run. AIDE was re-baselined after the system changes.

Open: the gaming-pc node itself, its NFS exports, seeding browser profiles into the new per-worker volumes, and later moving the database, queue
and UI into the cluster, still on the server's disk.

## 2026-11-11, later: the gaming-pc side begins

Installed WSL 2 on the gaming-pc so it can join the server's Kubernetes cluster as a second worker node;
it finishes after the next reboot. The WSL configuration caps the distro's memory and CPU, uses mirrored
networking so the distro shares the host's LAN address, and a logon task keeps the distro alive so the
agent does not stop when no terminal is open. Host firewall rules for the cluster ports accept only the
server. With the host's memory shared by two game VMs and a local LLM, the worker memory limit on that
node is set lower than on the server, and workers are added in steps with free memory checked each time.

## 2026-11-11, night: the second node joins, and WSL's networking teaches a lesson

The gaming-pc's WSL 2 distro joined the cluster as an agent within minutes. Then the pod overlay turned out to
be one-way: the distro's encapsulated packets reached the server and were answered, but the answers never
arrived. WSL's mirrored networking hands inbound traffic only to real Linux listening sockets; the overlay's
kernel socket, the kernel NFS client and Kubernetes' iptables-only hostPorts are all invisible to it. The
distro also renames its network interfaces across restarts, so nothing may reference an interface name.

The fix that covers all of it at once: a dedicated WireGuard tunnel between the server and the distro, with
the distro end running the userspace implementation and initiating with a keepalive. Windows then sees a
single outbound flow from an ordinary socket, and the overlay, the kubelet port and NFS ride inside it. The
agent uses the tunnel interface and address, which never change. Changing a node's address after it has
registered needs a delete and re-register, or the kubelet certificate and the node record disagree and log
and exec calls fail with a certificate error.

NFS had a second trap: nested exports on one filesystem inherit the parent's read-only flag, so a read-write
child under a read-only parent came out read-only. Each export is now its own bind mountpoint, read-only
where it should be, enforced by the kernel rather than by the export flag.

The remote-display links for that node's workers are served by a small gateway pod on the server, which
publishes one port per worker and forwards over the overlay. The first worker pod on the gaming-pc came up
paused, heartbeating into the shared queue, with the server's folders mounted over the tunnel. A shutdown
and restart of the distro brought the tunnel and the agent back on their own in under half a minute.
Reaching the gaming-pc's local LLM from inside its own node did not work under mirrored networking and was
dropped by the owner; those workers use the cloud models like everything else.

## 2026-11-12: ports locked to the second node

Restricted the Kubernetes control, overlay and storage ports on the server so only the second node can
reach them; everything else on the LAN is unchanged. The registry and the database proxy got the same
treatment at the Docker layer. The lock-down script was reviewed and run by the gaming-pc's assistant with
the owner's explicit yes, and it found two bugs in the script on the way: a presence check that read a
root-only file without privileges (so a re-run would have duplicated the block) and a rule match that
ignored the firewall tool's column padding. Both fixed; the script is safely re-runnable.

## 2026-11-12: everything moves in; Compose retired

With the owner's "do it all", the rest of the app followed the workers into the cluster in one evening, run by
a build agent against a written brief while the app stayed live. The remaining Compose workers became pods on
the server with their assignments, holds and browser profiles carried over (profiles copied only while both the
old and the new worker were stopped, never shared live). The database became a StatefulSet on the same data
directory, with row counts and the schema revision checked before and after. The queue's credential is rendered
from the TPM credstore like every other secret. The web UI and the remaining services became pods, the systemd timers
became CronJobs, and a nightly database dump CronJob was added because the nightly backup no longer stops the
database. The old Compose containers were removed rather than stopped: the backup job's safety net restarts
every exited container it finds, which would have resurrected them. The Compose files stay as the documented
fallback, with a per-step rollback written down.

Lessons from the night: a pre-existing firewall mark can overlap the CNI port-mapping plugin's masquerade
bit, which needs its own small nftables rule. A single-replica Deployment that owns a hostPort needs the
Recreate strategy or its rollout deadlocks on its own port. A manually started job is not covered by a
CronJob's concurrency policy. And the dashboard's "add a worker" control now asks which node the worker should
spawn on, since there is more than one.

## 2026-11-13: source-address preservation for containers next to k3s

Added a second chain to the existing nftables table so the CNI port-mapping plugin's masquerade applies
only to pod traffic, and Docker containers on the same host keep seeing the original client address. It
was loaded in one atomic transaction without touching the k3s unit. A health snapshot before and after
was identical, and the file-integrity baseline was refreshed.

## 2026-11-21: no nightly pause, faster recovery, images on both nodes

The owner asked whether the single-copy apps in the cluster could run as several copies behind a load
balancer. They cannot: these are single-instance applications by design. So the goal became the next best thing:
remove the planned downtime, and make the unplanned kind as short as a restart allows.

The planned downtime was the nightly backup, which scaled the apps to zero for a consistent copy. It now
takes consistent copies while they run. The shared database server is dumped with its own tool, which
reads each database as of one moment. Apps with embedded databases are copied with a method that is safe
while they run, and each copy is checked before it replaces the previous one. Each step stands alone; if
one fails, the problem is logged, the last good copy is kept and the rest of the backup carries on. The
old pause is kept as a manual fallback.

For the unplanned kind, each app's pod was deleted once and timed first. Most were ready again in about
six seconds, so the settings around the restart were tightened instead: pods leave a lost node sooner,
a hung app is caught in thirty seconds instead of two minutes, and readiness is checked more often. A small
DaemonSet now starts every movable app's image once on each node with a no-op command, so a pod that moves
never waits for a download.

Verified: a real run of the new backup step with the apps probed throughout and every probe answered; the
database dump restored into a throwaway, network-less container with the same tables as the live databases
and row counts equal or a row or two behind, which is the writing that happened after the dump; an embedded
database copy matching its source. Lesson: the pre-pull DaemonSet needs the same registry
pull secret as the apps it mirrors, or it sits waiting on the images from the private registry.

Later the same day the owner asked that the snapshots send only what changed, like the rest of the backup.
They already travel inside the nightly backup, which uploads only data it has not seen. Two of them
defeated that by being compressed archives, which look entirely new every night. One is now stored
unpacked, and the database dump is compressed in a way that keeps unchanged parts byte-identical. In a
throwaway repository the unpacked copy added nothing on top of data the backup already holds, and a
second dump taken minutes after the first added about a third of its size instead of all of it.

## 2026-11-26: the cluster comes back by itself when the data disk is late

The server's container runtime and the cluster both wait for the large data disk before they start,
so that nothing ever runs against an empty folder. After a power cut that disk can take longer than
usual to appear, and it may be checked for consistency first, which takes minutes on a disk this size.

Three changes make that case recover with nobody at the keyboard:

- Boot waits longer for the disk before moving on. A disk that is truly gone still does not block
  the boot.
- The disk's mount now pulls in the container runtime and the cluster. Whenever the disk is mounted,
  at boot or later, both are started right after it.
- The second node reaches the same data over the network, through the tunnel. It now retries its
  network mounts every two minutes until they are there. The check reads the mount table only, so it
  cannot hang on a server that is not answering. An app waiting on its mount guard then starts at its
  next retry.

One thing learned on the way: a service definition expands shell-style variables itself, so a small
loop written inline came out empty. The loop lives in a script now.

Verified: the health list (failed services, containers, pods) was identical before and after; the
new settings were read back from the service manager; the retry script was run by hand.

## 2026-11-29: pods that sleep when idle

Rarely used pods now go to zero replicas and come back by themselves. A handful of web apps sleep after
thirty idle minutes and wake on the first request, with a waiting page for people and held requests for
everything else. KEDA was installed for the event-driven kind. The README has the design.

How: the web apps were timed from zero first (container running, app answering, marked ready), and the
waiting page's estimate comes from those numbers. Every wake was then measured in a real headless browser
against an app the wake-on-request service itself had put to sleep, from inside the network and from
outside, at desktop and phone size. The entry point was restarted once, with every change batched into
that restart, and a health check of every pod and every address ran before and after.

What broke, and how it was fixed:

- **A route went live before its group was known.** The first app answered "not found" for about fifteen
  seconds, because the route with the sleep step was applied before the wake-on-request service had seen
  the app's label. For the others the label went first and the route second, and there was no gap.
- **Removing a Service's selector left its old endpoints behind.** The Service kept sending some calls to
  the old pod addresses, one of them dead. The stale objects were deleted by hand.
- **The GitOps tool woke everything.** It restored the pinned replica count on each sync, so the count
  left the manifests and the tool ignores the field.
- **A new autoscaling object put an idle worker to sleep at its very first check.** An initial grace
  period fixed that.
- **Stopping an app seconds after waking it** led to one slow first request, rescued by the retry. With
  a thirty-minute idle time that does not happen outside a test.

## 2026-12-18: apps return to their preferred node by themselves

Apps that live on the laptop node carry a preferred node affinity. That preference only counts at the
moment a pod is placed: when the node dropped out for a few minutes, its apps restarted on the server
as designed, and then stayed there after the node came back.

The descheduler now has a second profile for this. Every round it looks for pods that prefer a node
but run elsewhere, and evicts them if the preferred node is ready and has room, so the scheduler places
them at home again. It moves at most one pod per node per round and never a pod younger than twenty
minutes, so a node that comes and goes cannot make the apps bounce. Pods without a preferred node are
not touched.

Verified: the first round evicted one app and it started on the laptop node; the others followed, and
every app answered at its usual address afterwards.

## 2026-12-19: the laptop node can use homelab-built images

The laptop node can now pull images built in the homelab, in addition to public images. Its network
access stays limited to what it needs.
