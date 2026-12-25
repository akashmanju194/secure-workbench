"""Small numerical Python programs written locally, run only by the sandboxed runner.

The model writes one return expression. The workbench supplies the function interface
and the driver. Expected answers are calculated outside the runner and never sent to
it. The model only sees the brief and, after failures, feedback on practice cases.
"""

import ast
import hashlib
import json
import math
import os
import re
import threading

from fastapi import HTTPException, Response
from pydantic import BaseModel, Field, StrictFloat

from server import confinement
from server.chat import Busy
from server.jobs import NotFound
from server.ollama import OllamaError
from server.router import choose, list_models, NoModel
from server.tools import sandbox
from server.tools.checks import METHOD_LABEL


TASKS = {
    "trend": ("Thickness trend", "Mean signed change per interval. A falling thickness gives a negative result.",
              "mm/interval", lambda v: math.fsum(b-a for a, b in zip(v, v[1:])) / (len(v)-1)),
    "loss": ("Total thickness loss", "First minus last reading, retaining the sign.", "mm", lambda v: v[0]-v[-1]),
    "mean": ("Average thickness", "Arithmetic mean of all readings.", "mm", lambda v: math.fsum(v)/len(v)),
    "range": ("Thickness range", "Largest reading minus smallest reading.", "mm", lambda v: max(v)-min(v)),
    "latest": ("Latest loss", "Penultimate reading minus last reading, retaining the sign.", "mm", lambda v: v[-2]-v[-1]),
    "minimum": ("Minimum thickness", "Smallest reading in the series.", "mm", min),
    "maximum": ("Maximum thickness", "Largest reading in the series.", "mm", max),
    "percent": ("Percentage lost", "Signed loss as a percentage of the first reading. A decrease is positive.",
                "%", lambda v: 100 * (1-v[-1]/v[0])),
    "offset": ("Latest deviation", "Last reading minus the arithmetic mean of all readings.", "mm",
               lambda v: v[-1]-math.fsum(v)/len(v)),
    "midrange": ("Midrange", "Midpoint of the smallest and largest readings.", "mm", lambda v: (min(v)+max(v))/2),
}
# Invented examples, in mm at equally spaced inspections. Only practice failures can drive repairs.
PRACTICE = [[12., 11.5, 11.2], [3., 3.5], [7., 7., 7., 7.]]
HELD_OUT = [[8.21, 9.43, 7.12, 8.19, 8.32], [0.65, 0.42], [6.11, 4.22, 6.01, 6.11]]
PROMPT = """Write a Python expression for the return value of def calculate(values).
values is a list of 2 to 100 positive thickness readings in mm, oldest first, equally spaced.
Use values[0], values[1], values[-1], values[-2], sum(values), len(values), min(values), max(values),
numeric constants and + - * / with parentheses as needed. Use no other syntax. Do not round.
Return only the expression on one line. No prose, code fences, function definition or return keyword."""
MAX_ATTEMPTS = 3
JOB_KIND = "code"


class Series(BaseModel):
    task: str = Field(max_length=40)
    values: list[StrictFloat] = Field(min_length=2, max_length=100)


class Approval(BaseModel):
    version: int


class InvalidCode(ValueError):
    pass


def numeric(node):
    """Allow only scalar arithmetic. No general Python, list operations or arbitrary calls."""
    if isinstance(node, ast.Constant):
        return type(node.value) in (int, float) and abs(node.value) <= 10000
    if isinstance(node, ast.UnaryOp):
        return isinstance(node.op, (ast.UAdd, ast.USub)) and numeric(node.operand)
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)) and numeric(node.left) and numeric(node.right)
    if isinstance(node, ast.Subscript):
        return (isinstance(node.value, ast.Name) and node.value.id == "values"
                and ast.unparse(node.slice) in ("0", "1", "-1", "-2"))
    if isinstance(node, ast.Call):
        return (isinstance(node.func, ast.Name) and node.func.id in ("min", "max", "sum", "len")
                and not node.keywords and len(node.args) == 1
                and isinstance(node.args[0], ast.Name) and node.args[0].id == "values")
    return False


def function(reply):
    """Rebuild the function from a checked syntax tree. Raw model text is never run."""
    reply = reply.strip()
    if fenced := re.fullmatch(r"```(?:python|py)?\s*(.*?)\s*```", reply, re.S | re.I):
        reply = fenced[1].strip()
    reply = reply.removeprefix("return ").strip()
    if not reply.isascii() or len(reply) > 256 or "\n" in reply:
        raise InvalidCode("Expected one short Python expression.")
    try:
        tree = ast.parse(reply, mode="eval")
    except (SyntaxError, ValueError, RecursionError):
        raise InvalidCode("The expression has a syntax error.") from None
    if len(list(ast.walk(tree))) > 80 or not numeric(tree.body):
        raise InvalidCode("Only the listed indexing, functions and arithmetic are allowed.")
    return "def calculate(values):\n    return " + ast.unparse(tree.body) + "\n"


def source(task, function_text, automated):
    """A runnable .py file with the tested function. It holds no personal readings."""
    label = "Approved automatically for a test. No person approved this file." if automated else "Approved for download."
    return (f"# {TASKS[task][0]} ({TASKS[task][2]}). {TASKS[task][1]}\n"
            f"# {METHOD_LABEL}\n# {label}\n"
            "# Usage: python3 " + task + ".py 12.0 11.7 11.4   (invented example in mm, equal intervals)\n"
            "import math\nimport sys\n\n" + function_text +
            "\nif __name__ == '__main__':\n"
            "    values = [float(x) for x in sys.argv[1:]]\n"
            "    if not 2 <= len(values) <= 100 or not all(0.000001 <= x <= 1000000 for x in values):\n"
            "        sys.exit('Give 2 to 100 readings in mm from 0.000001 to 1000000.')\n"
            "    result = calculate(values)\n"
            "    if not math.isfinite(result):\n"
            "        sys.exit('The calculation did not return a finite result.')\n"
            f"    print(result, {TASKS[task][2]!r})\n")


def runner_pid(status):
    pid = confinement.launcher_state(status.state_dir).get("runner")
    if (status.unsandboxed is not None or not pid or not confinement.is_sandboxed()
            or not sandbox.runner_state(status.workspace / "runs", pid)["on"]):
        raise sandbox.SandboxNotAvailable("The protected code runner is unavailable. Start the app with ./run.sh.")
    return pid


def check_program(task, code, inputs, status):
    """Execute in a separate process. Only the list of inputs goes to the child."""
    driver = "\nimport json, sys\nprint(json.dumps([calculate(v) for v in json.load(sys.stdin)], allow_nan=False))\n"
    result = sandbox.execute(code + driver, stdin=json.dumps(inputs), seconds=3,
                             expected=runner_pid(status), runs=status.workspace / "runs")
    if result["status"] != "finished" or result["returncode"] != 0:
        raise InvalidCode("The program stopped before returning finite numbers. Check the arithmetic and divisors.")
    try:
        actual = json.loads(result["output"])
    except ValueError:
        actual = None
    if (not isinstance(actual, list) or len(actual) != len(inputs)
            or not all(type(x) in (int, float) and math.isfinite(x) for x in actual)):
        raise InvalidCode("The runner did not return one finite number for every series.")
    checks = []
    for values, got in zip(inputs, actual):
        expected = TASKS[task][3](values)
        checks.append({"values": values, "expected": expected, "actual": got,
                       "passed": math.isclose(got, expected, rel_tol=1e-9, abs_tol=1e-10)})
    return checks


class CodeTasks:
    def __init__(self, client, record, turn, status, automated):
        self.client, self.record, self.turn = client, record, turn
        self.status, self.automated = status, automated
        self.lock = threading.RLock()
        self.active = None
        self.stream = None
        self.cancel = threading.Event()

    def get(self, job_id):
        with self.lock:
            job = self.record.job(job_id)
            if job["kind"] != JOB_KIND:
                raise NotFound("No such code task.")
            step = job["steps"][-1]
            state = step["state"]
            if state == "done":
                state = "approved" if step["name"] == "approve" else "review"
            return {**job, "state": state, "version": step["id"], **job["steps"][0]["details"]["request"]}

    def start(self, body):
        if body.task not in TASKS:
            raise HTTPException(422, "Choose a task from the list.")
        if not all(1e-6 <= x <= 1e6 for x in body.values):
            raise HTTPException(422, "Each thickness must be between 0.000001 and 1000000 mm.")
        if not self.turn.acquire(blocking=False):
            raise Busy("Another task is running. Wait for it to finish or stop it first.")
        try:
            runner_pid(self.status)
            picked = choose("code", list_models(), self.client.installed())
            model = picked["model"]
            info = {"id": model["id"], "name": model["name"], "reason": picked["reason"],
                    "digest": picked["digest"], "runtime_version": self.client.version()}
            title, brief, unit, _ = TASKS[body.task]
            request = {"task": body.task, "values": body.values, "brief": brief, "unit": unit, "automated": self.automated}
            with self.lock:
                job_id = self.record.add_job(JOB_KIND, title)
                step = self.record.start_step(job_id, "generate and test", input=brief, model=info,
                                              details={"request": request})
                self.active = job_id
                self.cancel.clear()
                threading.Thread(target=self.work, args=(step, request, info), daemon=True).start()
            return job_id
        except Exception:
            self.turn.release()
            raise

    def stop(self, job_id):
        with self.lock:
            if self.active != job_id:
                return False
            self.cancel.set()
            if self.stream:
                self.stream.stop()
            return True

    def work(self, step, request, model):
        attempts, state, error = [], "failed", None
        try:
            self.client.unload_others(model["id"])
            messages = [{"role": "system", "content": PROMPT}, {"role": "user", "content": request["brief"]}]
            for _ in range(MAX_ATTEMPTS):
                with self.lock:
                    if self.cancel.is_set():
                        break
                    self.stream = self.client.chat(model["id"], messages, options={"temperature": 0, "num_predict": 128, "num_ctx": 2048})
                reply = "".join(part.get("text", "") for part in self.stream)
                if self.cancel.is_set():
                    break
                attempt = {"reply": reply}
                attempts.append(attempt)
                try:
                    if self.stream.done_reason != "stop":
                        raise InvalidCode("The model reached the length limit.")
                    code = function(reply)
                    attempt["code"] = code
                    practice = check_program(request["task"], code, PRACTICE, self.status)
                    attempt["practice"] = practice
                    failed = next((c for c in practice if not c["passed"]), None)
                    if failed:
                        raise InvalidCode(f"For {failed['values']} expected {failed['expected']} but got {failed['actual']}.")
                except InvalidCode as problem:
                    attempt["error"] = str(problem)
                    messages.extend([{"role": "assistant", "content": reply},
                                     {"role": "user", "content": str(problem) + " Correct the expression and return only that expression."}])
                    continue
                # No feedback or retries on the held-out tests or the person's readings.
                tests = check_program(request["task"], code, [*HELD_OUT, request["values"]], self.status)
                attempt["held_out"], attempt["requested"] = tests[:-1], tests[-1]
                if all(c["passed"] for c in tests):
                    state = "done"
                else:
                    error = "The program failed an independent check. No file can be approved."
                break
            else:
                error = "All three attempts failed. Review the errors below."
        except (OllamaError, sandbox.SandboxNotAvailable, InvalidCode) as problem:
            error = str(problem)
        except Exception:
            error = "The code task stopped unexpectedly. No program can be approved."
        finally:
            with self.lock:
                if self.cancel.is_set():
                    state, error = "stopped", "You stopped this task."
                try:
                    self.record.end_step(step, state, details={"attempts": attempts}, error=error)
                finally:
                    self.active, self.stream = None, None
                    self.turn.release()

    def approve(self, job_id, version):
        with self.lock:
            job = self.get(job_id)
            if job["version"] != version or job["state"] != "review":
                raise HTTPException(409, "Only the current, passing program can be approved.")
            automated = self.automated or job["automated"]
            final = source(job["task"], job["steps"][0]["details"]["attempts"][-1]["code"], automated)
            step = self.record.start_step(job_id, "approve")
            self.record.end_step(step, "done", result=final, details={
                "automated": automated, "sha256": hashlib.sha256(final.encode()).hexdigest()})
            return self.get(job_id)

    def delete(self, job_id):
        with self.lock:
            if self.get(job_id)["state"] == "running":
                raise Busy("Stop this task before deleting it.")
            self.record.delete_job(job_id)


def install_code_tasks(app, client, record, turn, sandboxing, automated):
    tasks = CodeTasks(client, record, turn, sandboxing, automated)
    app.state.code_tasks = tasks

    @app.get("/api/code")
    def catalog():
        return {"tasks": [{"id": key, "name": title, "brief": brief, "unit": unit}
                          for key, (title, brief, unit, _) in TASKS.items()],
                "jobs": record.list_jobs(JOB_KIND), "automated": automated, "method": METHOD_LABEL}

    @app.post("/api/code")
    def start(body: Series):
        try:
            return {"id": tasks.start(body)}
        except (NoModel, OllamaError, sandbox.SandboxNotAvailable) as problem:
            raise HTTPException(503, str(problem)) from None

    @app.get("/api/code/{job_id}")
    def view(job_id: str):
        return tasks.get(job_id)

    @app.post("/api/code/{job_id}/stop")
    def stop(job_id: str):
        return {"stopped": tasks.stop(job_id)}

    @app.post("/api/code/{job_id}/approve")
    def approve(job_id: str, body: Approval):
        return tasks.approve(job_id, body.version)

    @app.get("/api/code/{job_id}/file")
    def download(job_id: str):
        job = tasks.get(job_id)
        if job["state"] != "approved":
            raise HTTPException(409, "Approve the tested program first.")
        return Response(job["steps"][-1]["result"], media_type="text/x-python",
                        headers={"Content-Disposition": f'attachment; filename="{job["task"]}.py"'})

    @app.delete("/api/code/{job_id}")
    def delete(job_id: str):
        tasks.delete(job_id)
        return {"deleted": job_id}
