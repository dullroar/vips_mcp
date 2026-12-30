# Bound failed HEIC checks within a review

## Ralph loop prompt

> Work on `heic-probe-failure`. Read AGENTS.md, goal.md, plan.md, spec.md and the assigned step. Use its branch and worktree. Change only the listed files. Keep the gate and protected checks intact. Run the gate. Record the command, date and result in evidence before marking done and committing. If incomplete, record the status and resume notes. Identify the decision for any blocker. Keep private data out of Git.

## Goal

Limit each `review_images` request to one synthetic HEIC decoder check.
A failed attempt counts toward this limit.

## Done when

A forced worker failure on two eligible HEIC rows causes one probe and two explicit row errors. JPEG processing still works. A later request can probe again.

## Out of scope

No changes to public schemas, access checks, decoder priority, limits or caching across requests.
