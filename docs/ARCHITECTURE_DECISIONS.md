# Architecture Decisions

ADR-style record. **Open** entries carry analysis and a recommendation;
only the developer marks one Accepted. Accepted entries state the
constraint they create. Sources: [REFERENCES.md](REFERENCES.md) (`R<n>`).
Use cases: [USE_CASES.md](USE_CASES.md) (`UC-<n>`).

| ADR | Topic | Status |
| ----- | ------- | -------- |
| [001](#adr-001-bufferbloat-is-measured-passively-in-ihm) | Bufferbloat is measured passively in IHM | Accepted |
| [002](#adr-002-ihm-stays-a-standalone-integration) | IHM stays a standalone integration | Accepted |
| [003](#adr-003-speed-testing-with-user-selected-backends) | Speed testing with user-selected backends | Open |
| [004](#adr-004-no-composite-health-sensors) | No composite health sensors | Open |
| [005](#adr-005-core-runs-anywhere) | Core runs anywhere | Open |
| [006](#adr-006-outside-services-only-by-user-choice) | Outside services only by user choice | Accepted |
| [007](#adr-007-fixed-60-second-polling) | Fixed 60-second polling | Accepted |
| [008](#adr-008-minimum-home-assistant-202610) | Minimum Home Assistant 2026.10 | Accepted |
| [009](#adr-009-jitter-is-consecutive-delay-variation) | Jitter is consecutive delay variation | Accepted |
| [010](#adr-010-names-are-changed-by-renaming-the-device) | Names are changed by renaming the device | Accepted |
| [011](#adr-011-roadmap-features-not-built) | Roadmap features not built | Accepted |
| [012](#adr-012-reachability-confirms-before-off-and-re-checks-fast-while-off) | Reachability confirms before off and re-checks fast while off | Open |
| [013](#adr-013-long-term-statistics-only-where-they-serve-a-use) | Long-term statistics only where they serve a use | Accepted |
| [014](#adr-014-ipv4-path-ready-for-ipv6) | IPv4 path, ready for IPv6 | Accepted |
| [015](#adr-015-internet-reference-ping-on-by-default-to-cloudflare) | Internet reference ping, on by default, to Cloudflare | Open |
| [016](#adr-016-gateway-hops-and-dns-always-run) | Gateway, hops and DNS always run | Accepted |
| [017](#adr-017-speed-test-latency-measured-as-waveform-measures-it) | Speed test latency measured as Waveform measures it | Open |
| [018](#adr-018-card-form-choices-translated-through-undocumented-frontend-behavior) | Card form choices translated through undocumented frontend behavior | Accepted |
| [019](#adr-019-latency-timed-off-home-assistants-event-loop) | Latency timed off Home Assistant's event loop | Accepted |
| [020](#adr-020-hops-past-the-home) | Hops past the home | Open |
| [021](#adr-021-hops-follow-the-route) | Hops follow the route | Open |
| [022](#adr-022-connection-type-is-what-the-system-reports) | Connection type is what the system reports | Accepted |
| [023](#adr-023-one-kernel-timed-probe-socket-the-ping-command-as-fallback) | One kernel-timed probe socket, the `ping` command as fallback | Accepted |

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
  140 MB on a 100/10 line (SPEED_TESTING.md § How Much Data Speed Tests Use),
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
shows as latency rising above its idle baseline. The readings say
where a rise starts and whether it carries on: one that starts at hop 2
and carries through hop 3 and the internet reference, while the gateway
stays flat, is consistent with a queue at or past the link out of the
home; one that starts at the gateway is consistent with a queue at or
before it, on the LAN or Wi-Fi (UC-8). A rise at one hop that later hops
do not share is consistent with that router answering pings slowly
(R29). It costs almost no data, loads nobody's servers, and graphs in HA
against the camera's streaming state.

**Constraints:**

- The passive signal works with no active test configured. Active
  tests are separate and opt-in
  ([ADR-003](#adr-003-speed-testing-with-user-selected-backends)).
- Gateway, hop and internet reference latency stay separate entities
  in ms with stable entity ids, so the comparison can be made in HA.
- **Wording.** Docs and labels state where a rise starts and whether
  later hops and the internet reference share it: "consistent with a
  queue at or past hop 2", never "the queue is in the modem". Where a
  queue sits is not observed, only where latency rises.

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
- Combined diagnosis happens in HA over entities (UC-7): Cable Modem
  Monitor's modem readings beside IHM's path readings, read as ADR-001
  § Wording states. IHM therefore keeps stable entity ids and ms
  units.
- ROADMAP non-goal "Cloud telemetry: all data stays local" stands. Any
  future telemetry would be a separate, opt-in consumer of HA entities,
  never code inside IHM.

---

## ADR-003: Speed testing with user-selected backends

**Status:** Open

**Question:** Offer active speed tests, given hass-speedtest-ookla (R8)
already ships throughput, loaded latency and a bloat grade?

**Decision:** Yes, done better than R8.

- **One interface, one module per backend.** A backend generates load:
  it runs each direction and returns download, upload and the data it
  used (Core `speed_test.py`, `backends/`). It measures no latency; IHM's
  bufferbloat component does, the same way for every backend (ADR-017).
  Adding a provider means adding one module.
- **The user chooses the backend:** Cloudflare, M-Lab NDT7 or
  LibreSpeed, or none (the default).
- **IHM runs its own tests.** No backend reads another HA integration's
  sensors.
- **Bufferbloat included:** IHM's bufferbloat component measures the
  latency increase under each direction's load and grades the larger on
  Waveform's scale (R3; ADR-004 § Grades on a published scale;
  ADR-017), complementing ADR-001's passive signal.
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
- **Same entities on every backend.** What one provider reports beyond
  throughput and data used (M-Lab's TCPInfo, R9) appears at most in
  diagnostics, never as an entity.

---

## ADR-004: No composite health sensors

**Status:** Open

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
state, or a grade under § Grades on a published scale below.
`gateway_reachable`, `internet_reachable` and `dns_resolving` each
report one directly observed state: the gateway answered a ping, the
internet reference answered a ping (ADR-015), the DNS server resolved a
lookup of a new name, replying NOERROR or NXDOMAIN (R14; ADR-012).

**Names say what was measured.** An entity's name and card label say
what was measured and where it was aimed, never an assumed location or
cause. Hop 1 is "Hop 1 (gateway)": the first router a trace finds, else
the default route's gateway (ADR-021). Hop 2 is
"Hop 2": who runs that router is not observed. The connection type is
what the system reports (ADR-022). Ids already in a user's registry
keep their names; a new install's ids follow these names (ADR-010).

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
download and upload increases are sensors of their own. IHM's bufferbloat
component measures them, the same way for every backend (ADR-017).
hass-speedtest-ookla's grade uses a scale of its own above B (R8); IHM
keeps to the source's.

---

## ADR-005: Core runs anywhere

**Status:** Open

**Decision:** The measurement core is a standalone Python package under
the Solent Labs namespace, following Cable Modem Monitor's packaging
(`solentlabs.cable_modem_monitor_core`): `solentlabs.internet_health_monitor_core`,
published to PyPI as `solentlabs-internet-health-monitor-core`. The
integration's `manifest.json` pins its version, as CMM's does, so each
release publishes Core to PyPI before the integration (RELEASING.md). It can run outside Home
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
`get_platform()` picks the module. Linux reads the default route from
`/proc/net/route`, the one up with the lowest metric, as Linux uses it
(R32), and pings through Core's own ICMP socket, with
the `ping` command as fallback (ADR-023); `ping` is required only when
no ICMP socket opens. `traceroute` is optional: without it hop 1 is the
default route's gateway, hops 2 and 3 stay unknown and everything else
is measured. Windows calls the IP Helper API directly (R13), so it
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
- The worst case of a poll without a trace (`steady_poll_bound_s`) must
  stay under `POLL_INTERVAL_S` at the maximum ping count; a test enforces
  it. A poll that traces adds the trace and, after a hop change, hostname
  and owner lookups, so at a high ping count in an outage it can run
  longer; HA starts the next poll after it ends, so polls never overlap.
  The CLI refuses an `--interval` shorter than the bound for the chosen
  ping count.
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
short enough for readable ids (`sensor.internet_health_hop_2_latency`).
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

**Status:** Open

**Context:** Gateway reachable, Internet reachable and DNS resolving
change on the 60-second poll (ADR-007). On one poll alone, one lost
packet, a ping or a UDP DNS query, shows a false outage for a minute,
and recovery takes up to a minute to show. Cable Modem Monitor runs a
separate health probe every 30 s by default (its `modem_health.py`); a
constant faster probe costs traffic all the time.

**Decision:** Check faster only while something is failing.

- While healthy, nothing runs between polls.
- A failed poll result does not turn a sensor off. Quick checks of the
  sensor's own target (one gateway ping, one internet reference ping,
  or one DNS lookup) follow 5 s apart; only if 2 more fail does it turn
  off. One success keeps it on.
- While off, one quick check every 10 s; the first success turns it
  back on. A successful poll also turns it on at once.
- A first poll that fails shows unknown until confirmed.
- **Nothing checks during a speed test.** A quick check due during a
  test waits for it to end, as the poll does, so the test's own load
  never turns a sensor off. A test starts its load only after a poll or
  quick check already running finishes. Only the bufferbloat component
  measures during a test (ADR-017).

Core holds the logic (`reachability.py`) and the checks
(`NetworkDiagnostics.check_gateway`, `check_internet`, `check_dns`); the
host does the scheduling (ADR-005). The counts are in `timing.py`.

**Consequences:** An outage shows within the poll interval plus about
10 s; recovery within about 10 s, or after a running speed test ends.
Quick checks are counted in the usage totals. During an outage each
failing sensor costs one ping or one DNS query every 10 s.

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
  hop and internet latency, jitter and packet loss, DNS latency and the
  speed test readings. The bufferbloat grade, a letter, has none: HA
  keeps no statistics for text states. A before-and-after trend over
  months (UC-6) needs it; the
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
  1. Gateway: `/proc/net/route` lists IPv4 routes (`platforms/linux.py`,
     R32); IPv6 routes are in `/proc/net/ipv6_route`.
  2. Pings: Core's Linux ICMP socket is `AF_INET` (`platforms/linux.py`),
     and Windows' `IcmpSendEcho` takes an IPv4 address
     (`platforms/_iphlpapi.py`, R13).
  3. Default trace target: `DEFAULT_TRACE_TARGET` is an IPv4 address.
  4. Hop ownership: `origin_query_name()` looks up IPv4 only
     (`hop_owner.py`).
  5. Entities: a second set of hop sensors, with unique ids per family.
  6. Linux pings through Core's own ICMP socket, IPv4 only (ADR-023),
     and `traceroute` takes the address as given; IPv6 needs an ICMPv6
     socket and checking on each supported host before use.

**Constraint:** Code that takes an address accepts either family and
checks the family where it matters, through `PATH_IP_VERSION`; no new
IPv4-only parsing.

---

## ADR-015: Internet reference ping, on by default, to Cloudflare

**Status:** Open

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
  is also IHM's DNS fallback and one of its speed test services.
- **A public IPv4 address only**, so it is past the ISP and on the
  measured path (ADR-014).
- **The traceroute aims at it.** Trace target: the reference when set,
  else the DNS server if public, else `DEFAULT_TRACE_TARGET`.
- **Internet reachable is the reference answering.** It reports whether
  a host past the ISP answered a ping; DNS resolving reports whether the
  DNS server resolved a lookup (ADR-004). Quick checks ping the reference
  (ADR-012).
- **The bufferbloat grade reads it** (ADR-017).
- **Off is its only switch.** Gateway, hops and DNS always run
  (ADR-016); choosing Off stops the reference and removes its sensors,
  Internet reachable included.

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

**Decision:** No switch for them. The gateway, the hops a trace finds
and DNS are measured on every install. The internet reference's Off is the only
probe switch, for the one reason with weight: not contacting an outside
provider. Hop ownership and speed tests keep their own opt-in options
(ADR-006). Option keys IHM does not define are ignored.

**Constraint:** A new switch for a probe needs a use case first.

---

## ADR-017: Speed test latency measured as Waveform measures it

**Status:** Open

**Context:** The grade reads Waveform's scale (R3; ADR-004 § Grades on
a published scale), which Waveform applies to its own measurement: an
8 s idle phase, probes every 100 ms, a fixed 4 s warm-up and the mean
(R3). A grade means the same on every backend only if its inputs are
measured the same way on every backend. Backends report latency
differently: an HTTP client times its own probes to the test server,
and NDT7 reports the server kernel's round trip of the test's own flow,
with no idle phase (R9). A backend generates load; how latency moves
under that load is IHM's to measure (ADR-003).

**Decision:** IHM's bufferbloat component measures latency around every
speed test, whatever the backend (SPEED_TEST_BACKENDS.md § How IHM
Measures):

- **Phases.** 8 s idle before any load, then each direction's load
  (10 s, ADR-003; an M-Lab download up to 13 s, R9). Loaded readings
  leave out each direction's first 4 s, timed from the start of load
  (Waveform: from the first byte), as the HTTP backends' throughput
  does; NDT7's throughput is M-Lab's own method (SPEED_TEST_BACKENDS.md
  § How IHM Measures). A data limit reached inside the warm-up measures
  the whole run.
- **Probes.** One ICMP echo every 0.1 s to each known hop (1 to 3) and the
  internet reference (ADR-015), timed off the event loop (ADR-019,
  ADR-023). A reply still out at a phase's end is not counted.
- **Readings.** The mean per target and phase. The internet
  reference's are the speed test's idle, download and upload latency
  and their increases. Each hop's loaded means are kept in the result
  and the diagnostics download, not as entities: a router may rate
  limit echo replies, which can look like latency (R29), so a hop's
  reading under load does not place the delay by itself. An increase below 0 reads 0, as Waveform shows
  "+0" and hass-speedtest-ookla clamps (R8).
- **The grade** reads the larger of the internet reference's two
  increases on Waveform's scale (R3). The reference is a host past the
  ISP whose job is to answer, the final hop R29 says to weigh; a router
  answering pings to itself can show latency of its own (R29). With the
  reference Off there is no internet latency and no grade; throughput
  and hop latency are still reported.
- **Nothing else measures during a test.** The poll and quick checks
  wait for it to end (ADR-012), so no other reading carries the test's
  load.

**Differences from Waveform, stated to users:** Waveform times HTTP
requests to nearby CDN hosts (R3); IHM pings the path and the
reference. Waveform loads 20 s over 12
streams (R3); IHM 10 s per direction over the backend's streams, the
length of an ndt7 test (R9). Results differ from Waveform's and from
speed.cloudflare.com's for the same line.

**Trade-offs:** About 1,100 pings per test (4 targets, 10 a second,
about 28 s), each 64 bytes. NDT7 tests take 8 s longer for the idle
phase. The mean counts spikes, the bloat signal, but a stray slow reply
moves it more than a median. A queue on the test server's path that the
reference's path does not share is not seen. The reference's terms
neither permit nor forbid ping (R27).

**Pinging the test server instead** would keep a grade with the
reference Off, but bufferbloat is delay a loaded link adds to other
traffic (R35), and neither Waveform nor bufferbloat.net's quick test
measures latency to the host carrying the load (R3, R7). The reference
is one fixed target for every backend and test.

**Field check** (on the motivating household's HA OS host; grades from
HA's history over two weeks spanning the change) [V, field
observation]: the HTTP probes' grades and the component's both
alternate between A and B, the line's upload increase sitting near B's
30 ms threshold (R3); the component's latest increase is 21.7 ms, an A.
The change shifted no grade.

**To settle before Accepted:**

1. The probe rate to hops: routers may rate limit echo replies (R29),
   so 0.1 s per hop may need to be slower than the reference's.
2. How the poll after a test knows the queue has drained: a packet
   capture of one test on the HA host shows how long sending continues
   after the test ends.
3. Which IP version the load uses on the HA host: Home Assistant's web
   session allows IPv6 (R36), while IHM pings over IPv4 (ADR-014), so
   the load and the probes may take different paths past the ISP.

**Constraint:** Speed test latency stays measured as this ADR states,
and the method as REFERENCES.md § R3 records Waveform's, unless this ADR
is rewritten first. Re-reading Waveform and updating R3 is a deliberate
change.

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

**Status:** Accepted

**Context:** Core times two kinds of reading itself: DNS latency, and
pings through its own ICMP socket (ADR-023), the bufferbloat
component's included (ADR-017). The `ping` command, the fallback,
reports its own round-trip time (R10). Timed on Home Assistant's event loop, a reply is stamped only
when the loop gets to it, so time the loop spends on other work reads
as latency. During a speed test that other work includes moving the
test's own data, which inflates loaded latency and the bufferbloat
grade built on it.

**Decision:** Core times its own latency readings away from that loop.

- **One timed exchange** sends every probe Core times: DNS queries
  over UDP, the owner lookup's TXT queries (ADR-006) and pings over
  ICMP (ADR-023). It runs on a worker thread (`asyncio.to_thread`) with
  a blocking socket, and waits with `poll()`, which takes any
  descriptor; `select()` refuses one past 1024, as a busy HA process
  can hold.
- **Kernel stamps on Linux.** The kernel stamps the reply as it arrives
  and the request as the driver sends it, else as it enters the send
  queue (`SO_TIMESTAMPING_NEW`, R37). Where a stamp is missing, or on
  Windows, the thread reads the clock right before it sends and right
  after the reply arrives. The stamps are system time, which can step
  (R37), so a stamp difference below 0 or past the wait uses the
  thread's clock. Diagnostics count the poll's and quick
  checks' readings timed each way; a speed test's echoes are not
  counted.
- **During a speed test** one thread starts an echo to each target
  every 0.1 s, and each echo is timed on a worker thread of its own, so
  a slow reply never delays the next (ADR-017). When the test ends all
  are joined, so none outlives it.

**Trade-offs:** One extra thread per DNS query or ping, held until the
reply or the timeout. During a speed test that is about one per target
for each 0.1 s a reply takes, up to 21 per target that never answers,
and up to 51 where the `ping` command answers, which can block for its
process grace past the timeout (ADR-023).
A thread reading Python's clock waits for the interpreter lock: in a bench,
pure-Python work elsewhere in the process added 11 to 57 ms on average,
while moving data on the loop added nothing (R37). Kernel stamps
removed that delay; they need driver support for the send stamp (R37).
A paused or starved host still adds its pause, as it does to everything
on that machine.

LibreSpeed's server choice probes each listed server once, together, on
the host's loop: a ranking, not a reading, and a busy moment delays all
of them alike.

**Constraint:** A latency reading Core times itself is never timed on
the event loop the host runs Core on.

---

## ADR-020: Hops past the home

**Status:** Open

**Context:** IHM watches the first three hops by position: hop 1 is the
first router a trace finds, usually the gateway (ADR-021), hops 2 and 3
the routers after it. With one router in the home,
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

---

## ADR-021: Hops follow the route

**Status:** Open

**Context:** Hops 1 to 3 are the routers a trace finds at those
positions, every 10 minutes while any is missing (`TRACE_RETRY_S`) and
hourly once all are known (`PATH_RECHECK_S`). If a hop kept its place
for as long as it answered pings, then after the ISP reroutes, a router
off the path would stay measured as hop 2. Behind policy routing, such
as a VPN that leaves the main table's default route alone, the first
router on the path is not the default route's gateway.

**Decision:** Each trace sets every position to the router that answered
there. A position with no answer, or a trace that fails, keeps its
router. With no trace answer at position 1, hop 1 is the default route's
gateway. Gateway reachable pings the default route's gateway, else the
trace's first hop. Traces run whether or not a gateway is detected.

**Consequences:** Sensors are by position (unique id
`<entry>_hop_2_latency`), so nothing migrates. After a reroute a hop's
history steps to the new router. Where an ISP runs parallel routers at
a position, traces can name a different one each time (R40), so that
hop's address and history can step between them. No report of this at hops 2 and 3 is
known; one is the use case to revisit this decision. The sensor's
`hop_ip` history shows which router each reading came from.

**Constraint:** A hop's target changes only from a trace's answer at
that position.

---

## ADR-022: Connection type is what the system reports

**Status:** Accepted

**Context:** Read from an interface name's prefix (`eth`, `wlan`, ...),
connection type misses names outside the list, which read unknown: `end0` on
HA OS on a Raspberry Pi (community reports only, R33) and USB adapters
named `enx...`. A virtual machine's adapter reads Ethernet whatever the
host machine uses. Both fail ADR-004 § Names say what was measured.

**Decision:** Connection type reads the default route's interface as
Linux labels it, from the interface's own files and resolved path, as
the kernel's sysfs rules allow and systemd's `networkctl` does (R33).
Checked in this order, the first match wins:

- **Wi-Fi:** `DEVTYPE=wlan` in its `uevent`, or its own `wireless`
  directory.
- **Bridge:** `DEVTYPE=bridge` in its `uevent`.
- **Virtual:** its path resolves under `/sys/devices/virtual/`, or Home
  Assistant reports chassis `vm` (HA OS and Supervised only).
- **Ethernet:** `type` 1, Ethernet framing, on a device with hardware
  behind it: what `networkctl` calls "ether". It is not proof of a
  cable: a virtual machine's adapter on a Container or Core install,
  or a phone tethered over USB, reads Ethernet too. The README says so.
- **Unknown:** anything else.

The sensor's states are `wifi`, `bridge`, `virtual`, `ethernet` and
`unknown`. A container on the host's network sees the host's interfaces
(R33).
Links to other devices, such as `device` and `phy80211`, are never
read (R33).

**Constraint:** No state is inferred from an interface's name.

---

## ADR-023: One kernel-timed probe socket, the `ping` command as fallback

**Status:** Accepted

**Context:** The `ping` command reports its own round-trip time (R10),
but a host may not have it: on NixOS, Home Assistant's service has
`ping` only when its Ping or Wake on LAN integration is enabled (R31).
icmplib, the library Home Assistant's Ping integration uses, reads
Python's clock (R34), which other Python work in Home Assistant's
process can delay by tens of ms (R37). DNS and pings timed two ways
would not be timed alike.

**Decision:**

- **Linux pings through ADR-019's timed exchange,** on Core's own ICMP
  socket, with kernel stamps (R37).
- **The echo code is one Core module, `icmp.py`:** it builds the echo
  request, computes the checksum and matches each reply to its own
  request. It holds nothing else and has no `homeassistant` import.
- **Socket order, chosen once per run:** an unprivileged ICMP socket,
  which needs the process's group inside `net.ipv4.ping_group_range`;
  else a raw socket, which needs root or `CAP_NET_RAW`; else the `ping`
  command (R38).
- **Windows stays on `IcmpSendEcho`** (ADR-005, R13).
- **`traceroute` stays the command,** optional (ADR-005).
- **No ICMP library.** icmplib is not used (R34).

**Trade-offs:** Core owns its echo code and its tests. Cable Modem Monitor pings through icmplib;
the two projects time pings differently.

**Bench:** on one Linux host, not WSL, echoes interleaved by method to
the gateway, a far hop and the internet reference. The socket's mean
round trip and jitter (ADR-009) agree with the `ping` command's: each
difference is below either method's jitter (REFERENCES.md § R38).

**Constraint:** On Linux, every reading Core times itself goes through
the one timed exchange; the socket is used only after the bench shows
its readings agree with the `ping` command's.
