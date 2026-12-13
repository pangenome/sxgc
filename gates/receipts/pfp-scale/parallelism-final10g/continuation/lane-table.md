| stage | L | wall s | CPU s | avg cores | occupancy avg/L | peak interval cores | peak runnable threads | high-parallel fraction (observed) | high fraction of full wall (lower bound) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| WHOLE BUILD | 64 | 2463.99 | 42797.83 | 17.37 | 27.1% | 129.01 | 132 | 13.3% | 1.4% |
| pfp_parse | 64 | 111.95 | 3387.39 | 30.26 | 47.3% | N/A | None | N/A | N/A |
| rank_lift_id_parse | 64 | 1.94 | N/A | N/A | N/A | N/A | None | N/A | N/A |
| rank_lift | 64 | 6.03 | N/A | N/A | N/A | N/A | None | N/A | N/A |
| vocab | 1 | 99.25 | N/A | N/A | N/A | N/A | None | N/A | N/A |
| shard_context | 64 | 45.92 | 1833.44 | 39.92 | 62.4% | 64.05 | 64 | 59.3% | 58.8% |
| shard_writer | 64 | 34.92 | 1067.43 | 30.57 | 47.8% | 64.33 | 64 | 30.4% | 30.1% |
| assembler | 64 | 86.18 | 567.95 | 6.59 | 10.3% | 64.35 | 64 | 6.4% | 6.4% |
| xsa_driver | 1 | 2463.99 | 521.48 | 0.21 | 21.2% | 28.83 | 31 | 65.6% | 6.8% |
| wrapper | 0 | 2464.00 | 0.00 | 0.00 | N/A | N/A | None | N/A | N/A |
