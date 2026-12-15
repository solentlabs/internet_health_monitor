# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0b2] - 2026-12-14

### Removed

- Hop latency during download and upload sensors, added in 0.4.0b1.
  Each hop's readings stay in the diagnostics download.

## [0.4.0b1] - 2026-12-14

### Added

- NixOS installation steps in `docs/INSTALL_NIXOS.md`, tested on NixOS
  26.11.
- DNS resolving: on while your DNS server answers a lookup, with or
  without an address for the name.
- Hop latency during download and upload, for hops 1 to 3, so a rise
  under load can be followed along the path.

### Changed

- Internet reachable now means the internet reference answered a ping.
  Until now it meant a DNS lookup worked, which DNS resolving now
  reports. With the internet reference Off, Internet reachable is
  removed. Automations that use it should check which meaning they
  need.
- Speed test latency, its increases and the bufferbloat grade come from
  IHM's own pings to the internet reference, the same way for every
  speed test service. With the internet reference Off, a speed test
  reports throughput and hop latency, with no internet latency and no
  grade.
- Hop 2 is named "Hop 2", without "(ISP)": who runs that router is not
  observed. Existing entity ids keep their `_isp` ending; a new install
  gets `sensor.internet_health_hop_2_latency` and the like.
- Connection type shows Virtual, not Virtual Ethernet, for any virtual
  adapter, including a virtual machine's on HA OS. Its state is
  `virtual`, not `veth`.
- On Linux, IHM pings through its own socket where the system allows
  it, and uses the `ping` command only when it does not.
- On Linux, IHM reads the default route from `/proc/net/route` and no
  longer needs the `ip` command. Of several default routes it takes the
  one Linux uses, with the lowest metric.
- Hops follow every trace: each trace sets each hop to the router that
  answered there, even if the previous one still answers, so a hop no
  longer stays on a router your traffic stopped passing. A hop with no
  answer keeps its router.
- Hop 1 is the first router a trace finds, else the default route's
  gateway, and Gateway reachable pings the default route's gateway,
  else that first router. Behind a VPN that routes around the main
  table, hop 1 is the tunnel's first router. Traces run even when no
  gateway is detected.
- Updating a speed test entity, as `homeassistant.update_entity` does,
  no longer runs a test. Tests start from Run speed test or the
  automatic schedule, within the limits.

### Fixed

- Connection type reads what Linux reports for the interface, not its
  name, so adapters such as `end0` on a Raspberry Pi and USB adapters
  named `enx...` no longer read unknown.
- On Linux, DNS lookups and IHM's own pings are timed by the kernel
  where Linux provides the timestamps, so other work in Home Assistant
  no longer adds to them.
- A reachable sensor's re-check due during a speed test waits for the
  test to end, so the test's own load no longer turns a sensor off.
- M-Lab speed tests follow no redirect, as the other services already
  did, so a server cannot point the test's load at another address.
- The generated card leaves out the throughput graph when download and
  upload are both disabled.
- A speed test started while a poll or re-check is pinging waits for it
  to finish, so that reading never carries the test's load.

## [0.3.1] - 2026-12-07

### Fixed

- DNS latency no longer counts time Home Assistant spends on other
  work. A busy moment could read as a DNS lookup of up to a second
  while the pings in the same poll were normal.
- Speed test latency with Cloudflare or LibreSpeed no longer counts
  time Home Assistant spends moving the test's own data. Loaded
  latency, and the bufferbloat grade built on it, could read high.
- Hops follow a change on your ISP's side. IHM traces the route again
  every hour, and replaces a hop that stopped answering when a trace
  finds a different router in its place. Before, the old address was
  pinged until a restart, reading as 100% loss.
- The hop lines in the log appear when the hops change, not on every
  retry. Where a router never answers traceroute, the log got a line
  every 10 minutes.
- With DNS server on Auto, IHM follows a new DNS server from your router:
  it reads the host's server again every hour and when the gateway
  changes. Before, a new router or DHCP change left DNS failing and
  Internet reachable off until a restart.
- One speed test runs at a time. The automatic test, or a waiting M-Lab
  run, that comes due during another test is skipped and not charged.
  A waiting M-Lab run that a restart drops no longer counts against the
  day's tests or the budget.
- Polls wait for a running speed test to end, so the hop, internet and
  DNS sensors no longer read the test's own load.
- Reloading IHM during a speed test, as saving its options does, waits
  for the test to end, so its data reaches the usage totals and a
  second test cannot start alongside it.

## [0.3.0] - 2026-12-01

### Changed

- The dashboard card shows in your Home Assistant language: its titles,
  row names, table headings and the Run speed test confirmation, its
  settings form and the hop layout choices. It switches when you change
  your language. The `generate_dashboard_card` action's YAML is in the
  server's language.
- IHM logs at INFO unless you set its level in HA, so the diagnostics
  download carries recent history by default. A few lines appear in
  HA's log at startup, then one per gateway or route change or skipped
  automatic test.
- Setup ends with an Initialized line: the poll interval, the speed
  test service and when the next automatic test runs.
- The first gateway logs as "Gateway found", and a lost one as
  "Gateway lost", instead of "Gateway is now … (was None)".

### Fixed

- The Simplified Chinese translation loads. Its file was named for a
  language code Home Assistant never asks for, so Chinese showed English.

## [0.2.0] - 2026-11-29

### Changed

- The internet reference is labeled Internet on the dashboard card and in
  the settings form, matching its graph line and sensors.
- Speed test latency is measured as Waveform measures it, with no extra
  data. Cloudflare and LibreSpeed: idle latency comes from probes every
  0.1 s for 8 s, not 10 in a row, so one slow moment no longer sets the
  baseline; loaded probes run every 0.1 s, not 0.4 s, after a 4 s
  warm-up, not 1.5 s. Each probe starts on schedule without waiting
  for the last, so one that stalls no longer stops the others. Idle and loaded latency are means, the statistic
  Waveform grades, not medians (M-Lab: loaded latency).

### Fixed

- Bufferbloat: a latency increase never reads below 0. When loaded
  latency is not above idle it reads 0, as on Waveform; the grade stays
  A+.
- Speed test throughput (Cloudflare, LibreSpeed) read low when the data
  limit ended a direction during the warm-up: it was divided by the
  whole warm-up, not the time the direction ran, so by half for a
  direction that hit its limit halfway through.

## [0.1.1] - 2026-11-24

### Added

- Dashboard card: the speed test list ends with Last test, the date and time
  the shown test ran.

### Changed

- Internet Health Monitor is in the Marketplace's list (HACS's default
  repositories): search for it in Settings → Marketplace, no custom
  repository needed. The README's setup steps say so.

## [0.1.0] - 2026-11-23

### Overview

The first release of Internet Health Monitor: latency, jitter and packet
loss along the path from Home Assistant to the internet (the gateway, the
next two hops and a reference address past your ISP), DNS latency,
reachability, and optional speed tests. Comparing the points shows
whether a problem starts at home, on your line or beyond it, including
bufferbloat past the router. Requires Home Assistant 2026.10.0 or later
on Linux (HA OS, Container, Supervised or Core) with `ip` and `ping`;
`traceroute` adds hops 2 and 3. Core, the measurement engine, is its own
package on PyPI (`solentlabs-internet-health-monitor-core`) and runs on
Linux and Windows with Python 3.12 or later. Betas 0.1.0b1 to 0.1.0b5
led here.

### Added

- **Path sensors.** Latency, jitter and packet loss for hops 1 to 3 every
  60 seconds, with each hop's address and address type (private, shared
  ISP space or public). The gateway and hops are detected, and detected
  again when the gateway changes or a hop was missing. Jitter is the
  average change between consecutive round trips in a poll (RFC 3550, as
  Cloudflare's speed test measures it).
- **Internet reference.** The same three readings for an address past
  your ISP: Cloudflare's 1.1.1.1 by default; Google, Quad9, OpenDNS or a
  custom public IPv4 address; or off. The traceroute aims at it, so hops
  1 to 3 lie on the path to it.
- **DNS latency.** One uncached lookup per poll at your DNS server: on
  auto, the one the host uses (on HA OS and Supervised, the host's own
  server, which the Supervisor reports), or a provider or custom address
  you choose. Its attributes name the server and where it came from.
- **Gateway reachable and Internet reachable.** A failed check is
  confirmed by two quick re-checks before either turns off, and while off
  IHM re-checks every 10 seconds, so recovery shows within seconds.
  Nothing extra runs while everything answers.
- **Speed tests (off by default)** with Cloudflare, M-Lab NDT7 or
  LibreSpeed: download, upload, latency at rest and under load each way,
  and the data used, each throughput saying whether time or the data
  limit ended it. Automatic tests at a random time from 1 to 5 am, weekly
  or as often as the 30-day data budget holds every test; the Run speed
  test button, which asks first, and automations run them too, within a
  daily test limit. The data limit per test is automatic by default,
  sized from the last result for a whole test, and the setup screen shows
  its working. Each option says what the service sees; M-Lab asks for
  consent first because it publishes results with your IP address.
- **Bufferbloat:** the latency increase under load in each direction, and
  a grade from A+ to F on Waveform's published scale, shown on the card
  as gauges colored where Waveform says real-time use suffers.
- **Hop ownership (off by default):** the network operator of each public
  hop, from Team Cymru over DNS.
- **Usage totals:** pings, traceroutes, DNS queries, speed tests and their
  data, counted since install, always in the diagnostics download and as
  six optional sensors.
- **Long-term statistics (off by default)** for latency, jitter, packet
  loss, DNS latency and speed tests, for trends over months. They add
  about 10 to 15 MB to Home Assistant's database a year; the README's
  Database Space section gives the figures per option.
- **Connection type and Install type** diagnostic sensors.
- **Dashboard card:** pick Internet Health in Add card and set it up in a
  form, with a card per hop or one combined Network path card; the
  `generate_dashboard_card` action returns the same card as YAML.
- **Diagnostics download** with IHM's recent log records; hop hostnames
  and public IP addresses are redacted. The startup log line names the
  integration's version, the install type and the installed Core's.
- **Repair issue** when `traceroute` is missing, saying how to install it.
- **Command line:** `internet-health-monitor` prints each poll as a JSON
  line; `--speed-test` runs one speed test, keeping to M-Lab's limits for
  automated clients; `--internet-reference` picks the reference or turns
  it off.
- **Translations:** German, Spanish, French, Brazilian Portuguese and
  Simplified Chinese, plus English.
