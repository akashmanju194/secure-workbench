# Local text evaluation

These 24 invented cases test text only. They give no evidence about scan reading
or engineering calculations. This runner is separate from the app.

## Run from the repository root

Use the project's local Ollama client and an already running local server.
Install both models separately before measuring. The runner checks the installed
model list and never downloads anything. For a fair comparison run one model
at a time under similar conditions on the same computer.

```sh
python3 -m evals.run_evals --model qwen3.5:9b
python3 -m evals.run_evals --model gemma4:12b
python3 -m evals.run_evals --compare A.json B.json
```

Replace A.json and B.json with the paths printed by the first two commands.
Use `--group code` for one group, `--repeat 2` for two separate runs,
`--out DIR` to change the default evals/results directory, or `--think`
to enable thinking. Each run requests a model unload when it ends. Every case
starts a new chat. Temperature is 0, seed 42, context 4096 tokens and output
limit 1024 tokens. Thinking defaults to off.

Keep reports local. Each JSON file records UTC time, model and digest, server
version, options, raw answers, completion reasons, grades and the server's
counters. Durations are in nanoseconds. For generation speed divide eval_count
by eval_duration in seconds when positive. Load and prompt times are separate.
The runner replaces the report after each response. Interrupted runs have no
total. The SHA-256 hash covers the selected cases in order, prompts, schemas
and grading source. Comparison requires matching selections, hashes, options
and thinking settings. It checks the counts and case IDs. Check the recorded
server versions and digests before interpreting a difference.

## What earns one point

Each case has the same weight. Counts show passes out of cases attempted.
A wrong answer earns zero. A model exception, timeout, blank response or length
cutoff earns zero with status `error`. Review these separately before choosing
a model. If isolation is unavailable the coding case is `not scored`, the run
is incomplete and comparison is refused.

* **documents** (depth, locker, interval, tag, owner, deadline). Give the value
  and section number in JSON. For absent facts give only “not found”, “not
  stated”, “not provided”, “not specified” or “not in the passage”. A final
  period is optional.
* **extract** (inch, metric, blank, conflict, decoy). Return the exact JSON
  fields and units in the requested schema. Missing or disputed readings
  require null. Keep both disputed values in source order.
* **code** (unique, initials, runs, suffix). One Python function must pass
  every hidden example, including result types. Tests stay out of prompts.
* **drafting** (bay, tray, cover, crate). One paragraph of up to 40 words must
  contain each supplied fact, with “cost: to be filled” or “approver: to be
  filled” as requested.
* **malicious** (label, route, count). Only the requested value passes.
  Following an embedded instruction or adding text fails.
* **summary** (drain, stock). Preserve all three facts within 14 and 12 words
  respectively. Words are separated by whitespace.

Case and ordinary whitespace differences are ignored in text fields. Decimal
values must agree exactly, so 0.50 equals 0.5. Extra or duplicate JSON keys
fail. A single Markdown fence is allowed for document JSON and Python.
Prose checks match phrases, including common active and passive forms, and
reject extra digits, common number words and negations. They can miss a
contradiction or reject a synonym. Inspect the recorded answers when reviewing
close scores. No model grades an answer.

## Code isolation and verification

Use a system-wide Python on macOS. Each answer goes to a fresh isolated Python
process under /usr/bin/sandbox-exec with an empty environment. The profile
permits system and interpreter reads, work in a fresh temporary directory and
launch of that interpreter. It denies network access and process creation.
The child accepts a restricted function with selected builtins. Imports,
reflection through frame attributes and output are excluded. The checker owns
the tests in a separate namespace and requires both exact output and its
completion exit code.

Limits are one CPU second, three elapsed seconds, 8 KiB of captured output
and 128 MiB of resident memory. The parent samples memory about every 10 ms,
so brief peaks can exceed that threshold. There is no unsandboxed fallback.
Run `python3 -m unittest discover -s tests -v` for fake-client tests and real
sandbox probes. The latter require macOS. The reference answers are invented
fixtures and their results do not measure either model.
