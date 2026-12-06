from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any

from .ast import Program
from .basis import classify_dag
from .dag import DAG, build_dag, build_pool_dag
from .fields import FieldCatalog, InMemoryFieldCatalog
from .parser import parse
from .registry import OPERATOR_REGISTRY_VERSION, OperatorRegistry
from .semantic import ResolvedProgram, analyze
from .units import check_units

DSL_VERSION = "0.5.0"


@dataclass(frozen=True)
class CompileArtifact:
    dsl_version: str
    operator_registry_version: str
    source_hash: str
    ast: dict[str, Any]
    dag: dict[str, Any]
    dependencies: dict[str, Any]
    diagnostics: list[dict[str, Any]]
    basis: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dsl_version": self.dsl_version,
            "operator_registry_version": self.operator_registry_version,
            "source_hash": self.source_hash,
            "ast": self.ast,
            "dag": self.dag,
            "dependencies": self.dependencies,
            "diagnostics": self.diagnostics,
            "basis": self.basis,
        }


def compile_alpha(
    source: str,
    alpha_id: str = "alpha",
    field_catalog: FieldCatalog | None = None,
    operator_registry: OperatorRegistry | None = None,
) -> CompileArtifact:
    registry = operator_registry or OperatorRegistry()
    catalog = field_catalog or InMemoryFieldCatalog()
    program = parse(source)
    resolved = analyze(program, catalog, registry)
    dag = build_dag(resolved, alpha_id)
    return _artifact(source, program, resolved, dag, diagnostics=check_units(resolved, catalog),
                     basis=_classify(dag, catalog, registry))


def compile_alpha_pool(
    sources: dict[str, str],
    field_catalog: FieldCatalog | None = None,
    operator_registry: OperatorRegistry | None = None,
) -> CompileArtifact:
    registry = operator_registry or OperatorRegistry()
    catalog = field_catalog or InMemoryFieldCatalog()
    programs: dict[str, Program] = {}
    resolved_programs: dict[str, ResolvedProgram] = {}
    all_fields: set[str] = set()
    lookback_days = 0
    for alpha_id, source in sources.items():
        program = parse(source)
        resolved = analyze(program, catalog, registry)
        programs[alpha_id] = program
        resolved_programs[alpha_id] = resolved
        all_fields.update(resolved.fields)
        lookback_days = max(lookback_days, resolved.lookback_days)
    dag = build_pool_dag(resolved_programs)
    combined_source = "\n".join(f"-- {alpha_id}\n{source}" for alpha_id, source in sources.items())
    return CompileArtifact(
        dsl_version=DSL_VERSION,
        operator_registry_version=OPERATOR_REGISTRY_VERSION,
        source_hash=_source_hash(combined_source),
        ast={alpha_id: program.to_dict() for alpha_id, program in programs.items()},
        dag=dag.to_dict(),
        dependencies={"fields": sorted(all_fields), "lookback_days": lookback_days},
        diagnostics=[],
        basis=_classify(dag, catalog, registry),
    )


def _artifact(source: str, program: Program, resolved: ResolvedProgram, dag: DAG,
              diagnostics: list[dict[str, Any]], basis: dict[str, Any]) -> CompileArtifact:
    return CompileArtifact(
        dsl_version=DSL_VERSION,
        operator_registry_version=OPERATOR_REGISTRY_VERSION,
        source_hash=_source_hash(source),
        ast=program.to_dict(),
        dag=dag.to_dict(),
        dependencies={"fields": sorted(resolved.fields), "lookback_days": resolved.lookback_days},
        diagnostics=diagnostics,
        basis=basis,
    )


def _classify(dag: DAG, catalog: FieldCatalog, registry: OperatorRegistry) -> dict[str, Any]:
    field_basis: dict[str, tuple[int, int]] = {}
    for node in dag.nodes:
        if node.kind == "field" and node.ref not in field_basis:
            spec = catalog.resolve(node.ref)
            field_basis[node.ref] = (spec.basis_price, spec.basis_split) if spec else (0, 0)
    specs = {name: registry.resolve(name) for name in registry.names()}
    return classify_dag(dag.to_dict(), field_basis, specs)


def _source_hash(source: str) -> str:
    return sha256(source.encode("utf-8")).hexdigest()
