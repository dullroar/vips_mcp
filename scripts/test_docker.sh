#!/usr/bin/env bash
# Run me when: I want to verify the Docker build, context checks and MCP stdio tools.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
snapshot=$(mktemp -d "${TMPDIR:-/tmp}/vips-mcp-test.XXXXXXXX")
run_name="vips-mcp-test-${snapshot##*.}"
image="vips-mcp-test:${snapshot##*.}"
built=false

cleanup() {
    local status=$?
    if "$built"; then
        docker image rm "$image" >/dev/null || true
    fi
    rm -rf -- "$snapshot"
    return "$status"
}
trap cleanup EXIT

# Copy indexed files from this worktree, including unstaged edits. The context
# checks can scan the snapshot without the linked worktree's Git metadata.
git ls-files --cached --deduplicate -z \
    | tar --create --file=- --null --no-recursion --files-from=- \
    | tar --extract --file=- --directory="$snapshot"

docker build --tag "$image" "$snapshot"
built=true

# The runner report goes to its own file. The server logs stay on stderr. The
# report prints after the suite ends, so that logs cannot split its rows.
# Discovery and exit status are the same as for `python -m unittest discover -s tests -v`.
container_script=$(cat <<'EOF'
python scripts/check_context.py
report=$(mktemp)
status=0
python -c '
import sys
import unittest

with open(sys.argv[1], "w", encoding="utf-8") as stream:
    runner = unittest.TextTestRunner(stream=stream, verbosity=2)
    program = unittest.main(
        module=None,
        argv=["unittest", "discover", "-s", "tests", "-v"],
        testRunner=runner,
        exit=False,
    )
sys.exit(0 if program.result.wasSuccessful() else 1)
' "$report" || status=$?
cat "$report"
exit "$status"
EOF
)
docker run --rm --name "$run_name" --network none --read-only \
    --tmpfs /tmp:rw,nosuid,nodev,mode=1777 "$image" \
    bash -ec "$container_script"
