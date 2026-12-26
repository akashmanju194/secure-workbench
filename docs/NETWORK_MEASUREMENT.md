# Observe the running workbench

The sandbox enforces rules. The separate observer asks macOS which TCP and UDP
sockets the running processes have and how their byte counters change. Use it
alongside the Sandbox tab and `./scripts/prove_offline` when demonstrating a job.

## Rehearse on a Mac

1. Start `./run.sh`. Wait for the app to open. Leave it running.
2. In a second terminal in **the same checkout**, run the following command.
   The observer needs the project's existing `psutil` dependency and the built-in
   `/usr/bin/nettop`. It does not require administrator access.

   ```sh
   python3 scripts/measure_network.py --seconds 180 --output workspace/observation-1.json
   ```

3. Wait for **Watching Workbench**. Ask a local model a question with an invented
   example. While recording, use the Sandbox tab's **Try it** button to get
   separate evidence of a denied attempt. The observer itself sends no traffic.
4. Wait for the JSON summary or press Ctrl-C once to finish early. Keep the
   app running until the observer finishes. Use a new filename on each run.
   Omitting `--output` prints the report without saving a file.

| Result | Exit | Meaning |
| --- | --- | --- |
| `ONLY_LOOPBACK_OBSERVED` | 0 | Observed byte activity and only loopback sockets in the samples. |
| `NON_LOOPBACK_OBSERVED` | 1 | A sampled address was outside loopback, or a listener was bound beyond loopback. A bind alone does not show a transfer. Check the reported role, time and any coverage issues. |
| `INCONCLUSIVE` | 2 | Evidence was insufficient. Check the issues list, restart a stopped stack, or repeat with a longer job. |

## How to read the report

- The launcher record in `.sandbox/state.json` identifies the app, Ollama and
  runner. The observer checks process ownership, identity and sandbox status,
  and rediscovers descendants each sample. The record is a local trust
  dependency. macOS cannot tell the observer which sandbox rules are in force.
- Each iteration runs numeric, PID-filtered `nettop` and waits about a quarter
  second before the next sample. `process_samples` counts process appearances
  by role. Multiple helpers may appear in one sample. The runner may have no
  sockets at all. Missing app or model listeners, a gap over two seconds, a
  replaced process or unknown socket details prevent a clean result.
- `socket_samples` groups observations by numeric endpoint class. The loopback
  class includes 127.0.0.0/8 and ::1. IPv4-mapped addresses use their IPv4
  value. The Mac's own Wi-Fi address and wildcard listeners are outside that
  class. A UDP socket bound to a loopback address with no peer, as nettop shows
  `udp4 127.0.0.1:N<->*:*`, can reach only this computer and counts as loopback.
- nettop prints no byte counts for a TCP socket that is closing, for example
  `tcp4 127.0.0.1:60898<->127.0.0.1:60899,lo0,Closed,,,`. Empty counts are not
  zero. The observer keeps the socket's last known counts, classifies it by its
  addresses, and reports a counter reset only when both counts are shown and one
  is lower than before. `closed_without_counts` says how often this happened.
- The first snapshot supplies a baseline. Later byte counts add positive
  changes per socket and the first reported counters of newly seen sockets.
  `traffic_by_role` shows the same changes grouped by process role and the
  times of the first and last observed changes. Both endpoints may count the
  same data. Do not interpret their sum as unique bytes or a particular job's
  volume. Concurrent work on the observed stack is included.
- The saved summary omits names, process IDs, ports, addresses, file paths,
  prompts and payloads. It includes a UTC start time and elapsed seconds so
  a reviewer can match it to a rehearsal log.

## The recorded observation

`evals/results/network-observation-20261226T092729Z.json`, 26 December 2026, a separate automated copy started with
`./run.sh` on ports 8091 and 11435 with an empty test workspace. During the 150 seconds an invented PDF
(`evals/documents/pump_care_manual.pdf`) was imported and one question was asked ("What is the inspection interval
for pump P-104?"), with Qwen3-Embedding-0.6B to search and Gemma 4 12B to answer. The answer was right.

The verdict was `ONLY_LOOPBACK_OBSERVED`, with no issues: 484 samples, no gap over 0.53 seconds, 2,770 socket
observations all on loopback, none outside it and none unknown, and counter changes for the app, the model server
and its helper. One closing socket had no counts. Before the closing-socket fix, every real job came out
`INCONCLUSIVE`, because such rows were read as a counter reset to zero and as unknown.

This is one observation of one short job. It is evidence, not proof: see the limits below.

## Rehearsal and follow-up on 26 December 2026

The [full observation](../evals/results/network-rehearsals-4bf2c31.json) covered all three
rehearsals of application commit `4bf2c31` and the sandbox checks. Across 4,472 snapshots in
1,448.46 seconds, 35,196 socket observations were on loopback, none were identified as external
and one could not be classified. The longest gap was 1.68 seconds. The verdict is
`INCONCLUSIVE`. The saved summary cannot identify the unknown socket's destination.

A separate [160-second observation](../evals/results/network-document-rerun-4bf2c31.json)
during the document evaluation recorded 513 snapshots, 2,900 loopback observations, no other
endpoints and no unclassified rows. The longest gap was 0.713 seconds. The model server and
its helper both showed counter changes. Its verdict is `ONLY_LOOPBACK_OBSERVED`. This sample
covers the running stack. The separate evaluation script uses a temporary in-process app outside
the observed process tree. This shorter measurement cannot resolve the unknown observation above.

## Limits

This is sampled socket accounting. There is **no packet capture**. Connections
and workers can start and finish between snapshots, and counter updates can lag.
A denied operation may never produce a socket. The observer does not measure
the browser, unrelated programs, relays through other local services or traffic
outside this process tree. A clean observation alone cannot establish that data
never left the machine. Keep the separate sandbox checks and their limitations
with the report.
