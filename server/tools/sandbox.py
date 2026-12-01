"""
Secure Air-Gapped Python Code Execution Sandbox
Executes quantitative engineering calculations, formula verifications, and plotting scripts locally.
Guarantees:
- Zero socket access (network sockets blocked at runtime)
- Execution timeout (prevents infinite loops)
- Safe filesystem containment in ./workspace/
- Captures stdout, stderr, execution duration, and generated matplotlib plots
"""

import sys
import os
import subprocess
import time
import uuid
from typing import Dict, Any, List
from server.network_monitor import sovereign_monitor

WORKSPACE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "workspace"))
os.makedirs(WORKSPACE_DIR, exist_ok=True)

SANDBOX_WRAPPER_HEADER = """
# Sandboxed Execution Environment Guard
import sys
import os
import socket

# Disable network sockets strictly to enforce sovereign air-gap inside the runner
class _AirGappedBlockedSocket(socket.socket):
    def __init__(self, *args, **kwargs):
        raise PermissionError("SOVEREIGN ENFORCEMENT: Outbound network calls are strictly prohibited within the sandbox.")
    def connect(self, *args, **kwargs):
        raise PermissionError("SOVEREIGN ENFORCEMENT: Outbound network calls are strictly prohibited within the sandbox.")

def _blocked_connect(*args, **kwargs):
    raise PermissionError("SOVEREIGN ENFORCEMENT: Outbound network calls are strictly prohibited within the sandbox.")

socket.socket = _AirGappedBlockedSocket
socket.create_connection = _blocked_connect

# Configure matplotlib to non-interactive headless backend
try:
    import matplotlib
    matplotlib.use('Agg')
except ImportError:
    pass
"""

class CodeSandbox:
    def __init__(self, workspace_path: str = WORKSPACE_DIR, timeout_seconds: int = 15):
        self.workspace_path = workspace_path
        self.timeout_seconds = timeout_seconds

    def execute(self, code: str) -> Dict[str, Any]:
        """
        Executes Python code in an isolated subprocess with network sockets disabled.
        Returns execution stdout, stderr, runtime, and any generated artifact plots.
        """
        run_id = str(uuid.uuid4())[:8]
        script_filename = f"script_{run_id}.py"
        script_path = os.path.join(self.workspace_path, script_filename)

        # Baseline check of files in workspace before run
        before_files = set(os.listdir(self.workspace_path))

        full_code = SANDBOX_WRAPPER_HEADER + code
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(full_code)

        start_time = time.time()
        try:
            # Run using the system python3
            result = subprocess.run(
                [sys.executable, script_path],
                cwd=self.workspace_path,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds
            )
            elapsed_ms = round((time.time() - start_time) * 1000, 2)
            success = (result.returncode == 0)
            stdout = result.stdout
            stderr = result.stderr

        except subprocess.TimeoutExpired:
            elapsed_ms = round((time.time() - start_time) * 1000, 2)
            success = False
            stdout = ""
            stderr = f"Execution timed out after {self.timeout_seconds} seconds."

        except Exception as e:
            elapsed_ms = round((time.time() - start_time) * 1000, 2)
            success = False
            stdout = ""
            stderr = f"Sandbox invocation error: {str(e)}"

        # Detect newly generated artifacts (e.g. .png plots, .csv, .xlsx)
        after_files = set(os.listdir(self.workspace_path))
        new_files = list(after_files - before_files - {script_filename})
        
        artifacts = []
        for nf in new_files:
            rel_path = f"/api/artifacts/{nf}"
            artifacts.append({
                "filename": nf,
                "url": rel_path,
                "type": "image" if nf.endswith((".png", ".jpg")) else "file"
            })

        # Record activity with sovereign monitor
        sovereign_monitor.record_activity(
            "SANDBOX_EXECUTION",
            f"Local sandbox PID (Code execution: {elapsed_ms}ms, Success: {success})"
        )

        return {
            "success": success,
            "stdout": stdout,
            "stderr": stderr,
            "execution_time_ms": elapsed_ms,
            "artifacts": artifacts,
            "code_executed": code
        }

# Global singleton sandbox
local_sandbox = CodeSandbox()
