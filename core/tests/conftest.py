"""Every test run checks the engine socket contracts (ADR 048), in this process and in `nve` subprocesses."""
import os

os.environ.setdefault("NVE_CHECK_CONTRACTS", "1")
