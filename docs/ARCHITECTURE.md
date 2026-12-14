# Architecture

How Internet Health Monitor (IHM) works, for someone reading the code
for the first time. Scope and non-goals: [ROADMAP.md](ROADMAP.md).
Decisions and their reasons:
[ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md) (ADR-nnn below).
Sources: [REFERENCES.md](REFERENCES.md) (Rnn below). Use cases:
[USE_CASES.md](USE_CASES.md).

## What It Measures

IHM measures the path from the Home Assistant host to the internet. Every
reading is one measurement of one target; none is a score built from
several (ADR-004).

```mermaid
flowchart LR
    host[HA host] --> hop1["Hop 1<br/>(gateway)"] --> hop2[Hop 2] --> hop3[Hop 3]
    host -. ping .-> ref["Internet reference<br/>1.1.1.1 by default"]
    host -. query .-> dns[DNS server]
```

| Target | Found by | Readings |
| ------ | -------- | -------- |
| Hop 1 (gateway) | `traceroute`'s first hop, else the default route (`/proc/net/route`) | Latency, jitter, packet loss; the hop's address and `address_type` |
| Gateway | The default route, else `traceroute`'s first hop | Gateway reachable |
| Hops 2 and 3 | `traceroute` toward the internet reference | Latency, jitter, packet loss; the hop's address and `address_type` |
| Internet reference | The option, Cloudflare's 1.1.1.1 by default, or Off (ADR-015) | Latency, jitter, packet loss; Internet reachable |
| DNS server | Auto-detected, or the option | DNS latency of one uncached lookup; DNS resolving |

Comparing targets places a slowdown: hop 2 rising while hop 1 stays flat
points past the router; only the reference rising points past hop 3.
That is how IHM sees bufferbloat between speed tests (ADR-001). A speed
test adds latency under load, graded A+ to F (ADR-017).

## Layers

Two layers with a one-way dependency. Core does all measuring and has no
`homeassistant` import, so the command line uses it too (ADR-005). The
HA layer turns results into entities and owns settings and scheduling;
it measures nothing.

```mermaid
flowchart TB
    subgraph HA["HA layer: custom_components/internet_health_monitor"]
        coord[coordinator.py<br/>polls, quick checks, speed tests]
        entities[sensor / binary_sensor / button<br/>entities from results]
        diag[diagnostics.py]
    end
    cli[cli.py<br/>one JSON line per poll]
    subgraph Core["Core: solentlabs.internet_health_monitor_core (PyPI)"]
        nd[network_diagnostics.py<br/>one poll]
        st[speed_test_runner.py<br/>one speed test]
        plat[platforms/<br/>Linux or Windows]
    end
    net((The network))
    coord --> nd
    coord --> st
    cli --> nd
    cli --> st
    nd --> plat --> net
    st --> plat
    st --> net
    coord --> entities
```

`manifest.json` pins the Core version and HA installs it from PyPI. In
development, `requirements-dev.txt` and the test container
(`scripts/dev/ha-entrypoint.sh`) install the local copy. Core runs on
Linux and Windows (ADR-005).

## Core Modules

Each module has one job. Arrows read "calls".

```mermaid
flowchart LR
    nd[network_diagnostics.py] --> plat[platforms/]
    nd --> dns[dns_probe.py]
    nd --> owner[hop_owner.py]
    nd --> bb
    owner --> dns
    plat --> icmp[icmp.py]
    plat --> tx[timed_exchange.py]
    dns --> tx
    runner[speed_test_runner.py] --> bb[bufferbloat.py]
    runner --> backends[backends/]
    runner --> plat
    backends --> bb
    bb --> plat
    reach[reachability.py<br/>called by HA's coordinator]
```

| Module | Its one job |
| ------ | ----------- |
| `network_diagnostics.py` | One poll: finds the gateway, hops and DNS server, caches them, pings and queries, computes jitter and loss, counts every probe sent and how each reading was timed |
| `platforms/` | The OS: `linux.py` reads `/proc/net/route`, opens Core's ICMP socket (or runs `ping`), runs `traceroute`, reads the interface type; `windows.py` calls the IP Helper API (`_iphlpapi.py`) |
| `icmp.py` | ICMP echo bytes only: build a request, the checksum, match a reply (R39) |
| `timed_exchange.py` | The one place Core times a probe: send, wait off the event loop, kernel stamps on Linux (ADR-019) |
| `dns_probe.py` | DNS message bytes: the A query DNS latency times, and the TXT queries hop ownership sends (R14) |
| `hop_owner.py` | Opt-in: a public hop's network operator, from Team Cymru over DNS (ADR-006) |
| `reachability.py` | When an on/off sensor turns off and how often to re-check (ADR-012) |
| `speed_test_runner.py` | One speed test: the backend registry, the time limit, failures as one error |
| `speed_test.py` | The interface every backend implements and the result it returns (ADR-003) |
| `backends/` | Load only: `cloudflare.py` and `librespeed.py` over the shared HTTP engine `_http.py`; `ndt7.py` (M-Lab) |
| `bufferbloat.py` | Latency around every speed test, the same for every backend, and Waveform's grade (ADR-017) |
| `data_plan.py` | A test's data limit and how often automatic tests fit the budget |
| `mlab_runs.py` | M-Lab's per-client limits for the command line |
| `timing.py` | Every interval, timeout and limit, in one place (ADR-007) |
| `cli.py` | The command line |

## One Poll

The coordinator runs one poll every 60 s (ADR-007). A poll due during a
speed test waits for it to end, so no poll reading carries the test's load.

```mermaid
sequenceDiagram
    participant C as Coordinator (HA)
    participant N as NetworkDiagnostics (Core)
    participant P as Platform
    C->>N: run_diagnostics()
    N->>P: default gateway (/proc/net/route), every poll
    opt first run, then with auto hourly and on a new gateway
        N->>N: resolve the DNS server
    end
    opt hops missing (every 10 min) or due (hourly)
        N->>P: traceroute for hops 1 to 3
    end
    opt after the hops change
        N->>N: hop hostnames (reverse DNS), owners with Hop ownership on
    end
    opt first run
        N->>P: host environment
    end
    par every poll, in parallel
        N->>P: ping the gateway
    and
        N->>P: ping each hop (hop 1: the trace's, else the gateway)
    and
        N->>P: ping the internet reference
    and
        N->>N: one DNS query
    end
    N-->>C: NetworkDiagnosticsResult
    C->>C: entities update, reachability observes
```

**The DNS server** is the one chosen in the options, or with auto: the
host's own server from the Supervisor (`host`), else
`/etc/resolv.conf` (`system`), else 1.1.1.1 (`fallback`). Auto reads it
again hourly and on a new gateway. `/etc/resolv.conf` can name a local
relay, such as Docker's 127.0.0.11 (R26); the DNS latency sensor's
`dns_source` says which.

**Hops** are traced toward the internet reference, else a public DNS
server, else 8.8.8.8 (ADR-014): every 10 minutes while any is missing,
hourly once all are known. Each trace sets every position to the router
that answered there; a position with no answer keeps its router
(ADR-021). Without a trace answer at position 1, hop 1 is the default
route's gateway.

**How a trace finds hops.** `traceroute -n -q 1 -w 2 -m 3` sends one
UDP probe with TTL 1, one with TTL 2 and one with TTL 3. Each router
lowers the TTL by one; the router that takes it to zero drops the
probe and answers ICMP "time exceeded", naming itself. So the answer to
TTL *n* is hop *n* (R40). Each probe goes to the next destination port,
and a router splitting traffic over parallel routers picks one by
hashing fields that identify a flow (RFC 2992, R40), so a trace can
name a different parallel router than the last one. Polls then ping
each named router's own address.

**Each target** gets `ping_count` echoes, one after another. When the
gateway is hop 1 it gets two sets, one for Gateway reachable and one for
hop 1. Latency is
the mean round trip of the replies, loss the share with no reply, and
jitter the mean change between consecutive round trips (ADR-009, R18).
Values are rounded to 0.001 ms and 0.1 %.

**DNS latency** is one query Core builds itself (RFC 1035, R14) for a
random name (`_ihm-<random>.cloudflare.com`), so no cache can answer.
NOERROR and NXDOMAIN both mean the server finished resolving.

**One failing check** never fails the poll: the checks run under
`asyncio.gather` with `return_exceptions=True`, so only that target
reads unreachable.

## How a Reading Is Timed

Every latency Core times itself, DNS and pings alike, goes through one
function, `timed_exchange.exchange`, on a worker thread (ADR-019). A
reading timed on Home Assistant's event loop would include time the loop
spent on other work; Python's clock on a thread waits for the
interpreter lock, which a bench measured at 11 to 57 ms on average while
other Python work ran (R37). The kernel's own timestamps have neither
delay.

```mermaid
flowchart TD
    start[Send the probe on a blocking socket<br/>on a worker thread] --> wait[Wait for the packet that matches<br/>skip any other]
    wait -->|timeout| none[No reading]
    wait -->|reply| stamps{Kernel stamps?<br/>Linux only}
    stamps -->|receive stamp and<br/>driver send stamp| driver[driver]
    stamps -->|receive stamp and<br/>scheduler send stamp| sched[scheduler]
    stamps -->|missing, or Windows| clock[clock: the thread's<br/>own before and after]
```

Each reading records which of the three timed it, and the diagnostics
download counts them (§ Diagnostics).

**Pings** pick their route once per run (ADR-023):

```mermaid
flowchart TD
    os{OS} -->|Windows| win[IcmpSendEcho<br/>IP Helper API, whole ms]
    os -->|Linux| dgram{Unprivileged ICMP socket<br/>group in ping_group_range?}
    dgram -->|opens| tx[Core's echo via icmp.py<br/>through the timed exchange]
    dgram -->|refused| raw{Raw ICMP socket<br/>root or CAP_NET_RAW?}
    raw -->|opens| tx
    raw -->|refused| cmd[ping -c 1<br/>its own round-trip time]
```

The `ping` command reports its own round trip from its summary line
(iputils and BusyBox formats), never timed from outside, which would add
process start-up (R10). Setup stops with an error only when `ping` is
missing where neither socket opens.

## On/Off Sensors

Gateway reachable, Internet reachable and DNS resolving each watch one
target: the gateway's ping, the internet reference's ping, or a DNS
lookup (ADR-004). One lost packet must not show an outage, so each
confirms before turning off and re-checks fast while off (ADR-012).

```mermaid
stateDiagram-v2
    [*] --> Unknown
    Unknown --> On: success
    Unknown --> Confirming: failure
    On --> Confirming: failure
    Confirming --> On: success
    Confirming --> Confirming: failure, check again in 5 s
    Confirming --> Off: third failure in a row
    Off --> Off: failure, check again in 10 s
    Off --> On: success
```

The sensor shows its last confirmed state while confirming. Core
(`reachability.py`) decides; the coordinator schedules the checks.
Nothing runs between polls while everything answers, and no check runs
during a speed test. With the internet reference Off, Internet reachable
is not created.

## One Speed Test

A backend only loads the line and reports throughput. Latency under that
load is IHM's own, measured the same way for every backend (ADR-003,
ADR-017; [SPEED_TEST_BACKENDS.md](SPEED_TEST_BACKENDS.md)).

```mermaid
sequenceDiagram
    participant S as SpeedTestCoordinator (HA)
    participant R as speed_test_runner
    participant B as bufferbloat probes
    participant L as Backend
    S->>S: limits allow it? (daily, budget, M-Lab rules)
    S->>R: run_speed_test(backend, data limit, targets)
    R->>B: start: hops 1 to 3 and the reference
    Note over B: 8 s idle, an echo every 0.1 s per target,<br/>each timed on a worker thread
    R->>L: download, 10 s (M-Lab up to 13 s), marking when its load starts and ends
    R->>L: upload, 10 s, marking the same
    Note over B: loaded readings skip each direction's first 4 s
    R->>B: stop, join the threads
    R-->>S: throughput, data used, mean latency<br/>per target and phase, grade
    S->>S: store, update sensors, notify if a person pressed
```

**Latency and the grade** are measured as
[SPEED_TEST_BACKENDS.md § How IHM Measures](SPEED_TEST_BACKENDS.md#how-ihm-measures)
describes. With the reference Off a test reports throughput and hop
latency, with no internet latency and no grade.

**Limits** are the coordinator's: one test at a time, the daily test
limit, the 30-day data budget, a data limit per test (set by hand, or
automatic: sized from the last result, `data_plan.py`), and M-Lab's rules for automated clients (R9).
A press or a run that comes due during a test is skipped and not
charged.

## HA Layer Files

| File | Role |
| ------ | ------ |
| `__init__.py` | Builds `NetworkDiagnostics` from the entry's options and, under the Supervisor, gives it a reader for the host's DNS server. Fails setup on an unsupported OS or a missing tool (§ How a Reading Is Timed). Unload waits for a running speed test, then writes the usage totals. |
| `coordinator.py` | `InternetHealthCoordinator`: the 60 s poll and the quick checks. `SpeedTestCoordinator`: the button, automatic tests overnight, every limit, one test at a time, and the stored runs and last result (HA storage `internet_health_monitor.speed_test`). |
| `config_flow.py` | Setup and options: DNS server, pings per target, internet reference, hop ownership, long-term statistics, usage totals, speed test service; then the speed test settings with their working shown; M-Lab's consent step. One entry per HA. |
| `entity.py` | Unique ids and the one service device every entity belongs to. |
| `sensor.py` | Latency, jitter and loss per hop and for the reference; DNS latency; speed test readings, hop latency during download and upload; usage totals; Connection type and Install type. Long-term statistics only with that option on (ADR-013). |
| `binary_sensor.py` | Gateway reachable, Internet reachable (not created with the reference Off), DNS resolving. |
| `button.py` | Refresh diagnostics, Reset network cache (disabled by default), Run speed test. |
| `dashboard.py`, `services.py`, `card/` | The dashboard card and the `generate_dashboard_card` action, built from one layout ([DASHBOARD_CARD.md](DASHBOARD_CARD.md)). A card failure never stops monitoring. |
| `usage.py` | Running totals of pings, traceroutes, DNS queries and speed test data, stored in HA (`internet_health_monitor.usage`). |
| `diagnostics.py`, `log_buffer.py`, `redact.py` | The diagnostics download, its recent logs, and what it leaves out (§ Diagnostics). |
| `strings.json`, `translations/`, `icons.json`, `common_text.py` | Every name, label, message and icon; none in code. |
| `quality_scale.yaml` | Self-assessment against HA's quality scale. |

**Container networking:** IHM sees the path from its own network
namespace. Docker Desktop hides every router past its own bridge, and
WSL2's NAT puts its bridge and the home's routers in hops 1 to 3. Hops 2
and 3 are past the home only with HA on the real network: HA OS, a
bridged VM, or a container with host networking on Linux.

## Data Leaving the Host

The probes (pings, including a speed test's, traceroute and the DNS
query) reach the gateway, the hops, the DNS server and the internet
reference, which sees the host's public IP address as any ping does.
Beyond them, IHM sends only:

| Destination | What is sent | When |
| ------------- | -------------- | ------ |
| The host's configured DNS resolver | Each hop IP, as a reverse DNS query | After each change of hops, and after a cache reset |
| Team Cymru, through the DNS server under test | Each public hop IP, as an `origin.asn.cymru.com` query, then its ASN | Only with Hop ownership on (off by default); same timing as reverse DNS |
| Cloudflare (speed.cloudflare.com) | Test data both ways; it sees the public IP address. Nothing is posted to its results endpoint | Each speed test, with Cloudflare chosen |
| M-Lab (Locate API, then an M-Lab server) | Client name and version; test data both ways. **M-Lab publishes the result with the public IP address** | Each speed test, with M-Lab chosen and consent given |
| LibreSpeed (librespeed.org server list, then volunteer servers) | The list request to librespeed.org; one small request to each listed server to choose one, so each sees the public IP address; test data both ways with that one. No telemetry | Each speed test, with LibreSpeed chosen |

Nothing else goes to an outside service; any that is added is opt-in and
listed here (ADR-006). Every speed test request carries the User-Agent
`internet-health-monitor/<version> (+https://github.com/solentlabs/internet_health_monitor)`.

## Diagnostics

HA's diagnostics download is what a user attaches to a bug report. HA
OS keeps no log file a user can attach, so the download carries IHM's
recent log records.

- **Logs:** `log_buffer.py` keeps the newest 200 records from IHM's and
  Core's loggers. At HA start IHM sets both to INFO unless they already
  have a level, so the download has history; a level the user sets wins.
  INFO lines are few: some at setup, then one per gateway, hop or DNS
  server change or skipped automatic test.
- **How pings go and readings are timed:** the detection state gives
  `ping_method` (`unprivileged_socket`, `raw_socket`, `ping_command` or
  `icmp_send_echo`) and counts, since setup, the latency readings polls
  and quick checks timed in Core, by `driver` or `scheduler` (kernel
  send stamps) or `clock` (§ How a Reading Is Timed). These counts show
  which hosts get kernel stamps (REFERENCES.md, Open Verification
  Item 12).
- **Redacted** (R24): hop hostnames, by key, and every public address,
  wherever it appears, logs included. Kept: private, shared (CGNAT),
  loopback and link-local ranges, the public resolvers IHM offers, and
  each hop's network owner, so the ISP is still known.
- **Never logged:** a hop's hostname.

## Security

`packages/internet_health_monitor_core/tests/test_security.py` holds
each guarantee.

- **No shell, no option injection.** Linux runs `ping` and
  `traceroute` from an argument list, never a shell. The only outside
  value is the target, and the platform's `ping` and `trace` and Core's
  ICMP socket refuse anything that is not an IP address, so text
  from tool output, `/etc/resolv.conf`, stored options or `--dns-server`
  can never become an option. The parsers keep only addresses from tool
  output. Windows calls the IP Helper API directly.
- **Provider-supplied URLs need TLS.** LibreSpeed's server list and
  M-Lab's Locate reply name the hosts a test loads. IHM uses only
  `https://` and `wss://` URLs from them, with certificate checks, and
  follows no redirects, so a tampered list cannot aim test traffic at a
  device on the LAN.
- **Nothing secret is held.** IHM stores no credentials and never reads
  the public IP address.
- **The card renders no HTML from data.** Messages are set with
  `textContent`; the layout is built by HA's own card helpers.

## Neighbors

No code dependency in either direction (ADR-002).

| Integration | Measures | Boundary |
| ------------- | ---------- | ---------- |
| Cable Modem Monitor | DOCSIS signal, errors, modem ping | Combined with IHM in HA templates over entities (UC-7). |
| Other speed test integrations | Throughput | IHM does not read them (ADR-003). |

What makes combining possible is stable entity ids and ms units.
