"""Persistent SQLite-backed Agent Registry with versioned immutable specs, capability matching, and lifecycle governance."""

from __future__ import annotations

import json
import time
from typing import Any, Literal

from sqlalchemy import select

from ..model_gateway.schemas import ModelDescriptor
from ..security.redactor import default_redactor
from ..storage.database import DatabaseManager
from ..storage.models import AgentValidationLogRow, RegisteredAgentRow
from .contracts import (
	DEFAULT_ALLOWED_TOOLS,
	AgentBlueprintCatalog,
	AgentValidationError,
	DuplicateAgentError,
	validate_agent_specification,
)
from .schemas import (
	AgentLifecycleState,
	AgentSpecification,
	AgentStatus,
	SpecialistCapabilityRequirements,
	SpecialistRole,
	ToolPermissionScope,
)


def _bump_semver(version: str, bump: Literal["patch", "minor", "major"] = "minor") -> str:
	core = version.split("-")[0]
	parts = [int(p) for p in core.split(".")]
	if len(parts) != 3:
		parts = [1, 0, 0]
	if bump == "major":
		return f"{parts[0] + 1}.0.0"
	if bump == "minor":
		return f"{parts[0]}.{parts[1] + 1}.0"
	return f"{parts[0]}.{parts[1]}.{parts[2] + 1}"


class AgentRegistry:
	"""Manages persistent SQLite registration, versioning, discovery, reuse, and retirement of specialists."""

	def __init__(
		self,
		db: DatabaseManager,
		catalog: AgentBlueprintCatalog | None = None,
	) -> None:
		self.db = db
		self.catalog = catalog or AgentBlueprintCatalog()
		self._seeded = False

	async def ensure_seeded(self) -> None:
		if self._seeded:
			return
		now_ms = int(time.time() * 1000)
		async with self.db.session_factory() as session:
			for spec in self.catalog.list_specialists():
				existing = (
					await session.execute(
						select(RegisteredAgentRow).where(
							RegisteredAgentRow.slug == spec.slug,
							RegisteredAgentRow.version == spec.version,
						)
					)
				).scalar_one_or_none()
				if existing is None:
					content_hash = spec.compute_content_hash()
					spec.content_hash = content_hash
					session.add(
						RegisteredAgentRow(
							agent_id=spec.agent_id,
							slug=spec.slug,
							version=spec.version,
							role=spec.role,
							display_name=spec.display_name,
							description=spec.description,
							domain_tags_json=json.dumps(spec.domain_tags),
							lifecycle=spec.lifecycle,
							status=spec.status,
							provenance=spec.provenance,
							content_hash=content_hash,
							spec_json=spec.model_dump_json(),
							created_by_run_id=None,
							reuse_count=0,
							created_at=now_ms,
							updated_at=now_ms,
						)
					)
			await session.commit()
		self._seeded = True

	async def register_agent(
		self,
		spec: AgentSpecification,
		*,
		session_id: str = "system",
		run_id: str | None = None,
		allowed_session_tools: frozenset[str] = DEFAULT_ALLOWED_TOOLS,
		provider_models: list[ModelDescriptor] | None = None,
		parent_permissions: ToolPermissionScope | None = None,
	) -> AgentSpecification:
		"""Validate and register an immutable versioned AgentSpecification in SQLite."""
		await self.ensure_seeded()

		val = validate_agent_specification(
			spec,
			allowed_session_tools=allowed_session_tools,
			provider_models=provider_models,
			parent_permissions=parent_permissions,
		)
		spec.content_hash = val.content_hash

		await self._log_validation(
			agent_id=spec.agent_id,
			slug=spec.slug,
			version=spec.version,
			valid=val.valid,
			errors=val.errors,
			provenance=spec.provenance,
			run_id=run_id,
		)

		if not val.valid:
			await self.db.record_audit_event(
				session_id=session_id,
				run_id=run_id,
				event_type="agent_registration_rejected",
				severity="warning",
				detail=f"Rejected specialist '{spec.slug}' v{spec.version}: {'; '.join(val.errors)}",
			)
			raise AgentValidationError("; ".join(val.errors))

		now_ms = int(time.time() * 1000)
		async with self.db.session_factory() as session:
			existing = (
				await session.execute(
					select(RegisteredAgentRow).where(
						RegisteredAgentRow.slug == spec.slug,
						RegisteredAgentRow.version == spec.version,
					)
				)
			).scalar_one_or_none()

			if existing is not None:
				if existing.content_hash == spec.content_hash:
					return self._row_to_spec(existing)
				raise DuplicateAgentError(
					f"Conflicting specification already registered for '{spec.slug}' v{spec.version} "
					"(versioned specifications are immutable; bump version to update)."
				)

			id_conflict = await session.get(RegisteredAgentRow, spec.agent_id)
			if id_conflict is not None:
				raise DuplicateAgentError(f"Duplicate agent_id '{spec.agent_id}' already registered.")

			row = RegisteredAgentRow(
				agent_id=spec.agent_id,
				slug=spec.slug,
				version=spec.version,
				role=spec.role,
				display_name=default_redactor.redact(spec.display_name),
				description=default_redactor.redact(spec.description),
				domain_tags_json=json.dumps(spec.domain_tags),
				lifecycle=spec.lifecycle,
				status=spec.status,
				provenance=spec.provenance,
				content_hash=spec.content_hash,
				spec_json=default_redactor.redact(spec.model_dump_json()),
				created_by_run_id=run_id or spec.created_by_run_id,
				reuse_count=0,
				created_at=now_ms,
				updated_at=now_ms,
			)
			session.add(row)
			await session.commit()

		await self.db.record_audit_event(
			session_id=session_id,
			run_id=run_id,
			event_type="agent_registered",
			severity="info",
			detail=f"Registered specialist '{spec.slug}' v{spec.version} ({spec.lifecycle}, provenance={spec.provenance}).",
		)
		return spec

	async def register_new_version(
		self,
		slug: str,
		updated_spec: AgentSpecification,
		*,
		bump: Literal["patch", "minor", "major"] = "minor",
		deprecate_previous: bool = True,
		session_id: str = "system",
		run_id: str | None = None,
	) -> AgentSpecification:
		"""Create a new immutable version of an existing specialist and optionally deprecate prior active versions."""
		await self.ensure_seeded()
		versions = await self.query_agents(slug=slug)
		if not versions:
			raise ValueError(f"Cannot bump version for unknown specialist slug '{slug}'.")

		latest = versions[0]
		next_ver = _bump_semver(latest.version, bump)
		ver_tag = next_ver.replace(".", "_")
		new_spec = updated_spec.model_copy(
			update={
				"slug": slug,
				"version": next_ver,
				"agent_id": f"{slug}_v{ver_tag}",
				"status": "active",
				"reuse_count": 0,
			}
		)

		registered = await self.register_agent(new_spec, session_id=session_id, run_id=run_id)
		if deprecate_previous:
			for prev in versions:
				if prev.version != next_ver and prev.status == "active":
					await self.set_agent_status(
						slug,
						prev.version,
						"deprecated",
						session_id=session_id,
						run_id=run_id,
					)
		return registered

	async def set_agent_status(
		self,
		slug: str,
		version: str,
		status: AgentStatus,
		*,
		session_id: str = "system",
		run_id: str | None = None,
	) -> AgentSpecification:
		"""Transition an agent version between draft, active, deprecated, and retired states."""
		await self.ensure_seeded()
		now_ms = int(time.time() * 1000)
		async with self.db.session_factory() as session:
			row = (
				await session.execute(
					select(RegisteredAgentRow).where(
						RegisteredAgentRow.slug == slug,
						RegisteredAgentRow.version == version,
					)
				)
			).scalar_one_or_none()
			if row is None:
				raise ValueError(f"Specialist '{slug}' v{version} not found in registry.")

			row.status = status
			row.updated_at = now_ms
			spec_obj = AgentSpecification.model_validate_json(row.spec_json)
			spec_obj.status = status
			row.spec_json = spec_obj.model_dump_json()
			await session.commit()
			result = self._row_to_spec(row)

		await self.db.record_audit_event(
			session_id=session_id,
			run_id=run_id,
			event_type=f"agent_status_{status}",
			severity="info",
			detail=f"Specialist '{slug}' v{version} transitioned to status='{status}'.",
		)
		return result

	async def find_matching_specialist(
		self,
		*,
		role: SpecialistRole,
		required_capabilities: SpecialistCapabilityRequirements,
		required_domain_tags: list[str] | None = None,
		increment_reuse: bool = True,
	) -> AgentSpecification | None:
		"""Find the best active registered specialist matching role, capabilities, and required domain tags."""
		await self.ensure_seeded()
		candidates = await self.query_agents(status="active")
		needed_tags = {t.strip().lower() for t in (required_domain_tags or []) if t.strip()}

		scored: list[tuple[float, AgentSpecification]] = []
		for spec in candidates:
			if not self._satisfies_capabilities(spec.capability_requirements, required_capabilities):
				continue

			spec_tags = {t.lower() for t in spec.domain_tags}
			if needed_tags:
				# If task demands specific niche domain tags, only match a specialist that covers all of them.
				if not needed_tags.issubset(spec_tags):
					continue

			score = 0.0
			if spec.role == role:
				score += 10.0
			elif role == "custom_specialist":
				score += 5.0
			else:
				continue

			if needed_tags:
				score += 5.0 * len(needed_tags & spec_tags)
			if spec.lifecycle in ("permanent", "builtin"):
				score += 1.0
			score += min(spec.reuse_count * 0.1, 2.0)
			scored.append((score, spec))

		if not scored:
			return None

		scored.sort(key=lambda pair: pair[0], reverse=True)
		chosen = scored[0][1]
		if increment_reuse:
			chosen = await self.increment_reuse_count(chosen.slug, chosen.version)
		return chosen

	async def increment_reuse_count(self, slug: str, version: str) -> AgentSpecification:
		async with self.db.session_factory() as session:
			row = (
				await session.execute(
					select(RegisteredAgentRow).where(
						RegisteredAgentRow.slug == slug,
						RegisteredAgentRow.version == version,
					)
				)
			).scalar_one_or_none()
			if row is None:
				raise ValueError(f"Specialist '{slug}' v{version} not found.")
			row.reuse_count += 1
			row.updated_at = int(time.time() * 1000)
			spec = self._row_to_spec(row)
			row.spec_json = spec.model_dump_json()
			await session.commit()
			return spec

	async def query_agents(
		self,
		*,
		slug: str | None = None,
		status: AgentStatus | None = None,
		role: SpecialistRole | None = None,
		lifecycle: AgentLifecycleState | None = None,
		domain_tag: str | None = None,
	) -> list[AgentSpecification]:
		await self.ensure_seeded()
		async with self.db.session_factory() as session:
			stmt = select(RegisteredAgentRow).order_by(RegisteredAgentRow.updated_at.desc())
			if slug is not None:
				stmt = stmt.where(RegisteredAgentRow.slug == slug)
			if status is not None:
				stmt = stmt.where(RegisteredAgentRow.status == status)
			if role is not None:
				stmt = stmt.where(RegisteredAgentRow.role == role)
			if lifecycle is not None:
				stmt = stmt.where(RegisteredAgentRow.lifecycle == lifecycle)
			rows = (await session.execute(stmt)).scalars().all()

		specs = [self._row_to_spec(r) for r in rows]
		if domain_tag:
			target_tag = domain_tag.strip().lower()
			specs = [s for s in specs if any(t.lower() == target_tag for t in s.domain_tags)]
		return specs

	async def get_validation_history(self, slug: str | None = None) -> list[dict[str, Any]]:
		async with self.db.session_factory() as session:
			stmt = select(AgentValidationLogRow).order_by(AgentValidationLogRow.id.desc())
			if slug:
				stmt = stmt.where(AgentValidationLogRow.slug == slug)
			rows = (await session.execute(stmt)).scalars().all()
			return [
				{
					"id": r.id,
					"agent_id": r.agent_id,
					"slug": r.slug,
					"version": r.version,
					"valid": r.valid,
					"errors": json.loads(r.errors_json),
					"provenance": r.provenance,
					"run_id": r.run_id,
					"created_at": r.created_at,
				}
				for r in rows
			]

	def _satisfies_capabilities(
		self,
		candidate: SpecialistCapabilityRequirements,
		required: SpecialistCapabilityRequirements,
	) -> bool:
		if required.requires_image_generation and not candidate.requires_image_generation:
			return False
		if required.requires_vision and not candidate.requires_vision:
			return False
		return True

	def _row_to_spec(self, row: RegisteredAgentRow) -> AgentSpecification:
		spec = AgentSpecification.model_validate_json(row.spec_json)
		spec.status = row.status  # type: ignore[assignment]
		spec.reuse_count = row.reuse_count
		spec.content_hash = row.content_hash
		return spec

	async def _log_validation(
		self,
		*,
		agent_id: str,
		slug: str,
		version: str,
		valid: bool,
		errors: list[str],
		provenance: str,
		run_id: str | None,
	) -> None:
		async with self.db.session_factory() as session:
			session.add(
				AgentValidationLogRow(
					agent_id=agent_id,
					slug=slug,
					version=version,
					valid=valid,
					errors_json=json.dumps(errors),
					provenance=provenance,
					run_id=run_id,
				)
			)
			await session.commit()
