# References

Annotated sources, with license and what we may reuse versus only cite.
Other docs cite entries here as `REFERENCES.md § R<n>`. Entries and
numbering carry over from the retired BufferBloat design
([ARCHITECTURE_DECISIONS.md § ADR-001](ARCHITECTURE_DECISIONS.md#adr-001-bufferbloat-is-measured-passively-in-ihm)).

**Evidence labels** (research pass of 2026-11-18, docs and source only,
no test traffic sent):

- **[V]** read at the cited URL.
- **[V*]** read at the cited URL and re-checked independently.
- **[U]** unverified or assumed. Must be verified before code depends on it.
- **[C]** our arithmetic from [V] inputs.

## R1. IETF draft-ietf-ippm-responsiveness-09

*Responsiveness under Working Conditions.* Relevant only if an active
test is ever revisited.

- <https://datatracker.ietf.org/doc/draft-ietf-ippm-responsiveness/>
- Latest revision -09, 2026-07-06, an Internet-Draft (bpm WG), not an
  RFC [V*].
- RPM = 60000 / RTT(ms), single-sided 95% trimmed mean; classes Poor
  < 300 RPM, Fair 300 to 1000, Good 1000 to 6000, Excellent > 6000 [V].
- Sequential mode (up and down separately) "should" be offered (§5.1.2) [V].

**License:** IETF Trust Legal Provisions (BCP 78); code components
Revised BSD. **Reuse:** method and formulas. **Cite only:** prose.

## R2. github.com/network-quality

Only if an active test is revisited.

- goserver: Go reference RPM server, MIT, last push 2025-10-21 [V].
  Usable as a self-hosted or LAN load server.
- goresponsiveness: Go client, GPL-2.0, dormant since 2024-01-30; its
  aggregates differ from R1 [V]. Cite only.
- Apple `networkQuality` servers: no published permission for
  third-party use [V that it is absent]. Treat as not permitted [U].

## R3. Waveform bufferbloat test (grading scale and method)

<!-- cspell:ignore BXTVNU CNNF (hashes in Waveform's asset names) -->

<https://www.waveform.com/tools/bufferbloat>. Never contacted by our code.
IHM grades on this scale (ADR-004 § Grades on a published scale) and
follows Waveform's idle phase, warm-up length, probe spacing, mean and
"+0" (ADR-017).

| Fact | Label |
| ------ | ------- |
| Thresholds on latency increase: A+ < 5 ms, A < 30, B < 60, C < 200, D < 400, F ≥ 400. In the grading code, `pe=[{until:5,grade:"A+"},{until:30,grade:"A"},{until:60,grade:"B"},{until:200,grade:"C"},{until:400,grade:"D"},{until:1/0,grade:"F"}]`; the page's own text gives the same scale ("Less than 5 ms" ... "400 ms or more"). | [V] re-read 2026-11-20 via Wayback: the page captured 2026-11-19 (<https://web.archive.org/web/20261119044114/https://www.waveform.com/tools/bufferbloat>) loads `index-BXTVNUHd.js`, which imports `entry_v2-CNNFEkiB.js` (<https://web.archive.org/web/20261116214256id_/https://www.waveform.com/tools/bufferbloat/assets/entry_v2-CNNFEkiB.js>). Page says "Last updated July 2026" |
| "Whichever test creates the larger increase determines your final grade." | [V] same source |
| "Anything worse than a B may affect video calls, gaming, and other real-time applications." | [V] same source |
| Waveform grades means: the constants set `BUFFERBLOAT_MEASUREMENT_METHOD:O.MEAN`, and the statistics function takes idle (`latency_unloaded`) and loaded latency from `means` unless a saved result predates schema `1.0.7` or was made with `MEDIAN` (`we()`). The page's text names no statistic. | [V] read 2026-11-29, same `entry_v2-CNNFEkiB.js` capture |
| An increase of 0 or less shows as "+0": the result formatter is ``be=e=>{...let t=Math.round(e);return t>0?`+${t}`:`+0`}``, applied to each loaded latency minus `unloaded_latency`. | [V] read 2026-11-29, same `entry_v2-CNNFEkiB.js` capture |
| Idle phase: `PING_INTERVAL:100` (ms) and `LATENCY_MEASUREMENT_DURATION:8` (s) in the test's constants. | [V] read 2026-11-29, same capture |
| Probe scheduling: `measure_latencies` starts a measurement, then `await Oe.sleep(this.interval)` without awaiting it, rotating its connection index (`t%=k.NUM_LATENCY_STREAMS-1,t+=1`); a result arriving after the phase is cancelled is ignored ("ignoring this measurement cuz cancelled"). Before measuring, `warmup_all_*` opens `NUM_LATENCY_STREAMS:6` connections in parallel. | [V] read 2026-11-29, same capture |
| Latency hosts are not the load's: the load goes to `https://speed.cloudflare.com` and `https://ping-cf-${e}.waveform.com` (`NUM_STREAMS:{CF_SPEEDTEST:6,CF_WORKERS:6,FLYIO:0}`); latency goes to `https://waveform-speedtest-${e}.global.ssl.fastly.net` or `https://latency-c${e}.waveform.com`, whichever answers faster before the test (`select_between_fastly_and_cloudflare`). | [V] read 2026-12-12, same `entry_v2-CNNFEkiB.js` capture |
| Loaded phase: bytes pass a time filter that opens `IGNORE_FIRST_N_SECONDS:4` after the first byte; the first throughput reading after it starts latency probes at `PING_INTERVAL`, and the load runs `DOWNLOAD_DURATION:20` / `UPLOAD_DURATION:20` s more, over `BANDWIDTH_NUM_STREAMS:12` streams. | [V] read 2026-11-29, same capture |

**License:** proprietary site. **Cite only**, as a fact, with link.
The live site refuses scripted requests (HTTP 403), so it is read via
Wayback; a live re-read in a browser is an Open Verification Item.

## R4. DSLReports speed test grading (historical)

Archived FAQ: <https://web.archive.org/web/20230802002937/https://www.dslreports.com/faq/17930>.
Site shut down [V].

- Same cutoffs as R3 [V].
- Basis is the **average** of download and upload increase, not
  worst-of [V].

**Cite only.** Wayback-only.

## R5. Cloudflare speed test

- <https://github.com/cloudflare/speedtest>, MIT [V].
- Endpoints, from `src/config/defaultConfig.ts` and
  `src/engines/BandwidthEngine/BandwidthEngine.ts`, read 2026-11-19 [V]:
  `https://speed.cloudflare.com/__down?bytes=N` (GET) and `__up` (POST);
  no required headers.
- Latency: `bytes=0` requests; "ping = ttfb - baseServerTime -
  serverTimeDelta", server time from the `server-timing` header
  (`cfRequestDuration;dur=`, else the sum of `cfSpeed*;dur=` entries);
  median (`latencyPercentile: 0.5`). Loaded latency: one such request
  every `loadedLatencyThrottle: 400` ms during each direction [V].
- Idle latency, `measurements` in `src/config/defaultConfig.ts`, read
  2026-11-29 [V]: `{ type: 'latency', numPackets: 2 }, // initial ttfb
  estimation`, then after a small download `{ type: 'latency',
  numPackets: 20 }`, then 2-packet steps between later bandwidth steps.
- Results: README, "measurement results are collected by Cloudflare on
  completion"; the library posts them to `__results` unless
  `logAimApiUrl` is `null` [V]. IHM never posts.
- A real `bytes=0` request on 2026-11-19 returned `server-timing:
  cfSpeedEdge;dur=4, cfSpeedWorker;dur=18`, the summed form IHM reads [V].
- speed.cloudflare.com, "Privacy and Speed Test", read with curl
  2026-11-20 [V]: Cloudflare receives "Your IP address; An estimate of
  your location (Country, City); The Autonomous System Number of your
  ISP (ASN)", "truncates your IP address that it receives as part of
  your use of the Speed Test to /24 and /48 for IPv4 and IPv6 addresses,
  respectively", and "shares anonymized measurement information (e.g.,
  the estimated geolocation, ASN associated with your Speed Test, etc.)
  with our measurement partners". The page names no retention for
  requests that post no result, as IHM's do not.
- No terms specific to speed.cloudflare.com. Cloudflare Website and
  Online Services Terms (<https://www.cloudflare.com/website-terms/>,
  effective 2025-08-01), read with curl 2026-11-19 [V*]: they cover
  websites "that Cloudflare operates and that link to these Terms";
  § 7 bars use that "could damage, disable, overburden, disrupt or
  impair any Cloudflare servers or APIs", exceeding "limitations on the
  Websites or Online Services, including on any API calls", and use
  "that violates any Cloudflare documentation"; § 8 bars automated bots
  only "for developing, training, fine-tuning, or otherwise contributing
  to or improving a machine learning model or artificial intelligence
  (AI) system". No permission was sought or obtained.

## R6. crusader

<https://github.com/Zoxc/crusader>. Rust, MIT / Apache-2.0, v0.3.2
(2024-10-03) [V]. LAN client/server latency-under-load tool; latency
sampled every 5 ms over UDP [V]. Useful for a manual LAN vs WAN check
(UC-8) if an active test is ever revisited.

## R7. bufferbloat.net testing guidance

<https://www.bufferbloat.net/projects/bloat/wiki/Tests_for_Bufferbloat/>
(updated 2026-01-26) [V]

- Recommends web tests (Waveform, Cloudflare, LibreQoS), a "ping during
  a speed test" quick test, and Flent RRUL as the best test [V].
- Quick test, read 2026-12-12 [V]: "start a ping to google.com", start a
  speed test, and "If the times jump up when uploading or downloading,
  then your router is probably bloated." The pinged host is not the
  speed test's.
- Rule of thumb: "above 50 msec, or a grade lower than 'B'" is a
  problem [V].
- RRUL spec (<https://www.bufferbloat.net/projects/bloat/wiki/RRUL_Spec/>):
  measure unloaded and saturated; insufficient tester CPU invalidates a
  test [V].

**License:** site content CC BY-SA 4.0 [V]. **Cite only;** quoting
requires attribution and share-alike.

## R8. Prior art in Home Assistant

| Project | What it does | License | Label |
| --------- | -------------- | --------- | ------- |
| HA core | No bufferbloat or responsiveness integration. `speedtestdotnet` and `fastdotcom` report no loaded latency. | Apache-2.0 | [V] |
| **soulripper13/hass-speedtest-ookla** (HACS default) | Wraps Ookla's CLI. Loaded latency IQM per direction and a "Bufferbloat Grade": `delta = max(0, max_loaded - ping_idle)` (`__init__.py:484`, re-read 2026-11-29), A+ ≤ 5, A ≤ 30, B ≤ 60, C ≤ 120, D ≤ 300, E ≤ 600, F > 600. Matches R3 only up to B. | MIT | [V*] <https://raw.githubusercontent.com/soulripper13/hass-speedtest-ookla/main/custom_components/ookla_speedtest/__init__.py> |
| Ookla CLI (its dependency) | EULA: "personal, non-commercial use on a single personal computer". | Proprietary | [V] |
| DigitallyRefined/ha-cloudflare-speed-test | Idle latency and jitter, no loaded latency. | MIT | [V] README, [U] code |
| lynxthecat/cake-autorate `mqtt-publisher.sh` | OpenWrt only. MQTT discovery of shaper rates and delay deltas. No grade. | GPL-2.0 | [V] |

**How these integrations reach their providers** (read 2026-11-18):

- hass-speedtest-ookla downloads the Ookla CLI itself and runs
  `[SPEEDTEST_BIN_PATH, "--accept-license", "--accept-gdpr", "--format=json"]`;
  its README says nothing on Ookla's terms [V]
  <https://raw.githubusercontent.com/soulripper13/hass-speedtest-ookla/main/custom_components/ookla_speedtest/__init__.py>
- ha-cloudflare-speed-test uses cloudflarepycli against
  speed.cloudflare.com, "every hour" by default, "not affiliated or
  associated with Cloudflare"; no permission statement [V]
  <https://github.com/DigitallyRefined/ha-cloudflare-speed-test>

**hass-speedtest-ookla v3.1.6 review notes** (commit dad6a77, read by
the BufferBloat session 2026-11-18, not re-checked here [U]):

- Latency-under-load sensors are disabled by default and have no
  `state_class`, so no long-term statistics.
- Manual mode plus a `start_time` silently starts daily scheduled tests
  after the first manual run (`__init__.py:271-272`).
- In interval mode a test runs 60 s after every HA restart.
- Non-timeout failures return `None`, so sensors keep stale values with
  no failure signal.
- No tests.

## R9. Speed test backend survey (ADR-003)

Research pass of 2026-11-18, docs only, no tests run. Only M-Lab
publishes a permission basis for automated third-party clients.

**M-Lab NDT7**

- <https://www.measurementlab.net/develop/>: "M-Lab welcomes automated and
  repeated testing." Integrations should test "no more than 4 times per
  day" at Poisson-randomized times; hard limit "40 tests per client per
  day" [V].
- AUP <https://www.measurementlab.net/aup/>: "measurements must be actively
  initiated based on informed consent", with a link to M-Lab's privacy
  policy; "Integration developers with commercial applications need to
  contribute to the platform" [V].
- Privacy <https://www.measurementlab.net/privacy/>: results, including
  IP addresses, are "published publicly" and "retained indefinitely" [V].
- Client: ndt7-client-go, Apache-2.0, v0.10.1 (2026-01-26). It must
  identify itself by client name; access tokens come from Locate API v2
  [V]. No Python client on PyPI [V].
- Latency: no dedicated loaded-latency test. The server reports TCPInfo
  `RTT` and `MinRTT` (<https://github.com/m-lab/ndt-server/blob/main/spec/ndt7-protocol.md>) [V].
  IHM does not read them: its speed test latency is its own (ADR-017).

- Locate API v2 (<https://www.measurementlab.net/develop/locate-v2/>) and
  `api/v2/api.go` (github.com/m-lab/locate), read 2026-11-19 [V]:
  `https://locate.measurementlab.net/v2/nearest/ndt/ndt7` returns
  `results[]` with `machine`, `location` and `urls`, e.g. key
  `wss:///ndt/v7/download` with an `access_token`, and
  `wss:///ndt/v7/upload` (confirmed by a real test from the developer's
  connection, 2026-11-19) [V].
  `client_name` and `client_version` are recommended query parameters
  (ndt7-js README) [V].
- Protocol (`spec/ndt7-protocol.md`, github.com/m-lab/ndt-server,
  Apache-2.0), read 2026-11-19 [V]: subprotocol
  `net.measurementlab.ndt.v7`; "The client SHOULD also include a
  meaningful, non-generic User-Agent string"; binary messages "SHOULD
  initially be sending binary messages containing 1 << 13 bytes",
  doubling "when it is smaller than 1/16 of the queued bytes"; "The
  expected duration of a test is *up to* ten seconds"; a client "MAY
  close" after thirteen; `MinRTT` and `RTT` are "measured in
  microseconds"; `AppInfo.NumBytes` counts application bytes; Locate
  `204` is "the no-capacity signal".
- Who ends a test, read 2026-12-11 [V]: the protocol's design is that
  "clients should be maximally simple, and that all complexity should
  implemented on the server side", and the server "should be able to
  determine if the performance has stabilized in less than ten seconds"
  (`spec/ndt7-protocol.md`). The server's upload measures for
  `DefaultRuntime = 10 * time.Second`, then starts closing the
  connection, with a write deadline of `MaxRuntime = 15 * time.Second`
  (`ndt7/spec/spec.go`, `ndt7/upload/sender/sender.go`).
- AUP (<https://www.measurementlab.net/aup/>), read with curl 2026-11-19
  [V*]: "Interactive users must not run more than 40 tests per day.
  Automated software or hardware clients should not run more than 4
  tests per day, and test times should be randomized"; "Automated and
  repeated testing requires user consent and care in implementation".
- Developer guide (<https://www.measurementlab.net/develop/>), read with
  curl 2026-11-19 [V*]: "Clients are required to provide informed consent
  about collection of personal information"; "Clients that hit this rate
  limit will be provided a 204 No Content response".
- Privacy (<https://www.measurementlab.net/privacy/>), read with curl
  2026-11-19 [V*]: "All experiment data is retained indefinitely and
  published publicly".

**M-Lab MSAK** (<https://github.com/m-lab/msak>): Apache-2.0, adds a UDP
`latency1` test [V]. Whether third-party use is permitted and whether
latency1 runs under load are [U].

**No permission basis found:** LibreSpeed public servers (no terms;
client LGPL-3.0; no loaded latency) [V]; Fast.com (undocumented API) [V];
Cloudflare (R5); Ookla (R8); nPerf, Apple (not assessed) [U].

**HA prior art:** no ndt7 or LibreSpeed integration found [V search].

## R10. Ping round-trip time

- **RFC 2681**, *A Round-trip Delay Metric for IPPM*
  (<https://www.rfc-editor.org/rfc/rfc2681.txt>). Round-trip delay is from
  when "Src sent the first bit" to when "Src received the last bit" of
  the reply, in wire-time. "ping" qualifies "with a Type-P of ICMP echo
  request/reply", but "the uncertainties associated with a typical ping
  program must be analyzed" [V].
- **iputils `ping(8)`** (<https://man7.org/linux/man-pages/man8/ping.8.html>):
  "Round-trip times and packet loss statistics are computed", from a
  timestamp carried in the packet payload; "Normally ping prints network
  round trip time" [V].
- **HA core `ping` integration**
  (<https://raw.githubusercontent.com/home-assistant/core/dev/homeassistant/components/ping/helpers.py>):
  uses icmplib's `min_rtt`/`avg_rtt`/`max_rtt`, or parses the
  min/avg/max(/mdev) summary of the `ping` binary, with a separate
  pattern for BusyBox output [V].

## R11. HA options flow `config_entry`

HA developer blog, 2024-11-12
(<https://contributors.home-assistant.io/blog/2024/11/12/options-flow/>):
`self.config_entry` is now a helper property HA provides on `OptionsFlow`;
setting it explicitly logs a warning and is allowed "until Home
Assistant Core 2025.12" [V]. HA 2026.9.3 raises `AttributeError:
property 'config_entry' ... has no setter` [V, local test log]. Exact
release that added the property [U].

## R12. Documentation addresses and names

RFC 5737 (<https://www.rfc-editor.org/rfc/rfc5737>): 192.0.2.0/24,
198.51.100.0/24 and 203.0.113.0/24 are reserved for documentation [V].
RFC 2606 (<https://www.rfc-editor.org/rfc/rfc2606>): `example.com`,
`example.net` and `example.org` are reserved for examples [V]. Used for
test fixtures (`CLAUDE.md § Code`).

## R13. Windows IP Helper API

Microsoft Learn, checked 2026-11-19:

- `IcmpSendEcho`
  (<https://learn.microsoft.com/en-us/windows/win32/api/icmpapi/nf-icmpapi-icmpsendecho>):
  exported from Iphlpapi.dll; "a synchronous function"; the reply buffer
  must hold one `ICMP_ECHO_REPLY` "plus RequestSize bytes of data" and "8
  more bytes" [V].
- `ICMP_ECHO_REPLY`
  (<https://learn.microsoft.com/en-us/windows/win32/api/ipexport/ns-ipexport-icmp_echo_reply>):
  `RoundTripTime` is a ULONG, "The round trip time, in milliseconds", so
  Windows readings are whole milliseconds [V]. Status codes: IP_SUCCESS 0,
  IP_REQ_TIMED_OUT 11010, IP_TTL_EXPIRED_TRANSIT 11013 [V].
- `IP_OPTION_INFORMATION`
  (<https://learn.microsoft.com/en-us/windows/win32/api/ipexport/ns-ipexport-ip_option_information>):
  `Ttl` is carried in the IPv4 header [V].
- `GetBestRoute` and `MIB_IPFORWARDROW`
  (<https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getbestroute>,
  <https://learn.microsoft.com/en-us/windows/win32/api/ipmib/ns-ipmib-mib_ipforwardrow>):
  `dwForwardNextHop` is the next system en route, in network byte order [V].
- `GetNetworkParams` and `FIXED_INFO`
  (<https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-getnetworkparams>,
  <https://learn.microsoft.com/en-us/windows/win32/api/iptypes/ns-iptypes-fixed_info_w2ksp1>):
  `DnsServerList` is a linked list of `IP_ADDR_STRING` [V].

Not stated by Microsoft, confirmed by a local run on 64-bit Windows,
Python 3.12, no admin rights (2026-11-19): the native `ICMP_ECHO_REPLY`
layout parses correctly; on TTL expiry `Address` is the router that
answered; no elevation is needed [V, local run]. `MAX_HOSTNAME_LEN` and
`MAX_DOMAIN_NAME_LEN` of 128 come from the Windows SDK headers [U]; the
local run read the DNS server list correctly with them.

## R14. DNS message format

RFC 1035 (<https://www.rfc-editor.org/rfc/rfc1035>), read 2026-11-19:
§ 4.1.1 header (ID, QR bit marks a response, RD "Recursion Desired",
RCODE 0 no error and 3 "Name Error"), § 4.1.2 question (each label "a
length octet followed by that number of characters", QTYPE, QCLASS),
§ 3.2.2 TYPE A = 1, § 3.2.4 CLASS IN = 1, § 4.2.1 UDP usage [V]. Used by
`dns_probe.py`. § 4.2.1, read 2026-12-14 [V]: a resolver retransmits a
query that gets no answer, and "the minimum retransmission interval
should be 2-5 seconds".

## R15. Team Cymru IP-to-ASN mapping

<https://www.team-cymru.com/ip-asn-mapping>, read 2026-11-19 [V]:

- DNS interface: "Reverse the octets and append the zone"
  (`origin.asn.cymru.com`); TXT answer "ASN | prefix | CC | registry |
  allocated"; "A prefix we do not hold returns NXDOMAIN". AS names from
  `AS<n>.asn.cymru.com`, answer "ASN | CC | registry | allocated | name".
- DNS is "Cacheable, low overhead, and the best fit for recurring
  lookups". Cost: "Free, forever." No formal terms of use are published.
- "this service should not be used for IP geolocation."
- Bulk guidance: "Keep each bulk run to a few thousand addresses"; IPs
  that "hammer" the whois server "are null routed". IHM sends at most
  six queries per hop detection.

Format confirmed by a live query for 8.8.8.8 (2026-11-19): ASN 15169,
"GOOGLE - Google LLC, US" [V, local run].

## R16. Polling intervals

HA's rule and guidance, read 2026-11-19 [V]:

- Quality scale `appropriate-polling`
  (<https://github.com/home-assistant/developers.home-assistant/blob/master/docs/core/integration-quality-scale/rules/appropriate-polling.md>):
  set "an appropriate polling interval that will serve the majority of
  users"; the interval "is not a field in the config flow"; users wanting
  more frequent updates "can define a custom polling interval"
  (<https://www.home-assistant.io/common-tasks/general/#defining-a-custom-polling-interval>).
- HA core's integration guidance
  (<https://github.com/home-assistant/core/blob/dev/.claude/skills/ha-integration-knowledge/SKILL.md>):
  "Polling intervals are NOT user-configurable. Never add scan_interval,
  update_interval, or polling frequency options to config flows or config
  entries."
- Counter-view: discussion #306
  (<https://github.com/orgs/home-assistant/discussions/306>) asks for
  configurable intervals and calls the automation route "not very user
  friendly".

Defaults of comparable tools, read from their source 2026-11-19 [V]:

| Tool | Interval | Probes per poll | Source |
| ------ | ---------- | ----------------- | -------- |
| HA Ping integration | 30 s | 5 pings | `homeassistant/components/ping/coordinator.py`, `const.py` (home-assistant/core, dev) |
| HA Speedtest.net integration | 60 min | one speed test | `speedtestdotnet/const.py` `DEFAULT_SCAN_INTERVAL = 60`, used as `timedelta(minutes=...)` in `coordinator.py` (HA 2026.10.4) |
| HA Fast.com integration | 1 h | one speed test | `fastdotcom/const.py` `DEFAULT_INTERVAL = 1`, used as `timedelta(hours=...)` in `coordinator.py` (HA 2026.10.4) |

Neither speed test integration offers an interval option; both mark
`appropriate-polling` done in their `quality_scale.yaml` (HA 2026.10.4) [V].
| Uptime Kuma | 60 s | one check | `src/pages/EditMonitor.vue` (louislam/uptime-kuma, master) |
| SmokePing | 300 s | 20 pings | `etc/config.dist.in` `step`, `pings` (oetiker/SmokePing, master) |

## R17. Probatio replaces voluptuous

HA developer blog, "Probatio is our validation engine", 2026-09-30
(<https://github.com/home-assistant/developers.home-assistant/blob/master/blog/2026-09-30-probatio-validation-engine.md>)
[V]: "Since Home Assistant Core 2026.9, schema validation runs on
Probatio instead of voluptuous"; `import voluptuous` still works through
an alias and "voluptuous is no longer installed at all"; "Core itself has
moved to importing Probatio directly"; reaching probatio's typed results
and translated errors "means importing `probatio` directly".

HA core `pyproject.toml` at release tags [V]: `voluptuous==0.15.2` up to
2026.7.0, `probatio==0.11.4` at 2026.9.0, `probatio==0.13.0` at 2026.10.0;
2026.9.0 and later require Python >=3.14.2. Local mypy runs (2026-11-19)
[V, local run]: HA 2026.9.4 still annotates flow `data_schema` as
voluptuous; 2026.10.4 annotates it as `probatio.schema.Schema`.

HA core strict typing settings: `mypy.ini`
(<https://github.com/home-assistant/core/blob/dev/mypy.ini>) [V].

## R18. Jitter

- RFC 3550 § 6.4.1 (<https://www.rfc-editor.org/rfc/rfc3550>), read
  2026-11-19 [V]: interarrival jitter "is defined to be the mean deviation
  (smoothed absolute value) of the difference D in packet spacing at the
  receiver compared to the sender for a pair of packets", updated as
  `J(i) = J(i-1) + (|D(i-1,i)| - J(i-1))/16`.
- RFC 5481 § 1 (<https://www.rfc-editor.org/rfc/rfc5481>) [V]: prefers
  "delay variation" because "jitter" has many meanings; the industry
  "predominantly implemented two specific formulations": IPDV, "where the
  reference is the previous packet in the stream", and PDV, against the
  minimum delay. RFC 3393 § 1.1 [V] likewise avoids the term.
- Cloudflare speed test, `src/Results/MeasurementCalculations.ts`
  (<https://github.com/cloudflare/speedtest>, MIT), read 2026-11-19 [V]:
  `getJitter` "Computes jitter (ms) as the mean absolute difference between
  consecutive latency samples. Returns `null` if fewer than 2 samples".

## R19. Fast.com

- No published API or terms of use: fast.com's page links only a
  privacy statement (<http://help.netflix.com/legal/fastprivacy>, updated
  2021-03-16), which covers "IP address" and "connection information
  such as speed and latency measurements" [V].
- Netflix Terms of Use (<https://help.netflix.com/legal/termsofuse>),
  read with curl 2026-11-19 [V*]: users may not "use any robot, spider,
  scraper or other automated means to access the Netflix service", and
  "Netflix service" means "the service provided by Netflix for
  discovering and accessing Netflix content. This includes all
  personalization, features and functionalities, recommendations and
  reviews, our websites, applications and user interfaces". On that
  reading the ban covers fast.com, so IHM does not offer it (ADR-003).
- Client method, from open-source clients, read 2026-11-19 [V]:
  maaslalani/fast `maas.go` finds the script with `app-[a-z0-9]+\.js`,
  the token with `token:"([^"]+)"`, then calls
  `https://api.fast.com/netflix/speedtest/v2` with `https`, `token` and
  `urlCount`; the reply has `targets[].url` and `location`. Latency is a
  GET with `Range: bytes=0-0`; upload is a POST to a target URL.
  Fast.com's own method is [U]: Netflix's engineering post could not be
  read.
- FAQ (<https://fast.com>, read 2026-11-19 [V]): "FAST.com performs a
  series of downloads from and uploads to Netflix servers" and reports
  two latencies, unloaded and loaded.
- `fastdotcom` 0.0.7 (PyPI, MIT, nkgilley/fast.com), the library HA
  core's Fast.com integration uses, read 2026-11-19 [V]: blocking
  `urllib`/`requests` with threads; returns `0` when the token cannot
  be fetched; sets no User-Agent; latency by ICMP via `icmplib`.

## R20. LibreSpeed

- Server list `https://librespeed.org/backend-servers/servers.php`
  (librespeed/speedtest-cli `speedtest/speedtest.go`), entries with
  `name`, `server`, `dlURL`, `ulURL`, `pingURL`, read 2026-11-19 [V].
- Backend (librespeed/speedtest, LGPL-3.0): `garbage.php?ckSize=N` sends
  N chunks of 1048576 bytes; `empty.php` takes uploads and pings; the
  official worker adds `r=` random values and uses
  `garbagePhp_chunkSize: 100` [V].
- Telemetry: `telemetry_level: 0, // 0=disabled` in the library;
  librespeed.org's own page has it enabled [V]. IHM sends none.
- No terms, acceptable-use policy or rate limit published for the public
  servers [V: none found on librespeed.org or either README].
- Upload body limits vary by server: on 2026-11-19 a listed server
  (Clouvider, New York) accepted 1 and 4 MB bodies and refused 8 MB with
  `413 Request Entity Too Large` [V]. nginx's default
  `client_max_body_size` is 1m [U: not read this pass]; IHM posts
  1,000,000-byte bodies to LibreSpeed servers.

## R21. FCC Measuring Broadband America

How a national program schedules home speed tests, read 2026-11-19 [V]:

- Technical Appendix to the Thirteenth MBA Report, fixed, 2023
  (<https://data.fcc.gov/download/measuring-broadband-america/2023/Technical-Appendix-fixed-2023.pdf>).
  Methods page: <https://www.fcc.gov/page/measuring-broadband-america-open-methodology>.
- Download and upload: "The test operates for a fixed duration of 10
  seconds", eight TCP connections (p. 28).
- Schedule (Table 8): download and upload to the off-net server once in
  each of 12am-6am, 6am-12pm, 12pm-6pm, 6pm-8pm, 8pm-10pm and 10pm-12am;
  estimated 75 MB a day at 10 Mbps down, 7.5 MB at 1 Mbps up.
- Busy line: tests wait while household traffic exceeds 200 kbps either
  way, retrying every 5 seconds "for up to six times before the test is
  abandoned".
- Caps: "Schedules were adjusted when required for specific tests to
  avoid triggering data usage limits applied by some ISPs."

## R22. SamKnows data use

- <https://samknows.zendesk.com/hc/en-gb/articles/115002327729-How-much-data-is-my-Whitebox-using>,
  read 2026-11-19 [V]: for a slower plan such as ADSL, "the testing
  should use less than 10% of your monthly cap (if you have one)"; "The
  faster your broadband connection, the more data the testing will
  use"; "the testing will not run when you are using the internet".
  SamKnows runs the FCC's test units (R21).

## R23. Home Assistant history and statistics

Read 2026-11-19 [V]:

- <https://data.home-assistant.io/docs/statistics/>: the states table
  keeps every state change "only for a limited time: 10 days by
  default"; long-term statistics "are compiled every hour ... They are
  never purged."
- Developer docs, sensor entity
  (<https://github.com/home-assistant/developers.home-assistant/blob/master/docs/core/entity/sensor.md>,
  § Long-term Statistics): a sensor is stored as long-term statistics
  "if the entity has `state_class` set".
- An integration can keep attributes out of the recorder
  (`_unrecorded_attributes`, `helpers/entity.py`, HA 2026.11) but not an
  entity's state; only the user's `recorder: exclude` does that.

## R24. Addresses that place no one

Read 2026-11-20 [V]:

- HA developer docs, integration diagnostics
  (<https://contributors.home-assistant.io/core/integrations/diagnostics/>):
  users post diagnostics in public issues, so "Location data, like
  coordinates and addresses" and "Personal information" stay out;
  `async_redact_data` replaces listed keys with `**REDACTED**`, and
  `None` passes through.
- RFC 1918 (<https://www.rfc-editor.org/rfc/rfc1918>) § 3: private
  blocks 10/8, 172.16/12, 192.168/16.
- RFC 6598 (<https://www.rfc-editor.org/rfc/rfc6598>): Shared Address
  Space 100.64.0.0/10, for carrier-grade NAT; packets using it "MUST
  NOT be forwarded across Service Provider boundaries."
- IANA special-purpose registries
  (<https://www.iana.org/assignments/iana-ipv4-special-registry/>,
  <https://www.iana.org/assignments/iana-ipv6-special-registry/>):
  127.0.0.0/8 loopback (RFC 1122) and 169.254.0.0/16 link local
  (RFC 3927), neither globally reachable; ::1/128 loopback and
  fe80::/10 link-local (RFC 4291), fc00::/7 unique local (RFC 4193).

## R25. PyPI trusted publishing

Read 2026-11-20 [V]:

- <https://docs.pypi.org/trusted-publishers/adding-a-publisher/>: a
  publisher names "the filename of the GitHub Actions workflow that's
  authorized to upload to PyPI"; an environment is optional "but
  **strongly** recommended".
- <https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/>:
  a project not yet on PyPI gets a "pending" publisher from the account's
  Publishing page; it "does not create a project or reserve a project's
  name until it is actually used to publish", and converts to a normal
  publisher after first use.
- Packaging guide
  (<https://packaging.python.org/en/latest/guides/publishing-package-distribution-releases-using-github-actions-ci-cd-workflows/>):
  one workflow, `publish-to-pypi` with `needs: build`, on tags only.

## R26. Local DNS relays

Read 2026-11-22 [V]:

- Home Assistant Supervisor network info, `aiohasupervisor` 0.6.0
  `models/network.py` (local copy): each interface reports `primary`
  and `ipv4.nameservers`, the host's own DNS servers; `docker.dns` is
  the Supervisor's DNS address on its internal network. On an HA OS
  host that address, 172.30.32.3, is what `/etc/resolv.conf` names
  inside HA [V, a user's diagnostics download, 2026-11-22].
- Docker (<https://docs.docker.com/engine/network/>, "DNS services"):
  containers on a custom network "use Docker's embedded DNS server";
  "The embedded DNS server address is `127.0.0.11`", and it "forwards
  external DNS lookups to the DNS servers configured on the host."
- systemd-resolved
  (<https://www.freedesktop.org/software/systemd/man/latest/systemd-resolved.service.html>):
  "provides a local DNS stub listener on the IP addresses 127.0.0.53
  and 127.0.0.54"; its stub `resolv.conf` "lists the 127.0.0.53 DNS
  stub (see above) as the only DNS server."

## R27. Public resolver terms

Read 2026-11-23 for pinging a resolver address every poll
(ARCHITECTURE_DECISIONS.md § ADR-015). None of the pages mentions ICMP
or ping as permitted or prohibited, and none publishes a client rate
limit [V].

- **Cloudflare.** Website and Online Services Terms
  (<https://www.cloudflare.com/website-terms/>, effective 2025-08-01):
  Online Services include "the 1.1.1.1 Public DNS Resolver service";
  § 7: "You may not use the Websites or Online Services in any manner
  that could damage, disable, overburden, disrupt or impair any
  Cloudflare servers". Resolver privacy
  (<https://developers.cloudflare.com/1.1.1.1/privacy/public-dns-resolver/>):
  "Cloudflare will not retain the source IP from DNS queries to the
  Public Resolver in non-volatile storage."
- **Google Public DNS.** Terms
  (<https://developers.google.com/speed/public-dns/terms>) bind users to
  the Google APIs Terms of Service
  (<https://developers.google.com/terms>, 2021-11-09): "You will only
  access (or attempt to access) an API by the means described in the
  documentation of that API." The FAQ
  (<https://developers.google.com/speed/public-dns/faq>) discusses users
  who "run `ping` or `traceroute` against the Google Public DNS
  resolvers", without permitting or forbidding it.
- **Quad9.** No terms page found: <https://quad9.net/service/terms-of-use>
  returns 404, and the privacy policy and FAQ do not link one. Privacy
  policy (<https://quad9.net/privacy/policy/>): "Quad9 does not collect
  or record user IP addresses."
- **OpenDNS.** <https://www.opendns.com/terms-of-service/> redirects to
  Cisco Umbrella, whose current terms are the Cisco End User License
  Agreement (not read); the archived 2016 terms cover enterprise
  services only.

## R28. Database space, measured

Measured 2026-11-23 [V, local measurement] with
`scripts/dev/measure_recorder_size.py`: Home Assistant's own recorder
tables (schema 53, HA 2026.10), SQLite, vacuumed before each size.

- **State history** (10 days, purged after; always recorded): one row
  per change, assuming each reading that changes most polls changes
  every poll. Default options (9 such readings): 18.6 MB; internet
  reference Off (7): 14.4 MB; Usage totals on adds 2: +4.2 MB.
- **Long-term statistics** (option on): hourly mean, min and max per
  measurement sensor, never purged: 19 sensors with a speed test
  service, 14.4 MB a year; 13 without, 9.8 MB; internet reference Off,
  12.1 and 7.5 MB. Their 5-minute rows, kept 10 days: 2.4 to 4.7 MB,
  held level.

## R29. Reading hop latency and loss

Read 2026-11-28 [V]:

- RFC 1812 § 4.3.2.8, *Rate Limiting*
  (<https://www.rfc-editor.org/rfc/rfc1812.txt>): "A router SHOULD also
  be able to limit the rate at which it sends other sorts of" ICMP
  messages; the discussion names the cost, "The use of router resources
  (e.g., memory, CPU time)", and says "a router may limit the frequency
  at which some other sorts of messages, such as ICMP Echo Replies" are
  sent.
- Akamai (formerly Linode), *Diagnosing Network Issues with MTR*,
  updated 2018-05-10
  (<https://www.akamai.com/cloud/guides/diagnosing-network-issues-with-mtr/>),
  cite only: "it is common practice among some service providers to
  rate limit the ICMP traffic that MTR uses"; "If the loss continues
  for more than one hop, than it is possible that there is some packet
  loss or routing issues"; "When different amounts of loss are
  reported, always trust the reports from later hops"; "ICMP rate
  limiting can also create the appearance of latency"; "Consider the
  latency to the final hop when evaluating an MTR report."

## R30. Home Assistant card editor and translations

Read 2026-12-01 for the card's form (DASHBOARD_CARD.md § Card;
ARCHITECTURE_DECISIONS.md § ADR-018).

- Custom card editor
  (<https://contributors.home-assistant.io/frontend/custom-ui/card-editor/>)
  [V]: "Return a schema from the static `getConfigForm()`, and Home
  Assistant renders the form with the same controls as the built-in
  cards"; `computeLabel(schema, localize)` "Returns the label of a
  field." It does not say `getConfigForm` may return a Promise, and it
  names no way to translate a select's choices.
- The `hass` object
  (<https://contributors.home-assistant.io/frontend/reference/hass-object/>)
  [V]: "`hass.loadBackendTranslation(category, integrations)` loads
  translations from Core, like `"title"` or `"entity"`, and resolves
  with a `localize` function that knows them." No page read here
  describes reaching `hass` outside a card or editor, as through the
  page's `home-assistant` element.
- Frontend source, a local copy (release not recorded) [V]:
  `hui-card-element-editor.ts` returns `getConfigForm()` from an async
  method, and `hui-element-editor.ts` awaits it before building the
  form; `hui-form-editor.ts` gives `ha-form` `computeLabel` and
  `computeHelper` but no `localizeValue`, the hook a select's choices
  are translated through.

## R31. Home Assistant on NixOS

nixpkgs module `nixos/modules/services/home-automation/home-assistant.nix`
on the `nixos-26.11` branch
(<https://github.com/NixOS/nixpkgs/blob/nixos-26.11/nixos/modules/services/home-automation/home-assistant.nix>),
read 2026-12-10 for INSTALL_NIXOS.md [V]:

- The service `path` adds `unixtools.ping` only when the `ping` or
  `wake_on_lan` component is used, and the system call filter allows
  `capset` and `setuid` for the same components
  (`componentsUsingPing`). No component adds `iproute2` or
  `traceroute`.
- NixOS's default service PATH is coreutils, findutils, grep, sed and
  systemd (`nixos/modules/system/boot/systemd.nix`, `systemd.defaultPath`).
- The service runs with `ProcSubset = "all"` and
  `ProtectProc = "invisible"`.
- Read 2026-12-11, same file on `nixos-26.11` [V]: the service runs as
  `User = "hass"`; `CAP_NET_RAW` is in its ambient capabilities only
  when Bluetooth, `default_config` or `dhcp` (packet capture) or
  `nmap_tracker` is used.
- NixOS installs systemd's `sysctl.d/50-default.conf`
  (`nixos/modules/system/boot/systemd.nix`, `nixos-26.11`), which sets
  `-net.ipv4.ping_group_range = 0 2147483647`
  (<https://github.com/systemd/systemd/blob/main/sysctl.d/50-default.conf>),
  so any user may open an unprivileged ICMP echo socket [V]. Tested
  2026-12-18 on the VM with IHM 0.4.0b2 [V, local test]: as `hass`
  inside the service, IHM's ping method was `unprivileged_socket`, and
  48 of 48 readings were timed by the driver's send stamp (R37).

Tested 2026-12-10 [V, local test] on a NixOS 26.11 VM (nixpkgs
4d32be5ef474), Home Assistant Core 2026.11.3, IHM 0.3.1 installed by
hand:

- Home Assistant logged "Skipping pip installation of required
  modules", and IHM failed to load: "No module named
  'solentlabs.internet_health_monitor_core'".
- With the core package from `extraPackages` and no `ping` component,
  setup failed: "Required system tools are missing on this host: ip,
  ping".
- With the `ping` component and `path = [ pkgs.iproute2 pkgs.traceroute ]`,
  setup passed and hops 1 to 3, DNS and the internet reference reported.
  `/proc/net/route`, read as `hass` inside the service's namespace,
  matched `ip route show default`.

## R32. Linux default route from `/proc/net/route`

Linux kernel `net/ipv4/fib_trie.c`
(<https://github.com/torvalds/linux/blob/master/net/ipv4/fib_trie.c>),
read 2026-12-11 [V]: `/proc/net/route` is written by
`fib_route_seq_show` from the main routing table (`RT_TABLE_MAIN`), with
the header `Iface Destination Gateway Flags RefCnt Use Metric Mask MTU
Window IRTT`. Addresses are hexadecimal in the kernel's byte order:
`01301CAC` on a little-endian host is 172.28.48.1 [V, local test,
matching `ip route show default`]. The `proc_net(5)` man page does not
describe the file's columns; the kernel source is the reference.
`ip-route(8)` (iproute2 6.1.0), read 2026-12-14 [V]: a route's `metric`
is "the preference value of the route ... routes with lower values are
preferred". So of several default routes, IHM takes the lowest `Metric`.
Linux UAPI header `include/uapi/linux/route.h`, read 2026-12-14 [V]:
`#define RTF_UP 0x0001 /* route usable */`, the `Flags` bit IHM requires.

## R33. Linux network interface type

- Kernel `Documentation/admin-guide/sysfs-rules.rst`
  (<https://github.com/torvalds/linux/blob/master/Documentation/admin-guide/sysfs-rules.rst>),
  read 2026-12-12 [V]: attributes are "the files in the device
  directory or files below subdirectories of the same device
  directory"; "accessing attributes reached by a symlink pointing to
  another device, like the "device"-link, is a bug in the application";
  "Never depend on the "device"-link"; "Accessing
  `/sys/class/net/eth0/device` is a bug in the application". A
  device's devpath is its real directory under `/sys/devices`. So the
  `phy80211` link that cfg80211 creates (`net/wireless/core.c`) is not
  read.
- Kernel `net/wireless/core.c`, read 2026-12-12 [V]: `wiphy_type` has
  `.name = "wlan"` and `SET_NETDEV_DEVTYPE(dev, &wiphy_type)` (lines
  1576-1577, 1812), so each interface cfg80211 registers has
  `DEVTYPE=wlan` in its `uevent`. `net/bridge/br_device.c`: `br_type`
  has `.name = "bridge"` and `SET_NETDEV_DEVTYPE(dev, &br_type)` [V];
  `docker0` read `DEVTYPE=bridge` [V, local test].
- Kernel `drivers/base/core.c`, read 2026-12-12 [V]: "If we have no
  parent, we live in "virtual"" (`virtual_device_parent`, line 3327).
  `docker0`, a container's veth, Docker Desktop's tap, `dummy0` and
  `lo` resolved under `/sys/devices/virtual/net/`; WSL's Hyper-V `eth0`
  resolved under a VMBus device path and reads like hardware [V, local
  test].
- systemd `systemd.network(5)`
  (<https://man7.org/linux/man-pages/man5/systemd.network.5.html>), read
  2026-12-12 [V]: `Type=` matches the device type "as exposed by
  networkctl list"; "Valid types are named either from the udev
  "DEVTYPE" attribute, or "ARPHRD_" macros in linux/if_arp.h", e.g.
  "ether", "loopback", "wlan", "wwan".
- systemd `machine-info(5)`, read 2026-12-12 [V]: `CHASSIS=` includes
  "the special chassis types "vm" and "container" for virtualized
  systems that lack an immediate physical chassis". Home Assistant
  reports `chassis` from Supervisor host info only
  (`homeassistant/helpers/system_info.py`) [V].
- Field results, IHM 0.4.0b2, 2026-12-18 [V, local test]: an HA OS 18.4
  virtual machine reported chassis `vm` and read `virtual`; on a Dell
  laptop running Ubuntu 26.04, Intel Wi-Fi (`iwlwifi`) had
  `DEVTYPE=wlan` and read `wifi`, and Intel Ethernet (`e1000e`) had no
  `DEVTYPE` and read `ethernet`; a NixOS 26.11 virtual machine running
  HA Core read `ethernet`, as a VM on a Core install does.
- Kernel `net/core/net-sysfs.c`
  (<https://github.com/torvalds/linux/blob/master/net/core/net-sysfs.c>),
  read 2026-12-10 [V]: a `wireless` attribute group is added when
  `wireless_group_needed()` is true, for a device with `ieee80211_ptr`
  (cfg80211) or `wireless_handlers` (wireless extensions).
- Kernel ABI `Documentation/ABI/testing/sysfs-class-net`
  (<https://github.com/torvalds/linux/blob/master/Documentation/ABI/testing/sysfs-class-net>),
  read 2026-12-11 [V]: neither `phy80211` nor `wireless` is listed.
  `type` "Indicates the interface protocol type as a decimal value"
  (`include/uapi/linux/if_arp.h`: `ARPHRD_ETHER` is 1); a bridge has
  `bridge/` attributes. Wi-Fi (`net/mac80211/iface.c`) and bridges
  (`net/bridge/br_device.c`) call `ether_setup`, so they read 1 like
  wired Ethernet [V]; a container's veth `eth0` read 1 [V, local test].
- Docker host network
  (<https://docs.docker.com/engine/network/drivers/host/>): a container
  on the host network "shares the host's networking namespace" [V]. On
  a local Docker host [V, local test]: `ls /sys/class/net` in a
  `--network host` container listed the host's interfaces; in a bridge
  container only `eth0` and `lo`.
- `end0` on HA OS on a Raspberry Pi: community reports only
  (<https://community.home-assistant.io/t/haos-dont-have-eth0/756571>)
  [U]. No Home Assistant documentation names it.

## R34. icmplib

<https://github.com/ValentinBELYN/icmplib>, version 3.0.4 as installed
for development, read 2026-12-11 [V]:

- License: LGPL-3.0 (package metadata).
- Home Assistant's Ping integration requires `icmplib==3.0.4`
  (`homeassistant/components/ping/manifest.json`, HA 2026.10). Once per
  run it pings `127.0.0.1` with `count=0`, privileged, then
  unprivileged on `SocketPermissionError`, and uses the `ping` command
  if neither opens (`homeassistant/components/ping/__init__.py`,
  `_can_use_icmp_lib_with_privilege`).
- `async_ping` reads `time()` after `loop.sock_recv` returns
  (`icmplib/sockets.py`), so a reply is timed when the event loop gets
  to it. Times are wall clock (`from time import time`), not monotonic.
- `traceroute` opens its socket with the default `privileged=True` and
  has no async form (`icmplib/traceroute.py`). Run as a normal user in a
  container it raised `SocketPermissionError`; the `traceroute` command
  (2.1.6, UDP probes) ran as the same user [V, local test].
- An unprivileged socket on Linux needs the user's group inside
  `net.ipv4.ping_group_range` (`icmplib/sockets.py` comments). A Docker
  container showed `0 2147483647` [V, local test]; NixOS sets the same
  (R31).

## R35. Bufferbloat defined (IETF)

IHM's definition of bufferbloat. No Standards Track RFC defines the
term; these are the IETF's statements, read at the RFC Editor
2026-12-11 [V]:

- [RFC 8033](https://www.rfc-editor.org/rfc/rfc8033.html) (PIE,
  Experimental), Abstract: "Bufferbloat is a phenomenon in which excess
  buffers in the network cause high latency and latency variation."
- [RFC 7567](https://www.rfc-editor.org/rfc/rfc7567.html#section-1.2)
  (BCP 197, AQM recommendations), §1.2: queueing "is normal in a
  packet-switched network and is often necessary to absorb bursts in
  transmission and perform statistical multiplexing of traffic, but
  excessive queueing can lead to unwanted delay, reducing the
  performance of some Internet applications." It does not use the word
  bufferbloat.
- [RFC 7928](https://www.rfc-editor.org/rfc/rfc7928.html) (AQM
  characterization, Informational): "Bufferbloat [BB2011] is the
  consequence of deploying large, unmanaged buffers on the Internet";
  it "increases end-to-end delay".
- [RFC 8034](https://www.rfc-editor.org/rfc/rfc8034.html) (PIE in
  DOCSIS, Informational): "the impact of buffering and bufferbloat in
  the cable modem can have a significant effect on user experience."

**License:** IETF Trust Legal Provisions (BCP 78). **Cite only;**
quote with attribution.

## R36. Home Assistant's web session and IP version

Read 2026-12-12 in the development environment (Home Assistant
2026.10.4, aiohttp 3.14.5) [V]:

- `async_get_clientsession(hass, verify_ssl=True, family=socket.AF_UNSPEC, ...)`
  (`homeassistant/helpers/aiohttp_client.py`): the shared session IHM's
  speed test uses allows IPv4 and IPv6.
- aiohttp's `TCPConnector` races addresses with
  `happy_eyeballs_delay: float | None = 0.25` (`aiohttp/connector.py`).
- speed.cloudflare.com resolves to IPv6 addresses as well as IPv4
  (`2606:4700:7::da`, `2a06:98c1:58::da`, looked up 2026-12-12).
- Which version a dual-stack HA host uses for the test is [U].

## R37. Timing off Python's clock

**Linux kernel timestamps.** `Documentation/networking/timestamping.rst`
(<https://www.kernel.org/doc/html/latest/networking/timestamping.html>),
read 2026-12-12 [V]: `SOF_TIMESTAMPING_RX_SOFTWARE` stamps "when data
enters the kernel"; `SOF_TIMESTAMPING_TX_SOFTWARE` stamps "when data
leaves the kernel", but these "require driver support and may not be
available for all devices"; transmit stamps come back through
`recvmsg()` with `MSG_ERRQUEUE`; `SOF_TIMESTAMPING_TX_SCHED` stamps
"prior to entering the packet scheduler"; "Always use
SO_TIMESTAMPING_NEW". Read again 2026-12-14 [V]: software stamps are
"(not necessarily monotonic) system time", so a clock step between two
stamps moves their difference. `select(2)`
(<https://man7.org/linux/man-pages/man2/select.2.html>), read
2026-12-14 [V]: "select() can monitor only file descriptors numbers
that are less than FD_SETSIZE (1024)"; "use poll(2) or epoll(7), which
do not suffer this limitation". `ethtool -T` lists "software-transmit" for a
driver that stamps sends (`net/ethtool/common.c`), and the kernel's
`tools/testing/selftests/net/txtimestamp.c` tests "software tx
timestamping" by sending packets [V]. In
`include/uapi/asm-generic/socket.h`, `SO_TIMESTAMPING_NEW` is 65 and
`SO_TIMESTAMPING_OLD` 37 [V]. Python's `socket` module defines neither
(3.14.5) [V, local test]. In `include/uapi/linux/net_tstamp.h`,
`TX_SOFTWARE` is `1<<1`, `RX_SOFTWARE` `1<<3`, `SOFTWARE` `1<<4`,
`TX_SCHED` `1<<8` and `OPT_TSONLY` `1<<11`; the doc encourages
`OPT_TSONLY` "to operate regardless of the setting of sysctl
net.core.tstamp_allow_data" [V]. A send stamp's type is in `ee_info` of
the `sock_extended_err` beside it (`include/uapi/linux/errqueue.h`):
`SCM_TSTAMP_SND` 0, "driver passed skb to NIC", and `SCM_TSTAMP_SCHED`
1, "data entered the packet scheduler"; that struct comes as
`IP_RECVERR` (11, `in.h`) or `IPV6_RECVERR` (25, `in6.h`), all read
2026-12-14 [V].

**iputils `ping`** reads a kernel receive timestamp: it sets
`SO_TIMESTAMP` and takes the time from the `recvmsg()` control message
(`ping/ping_common.c`, <https://github.com/iputils/iputils>, read
2026-12-12) [V].

**Bench,** WSL2, Python 3.14.5, 400 UDP echoes per run to a local echo
process, 2026-12-11 and 2026-12-12 [V, local test; not a timing rig]:

| Timing taken by | Rest of the process | Mean | p95 |
| ------ | ------ | ------ | ------ |
| Worker thread, Python clock | idle | 0.27-0.29 ms | 0.47-0.49 ms |
| Worker thread, Python clock | event loop downloading, 23 Gbit/s | 0.28-0.31 ms | 0.56-0.72 ms |
| Worker thread, Python clock | event loop running pure-Python work | 10.9-57 ms | 23-186 ms |
| Worker thread, kernel receive stamp only | same | 1.6-2.9 ms | 7.8-15 ms |
| Worker thread, kernel send and receive stamps | same | 0.12-0.13 ms | 0.16-0.22 ms |
| Separate process, Python clock | same | 0.15-0.16 ms | 0.26-0.29 ms |

The interpreter's switch interval was 0.005 s.

Stamps returned, 2026-12-12 [V, local test]: 20 of 20 DNS queries to
1.1.1.1 got driver send, scheduler send and receive stamps, over WSL's
Hyper-V adapter and over a Docker container's virtual Ethernet; an
unprivileged ICMP socket in a container got 20 of 20 driver send
stamps to the Docker bridge.

Field counts, IHM 0.4.0b2's diagnostics, readings timed each way
[V, local test]:

| Host | Adapter (driver) | Driver | Scheduler | Clock |
| ------ | ------ | ------ | ------ | ------ |
| HA OS 18.4 VM, 3.5 days | virtual (`enp0s3`) | 79,215 | 0 | 0 |
| NixOS 26.11 VM, HA Core | virtual (`ens3`) | 48 | 0 | 0 |
| Ubuntu 26.04 laptop | Ethernet (`e1000e`) | 30 of 30 echoes | 0 | 0 |
| Ubuntu 26.04 laptop | Wi-Fi (`iwlwifi`) | 5 | 75 | 0 |

`ethtool -T` lists "software-transmit" for `e1000e` and not for
`iwlwifi`, so Wi-Fi sends there carry the scheduler stamp. On the
laptop, Core's socket and `ping -c 10` to each target agreed within
the readings' jitter. On the HA OS host, hop 1's daily p95 latency was
1.07 to 1.52 ms with the `ping` command (0.3.x) and 0.76 to 0.79 ms
with the stamped socket, and its daily p95 jitter 0.77 to 1.31 ms and
0.34 to 0.37 ms (HA history, 2026-12-01 to 2026-12-18).

## R38. Linux ICMP sockets

- Kernel `Documentation/networking/ip-sysctl.rst`
  (<https://github.com/torvalds/linux/blob/master/Documentation/networking/ip-sysctl.rst>),
  read 2026-12-12 [V]: `ping_group_range` "Restrict ICMP_PROTO datagram
  sockets to users in the group range. The default is "1 0", meaning,
  that nobody (not even root) may create ping sockets."
- `raw(7)` (<https://man7.org/linux/man-pages/man7/raw.7.html>), read
  2026-12-12 [V]: "Only processes with an effective user ID of 0 or the
  CAP_NET_RAW attribute may do that."
- Tested 2026-12-12 [V, local test], 20 echoes each to the Docker
  bridge, with kernel send and receive stamps (R37):

| Where | Unprivileged ICMP socket | Raw socket |
| ------ | ------ | ------ |
| Container as root, `ping_group_range` `0 2147483647` | 20/20 | 20/20 |
| Container as a normal user | 20/20 | refused (EPERM) |
| Container as root without `CAP_NET_RAW` | 20/20 | refused (EPERM) |
| WSL as a normal user, `ping_group_range` `1 0` | refused (EACCES) | refused (EPERM) |

- Bench 2026-12-14 [V, local run], `scripts/dev/bench_icmp.py` on a
  NixOS 26.11 VM (one virtual adapter), unprivileged ICMP socket: 200
  rounds per target, Core's socket and `ping -c 1` interleaved, the
  first alternating each round. Every socket reading was timed by the
  driver's send stamp (R37). Socket minus command:

| Target | Mean (socket, command) | Mean difference | Median difference | Jitter (socket, command) | Lost (socket, command) |
| ------ | ------ | ------ | ------ | ------ | ------ |
| Gateway | 0.490, 0.577 ms | -0.087 ms | -0.035 ms | 0.092, 0.174 ms | 0, 0 |
| Hop 2 (carrier-grade NAT) | 8.519, 8.646 ms | -0.127 ms | +0.006 ms | 1.708, 1.523 ms | 0, 1 |
| 1.1.1.1 | 17.100, 17.000 ms | +0.100 ms | +0.140 ms | 1.498, 1.616 ms | 2, 0 |

  Each mean and median differs by less than either method's jitter at
  that target.

## R39. ICMP echo messages

- RFC 792 (<https://www.rfc-editor.org/rfc/rfc792.txt>), "Echo or Echo
  Reply Message", read 2026-12-14 [V]: type 8 for echo, 0 for echo
  reply, code 0; then checksum, a 16-bit identifier and a 16-bit
  sequence number, then data. "The data received in the echo message
  must be returned in the echo reply message." The identifier and
  sequence number are "to aid in matching echos and replies". The
  checksum is "the 16-bit ones's complement of the one's complement sum
  of the ICMP message starting with the ICMP Type", computed with the
  checksum field zero, and an odd length padded with one zero octet.
- RFC 1071 (<https://www.rfc-editor.org/rfc/rfc1071.txt>), read
  2026-12-14 [V]: "To check a checksum, the 1's complement sum is
  computed over the same set of octets, including the checksum field.
  If the result is all 1 bits (-0 in 1's complement arithmetic), the
  check succeeds."
- Linux `net/ipv4/ping.c`
  (<https://github.com/torvalds/linux/blob/master/net/ipv4/ping.c>),
  read 2026-12-14 [V]: on an unprivileged ICMP socket the kernel sets
  the checksum and replaces the identifier with the socket's own port
  (`pfh.icmph.un.echo.id = inet->inet_sport`), delivers a reply only to
  the socket whose port matches its identifier (`ping_lookup`), and
  returns it from the ICMP header on ("Push ICMP header back").
- `raw(7)` (<https://man7.org/linux/man-pages/man7/raw.7.html>), read
  2026-12-14 [V]: on a raw socket "For receiving, the IP header is
  always included in the packet", and "All packets or errors matching
  the protocol number specified for the raw socket are passed to this
  socket", so a raw socket also sees other programs' echo replies.

**License:** RFCs under the IETF Trust Legal Provisions (BCP 78); the
kernel GPL-2.0; man-pages per their own notices. **Reuse:** the message
format and the checksum method. **Cite only:** text and code.

## R40. How traceroute finds hops

- `traceroute(8)`, Traceroute for Linux
  (<https://man7.org/linux/man-pages/man8/traceroute.8.html>), read
  2026-12-14 [V]: it "utilizes the IP protocol's time to live (TTL)
  field and attempts to elicit an ICMP TIME_EXCEEDED response from each
  gateway along the path", "launching probe packets with a small ttl".
  The default method sends "udp datagrams with so-called "unlikely"
  destination ports"; the first is 33434, "then for each next probe it
  is incremented by one". `-q` sets the probes per hop, `-w` how long
  to wait for each, `-m` the largest TTL.
- RFC 2992 (<https://www.rfc-editor.org/rfc/rfc2992.txt>), § 1, read
  2026-12-14 [V]: a router with several equal-cost next hops picks one
  by "performing a hash (e.g., CRC16) over the packet header fields
  that identify a flow". Probes that differ in those fields can take
  different parallel routers. Where ISPs place such routers is not
  stated.

**License:** man-pages per their own notices; RFCs under the IETF Trust
Legal Provisions (BCP 78). **Cite only:** text.

## Open Verification Items

1. Whether ISP routers deprioritize ICMP aimed at themselves, making a
   stable host just past the first hop the better bloat target
   (ADR-001). R29 shows rate limiting of echo replies is permitted and
   common, which can inflate a hop's reading; whether that makes hop 2 a
   poor bloat target still needs a citation.
2. Probe cadence needed to catch bloat spikes; about 1 ping/s is an
   estimate, not a source (ADR-001).
3. Field check of the passive method on the motivating household: done
   2026-11-23, no upload bloat on that line (ADR-001 § Field check).
4. Waveform and DSLReports figures read via Wayback only (R3, R4);
   Waveform's live site refuses scripted requests.
5. Backend survey follow-ups (R9): whether M-Lab's "contribute to the
   platform" clause applies to a free open-source integration; whether
   MSAK is open to third parties and measures latency under load;
   whether on-demand runs count toward the 4-per-day guidance; the
   exact Ookla EULA text (fetch blocked this pass).
6. Whether camera live view is relayed through the vendor cloud
   (USE_CASES.md § Motivating Case).
7. Core's ICMP socket against the `ping` command on one Linux host:
   done 2026-12-14, readings agree (R38, ADR-023).
8. The bufferbloat grade before and after IHM's own probes, on one
   connection: done 2026-12-18, no grade shift (ADR-017 § Field check).
9. A packet capture of one speed test on the HA host: whether HTTP
   upload counts bytes handed to the kernel, and how long sending
   continues after a test ends (ADR-017).
10. `DEVTYPE=wlan` on a real Wi-Fi adapter, and the chassis on HA OS
    hosts: done 2026-12-18 (ADR-022, R33).
11. Unprivileged ICMP for `hass` on the NixOS VM: done 2026-12-18
    (R31).
12. Kernel send stamps on real hosts, Wi-Fi and physical adapters
    included: done 2026-12-18, none fell back to the clock (ADR-019,
    R37).
