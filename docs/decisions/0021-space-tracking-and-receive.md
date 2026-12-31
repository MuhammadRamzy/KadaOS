# 0021 — Space tracking and receive workspace

KadaOS ships tracking and SDR as the optional `space` installer item, with a native libadwaita window exposed through the existing desktop app catalog. The pass list uses OMM so it can carry six-digit catalog IDs. SatNOGS provides a labeled, cached TLE fallback when the record and orbit catalog numbers match.

Space carries the pass and target into the radio session and preserves the raw recording as SigMF. gr-satellites runs locally and can export KISS frames from the same archive. Gpredict remains available for visual tracking and its configured HEX20 module follows the verified public KOYO orbit. Company-specific decoder definitions stay local.

See the [Space guide](../SPACE.md) for entry points, data sources, and the tested workflows.
