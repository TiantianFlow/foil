"""Read an instruction file together with the on-demand files its core points at (F24)."""

from __future__ import annotations

from pathlib import Path


def with_sections(instruction: Path) -> str:
    """The file's text, then each file under `run/sections/<seat>/`, in name order."""

    folder = instruction.parent.parent / "sections" / instruction.stem
    parts = [instruction.read_text(encoding="utf-8")]
    parts += [path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.md"))]
    return "\n".join(parts)
