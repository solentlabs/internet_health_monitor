# Internet Health Monitor - Roadmap

## Vision

The most comprehensive, easiest-to-configure network health monitoring integration for Home Assistant. Zero-config where possible, flexible where needed, rock-solid always.

A Solent Labs project, alongside Cable Modem Monitor.

---

## Why This Exists

| Existing Solution | Problem |
| ------------------- | --------- |
| HA Ping integration | One host per entry, added by hand; no view of the path's hops |
| HA Speedtest.net | No scheduling control, runs whenever, heavy |
| HANetProbe | Requires MQTT broker + external daemon |
| DIY template sensors | Fragile, no auto-detection, maintenance burden |

**Our answer:** One integration that does it all - auto-detects everything, surfaces clean sensors, and prepares data for correlation.

---

## Differentiators

1. **Zero-config auto-detection** - Gateway, DNS, ISP hops discovered automatically
2. **Multi-hop network path visibility** - Latency at each hop (1, 2, 3+) - unique in HA ecosystem
3. **Bandwidth testing you control** - Whole tests over frequent ones: automatic tests spaced to fit your data budget (weekly without one), each sized from the last result, with the working shown; a button; a daily limit and an optional 30-day data budget
4. **Bufferbloat, graded and localized** - Latency increase under load per direction and Waveform's grade from each speed test; hop latency during each test and between tests shows where along the path latency rises
5. **Pluggable backends** - User picks the speed test service; each is a drop-in module that keeps to its provider's terms (docs/SPEED_TEST_BACKENDS.md)
6. **Unified configuration** - One integration, one options flow, done
7. **Correlation-ready** - Stable entity ids and units, combined with other integrations in HA (ADR-002)

---

## Where the Details Live

This roadmap holds IHM's scope: what it is for, what it will not do and
when it reaches 1.0. What IHM does is specified once, where it is
implemented:

| Topic | Doc |
| ------- | ----- |
| Entities and attributes | [.github/README.md § Entities](../.github/README.md#entities) |
| Options | [.github/README.md § Configuration](../.github/README.md#configuration) |
| Speed tests, backends, limits | [SPEED_TEST_BACKENDS.md](SPEED_TEST_BACKENDS.md) |
| Dashboard card and action | [DASHBOARD_CARD.md](DASHBOARD_CARD.md) |
| Layers, files, one poll, failure isolation, data leaving the host | [ARCHITECTURE.md](ARCHITECTURE.md) |

---

## Non-Goals (Out of Scope)

- **Reading other HA speed test integrations** - IHM runs its own tests (ADR-003)
- **Composite health scores** - Each entity reports one measurement, or one grade on a cited scale; build composites in HA (ARCHITECTURE_DECISIONS.md ADR-004)
- **Correlation/diagnosis** - Done in HA over entities (ADR-002)
- **Historical storage** - HA recorder handles this
- **Alerting/notifications** - Use HA automations
- **Cloud telemetry** - All data stays local
- **Router/modem configuration** - Read-only monitoring

---

## Ideas

What could come next lives in
[Discussions § Ideas](https://github.com/solentlabs/internet_health_monitor/discussions/categories/ideas),
one discussion each: vote for the ones you want, or add your own. How
many people ask for each sets the order.
Before one is built it needs a use case in USE_CASES.md and a decision
in ARCHITECTURE_DECISIONS.md (ADR-011). Every idea keeps IHM's rules:
each sensor reports one measured value, no composite scores (ADR-004),
and outside services only by the user's choice (ADR-006).

## Not Built

Custom hop targets, interface selection, SNMP router counters and an
Aggregator hook were considered and cut, each for a recorded reason:
ARCHITECTURE_DECISIONS.md § ADR-011.

---

## Success Criteria

**v1.0.0 is ready when:**

1. Zero-config setup works on fresh HA install
2. Every entity in .github/README.md § Entities functional
3. Multi-hop latency is unique differentiator
4. Bandwidth testing is pluggable and runs automatically, from a button or from an automation
5. Test coverage above 95% for the HA layer and 90% for Core
6. Multi-language support (six languages)
7. Tested on real HA instance (not just dev)
8. Documentation complete
9. HACS-ready
