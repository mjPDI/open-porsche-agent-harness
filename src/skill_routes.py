"""Skill discovery API endpoints.

Scans the ``.agents/skills/`` directory for skill definitions (SKILL.md
with YAML frontmatter) and loose markdown files, exposing them as a
read-only REST API.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .config import PROJECT_ROOT

router = APIRouter(prefix="/skills", tags=["skills"])

SKILLS_DIR = PROJECT_ROOT / ".agents" / "skills"


# --- Response models ---


class SkillSummary(BaseModel):
    """Abbreviated skill info returned by the list endpoint."""

    name: str
    description: str
    has_stages: bool


class SkillListResponse(BaseModel):
    """Response for GET /skills."""

    skills: list[SkillSummary]


class SkillDetail(BaseModel):
    """Full skill detail including raw instructions and optional stages."""

    name: str
    description: str
    has_stages: bool
    instructions: str
    stages: dict | None = None


# --- Helpers ---


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """Parse YAML frontmatter from a markdown file.

    Returns ``(frontmatter_dict, body)`` where *body* is everything after
    the closing ``---`` marker.
    """
    if not text.startswith("---"):
        return {}, text
    end = text.find("---", 3)
    if end == -1:
        return {}, text
    frontmatter = text[3:end].strip()
    body = text[end + 3 :].strip()
    return yaml.safe_load(frontmatter) or {}, body


def _parse_loose_description(text: str) -> str:
    """Extract a description from the first paragraph of a loose .md file.

    Skips blank lines and heading lines (``#``), then collects the first
    contiguous block of body text.
    """
    lines = text.strip().split("\n")
    desc_lines: list[str] = []
    found_content = False
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if found_content:
                break
            continue
        if stripped.startswith("#"):
            continue
        found_content = True
        desc_lines.append(stripped)
    return " ".join(desc_lines)


def _discover_skills() -> list[dict]:
    """Scan the skills directory and return skill metadata.

    Each returned dict contains ``name``, ``description``, ``has_stages``,
    and ``path`` (a :class:`Path` pointing to the directory or file).
    """
    skills: list[dict] = []

    if not SKILLS_DIR.exists():
        return skills

    for entry in sorted(SKILLS_DIR.iterdir(), key=lambda p: p.name):
        if entry.is_dir():
            skill_md = entry / "SKILL.md"
            if not skill_md.exists():
                continue
            content = skill_md.read_text()
            fm, _ = _parse_frontmatter(content)
            skills.append(
                {
                    "name": fm.get("name", entry.name),
                    "description": fm.get("description", ""),
                    "has_stages": (entry / "stages.yaml").exists(),
                    "path": entry,
                }
            )
        elif entry.is_file() and entry.suffix == ".md":
            content = entry.read_text()
            skills.append(
                {
                    "name": entry.stem,
                    "description": _parse_loose_description(content),
                    "has_stages": False,
                    "path": entry,
                }
            )

    skills.sort(key=lambda s: s["name"])
    return skills


# --- Routes ---


@router.get("", response_model=SkillListResponse)
async def list_skills():
    """List all available skills."""
    skills = _discover_skills()
    return SkillListResponse(
        skills=[
            SkillSummary(
                name=s["name"],
                description=s["description"],
                has_stages=s["has_stages"],
            )
            for s in skills
        ]
    )


@router.get("/{name}", response_model=SkillDetail)
async def get_skill(name: str):
    """Return full skill detail including instructions and optional stages."""
    skills = _discover_skills()
    skill = next((s for s in skills if s["name"] == name), None)
    if skill is None:
        raise HTTPException(status_code=404, detail=f"Skill '{name}' not found")

    path: Path = skill["path"]

    if path.is_dir():
        raw = (path / "SKILL.md").read_text()
        _, body = _parse_frontmatter(raw)
        stages = None
        stages_path = path / "stages.yaml"
        if stages_path.exists():
            stages = yaml.safe_load(stages_path.read_text())
        return SkillDetail(
            name=skill["name"],
            description=skill["description"],
            has_stages=skill["has_stages"],
            instructions=body,
            stages=stages,
        )

    # Loose .md file
    raw = path.read_text()
    _, body = _parse_frontmatter(raw)
    return SkillDetail(
        name=skill["name"],
        description=skill["description"],
        has_stages=False,
        instructions=body,
        stages=None,
    )
