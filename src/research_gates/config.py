"""Declarative configuration for the four gates.

A gate you have to remember to run is a checklist item. A gate declared in a file that CI
runs is a gate. Everything here is data, so the checks are reproducible by anyone holding
the repository.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(Exception):
    """Raised when gates.toml is missing something a check needs."""


@dataclass(frozen=True)
class Generator:
    """A command that produces artifacts, and the artifacts it owns."""

    command: str
    outputs: tuple[str, ...]


@dataclass(frozen=True)
class Quantity:
    """A reported value that must read identically everywhere it appears."""

    name: str
    pattern: str


@dataclass(frozen=True)
class ProvenanceConfig:
    generators: tuple[Generator, ...]


@dataclass(frozen=True)
class ArtifactsConfig:
    files: tuple[str, ...]
    quantities: tuple[Quantity, ...]
    require_in_all: bool = False


@dataclass(frozen=True)
class UploadsConfig:
    manifest: str
    root: str


@dataclass(frozen=True)
class PromisesConfig:
    letter: str
    current: str
    previous: str | None = None


@dataclass(frozen=True)
class Config:
    root: Path
    provenance: ProvenanceConfig | None = None
    artifacts: ArtifactsConfig | None = None
    uploads: UploadsConfig | None = None
    promises: PromisesConfig | None = None
    declared: tuple[str, ...] = field(default_factory=tuple)


def _req(table: dict, key: str, section: str):
    if key not in table:
        raise ConfigError(f"[{section}] is missing required key '{key}'")
    return table[key]


def load(path: Path) -> Config:
    if not path.exists():
        raise ConfigError(f"no config at {path}")
    with path.open("rb") as fh:
        raw = tomllib.load(fh)

    root = path.parent
    declared = tuple(k for k in ("provenance", "artifacts", "uploads", "promises") if k in raw)
    if not declared:
        raise ConfigError(
            f"{path.name} declares no gates. Add at least one of "
            "[provenance], [artifacts], [uploads], [promises]."
        )

    prov = None
    if "provenance" in raw:
        gens = _req(raw["provenance"], "generators", "provenance")
        if not gens:
            raise ConfigError("[provenance] declares an empty generator list")
        prov = ProvenanceConfig(
            generators=tuple(
                Generator(
                    command=_req(g, "command", "provenance.generators"),
                    outputs=tuple(_req(g, "outputs", "provenance.generators")),
                )
                for g in gens
            )
        )

    arts = None
    if "artifacts" in raw:
        table = raw["artifacts"]
        quantities = tuple(
            Quantity(name=_req(q, "name", "artifacts.quantity"),
                     pattern=_req(q, "pattern", "artifacts.quantity"))
            for q in table.get("quantity", [])
        )
        if not quantities:
            raise ConfigError("[artifacts] declares no [[artifacts.quantity]] entries")
        arts = ArtifactsConfig(
            files=tuple(_req(table, "files", "artifacts")),
            quantities=quantities,
            require_in_all=bool(table.get("require_in_all", False)),
        )

    ups = None
    if "uploads" in raw:
        table = raw["uploads"]
        ups = UploadsConfig(
            manifest=_req(table, "manifest", "uploads"),
            root=_req(table, "root", "uploads"),
        )

    proms = None
    if "promises" in raw:
        table = raw["promises"]
        proms = PromisesConfig(
            letter=_req(table, "letter", "promises"),
            current=_req(table, "current", "promises"),
            previous=table.get("previous"),
        )

    return Config(
        root=root, provenance=prov, artifacts=arts, uploads=ups, promises=proms,
        declared=declared,
    )
