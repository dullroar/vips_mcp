# Verification

Compared baseline `24affa79589ba41240033ae4cfda73f519699cb7` and guidance candidate `1780a3b4a9735c275b4a93149688f80c9e4fb1e5` in separate clean detached clones on Linux WSL2. The paired native gate ran the tracked secret guard, context shim, active plan preflight and full unittest discovery under the same Python 3.12.3 typed environment, libvips 8.15.1, pyvips 3.2.0 and MCP 1.30.0. All runs used the native process environment that supports the real MCP stdio fixture. Pair 2 reversed the order.

| Pair | Baseline | Candidate |
| --- | ---: | ---: |
| 1 | 39.62 s | 38.05 s |
| 2 | 36.63 s | 35.66 s |
| 3 | 34.90 s | 41.24 s |
| Median | 36.63 s | 38.05 s |

Baseline range was 34.90 to 39.62 seconds and candidate range was 35.66 to 41.24 seconds. The candidate was faster in 2 of three pairs. The local ranges overlap.

Each native run exercised all 51 test IDs with zero skips. The result logger matched every ID and 149 successful subtest identities, with only the detached checkout and disposable input roots normalized. Tests for codecs, ICC and orientation, pages, pixel values, batching, cleanup, deadlines and real stdio retained their fixture and expected-value assertions. The focused real stdio comparison reduced native header starts from 85 to 34. A scratch fixture mutation replaced the actual output with a 19 by 15 PNG after the expected MCP response, and the grouped native assertion failed on width. [Assertion ownership](assertions.md) records the old and retained contributors.

The stock `bash scripts/test_docker.sh` is verified separately with its indexed-tree snapshot, offline read-only container and full stdio suite. The baseline record describes its separate Docker and hosted timings. Three timing pairs were collected in the native environment. The stock Docker command verifies the container boundary without extrapolating those timing samples.

The workflow bytes and control pin match the baseline. Both named `check` and `controls` jobs are required by the strict branch rules. The PR checks use the exact candidate checkout and still cover host context, plan preflight, tracked and PR-range guards, and the stock Docker tests. The workflow has no deployment or artifact stages.
