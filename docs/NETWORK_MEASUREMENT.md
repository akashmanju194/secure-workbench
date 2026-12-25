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
  class. A UDP socket with no peer on a loopback bind is ambiguous.
- The first snapshot supplies a baseline. Later byte counts add positive
  changes per socket and the first reported counters of newly seen sockets.
  `traffic_by_role` shows the same changes grouped by process role and the
  times of the first and last observed changes. Both endpoints may count the
  same data. Do not interpret their sum as unique bytes or a particular job's
  volume. Concurrent work on the observed stack is included.
- The saved summary omits names, process IDs, ports, addresses, file paths,
  prompts and payloads. It includes a UTC start time and elapsed seconds so
  a reviewer can match it to a rehearsal log.

## Limits

This is sampled socket accounting. There is **no packet capture**. Connections
and workers can start and finish between snapshots, and counter updates can lag.
A denied operation may never produce a socket. The observer does not measure
the browser, unrelated programs, relays through other local services or traffic
outside this process tree. A clean observation alone cannot establish that data
never left the machine. Keep the separate sandbox checks and their limitations
with the report.
