"""Running generated code is switched off.

The first version tried to block the network from inside Python. A test script
got past it by starting another program, and could also list the home folder.
Nothing may run here until the operating system enforces the limits (Phase 3).
"""


class SandboxNotAvailable(RuntimeError):
    """Raised for every attempt to run code while the sandbox is switched off."""


def execute(code: str) -> None:
    raise SandboxNotAvailable("Running code is not available yet: the sandbox is being rebuilt.")
