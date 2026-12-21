"""Read an instruction file together with the on-demand files its core points at (F24)."""

from __future__ import annotations

from pathlib import Path


def with_sections(instruction: Path) -> str:
    """The file's text, then each file under `run/sections/<seat>/`, in name order."""

    folder = instruction.parent.parent / "sections" / instruction.stem
    parts = [instruction.read_text(encoding="utf-8")]
    parts += [path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.md"))]
    return "\n".join(parts)


def placement_for(repo: Path, seat: str, kind: str):
    """A placement of one kind for a seat, the way a spawn computes it (F45).

    A lead's own placement is its goal branch. A worker's own placement is a branch named
    for the seat. A worker without a worktree runs in the lead's worktree or the checkout.
    """

    from foil.lifecycle import JOINED_PLACEMENT, Placement

    goal = repo / "goal"
    if kind == "joined":
        return JOINED_PLACEMENT
    if kind == "own":
        branch = "foil/goal-main" if seat == "lead" else f"foil/{seat}"
        return Placement("own", repo / seat, branch, True)
    if kind == "lead-worktree":
        return Placement("lead-worktree", goal, "foil/goal-main", False)
    return Placement("checkout", repo, "", False)
