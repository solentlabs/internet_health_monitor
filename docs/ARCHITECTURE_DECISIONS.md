# Architecture Decisions

ADR-style record. **Open** entries carry analysis and a recommendation;
only the developer marks one Accepted. Accepted entries state the
constraint they create. Sources: [REFERENCES.md](REFERENCES.md) (`R<n>`).
Use cases: [USE_CASES.md](USE_CASES.md) (`UC-<n>`).

| ADR | Topic | Status |
| ----- | ------- | -------- |
| [001](#adr-001-bufferbloat-is-measured-passively-in-ihm) | Bufferbloat is measured passively in IHM | Accepted |
| [002](#adr-002-ihm-stays-a-standalone-integration) | IHM stays a standalone integration | Accepted |
| [003](#adr-003-speed-testing-with-user-selected-backends) | Speed testing with user-selected backends | Accepted |
| [004](#adr-004-no-composite-health-sensors) | No composite health sensors | Accepted |
| [005](#adr-005-core-runs-anywhere) | Core runs anywhere | Accepted |
| [006](#adr-006-outside-services-only-by-user-choice) | Outside services only by user choice | Accepted |
| [007](#adr-007-fixed-60-second-polling) | Fixed 60-second polling | Accepted |
| [008](#adr-008-minimum-home-assistant-202610) | Minimum Home Assistant 2026.10 | Accepted |
| [009](#adr-009-jitter-is-consecutive-delay-variation) | Jitter is consecutive delay variation | Accepted |
| [010](#adr-010-names-are-changed-by-renaming-the-device) | Names are changed by renaming the device | Accepted |
| [011](#adr-011-roadmap-features-not-built) | Roadmap features not built | Accepted |
| [012](#adr-012-reachability-confirms-before-off-and-re-checks-fast-while-off) | Reachability confirms before off and re-checks fast while off | Accepted |
| [013](#adr-013-long-term-statistics-only-where-they-serve-a-use) | Long-term statistics only where they serve a use | Accepted |
| [014](#adr-014-ipv4-path-ready-for-ipv6) | IPv4 path, ready for IPv6 | Accepted |
| [015](#adr-015-internet-reference-ping-on-by-default-to-cloudflare) | Internet reference ping, on by default, to Cloudflare | Accepted |
| [016](#adr-016-gateway-hops-and-dns-always-run) | Gateway, hops and DNS always run | Accepted |
| [017](#adr-017-speed-test-latency-measured-as-waveform-measures-it) | Speed test latency measured as Waveform measures it | Accepted |
| [018](#adr-018-card-form-choices-translated-through-undocumented-frontend-behavior) | Card form choices translated through undocumented frontend behavior | Accepted |
| [019](#adr-019-latency-timed-off-home-assistants-event-loop) | Latency timed off Home Assistant's event loop | Open |
| [020](#adr-020-hops-past-the-home) | Hops past the home | Open |

---

## ADR-001: Bufferbloat is measured passively in IHM

**Status:** Accepted

**Context:** No other Solent Labs project measures bufferbloat. The
alternative weighed here is an active latency-under-load test per the
IETF responsiveness draft (R1).

**Why passive, alongside active tests** (IHM's opt-in speed tests,
ADR-003, measure the latency increase under load and grade it on
Waveform's scale, R3):

- An active test causes the bloat it measures and costs data, about
  140 MB on a 100/10 line (.github/README.md § How Much Data Speed Tests Use),
  so IHM runs one at most nightly, overnight. Bloat from household
  traffic comes and goes during the day; only an always-on signal sees
  it.
- The passive signal needs no outside service and no setup; active
  tests need a provider the user chooses (ADR-006).
- A standalone active test of its own (the IETF method, R1) would add
  little over ADR-003's tests and hass-speedtest-ookla's (R8).

**Decision:** IHM detects bufferbloat **passively**, from latency it
already measures. Household traffic (the motivating case: camera video
filling a 10 Mbps uplink while cloud gaming lags, see USE_CASES.md)
shows as first-ISP-hop latency rising above its idle baseline while
gateway latency stays flat. A gateway rise instead points to LAN or
Wi-Fi queueing (UC-8). It costs almost no data, loads nobody's servers,
and graphs in HA against the camera's streaming state.

**Constraints:**

- The passive signal works with no active test configured. Active
  tests are separate and opt-in
  ([ADR-003](#adr-003-speed-testing-with-user-selected-backends)).
- Gateway and first-ISP-hop latency stay separate entities in ms with
  stable entity ids, so the comparison can be made in HA.

**Verify before relying on it** (Open Verification Items in
REFERENCES.md):

1. ISP routers may deprioritize ICMP aimed at themselves, so a stable
   host just past the first hop may be the better target. Needs a
   citation, not recall.
2. The default 60 s / 3-ping poll likely misses short spikes; bloat
   tracking probably needs about 1 ping/s to the hop target.
3. Zero-cost field check: ping hop 2 of `traceroute -n 1.1.1.1` while
   someone opens the camera live view; watch whether it climbs while the
   gateway stays flat.

**Field check** (item 3, on the motivating household's HA OS host;
minute readings from HA's history) [V, field observation]: ten minutes
of camera live view against the ten idle minutes preceding it. Hop 2
median 8.40 ms idle, 8.34 ms during; gateway 0.70 and 0.81 ms. No
sustained rise. Single readings peaked further out (hop 3 34.5 ms, the
internet reference 40.9 ms) and one poll lost a ping to hop 2. A speed
test's upload, which fills the uplink as no camera stream can, raised
latency 11 ms (grade A), which bounds what the camera could queue. So
on this line the camera causes no upload bloat for the passive signal
to see. Item 2 stays open: a faster probe needs evidence from a line
that does bloat and a new decision (ADR-007, ADR-012). Item 1 is eased
by the internet reference (ADR-015), a stable host past the ISP.

---

## ADR-002: IHM stays a standalone integration

**Status:** Accepted

**Question:** Merge IHM into Cable Modem Monitor (CMM)?

**Decision:** No. IHM stays its own integration.

**Rationale:**

- **Audience.** Gateway, DNS, hop and bloat monitoring apply to any ISP
  (fiber, DSL, 5G, cable). CMM's identity, setup flow and modem catalog
  are cable-only; non-cable users would never find these features inside
  it.
- **Scope.** CMM reads the modem. Probing hosts beyond the modem is a
  different job.
- **Cost of standing alone, offset.** IHM reuses CMM's patterns, not its
  code: the fast-cadence ICMP/TCP/HTTP HEAD probes independent of the
  data poll, with tests, in CMM's
  `packages/cable_modem_monitor_core/solentlabs/cable_modem_monitor_core/orchestration/modem_health.py`,
  and CMM's CI, release and HACS tooling.

**Constraints:**

- No code dependency between IHM and CMM in either direction.
- Combined diagnosis happens in HA over entities (UC-7). Three ping
  points localize a queue: router (IHM gateway), modem (CMM modem ping
  latency) and first ISP hop (IHM). ISP hop rising while modem ping
  stays flat under load puts the queue in the modem's upstream (DOCSIS)
  buffer, not LAN/Wi-Fi. IHM therefore keeps stable entity ids and ms
  units.
- ROADMAP non-goal "Cloud telemetry: all data stays local" stands. Any
  future telemetry would be a separate, opt-in consumer of HA entities,
  never code inside IHM.

---

## ADR-003: Speed testing with user-selected backends

**Status:** Accepted

**Question:** Offer active speed tests, given hass-speedtest-ookla (R8)
already ships throughput, loaded latency and a bloat grade?

**Decision:** Yes, done better than R8.

- **One interface, one module per backend.** Each backend runs a test and
  returns download, upload, idle latency, loaded latency per direction
  and the data it used (Core `speed_test.py`, `backends/`). Adding a
  provider means adding one module.
- **The user chooses the backend:** Cloudflare, M-Lab NDT7 or
  LibreSpeed, or none (the default).
- **IHM runs its own tests.** No backend reads another HA integration's
  sensors.
- **Bufferbloat included:** the latency increase under load per
  direction, and a grade of the larger on Waveform's scale (R3; ADR-004
  § Grades on a published scale), complementing ADR-001's passive signal.
- **No server to run,** by the user or Solent Labs.
- **When tests run:** automatic tests, on by default once a service is
  chosen, at a random time from 1 to 5 am local; plus the Run speed test
  button and automations that press it. The schedule is IHM's, not the
  user's: HA's `appropriate-polling` rule (R16) bars a user-set
  interval, so automatic tests are only on or off. IHM derives the
  spacing from the data budget: weekly with none, else as often as the
  budget holds every test at its limit (SPEED_TEST_BACKENDS.md § Data
  Use). Other times go through an automation. Overnight, a test is least
  likely to slow a call or a game; random, homes don't all test at once
  (R9). No test runs at startup.
- **Whole tests over frequent ones.** A test the data limit cuts short
  measures less well, so the data limit defaults to automatic: each
  direction gets 10 s at the last test's speed plus 25%, within the
  budget. Each throughput reading says whether time or the limit ended
  it. The setup screen shows the working.
- **No busy-line check.** The FCC's units skip a test while household
  traffic passes 200 kbps (R21), but they sit between modem and router;
  IHM on the HA host cannot see other devices' traffic, so it does not
  guess.
- **Three limits bound the cost,** counting every run, failed ones
  included: a data limit per test (default automatic; one set by hand
  stops each direction at half), a daily test limit (default 4, up to
  40), and an optional data budget per 30 days. A test starts only if
  its data limit fits what is left of the budget, so the budget is never
  exceeded. Setup advises keeping the budget to a small share of any
  plan cap (R22).
- **A failed test is visible:** the sensors go unavailable and the
  button gives the reason; nothing reads 0. A failure still reports the
  data it moved.
- **Our own clients.** A library that meets IHM's rules is reused, one
  with gaps is patched upstream, and otherwise IHM writes its own, which
  must beat the alternatives on measurable terms. None qualified:
  `fastdotcom` blocks, returns 0 on failure and sets no User-Agent
  (R19); no Python NDT7 client exists (R9); `cloudflarepycli` is
  GPL-3.0 (R5).

**Constraints:**

- **Keep to each provider's terms as closely as possible;** this is part
  of what IHM offers. Where terms are silent, use the provider as its
  own published client does, identify honestly, and stay modest.
- A backend may use a public endpoint without written permission
  (other HA integrations do: R8), provided the provider's published
  limits apply, requests identify IHM (User-Agent or client name), and
  the docs state IHM is not affiliated.
- **M-Lab:** the user consents before first use, since M-Lab publishes
  results with the user's IP address; a run no person started (an
  automatic test included) counts toward at most 4 a day; one an
  automation started waits a random time of up to an hour (R9).
- **Not offered:** Fast.com, because Netflix's Terms of Use forbid "any
  robot, spider, scraper or other automated means to access the Netflix
  service" and include "our websites" in it, while every client must
  read a token from fast.com's page (R19); Ookla, whose CLI needs a
  personal, non-commercial license accepted on the user's behalf (R8).
  Written permission from a provider would reopen it.
- No backend accepts a license or terms for the user, and client
  libraries must have a license compatible with distribution.

---

## ADR-004: No composite health sensors

**Status:** Accepted

**Question:** Offer a 0-100 `connection_quality` sensor or a
`connection_healthy` composite binary sensor?

**Decision:** No. IHM has neither.

**Rationale:**

- A composite hides which signal moved. Localizing a problem (ISP hop
  rising while the gateway stays flat, ADR-001) depends on seeing the
  signals separately.
- Weights and good/fair cutoffs would be our invention, with no source
  to cite.
- Users who want one signal build it in HA with their own thresholds.
  `docs/dashboard-examples.md` § Build Your Own Health Check gives a
  template.

**Constraint:** Every IHM entity reports one observed measurement or
state, or a grade under § Grades on a published scale below. `gateway_reachable` and
`internet_reachable` stay: each reports one directly observed state.

**Grades on a published scale.** A grade that reads one measured quantity
against a published, cited scale is a reading, not a composite: it
hides no signal and invents no cutoff. Allowed when:

- the input is one measured quantity, with its own entities, so the
  grade never hides what moved;
- the scale is the source's, cited in REFERENCES.md with a [V] label,
  never IHM's own;
- the grade follows the source's own rule for choosing the input.

IHM's one grade: the speed test bufferbloat grade, Waveform's scale applied
to the larger latency increase under load, as Waveform grades (R3); the
download and upload increases are sensors of their own.
hass-speedtest-ookla's grade uses a scale of its own above B (R8); IHM
keeps to the source's.

---

## ADR-005: Core runs anywhere

**Status:** Accepted

**Decision:** The measurement core is a standalone Python package under
the Solent Labs namespace, following Cable Modem Monitor's packaging
(`solentlabs.cable_modem_monitor_core`): `solentlabs.internet_health_monitor_core`,
published to PyPI as `solentlabs-internet-health-monitor-core`. The
integration's `manifest.json` pins its version, as CMM's does, so each
release publishes Core to PyPI before the integration (ROADMAP § Path to
Release). It can run outside Home
Assistant: a CLI, a cron job, a Windows service or scheduled task. Each
host is a thin adapter over the same core; the HA integration is one of
them.

**Constraints:**

- Core imports nothing from `homeassistant` and holds no host-specific
  scheduling, config storage or UI.
- Core's results are plain data (dataclasses), so any adapter can map
  them.
- A browser extension cannot send ICMP or run traceroute; it would reach
  core through a native helper, or measure HTTP timing only. Neither is
  planned.

**Platforms:** Linux and Windows. Only the probes
differ by OS (gateway, system DNS, ping, trace, host environment); they
sit behind one `Platform` interface in `core/platforms/`, and
`get_platform()` picks the module. Linux runs `ip`, `ping` and
`traceroute`. Windows calls the IP Helper API directly (R13), so it
parses no text and works in any display language, without admin rights.
Windows reports round-trip times in whole milliseconds (R13); a
sub-millisecond gateway reads 0 or 1 ms there. Any other OS raises
`UnsupportedPlatformError`.

macOS is not built: no demand yet and no Mac to capture test data on.
Adding it is one module implementing `Platform`, one branch in
`get_platform()`, and tests from captured macOS output.

---

## ADR-006: Outside services only by user choice

**Status:** Accepted

**Context:** Enrichment services, such as ip-api.com for hop addresses
(over plain HTTP) or api.macvendors.com for the gateway's MAC address,
tell a third party about the user's network and measure nothing. Always
on and undisclosed, they do so without the user knowing. IHM uses
neither.

**Decision (rule):** IHM may use an outside service only if
all of these hold:

1. **Off by default.** The user turns it on; nothing is sent until then.
2. **Transparent.** The option's own description names the service and
   what is sent, before the user enables it. .github/README.md documents its
   benefits and limits.
3. **Listed.** `docs/ARCHITECTURE.md § Data Leaving the Host` has a row
   for it.
4. **Minimal.** It sends only what it needs; never the user's own
   address or device identifiers. The exception is a speed test: it is a
   connection from the user's network, so the provider
   always sees the user's public IP address. The option's description
   says so, and says which provider publishes it (M-Lab, which also
   requires the user's confirmation before its first use).
5. **Cited.** The provider's terms are in REFERENCES.md, and IHM keeps
   within them.

The probes themselves (ping, traceroute, the DNS query) and reverse DNS
through the host's own resolver are not outside services under this
rule. Current uses: speed test backends (ADR-003) and hop ownership
(below).

**Hop ownership** is an opt-in option, off by
  default: each public hop's network operator (ASN and name) from Team
  Cymru's IP-to-ASN service over DNS (R15). The option's description
  says what is sent before the user enables it: public hop addresses
  (ISP routers, never the user's own address). Private and shared ISP
  addresses (10/8, 100.64/10, ...) have no owner and are never sent.
  Country is not used: Team Cymru says the service "should not be used
  for IP geolocation" (R15). Chosen over a bundled IP-to-ASN database,
  which would add several MB and age between releases. Limits, stated
  to users in .github/README.md § Hop Ownership: many home paths have no public
  address in the first three hops, so the option often finds nothing;
  a router at a handoff between networks can carry the other network's
  address.

**Constraints:** Every new outside service meets the rule above and is
recorded here or in its own ADR.

---

## ADR-007: Fixed 60-second polling

**Status:** Accepted

**Context:** IHM targets HA's Platinum quality scale. Its Bronze rule
`appropriate-polling`, and HA core's own guidance, say the developer sets
the interval and users do not get a field for it, in setup or options
(R16). IHM has no Scan Interval field.

**Decision:** IHM polls every 60 seconds.

- **Comparable tools** use 30 to 60 s for "is it working now" monitoring:
  HA Ping 30 s, Uptime Kuma 60 s. SmokePing's 300 s
  suits long-term graphs, too slow for live sensors (R16).
- **60 over 30:** half the probes and database writes; an outage shows
  within a minute either way. Jitter is measured within each poll
  (ADR-009), so the interval does not change it.
- **Other intervals:** HA's documented route (polling off, an automation
  calling `homeassistant.update_entity`; .github/README.md § Polling).

**Constraints:**

- Every interval, timeout and limit lives in Core's `timing.py`; the HA
  coordinator, the forms and the CLI read from it. No host defines its own.
- A regular poll's worst case (`steady_poll_bound_s`) must stay under
  `POLL_INTERVAL_S` at the maximum ping count; a test enforces it. The CLI
  refuses an `--interval` shorter than that bound for the chosen ping count.
- Passive bufferbloat (ADR-001) reads the 60 s poll. Whether that catches
  short bloat spikes is ADR-001's verification item 2. The field check
  (ADR-001 § Field check) found no bloat to catch on its line, so the
  question stays open; a faster probe would need evidence from a line
  that bloats and a new decision (ADR-012's constraint).

---

## ADR-008: Minimum Home Assistant 2026.10

**Status:** Accepted

**Context:** IHM targets HA's Platinum quality scale, whose `strict-typing`
rule means the integration type-checks against the HA it runs on, with HA
core's mypy settings. HA 2026.9 replaced voluptuous with probatio; 2026.10
is the first release whose flow APIs are typed for probatio (R17). Code
cannot be strictly typed against both sides of that change without
compatibility imports and suppressed errors.

**Decision:** The minimum is HA 2026.10.0, and forms import `probatio`
directly, as HA core does (R17).

- IHM is unreleased, so no installed user is cut off; its `brand/` icon
  already needed HA 2026.3.
- HA's blog says custom integrations may keep `import voluptuous`; IHM
  does not, because strict typing and probatio's typed and translated
  validation need the direct import (R17). Cable Modem Monitor keeps
  voluptuous on a 2025.1 floor; this decision is IHM's alone (ADR-002).

**Constraints:**

- The floor is stated in `hacs.json`, `requirements-dev.txt` and
  `ha-minimum.txt`; a test fails if they disagree.
- `make setup` and the CI "minimum" job install with `ha-minimum.txt`;
  `make setup-current` and the "newest" job install the newest HA the test
  harness supports. Both run Python 3.14 and HA core's mypy settings
  (`pyproject.toml [tool.mypy]`).
- Core alone still supports Python 3.12 (its CLI); a CI job tests it there,
  on Linux and on Windows (ADR-005).
- Raising the floor again needs a reason recorded here.

---

## ADR-009: Jitter is consecutive delay variation

**Status:** Accepted

**Context:** IHM reported jitter as the standard deviation of each poll's
mean latency over the last 30 polls. That is not a standard definition: it
measures drift across half an hour and averages away the packet-to-packet
variation that calls, games and streams suffer. RFC 3550's interarrival
jitter, RFC 5481's IPDV and Cloudflare's speed test all compare consecutive
samples (R18).

**Decision:** A target's jitter is the mean absolute difference between
consecutive round-trip times among one poll's pings (`consecutive_jitter`
in Core), as Cloudflare's speed test computes it (R18). It is the
unsmoothed form of RFC 3550's estimator, over round-trip rather than
one-way delay, since ping measures round trips.

**Constraints:**

- Jitter needs at least two replies in a poll; with one ping per target it
  is unknown. The default is three.
- No latency history is kept; each poll stands alone. HA's state history
  carries the trend for 10 days, and long-term statistics, when the user
  turns them on, carry it longer (ADR-013).
- Docs call it jitter (the term users know) and define it as above.

---

## ADR-010: Names are changed by renaming the device

**Status:** Accepted

**Context:** Cable Modem Monitor's experience suggests a customizable
entity name prefix. HA core's integration guidance says "Do
NOT allow users to set config entry names in config flows. Names are
automatically generated or can be customized later in UI" (R16). IHM
targets Platinum.

**Decision:** No prefix setting. Entity names and ids start with the
device name, which defaults to "Internet Health" (`const.DEVICE_NAME`),
short enough for readable ids (`sensor.internet_health_hop_2_latency_isp`).
Users who want another prefix rename the device in HA, which offers to
rename the entity ids to match (.github/README.md § Renaming).

**Constraints:**

- Docs use the default ids; `tests/components/test_docs.py` fails if an
  example names an id a new install does not create.
- The integration's own title stays "Internet Health Monitor"; only the
  device and entity names use the short form.

---

## ADR-011: Roadmap features not built

**Status:** Accepted

**Context:** The project does not defer work: each idea is built or cut
with a reason. These are cut.

**Decision:** None is built.

| Feature | Reason |
| --------- | -------- |
| IPv6 path | Not built until a user asks; ADR-014 keeps every IPv6 address out of the IPv4 path and names where IPv6 would be added |
| Custom hop targets | HA's own Ping integration pings any host the user adds, with latency, jitter and packet loss sensors (`homeassistant/components/ping/sensor.py`, HA 2026.10.4). IHM watches the path to the internet, not chosen hosts |
| Interface selection on multi-interface hosts | IHM follows the default route, the path the host's own internet traffic takes. Measuring another interface would report a path HA does not use |
| SNMP router counters | Reading the router is a different job from measuring the path, and needs a credential; IHM stores none. HA's SNMP integration exposes router counters as entities to combine with IHM's (as ADR-002 does with Cable Modem Monitor) |
| Solent Aggregator hook | ADR-002: combining happens in HA over entities, and any telemetry is a separate opt-in consumer. IHM owes an aggregator only its stable entity ids and units (ADR-001, ADR-002) |
| Reordering the dashboard card's sections in its form | HA's select selector has no reorder option (only the entity selector reorders, home-assistant.io/docs/blueprint/selectors [V]). A custom editor would be the card's first code CI cannot test, against the card's design as a thin layer over HA's own cards (DASHBOARD_CARD.md). `generate_dashboard_card` gives the card as YAML to reorder freely (.github/README.md § Your Own Order or Layout) |

**Constraint:** Building any of these needs a use case in USE_CASES.md
and a new decision here.

---

## ADR-012: Reachability confirms before off and re-checks fast while off

**Status:** Accepted

**Context:** Gateway reachable and Internet reachable changed only on the
60-second poll (ADR-007). Internet reachable rested on one DNS query, so
one lost UDP packet showed a false outage for a minute, and recovery took
up to a minute to show. Cable Modem Monitor runs a separate health probe
every 30 s by default (its `modem_health.py`); a constant faster probe
costs traffic all the time.

**Decision:** Check faster only while something is failing.

- While healthy, nothing runs between polls.
- A failed poll result does not turn a sensor off. Quick checks (one
  gateway ping, or one DNS query) follow 5 s apart; only if 2 more fail
  does it turn off. One answer keeps it on.
- While off, one quick check every 10 s; the first answer turns it back
  on. A successful poll also turns it on at once.
- A first poll that fails shows unknown until confirmed.

Core holds the logic (`reachability.py`) and the checks
(`NetworkDiagnostics.check_gateway`, `check_internet`); the host does the
scheduling (ADR-005). The counts are in `timing.py`.

**Consequences:** An outage shows within the poll interval plus about
10 s; recovery within about 10 s. Quick checks are counted in the usage
totals. During an outage the internet check costs one DNS query every
10 s.

**Constraint:** Nothing is added to the healthy path; a faster constant
cadence, such as a passive bufferbloat probe (ADR-007), needs a new
decision.

---

## ADR-013: Long-term statistics only where they serve a use

**Status:** Accepted

**Context:** Home Assistant keeps two kinds of history (R23). State
history records every change of every sensor and is purged after 10
days by default. Long-term statistics are hourly summaries, written only
for sensors with a `state_class`, and never purged. Cable Modem Monitor
measured what that costs: about 100 MB a year per modem, most of it from
per-channel sensors. An integration can choose `state_class`; it cannot
keep a sensor's state out of state history, which only the user's
`recorder: exclude` can.

**Decision:**

- **Usage totals carry no `state_class`.** The total is what matters, so
  they add nothing that is never purged. The README shows the
  `recorder: exclude` for users who want no state history either.
- **Measurement sensors carry one only by user choice.** A *Long-term
  statistics* option, off by default, sets `state_class: measurement` on
  hop latency, jitter and packet loss, DNS latency and the speed test
  readings. The bufferbloat grade, a letter, has none: HA keeps no
  statistics for text states. A before-and-after trend over months (UC-6) needs it; the
  10 days of state history serves the rest, and the card's graphs (at
  most 168 hours) never need it.

**Consequences:** Without `state_class`, the frontend still draws these
sensors as lines, since they have units (frontend `src/data/history.ts`).
Turning the option off after statistics exist makes HA raise one
"no longer has a state class" warning per sensor until the user deletes
its statistics (HA `sensor/recorder.py`); the option says so.

**Constraint:** A new sensor gets a `state_class` only under this
option, or with a use case that needs its statistics and a new
decision here.

---

## ADR-014: IPv4 path, ready for IPv6

**Status:** Accepted

**Context:** IHM measures the IPv4 path (ADR-011). Hosts with IPv6 can
still hand it an IPv6 address: `/etc/resolv.conf` may name an IPv6
resolver, and a trace aimed at such an address follows IPv6 hops
behind an IPv4 gateway. No user has asked for IPv6 monitoring.

**Decision:** IHM stays on the IPv4 path; IPv6 is built when a use case
asks for it (ADR-011's constraint). Until then:

- **One gate.** `PATH_IP_VERSION = 4` and `is_traceable()` in Core's
  `network_diagnostics.py` decide which address hops are traced toward:
  a public address of that version, else the default target. An IPv6
  address never enters the traced path.
- **Family-neutral where it costs nothing.** Address checks parse with
  `ipaddress`, which accepts both families (`platforms/base.py is_ip`);
  the DNS latency probe already queries an IPv6 resolver over IPv6
  (`dns_probe.py`); diagnostics redaction handles both (`redact.py`).
- **Where IPv6 would be added**, each IPv4-only today:
  1. Gateway: `ip route show default` lists IPv4 routes (`platforms/linux.py`);
     IPv6 needs `ip -6 route show default`.
  2. Windows probes: `IcmpSendEcho` takes an IPv4 address
     (`platforms/_iphlpapi.py`, R13).
  3. Default trace target: `DEFAULT_TRACE_TARGET` is an IPv4 address.
  4. Hop ownership: `origin_query_name()` looks up IPv4 only
     (`hop_owner.py`).
  5. Entities: a second set of hop sensors, with unique ids per family.
  6. Linux `ping` and `traceroute` take the address as given; their
     IPv6 behavior on each supported host needs checking before use.

**Constraint:** Code that takes an address accepts either family and
checks the family where it matters, through `PATH_IP_VERSION`; no new
IPv4-only parsing.

---

## ADR-015: Internet reference ping, on by default, to Cloudflare

**Status:** Accepted

**Context:** Hops 1 and 2 place a slowdown at home or on the line
(UC-3, UC-8). Nothing places one past the ISP (UC-9). Hop 3 is the
router after the ISP's first one, often still inside the ISP; a router
answers pings to itself as a side task, and the router at a given
position can change. DNS latency includes the resolver's own lookup
work, and on auto it may time a resolver at home (ARCHITECTURE.md
§ One Poll).

**Decision:**

- **A fourth ping target, the internet reference.** Each poll sends it
  `ping_count` pings and reports latency, jitter and packet loss, like a
  hop. It is a probe, not an outside service (ADR-006); the option's
  description still names the provider and how often it is pinged.
- **On by default, Cloudflare 1.1.1.1.** The user can pick Google,
  Quad9 or OpenDNS, type any public IPv4 address, or turn it off.
  Cloudflare because its terms name the 1.1.1.1 resolver and limit only
  use that would "overburden" or "disrupt" it; Google's terms admit use
  only "by the means described in the documentation"; Quad9's and
  OpenDNS's current terms could not be found
  ([REFERENCES.md § R27](REFERENCES.md#r27-public-resolver-terms)). It
  also matches IHM's DNS fallback and default speed test service.
- **A public IPv4 address only**, so it is past the ISP and on the
  measured path (ADR-014).
- **The traceroute aims at it.** Trace target: the reference when set,
  else the DNS server if public, else `DEFAULT_TRACE_TARGET`.
- **Off is its only switch.** Gateway, hops and DNS always run
  (ADR-016); choosing Off stops the reference and removes its sensors.

**Constraint:** A new default provider needs its terms read and this
ADR updated first.

---

## ADR-016: Gateway, hops and DNS always run

**Status:** Accepted

**Context:** No use case needs the gateway, hop or DNS probes off: they
are small (UC-5), and a network that blocks them shows as unknown or
loss, itself a reading. Switches for them beside the internet
reference's Off (ADR-015) would suggest that turning "monitoring" off
stops contact with Cloudflare, which it would not.

**Decision:** No switch for them. The gateway, hops 1 to 3 and DNS are
measured on every install. The internet reference's Off is the only
probe switch, for the one reason with weight: not contacting an outside
provider. Hop ownership and speed tests keep their own opt-in options
(ADR-006). Option keys IHM does not define are ignored.

**Constraint:** A new switch for a probe needs a use case first.

---

## ADR-017: Speed test latency measured as Waveform measures it

**Status:** Accepted

**Context:** The grade reads Waveform's scale (R3; ADR-004 § Grades on
a published scale), which Waveform applies to its own measurement: an
8 s idle phase, probes every 100 ms, a fixed 4 s warm-up and the mean
(R3). Cloudflare's client takes 22 idle probes, probes every 400 ms
under load and uses the median (R5). Graded on Waveform's scale, such
readings can put idle above loaded: a negative increase, which users
read as nonsense.

**Decision:** Measure the grade's inputs as Waveform does
(SPEED_TEST_BACKENDS.md § How IHM Measures):

- Load: 10 s per direction over 4 streams, the length of an ndt7 test
  (R9). Waveform loads 20 s over 12 streams (R3); matching it costs
  data per test, which competes with test frequency within the data
  budget (SPEED_TEST_BACKENDS.md § Data Use).
- Probes: one starts every 0.1 s without waiting for earlier ones, over
  six connections opened first; one still out at a phase's end is not
  counted.
- Idle: 8 s of probes.
- Loaded: probes after a 4 s warm-up, which throughput also
  leaves out, timed from the start of load (Waveform: from the first
  byte). A data limit reached inside it measures the whole run.
- Means, idle and loaded. NDT7 idle stays the server's minimum round
  trip: the protocol has no idle phase.
- An increase below 0 reads 0, as Waveform shows "+0" and
  hass-speedtest-ookla clamps (R8).

**Trade-offs:** No extra test data. Throughput and loaded latency come
from the last 6 s of each direction, about 60 loaded samples. The mean
counts spikes, the bloat signal, but a stray slow probe moves it more
than a median. About 3 to 4 times as many probe requests as
Cloudflare's client, each tiny. About 8 s more per test. Results differ
from speed.cloudflare.com's for the same line. On lines above about
500 Mbit/s, the first automatic test (250 MB each way) reaches its
limit inside the warm-up and is measured whole; later tests are sized
to run past it.

**Constraint:** Speed test latency stays measured as REFERENCES.md § R3
records Waveform's method, unless this ADR is rewritten first.
Re-reading Waveform and updating R3 is a deliberate change.

---

## ADR-018: Card form choices translated through undocumented frontend behavior

**Status:** Accepted

**Context:** The card shows in the viewer's language (DASHBOARD_CARD.md
§ Layout). Its form's field labels use HA's documented `computeLabel`
and `localize`, but HA's card editor offers no way to translate a
dropdown's choices, so the hop layout's two choices would stay English
while the rest of the card is translated (REFERENCES.md § R30).

**Decision:** Translate the choices through two
behaviors HA does not document (R30): the editor awaits a
`getConfigForm` that returns a Promise, and the form reaches `hass`
through the page's `home-assistant` element, since no card instance is
handed to it. With that `hass` it loads the integration's `selector`
translations and labels the choices with the `localize` the load
resolves with, which is documented.

**Trade-offs:** A HA release can change either behavior without
notice. Every step is guarded, so the failure is the two choices in
English; the field labels, the layout and monitoring are unaffected.
The alternative, English choices always, has no such risk but leaves
the one untranslated text in the card.

**Constraint:** The undocumented access stays confined to labeling the
form's choices, with the English fallback and its test; nothing else
in the card depends on it.

---

## ADR-019: Latency timed off Home Assistant's event loop

**Status:** Open

**Context:** Two readings are timed by Core itself: DNS latency, and
the HTTP speed test probes behind idle and loaded latency (Cloudflare,
LibreSpeed). Ping latency is the round-trip time `ping` reports (R10);
NDT7 latency is the server kernel's (R9). Timed on Home Assistant's
event loop, a reply is stamped only when the loop gets to it, so time
the loop spends on other work reads as latency. During a speed test
that other work includes moving the test's own data, which inflates
loaded latency and the bufferbloat grade built on it.

**Decision:** Core times its own latency readings away from that loop.

- DNS: the query runs on a worker thread (`asyncio.to_thread`) with a
  blocking UDP socket. The thread reads the clock right before it sends
  and right after the reply arrives. The owner lookup's TXT queries
  (ADR-006) use the same exchange.
- Speed test probes: a thread with its own event loop and its own
  HTTP session starts and times every probe, warm-up included, for the
  length of the test. The load streams stay on the session the host
  passes in. A session belongs to one loop, so probes cannot share it;
  the host passes the SSL context its session verifies servers with
  (`probe_ssl`), so both trust the same certificate authorities. Home
  Assistant passes the context its shared session uses
  (`homeassistant.util.ssl.client_context`). Without one, aiohttp's default. When
  the test ends the thread's loop shuts down its executor and waits for
  it, so no thread outlives the test.

**Trade-offs:** One extra thread per DNS query, held until the reply or
the timeout, and one per speed test. A thread still needs Python's
interpreter lock to read the clock, so a busy loop can add a little,
bounded by the interpreter's thread switch interval. A paused or
starved host still adds its pause, as it does to everything on that
machine. The probe session takes only the host's SSL context, not
other settings a host gives its shared session.

LibreSpeed's server choice probes each listed server once, together, on
the host's loop: a ranking, not a reading, and a busy moment delays all
of them alike.

**Constraint:** A latency reading Core times itself is never timed on
the event loop the host runs Core on.

---

## ADR-020: Hops past the home

**Status:** Open

**Context:** IHM watches the first three hops by position: hop 1 is the
gateway, hops 2 and 3 the routers after it. With one router in the home,
hops 2 and 3 are the ISP. With more (double NAT, a mesh system that
routes, a VM or WSL2 behind NAT), the routers in the home take hops 2
and 3 and the ISP is never pinged: a WSL2 host behind two home routers
traces the WSL bridge, a home router and the main router as hops 1 to 3.
.github/README.md § Known Limitations states this.

Address type cannot mark where the home ends. On the same path the
ISP's first router answered from a private RFC 1918 address and its
next one from shared space (RFC 6598), so "the first non-private hop"
would skip the ISP's first router.

Discussed in [Ideas #28](https://github.com/solentlabs/internet_health_monitor/discussions/28).

**Decision:** Not made. To settle before it is built:

- How the home's edge is found: a setting for the number of routers in
  the home, or something measured. Nothing inferred (ADR-004).
- What hop 2's sensors mean for a user whose hops move: their history
  and automations follow the new routers, a change for the CHANGELOG's
  Changed section in a minor version.

**Constraint:** Until decided, hops are counted from the gateway.
