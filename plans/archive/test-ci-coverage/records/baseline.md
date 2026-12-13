---
gist: "Read me when: you compare the test and CI gate with the baseline."
---

# Baseline evidence

Candidate: `24affa79589ba41240033ae4cfda73f519699cb7`. Commands run from the repository root in an isolated worktree. Synthetic data only. Local Linux, Python 3.12.3, libvips 8.15.1, MCP 1.30.0, pyvips 3.2.0 and AnyIO 4.16.0. The typed server environment supplied the interpreter without changes. `requirements.txt` permits `mcp[cli]>=1.26,<2` and `pyvips>=3.0,<4`; these are not lock pins. Docker uses `python:3.12-slim-bookworm`, installs `libvips-tools` and pip requirements at build time. The controls pin is `scripts/controls-requirements.txt`. Local timings are not hosted timings.

## Discovery and local execution

`PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -v`: 51 IDs listed below. No skip decorators or `skipTest` calls occur in the suite. Discovery does not report runtime skips. A bounded 35-second run stopped in the first real stdio case before a result, so it does not establish runtime skips or a local full-suite pass. A second bounded attempt using the separate repository environment also stopped in stdio. Neither timeout is a test pass or evidence that the application is defective; the sandbox transport boundary needs independent verification. The local run never reached remaining cases. No subtests are separately collected IDs: each is contained in its parent test. Subtest parameter sets are the literal loops in the named files, including tool schema names and invalid request tuples, filesystem path changes, plan graph pairs and relations, and secret-rule example strings. Ordinary loops also cover image codecs, pages, crop modes and output formats; preserve those cases when comparing coverage.

The following independent non-stdio subset was run three times on unchanged input. The first time includes process startup; no installation or cold dependency setup was performed. `unittest discover -s tests -p test_plan_preflight.py` ran 12 tests: wall 0.42, 0.42, 0.43 seconds, all OK. `unittest discover -s tests -p test_secret_guard.py` ran 21 tests: wall 5.42, 5.91, 5.60 seconds, all OK. Timings include test-generated temporary files and subprocesses. Full suite and stock Docker repetitions are recorded separately below when available.

Exact discovery IDs:

```text
test_core_workflows.CoreWorkflowsTest.test_codecs_alpha_and_color
test_core_workflows.CoreWorkflowsTest.test_headline_percentage_and_directory_recipe
test_core_workflows.CoreWorkflowsTest.test_orientation_geometry_and_thumbnail
test_core_workflows.CoreWorkflowsTest.test_select_single_page
test_expanded_workflows.ExpandedWorkflowsTest.test_composition_and_trim
test_expanded_workflows.ExpandedWorkflowsTest.test_directory_results_and_repeat_calls
test_expanded_workflows.ExpandedWorkflowsTest.test_filters_histogram_and_mask
test_expanded_workflows.ExpandedWorkflowsTest.test_limits_preflight_and_atomic_directory_conflict
test_expanded_workflows.ExpandedWorkflowsTest.test_pages_and_tiled_tiff
test_plan_preflight.GraphTests.test_ancestor_of_only_one_member_cannot_witness_a_conflict
test_plan_preflight.GraphTests.test_block_inline_and_quoted_values_parse_the_same
test_plan_preflight.GraphTests.test_dependency_cycle_gets_a_diagnostic
test_plan_preflight.GraphTests.test_done_or_unknown_dependencies_do_not_connect_live_steps
test_plan_preflight.GraphTests.test_segment_overlap
test_plan_preflight.GraphTests.test_transitively_ordered_pairs_are_ignored
test_plan_preflight.PreflightCliTests.test_all_checks_only_active_folders_with_steps
test_plan_preflight.PreflightCliTests.test_bad_input_exits_two
test_plan_preflight.PreflightCliTests.test_clean_and_done_fixtures_pass
test_plan_preflight.PreflightCliTests.test_lane_fails_with_gate_of_independent_step
test_plan_preflight.PreflightCliTests.test_note_is_counted_but_visible_only_on_request
test_plan_preflight.PreflightCliTests.test_overlap_fails_with_gate_of_one_member
test_secret_guard.TestExceptions.test_allow_entry_needs_reason
test_secret_guard.TestExceptions.test_fingerprint_allow
test_secret_guard.TestExceptions.test_inline_allow_needs_reason
test_secret_guard.TestFiles.test_binary_file
test_secret_guard.TestFiles.test_forbidden_names
test_secret_guard.TestFiles.test_large_file
test_secret_guard.TestFiles.test_npmrc_with_token
test_secret_guard.TestFiles.test_unreadable_file
test_secret_guard.TestModes.test_bad_range_and_not_a_repo
test_secret_guard.TestModes.test_history
test_secret_guard.TestModes.test_new_ref
test_secret_guard.TestModes.test_range_added_and_removed
test_secret_guard.TestModes.test_range_forbidden_file_and_spaces
test_secret_guard.TestModes.test_staged
test_secret_guard.TestModes.test_tracked
test_secret_guard.TestRedaction.test_secret_never_printed
test_secret_guard.TestRules.test_each_rule
test_secret_guard.TestRules.test_generic_formats
test_secret_guard.TestRules.test_generic_needs_length_and_entropy
test_secret_guard.TestRules.test_placeholders
test_secret_guard.TestRules.test_private_key_kinds
test_stdio.StdioTest.test_resize_image
test_tool_contract.ContractTest.test_invalid_schema_never_enters_job
test_tool_contract.ContractTest.test_stdio_discovery_and_rejection
test_tool_contract.FilesystemContractTest.test_batch_count_and_collision_preflight
test_tool_contract.FilesystemContractTest.test_batch_orders_one_directory_and_keeps_per_file_errors
test_tool_contract.FilesystemContractTest.test_existing_output_created_after_preflight_is_preserved
test_tool_contract.FilesystemContractTest.test_paths_conflicts_and_formats_rejected_before_native_dispatch
test_tool_contract.FilesystemContractTest.test_recipe_directory_paths_and_file_limit_before_native_dispatch
test_tool_contract.FilesystemContractTest.test_worker_limits_timeout_and_output_cleanup
```

## Repetition and assertion ownership

`CoreWorkflowsTest.shape` asks independent native `vipsheader -f` processes for width, height and bands. Loop expansion gives 25 shape calls: 8 recipe/resize, 7 orientation/geometry, 4 codecs, 6 pages. Thus 75 process starts and 75 field reads. The page test discards the band result after reading it. `StdioTest.test_resize_image` adds two independent `-f` calls. Single-field orientation, ICC and page-count probes and `vips getpoint` pixel probes have different assertion roles. Do not replace independent output observations with the server response.

A synthetic 40 x 30 one-band PNG was checked 25 times per trial with each method. Three trials of 75 `-f` starts took 2.030, 2.020, 2.020 seconds; 25 `-a` starts with explicit extraction of all three values took 0.657, 0.677, 0.637 seconds. Each returned 40, 30, 1. This is a local warm microbenchmark, not an end-to-end speedup claim. A possible step 02 change is one native header observation per output, without a persistent cache, preserving independently checked fields and failures. Keep distinct geometry, pixel, alpha, codec, orientation, metadata, ordering, conflict and stdio checks. Test `-a` parsing on the actual formats, including missing/duplicate fields, before adopting it.

The core photo fixture constructs the same 320 x 160 RGB gradient and saves a PNG in each of three isolated test directories; the oriented JPEG, alpha, ICC and other derivatives differ. Expanded tests create constants per isolated test; their repeated output observations open each produced image independently. Moving immutable source generation to a suite-scoped fixture is a candidate only if outputs stay isolated and inputs cannot mutate. Construction cost has not yet been measured separately.

Production is a separate safety boundary. `boundary.run_file` snapshots and sniffs each input into a fresh temporary directory, and `invoke_worker` starts a fresh Python worker for each file, including each batch member and dry run. `worker.select_page` loads the source once for page zero and twice for a nonzero page, reads page count and orientation and checks dimensions. `get_info` reads source image fields; a transform validates layout, applies orientation and validates output; an actual save reloads the encoded output and inspects its header, while dry run inspects the in-memory output. Thumbnail may invoke an additional native thumbnail load. Preparation and execution of a batch repeat snapshot, validation and process startup by design; they are different effects. Output reload is independent encoded-output truth, not an equivalent input read. Do not share mutable source facts across requests or remove resource, format, page, dimension and orientation checks to improve timing. Counts here describe the traced code paths; full runtime worker call counts remain unmeasured because stdio did not complete locally.

Candidate duplicates must be mapped by invariant, input, observable effect, layer and environment before removal. Examples: response width versus native output width checks the same numeric geometry at different layers; output width for each codec, crop mode, page and batch member checks different input or effect. Preview checks no output exists; execution checks generated files. These are not interchangeable. Filesystem contract mock assertions protect rejection before native dispatch, while worker limit and race tests protect resource and publication behavior.

A direct in-process diagnostic wrapped `worker.load`, `worker.metadata` and `worker.check_dimensions` for a synthetic 40 x 30 one-band PNG, 50% PNG recipe. One dry-run execution called source load once, page-count metadata once, orientation metadata once, ICC metadata once and dimension validation three times; it returned 20 x 15 x 1 and created no output. One actual execution made the same calls plus one encoded-output load and produced the output. These are calls per single worker invocation, not end-to-end batch or subprocess counts; Python attribute access for width, height and pixel format was not instrumented. The snapshot and format sniff are outside this probe. Independent CLI output verification was measured in the preceding microbenchmark. The stock `photo()` fixture, including gradient creation and `vips pngsave`, took 0.031, 0.029, 0.031 seconds in three isolated local trials. This is small against the native header subprocess cost and does not justify changing fixture isolation without further evidence.

A direct contract subset attempt completed `ContractTest.test_invalid_schema_never_enters_job`, then stalled at the first asynchronous filesystem case and was interrupted. It is not a complete subset result. The controls dependency pin is `deterministic-controls` commit `3a2e9f3d95136958c54f73c831e84b971fc9a054`.

## Complete native, Docker and hosted checks

After the bounded sandbox runs, the same full discovery ran outside the process sandbox with the typed environment and disposable fixture root. It passed all 51 tests in 40.026 seconds with zero skips. The command took 40.58 seconds wall time. This confirms the real stdio suite on native libvips 8.15.1 while keeping the sandbox timeouts distinct. The original project environment also lacked the pyvips distribution.

The first stock `bash scripts/test_docker.sh` run took 88.87 seconds with some cached build layers and passed 51 tests in 74.447 seconds. Three further warm runs took 76.71, 72.52 and 71.38 seconds, with 51 passing tests in 72.735, 68.450 and 67.488 seconds. Each passed the context shim and the actual MCP stdio tests in the standard offline, read-only container. The host and Docker time samples use different installed libvips builds and are separate observations.

The exact [main push run](https://github.com/dullroar/vips_mcp/actions/runs/49006206211) checked out the baseline and passed both `check` and `controls`. Ruleset `27270347` requires both jobs in strict mode. The workflow runs on pull requests and main pushes, with actions/checkout pinned at `11d5960a326750d5838078e36cf38b85af677262`. Both jobs started about three seconds after run creation. `check` took 179 seconds, including about one second to check out, six seconds for context, and 169 seconds for the Docker build and test. Its suite ran 51 tests in 113.533 seconds. `controls` took 13 seconds, with about two seconds of checkout and seven seconds for the controls step and its setup. Both skipped the PR-only range guard as expected on the push event. The workflow has no artifact or deployment steps.

A separate fixture probe of the registered libvips tool returned `unsupported_capability` for synthetic PPM and reported the expected 2 by 1 RGB PNG metadata for the fixture converted by the native helper. It verifies the installed typed tool, independent of test worktree stdout and the standard Docker gate.
