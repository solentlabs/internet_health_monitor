# Database Space and Usage Totals

What IHM keeps in Home Assistant's database, and what it has sent. The
options are in the [README § Configuration](../.github/README.md#configuration).

## Database Space

Home Assistant keeps 10 days of every sensor's history, then deletes it.
IHM's share holds at about 15 to 25 MB, depending on the options below,
and does not grow. It scales with the recorder's `purge_keep_days`: keeping
90 days holds about nine times as much.

Only *Long-term statistics* grows the database, because Home Assistant
never deletes statistics:

| Long-term statistics | Added per year |
| -------------------- | -------------- |
| Off (default) | Nothing |
| On | About 10 MB |
| On, with a speed test service | About 14 MB |
| On, with the internet reference Off | About 7.5 MB, or 12 MB with a speed test service |

Figures are for Home Assistant's default SQLite database; MariaDB and
PostgreSQL differ somewhat. Pings per target, the DNS server and hop
ownership do not change them. `scripts/dev/measure_recorder_size.py`
reproduces them ([REFERENCES.md § R28](REFERENCES.md#r28-database-space-measured)).

## Usage Totals

What IHM has sent since it was installed, so you can see what monitoring
costs your network. Turn on *Usage totals* under Configure to add these
six diagnostic sensors; turning it off removes them. IHM counts either
way, so they show everything since install. They count up across
restarts and reset only when the integration is removed.

They keep no long-term statistics, which Home Assistant never deletes.
Home Assistant still records their recent changes (10 days by default).
To keep only the totals, exclude them from the recorder in
`configuration.yaml`:

```yaml
recorder:
  exclude:
    entities:
      - sensor.internet_health_pings_sent
      - sensor.internet_health_traceroutes_run
      - sensor.internet_health_dns_queries_sent
      - sensor.internet_health_speed_tests_run
      - sensor.internet_health_speed_test_data_downloaded
      - sensor.internet_health_speed_test_data_uploaded
```

| Sensor | Unit | Counts |
| -------- | ------ | -------- |
| Pings sent | pings | Every ping to the gateway, the hops and the internet reference, including during speed tests |
| Traceroutes run | traceroutes | Each hop detection: at start, when the gateway changes, every 10 minutes while hops are missing, every hour once all are known, and after a cache reset |
| DNS queries sent | queries | Latency probes, reverse lookups of hops, and hop ownership queries |
| Speed tests run | tests | Every speed test started, failed ones included |
| Speed test data downloaded, uploaded | MB | Data moved by every speed test, including data a failed test moved before it stopped |
