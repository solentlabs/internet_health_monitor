# Speed Test Data Use and Bufferbloat

How IHM sizes each speed test, and how it grades bufferbloat. Choosing a
service and running tests: [README § Speed Testing](../.github/README.md#speed-testing).
How each service works: [SPEED_TEST_BACKENDS.md](SPEED_TEST_BACKENDS.md).

## How Much Data Speed Tests Use

A few whole tests a month say more than many cut short, so IHM sizes
each test to finish and spaces tests to fit your budget:

1. **A full test** loads each direction for 10 seconds (an M-Lab
   download can run to 13), so it moves
   about 1.25 MB for every Mbit/s of download plus upload. IHM's latency
   pings during the test, about 1,100 of 64 bytes, add under 0.2 MB.
2. **The automatic data limit** (*Data limit per test* 0, the default)
   gives each direction what 10 seconds at the last test's speed used,
   plus 25%, so a line up to a quarter faster still gets a whole test.
   Each direction is at least 50 MB. The first test, with nothing to go
   on, uses 500 MB, split evenly. A limit you set yourself is split
   evenly, and on a fast line it can stop a direction early.
3. **Never past the budget.** An automatic limit larger than the whole
   budget is cut to fit it, keeping the slower direction whole.
4. **Spacing.** With no budget, automatic tests run weekly. With one,
   IHM counts how many tests at their limit the budget holds and spaces
   them so no 30 days hold more, allowing for the 4-hour start window
   and a clock change. So the budget never refuses an automatic test.
5. **You see it.** The setup screen shows the working, and each
   download and upload reading says whether time or the data limit
   ended it (`ended_by`).

<!-- Generated from Core's data_plan.py; tests/components/test_docs.py checks it. -->
| Line (Mbit/s down/up) | A full test uses | Automatic limit | No budget | 10 GB budget | 50 GB budget |
| --- | --- | --- | --- | --- | --- |
| 100/10 | about 140 MB | 210 MB | weekly | daily | daily |
| 300/20 | about 400 MB | 520 MB | weekly | every 2 days | daily |
| 1000/40 | about 1300 MB | 1640 MB | weekly | every 6 days | every 2 days |
| 2000/100 | about 2620 MB | 3290 MB | weekly | every 11 days | every 3 days |

A 1000/40 line tested weekly uses about 1.3 GB a week; tested daily it
would use about 39 GB in 30 days. The exact rules: [docs/SPEED_TEST_BACKENDS.md § Data Use](SPEED_TEST_BACKENDS.md#data-use).

## Bufferbloat

Bufferbloat is "a phenomenon in which excess buffers in the network
cause high latency and latency variation"
([RFC 8033](https://www.rfc-editor.org/rfc/rfc8033.html)). Queueing
absorbs bursts, but "excessive queueing can lead to unwanted delay"
([RFC 7567](https://www.rfc-editor.org/rfc/rfc7567.html#section-1.2),
BCP 197). Each speed test
measures latency at rest and while each direction is loaded; the
difference is the **latency increase**, one sensor per direction. The
**bufferbloat grade** reads the larger increase on
[Waveform's published scale](https://www.waveform.com/tools/bufferbloat),
as Waveform grades its own test:

| Grade | Latency increase |
| ------- | ------------------ |
| A+ | under 5 ms |
| A | under 30 ms |
| B | under 60 ms |
| C | under 200 ms |
| D | under 400 ms |
| F | 400 ms or more |

Waveform: "Anything worse than a B may affect video calls, gaming, and
other real-time applications." IHM measures latency as Waveform does:
a probe every 0.1 seconds, averaged over 8 seconds at rest and over
each loaded direction after its first 4 seconds
([docs/SPEED_TEST_BACKENDS.md § How IHM Measures](SPEED_TEST_BACKENDS.md#how-ihm-measures)).
On lines above about 500 Mbit/s, the first automatic test reaches its
data limit within those 4 seconds and is measured whole; later tests
run past them. An increase reads 0 when loaded latency is not above
idle, as on Waveform, and grades A+. The two increase sensors show
which direction set the grade, and the hop latency during download and
upload shows where along the path a rise starts.

IHM's results differ from Waveform's and speed.cloudflare.com's for the
same line. Waveform times web requests to nearby CDN servers and loads
the line for 20 seconds over 12 connections; IHM pings the internet
reference and loads each direction for 10 seconds (an M-Lab download
up to 13) over the service's
own connections
([ADR-017](ARCHITECTURE_DECISIONS.md#adr-017-speed-test-latency-measured-as-waveform-measures-it)).
With the internet reference Off, a speed test reports throughput and
hop latency, with no internet latency and no grade.

Between tests, hop latency shows bloat for free: hop 2 rising while the
gateway stays flat points to a queue past your router
([ADR-001](ARCHITECTURE_DECISIONS.md#adr-001-bufferbloat-is-measured-passively-in-ihm)).

```yaml
type: entities
title: Bufferbloat
entities:
  - entity: sensor.internet_health_speed_test_bufferbloat_grade
    name: Grade
  - entity: sensor.internet_health_speed_test_download_latency_increase
    name: Download increase
  - entity: sensor.internet_health_speed_test_upload_latency_increase
    name: Upload increase
```
