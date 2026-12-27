"""Eligibility for STREAM DIRECTOR trials. Discovery alone does not verify I/O."""
from dataclasses import dataclass


@dataclass(frozen=True)
class StreamTarget:
    windows_x64: bool
    vm: bool
    wasapi_verified: bool = False
    gpu_verified: bool = False


def eligible(target: StreamTarget, mode: str, *, local_only: bool = False) -> bool:
    if not target.windows_x64 or (local_only and target.vm):
        return False
    if mode == "mock":
        return True
    if mode == "wasapi":
        return target.wasapi_verified
    if mode == "gpu":
        return target.gpu_verified
    if mode == "wasapi+gpu":
        return target.wasapi_verified and target.gpu_verified
    return False
