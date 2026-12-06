from collections.abc import Callable
import json
import subprocess
from typing import Any

from lakehouse_power.components import NAMESPACE, Target

Runner = Callable[[list[str]], str]


def run_kubectl(args: list[str]) -> str:
    res = subprocess.run(["kubectl", *args], check=True, capture_output=True, text=True)
    return res.stdout


class NotFound(Exception):
    pass


class Kube:
    def __init__(self, runner: Runner = run_kubectl, namespace: str = NAMESPACE) -> None:
        self.runner = runner
        self.namespace = namespace

    def _get_json(self, t: Target) -> dict[str, Any]:
        try:
            output = self.runner(["-n", self.namespace, "get", f"{t.kind}/{t.name}", "-o", "json"])
        except subprocess.CalledProcessError as e:
            if e.stderr and "NotFound" in e.stderr:
                raise NotFound(f"{t.kind}/{t.name} not found") from e
            raise
        return json.loads(output)

    def replicas(self, t: Target) -> int:
        data = self._get_json(t)
        return int(data.get("spec", {}).get("replicas", 0))

    def ready_replicas(self, t: Target) -> int:
        data = self._get_json(t)
        return int(data.get("status", {}).get("readyReplicas", 0))

    def scale(self, t: Target, n: int) -> None:
        self.runner(["-n", self.namespace, "scale", f"{t.kind}/{t.name}", f"--replicas={n}"])

    def get_annotation(self, t: Target, key: str) -> str | None:
        data = self._get_json(t)
        annotations = data.get("metadata", {}).get("annotations") or {}
        return annotations.get(key)

    def set_annotation(self, t: Target, key: str, value: str) -> None:
        self.runner(["-n", self.namespace, "annotate", "--overwrite", f"{t.kind}/{t.name}", f"{key}={value}"])
