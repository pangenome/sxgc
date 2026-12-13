| stage | L | wall s | CPU s | avg cores | occupancy avg/L | peak interval cores | peak runnable threads | high-parallel fraction (observed) | high fraction of full wall (lower bound) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| WHOLE BUILD | 64 | 2086.21 | 38893.05 | 18.64 | 29.1% | 64.86 | 64 | 5.1% | 2.6% |
| pfp_parse | 64 | 111.95 | 3387.39 | 30.26 | 47.3% | N/A | None | N/A | N/A |
| rank_lift_id_parse | 64 | 1.94 | N/A | N/A | N/A | N/A | None | N/A | N/A |
| rank_lift | 64 | 6.03 | N/A | N/A | N/A | N/A | None | N/A | N/A |
| vocab | 1 | 99.25 | N/A | N/A | N/A | N/A | None | N/A | N/A |
| pfp_rows | 64 | 1762.85 | 35113.50 | 19.92 | 31.1% | 64.86 | 64 | 5.3% | 3.1% |
| xsa_driver | 1 | 2086.21 | 103.50 | 0.05 | 5.0% | 1.04 | 1 | 3.6% | 1.9% |
| wrapper | 0 | 2086.22 | 0.00 | 0.00 | N/A | N/A | None | N/A | N/A |
