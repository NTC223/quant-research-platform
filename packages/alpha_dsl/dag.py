from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any

from .errors import DAGMergeConflict
from .semantic import ResolvedExpr, ResolvedProgram


@dataclass(frozen=True)
class DAGNode:
    id: str
    key: str
    kind: str
    value_type: str
    ref: str | None = None
    value: int | float | str | bool | None = None
    children: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "key": self.key,
            "kind": self.kind,
            "value_type": self.value_type,
            "ref": self.ref,
            "value": self.value,
            "children": list(self.children),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DAGNode:
        return cls(
            id=data["id"],
            key=data["key"],
            kind=data["kind"],
            value_type=data["value_type"],
            ref=data.get("ref"),
            value=data.get("value"),
            children=tuple(data.get("children") or ()),
        )


@dataclass(frozen=True)
class DAG:
    nodes: tuple[DAGNode, ...]
    outputs: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {"nodes": [node.to_dict() for node in self.nodes], "outputs": dict(self.outputs)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DAG:
        return cls(
            nodes=tuple(DAGNode.from_dict(node) for node in data["nodes"]),
            outputs=dict(data["outputs"]),
        )


@dataclass
class DAGBuilder:
    _nodes_by_key: dict[str, DAGNode] = field(default_factory=dict)
    _order: list[str] = field(default_factory=list)
    _outputs: dict[str, str] = field(default_factory=dict)

    def add_program(self, program_id: str, program: ResolvedProgram) -> None:
        for assignment in program.assignments:
            self._outputs[f"{program_id}.{assignment.name}"] = self._build(assignment.expr)
        if program.final_expr:
            self._outputs[f"{program_id}.final"] = self._build(program.final_expr)

    def build(self) -> DAG:
        return DAG(tuple(self._nodes_by_key[key] for key in self._order), dict(self._outputs))

    def _build(self, expr: ResolvedExpr) -> str:
        child_ids = tuple(self._build(child) for child in expr.children)
        if expr.kind == "variable":
            return child_ids[0]
        key = self._key(expr, child_ids)
        if key in self._nodes_by_key:
            return self._nodes_by_key[key].id
        node_id = "node_" + sha256(key.encode("utf-8")).hexdigest()[:16]
        node = DAGNode(
            id=node_id,
            key=key,
            kind=expr.kind,
            value_type=expr.value_type.value,
            ref=expr.ref,
            value=expr.literal_value,
            children=child_ids,
        )
        self._nodes_by_key[key] = node
        self._order.append(key)
        return node_id

    def _key(self, expr: ResolvedExpr, child_ids: tuple[str, ...]) -> str:
        if expr.kind == "literal":
            value = expr.literal_value
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            return f"literal:{value}:{expr.value_type.value}"
        if expr.kind == "field":
            return f"field:{expr.ref}:{expr.value_type.value}"
        if expr.kind == "variable":
            return f"variable:{expr.ref}:{child_ids[0]}:{expr.value_type.value}"
        children = ",".join(child_ids)
        return f"{expr.kind}:{expr.ref or ''}:{expr.value_type.value}:({children})"


def build_dag(program: ResolvedProgram, program_id: str = "alpha") -> DAG:
    builder = DAGBuilder()
    builder.add_program(program_id, program)
    return builder.build()


def build_pool_dag(programs: dict[str, ResolvedProgram]) -> DAG:
    builder = DAGBuilder()
    for program_id, program in programs.items():
        builder.add_program(program_id, program)
    return builder.build()


def merge_dags(dags: Mapping[str, DAG] | Sequence[DAG]) -> DAG:
    labelled: list[tuple[str, DAG]]
    if isinstance(dags, Mapping):
        labelled = [(f"alpha '{label}'", dag) for label, dag in dags.items()]
    else:
        labelled = [(f"DAG #{index}", dag) for index, dag in enumerate(dags)]

    nodes_by_id: dict[str, DAGNode] = {}
    node_source: dict[str, str] = {}
    order: list[str] = []
    outputs: dict[str, str] = {}
    output_source: dict[str, str] = {}

    for label, dag in labelled:
        for node in dag.nodes:
            existing = nodes_by_id.get(node.id)
            if existing is None:
                nodes_by_id[node.id] = node
                node_source[node.id] = label
                order.append(node.id)
            elif existing != node:
                raise DAGMergeConflict(
                    f"Node id '{node.id}' maps to two different nodes: "
                    f"{existing.key!r} (from {node_source[node.id]}) vs "
                    f"{node.key!r} (from {label})"
                )
        for name, node_id in dag.outputs.items():
            if name in outputs:
                raise DAGMergeConflict(
                    f"Output '{name}' is defined by more than one DAG: "
                    f"{output_source[name]} and {label}"
                )
            outputs[name] = node_id
            output_source[name] = label

    return DAG(tuple(nodes_by_id[node_id] for node_id in order), outputs)
