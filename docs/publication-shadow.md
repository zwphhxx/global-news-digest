# Publication shadow and recovery

The existing collectors and publishers stay enabled. The new command can validate and read back queued packages on a separate Git state branch, stage them on the exact tracked repository commit, and build candidate site files. It does not send workflow notifications, alter main, generate new media or deploy.

## State and package workflow

Use a separate checkout rooted at branch `gnd-publication-state` with a dedicated, single state writer. Put only vetted frozen article data, intended public media and redacted operational records in it. Exclude it from ordinary build and deployment workflows. The staging CLI rejects a state directory with an application checkout. It uses an ordinary fast-forward push and checks the committed reference when `--persist-git` is set.

~~~sh
python3 backend/publication.py --state /path/to/state --persist-git record run.json
python3 backend/publication.py --state /path/to/state --persist-git freeze news-run-1 news edition.json
python3 backend/publication.py --state /path/to/state scan /path/to/repository /path/to/shadow
python3 backend/publication.py --state /path/to/state progress
python3 backend/publication.py --state /path/to/state image-backlog
~~~

A run lists immutable `expectedScopes`. Each omitted check is recorded as uncovered and prevents `no_new`. The accepted count must match the frozen articles or supplement. `complete` requires the actual checked window and a redacted evidence reference. Example structure follows.

~~~json
{
  "runId": "news-run-1",
  "scheduledWindow": {"start":"2026-12-11T04:00:00Z","end":"2026-12-11T05:00:00Z"},
  "expectedScopes": ["official-filings", "local-asia"],
  "sourceChecks": {
    "official-filings": {
      "status": "complete",
      "window": {"start":"2026-12-11T04:00:00Z","end":"2026-12-11T05:00:00Z"},
      "evidenceRef":"official-filings-check-1"
    },
    "local-asia": {"status":"uncovered"}
  },
  "candidates": 2,
  "selected": 1,
  "finished": true
}
~~~

Persist the package before sending any notification. Lost notifications can be recovered from the `queue/` entries and their verified content hashes. Store an accepted issue and its media together using `--media` for assets with verified hashes. Use `--pending-image <story-id>` when the approved text has no suitable cover. Independent photo supplements can subsequently be staged with the frozen news edition and story locator.

Source progress uses completed source intervals, without using publication completion as evidence of coverage. A gap stays visible even if subsequent windows or independently sourced old developments were published. Empty candidate counts become `no_new` only if every registered source's recorded range covers the full plan. Publication can proceed for verified selections while the intake receipt retains uncovered slots and pending images.

## Application cutover acceptance

The shared runtime stages news editions, voice reports, company reports and news photo supplements. The state writer keeps packets until recovery, independent of Actions concurrency. Use the opt-in `GitPublication` transport with approved deployment and public readback callbacks. The transport has been exercised against a local bare repository. The runtime rechecks the latest base, transparently retries bounded compare-and-swap conflicts, confirms public content, and uses a main-branch release manifest to recover when a push succeeded before the state receipt.

Before swapping writers, confirm the repository state ref, actual Worker handoff, application Git write privilege, producer source evidence IDs, exact production Pages readback for each content kind, and that the reader build excludes the state ref. Run concurrent-change, missing notification, missing media and receipt-loss scenarios on frozen samples first.

The existing GitHub Actions and Mac backup can currently write directly. Repository scripts also submit Voices and Companies directly. Shadow stages all three but has no production transport wiring. It stages news photo supplements separately. The existing voice/company writers still own their cover retries until a corresponding dedicated transport is connected. A proposed cutover must route new writes from each enabled producer through the one approved writer, leave collection running during the handoff, and disable old write routes before the new writer is armed. Roll back by disarming the new writer and re-enabling the previous entry point only after checking the main release manifests and queue. No production activation is included in the shadow.
