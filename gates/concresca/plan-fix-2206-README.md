# Tape plan fix for pangenome/sxgc main at c2bbb884

`xsa build --tape` through the front door is refused at the gate after its four phases pass:

    TAPE_PLAN_DISAGREE bytes_per_row: the plan priced 90, the sorter ran 116

`xsa/src/plan.rs` still prices the retired merge sorter (90 B/row, wave sized from the 2n disk
window). `scatter_sort.cpp`'s `tape_budget_plan` prices 116 B/row and sizes its wave from the
arena. The gate has compared the two since `be50a54`; the plan was last touched 13 Nov; the
sorter's pricing terms are the same at `ca070091` and `c2bbb884`. The route is not met
on `--pfp`.

The patch makes the plan mirror the sorter term for term. One file, `xsa/src/plan.rs`:

- `tape_bytes_per_row`: 116 with LCP slices, 31 without (was 90 / 41)
- `disc_rows` counts 22 B wave records, as the sorter counts them (was 32 B wire rows)
- `rows_per_wave` is the smaller of the arena's and the disk window's (was the disk window's)
- `needed_memory_gb` names the even GiB whose half holds the envelope (it named 33 for 16.27)

Apply with `git am 0001-planner-price-the-scatter-sorter-s-wave-record.patch`, or take the file.

## Measured

| run | before | after |
|---|---|---|
| 200 MB case-law corpus, `xsa build --tape --threads 8 --memory-gb 8` | refused at the gate: `TAPE_PLAN_DISAGREE bytes_per_row: the plan priced 90, the sorter ran 116` | `XSA_BUILD_DONE chi=47873558`, `PHASE {emit-tape,ctx-tap,order-tape,finish-v2} END rc=0`, 1m56s |
| 30 GB case-law corpus, `--threads 22 --memory-gb 16` (plan line vs the sorter's journaled `SS_TAPE_BUDGET` line) | plan `bytes_per_row=90 bands=88 waves=120 rows_per_wave=251412656` vs sorter `bytes_per_row=116 bands_in_flight=22 waves=514 rows_per_wave=58392941` | equal on the 14 fields the unit test asserts (`the_plan_is_the_sorter_s_own_budget_line_for_the_30_gb_run`) |
| `cargo test --release --locked --manifest-path xsa/Cargo.toml plan::` | | 14 passed, 0 failed |

The sorter's pricing terms are the same at `ca070091` and `c2bbb884`: `wavekey_rec_bytes`,
`SS_WAVE_KEY_PLANE_BYTES`, and `tape_budget_plan`'s `bytes_per_row` and `rows_per_wave_arena`.

## Not touched

Four tests fail on pristine `c2bbb884` and fail the same with the patch:

- `chain::tests::finish_as_gb_parses_and_defaults` (`--finish-as-gb 64` parses, `finish_as_gb` stays `None`)
- `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias` (`--skip-fit-check` parses, `skip_fit_check` stays false)
- `chain::tests::wit_ram_over_the_memory_cap_is_refused` (`--memory-gb 8 --wit-ram-gb 16` parses where the test expects a refusal)
- `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2` (`consult.inc.rs:3639`, `(false, false)` where `(true, false)` is expected)
