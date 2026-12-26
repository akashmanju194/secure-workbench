# Reproducing the end-to-end check

Use a fresh local checkout of the tested revision. Check that the model files and Python packages are already installed. The test app requires its own workspace and three sandboxed processes. It never uses the usual job database. The commands below use 8093 and 11437 so the normal app can remain open. Leave other model jobs idle on a 16 GB computer.

In a terminal at the project root run

```sh
export WORKBENCH_PORT=8093 WORKBENCH_OLLAMA_PORT=11437
export WORKBENCH_WORKSPACE="$(mktemp -d)"
export WORKBENCH_AUTOMATED_TEST=1
printf 'export WORKBENCH_WORKSPACE="%s"\n' "$WORKBENCH_WORKSPACE"
./run.sh
```

In a second terminal in the same checkout, paste the workspace export printed by the first terminal. This points the proof at the running test instance. Then run

```sh
export WORKBENCH_PORT=8093 WORKBENCH_OLLAMA_PORT=11437
evidence="$(mktemp -d)"
echo "$evidence"
python3 -m evals.rehearse --port "$WORKBENCH_PORT" --runs 3 --output "$evidence/runs"
node evals/browser_smoke.mjs --live
```

The browser check needs Node.js and a Chromium-based browser. By default it uses Brave on macOS. To select a different installed executable set the CHROMIUM environment variable to its absolute path. The automated label must be visible. The check uses a separate browser profile.

For network observations, start the [observer](NETWORK_MEASUREMENT.md) in a third terminal before starting the rehearsals. Save outside the checkout. Stop the observer with Ctrl-C after the third run. A model server counter change is necessary for a clean observation. The samples alone cannot show which job produced the traffic.

The rehearsal runs `./scripts/prove_offline` once after the last run, with the same port variables, moves its report into the output folder so the checkout stays clean, and fails unless the verdict is PASS. Add `--no-proof` to skip it. To run the proof by hand instead, execute the following in the first terminal's environment, or copy all three path and port variables from the launcher to a separate terminal before running the proof.

```sh
./scripts/prove_offline
```

Keep the server running until the proof finishes. The proof creates local reports in the checkout. Start with a fresh checkout before repeating a release test. Stop only the test launcher with Ctrl-C. The reports explicitly distinguish an automated approval test from a human decision. Keep the result folder private, as it contains files and the full model replies used in testing.

## What counts

Each rehearsal checks the revision at startup and at the end. A missing model, an incorrect citation or a refused clean inspection fails the run. An intentionally incorrect spreadsheet must pause with the expected flags, and an ambiguous gauge export must ask for column assignments. A run also reads back the exported files, checks that downloads are blocked before approval and verifies that the deck came from the correct inspection. The run stops on the first failure. A completed set means all three consecutive runs passed without changing the build.

The separate unit and integration suite can be run from a clean checkout with `python3 -m unittest discover -s tests -v`. Tests using stand-in responses exercise application logic. Only the live rehearsals and the named live evaluations measure the installed language models.

## Release verification on 26 December 2026

The [three-run record](../evals/results/rehearsals-4bf2c31.json) identifies application commit `4bf2c31`.
A clean clone passed 573 tests with no skips. The three consecutive rehearsals took 498.9, 483.7 and
457.5 seconds. They used the installed local models on this Mac with invented inputs. All approvals
in these examples were automatic and are labelled as tests.

For each run a separate Decimal calculation took the six points from the original Excel file, five from
the CSV and four transcribed from the V-301 image. All 15 losses, rates and remaining-life results agreed
with the displayed Word values and the workbook's stored results at their respective precisions.
This checked the formula cells were present. It did not launch Excel or validate the method for real equipment.

The browser test downloaded a college report, study pack, slide deck and tested Python program with no
JavaScript exceptions. A separate browser walkthrough opened the P-101 citation on page 2, checked
the highlighted 14-day interval, and displayed the missing answer and document warning. A 78-second
captioned walkthrough of 13 captured screens is included with the local demo kit.

The [sandbox report](../evals/results/offline-proof-20261226T100231Z.txt) records 102 passes, no failures,
no unproved checks and one known limit. The model server can reach other local ports. In the saved
evidence, `[temporary test folder]` replaces the disposable folder name. Each rehearsal also ran 22
denied actions. The separate [network observation](../evals/results/network-rehearsals-4bf2c31.json)
was inconclusive because one socket observation could not be classified. See the
[measurement notes](NETWORK_MEASUREMENT.md) for scope.
