#!/usr/bin/env python3
"""Verification basis-hash staleness guard for dev-workflow.

Inspired by dsh-dev-hub's verification.mjs:
- Computes a deterministic fingerprint over (design_basis_hash + git HEAD + working-tree diff + untracked files).
- `stamp`: records the verified fingerprint to `.git/dev-workflow-verify.json` (never pollutes tracked files).
- `check`: compares current state against the last stamp and reports FRESH (exit 0) or STALE (exit 2).

Usage:
  python3 scripts/verify-basis.py stamp --repo . --design docs/designs/foo.md --cmd "pytest"
  python3 scripts/verify-basis.py stamp --repo . --design docs/designs/foo.md --cmd "pytest" --reviewed
  python3 scripts/verify-basis.py check --repo . --design docs/designs/foo.md

`check` reports three states:
- FRESH      (exit 0): design + code unchanged since stamp AND the tree is the one reviewers saw
- STALE      (exit 2): design/code changed since stamp -> re-run verification and re-stamp
- UNREVIEWED (exit 3): verification is fresh but no reviewer verdict covers this tree
  (missing `--reviewed` record, or code changed after the review stamp) -> re-dispatch
  reviewers before claiming a review conclusion
"""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

SCRIPT_DIR = Path(__file__).resolve().parent

_NOISE_FILTER = None


def is_noise_path(rel: str) -> bool:
    """Reuse gen-report.py's single noise definition (.DS_Store, dist/, node_modules/, ...)."""
    global _NOISE_FILTER
    if _NOISE_FILTER is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("gen_report", SCRIPT_DIR / "gen-report.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _NOISE_FILTER = mod.is_noise_path
    return bool(_NOISE_FILTER(rel))


def compute_design_hash(design_path: Optional[Path]) -> str:
    if design_path is None or not design_path.is_file():
        return "none"
    # Inline import of check-design.py without requiring module rename
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_design", SCRIPT_DIR / "check-design.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    res = mod.check_design_file(design_path)
    return str(res["design_basis_hash"])


def run_git(repo: Path, args: list) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    return proc.stdout if proc.returncode == 0 else ""


def compute_repo_fingerprint(repo: Path, design_path: Optional[Path]) -> Dict[str, str]:
    design_hash = compute_design_hash(design_path)
    head = run_git(repo, ["rev-parse", "HEAD"]).strip() or "no-git"
    diff_unstaged = run_git(repo, ["diff", "--no-ext-diff"])
    diff_staged = run_git(repo, ["diff", "--cached", "--no-ext-diff"])
    untracked = run_git(repo, ["ls-files", "--others", "--exclude-standard"])

    code_hasher = hashlib.sha256()
    code_hasher.update(head.encode("utf-8"))
    code_hasher.update(b"\0")
    code_hasher.update(diff_staged.encode("utf-8"))
    code_hasher.update(b"\0")
    code_hasher.update(diff_unstaged.encode("utf-8"))
    for rel in sorted(ln.strip() for ln in untracked.splitlines() if ln.strip()):
        if is_noise_path(rel):
            continue
        p = repo / rel
        if not p.is_file():
            continue
        code_hasher.update(b"\0FILE:")
        code_hasher.update(rel.encode("utf-8"))
        code_hasher.update(b"\0")
        try:
            with p.open("rb") as fh:
                chunk = fh.read(64 * 1024)
                while chunk:
                    code_hasher.update(chunk)
                    chunk = fh.read(64 * 1024)
        except OSError:
            code_hasher.update(b"\0UNREADABLE")
    code_hash = code_hasher.hexdigest()[:16]
    combined = hashlib.sha256(f"{design_hash}:{code_hash}".encode("utf-8")).hexdigest()[:16]
    return {
        "design_basis_hash": design_hash,
        "head": head,
        "code_hash": code_hash,
        "combined_hash": combined,
    }


def head_sha(repo: Path) -> str:
    """Current HEAD short sha (empty when the repo has no commits / not a git repo)."""
    try:
        return run_git(repo, ["rev-parse", "--short", "HEAD"]).strip()
    except SystemExit:
        return ""


def default_state_file(repo: Path) -> Path:
    git_dir = run_git(repo, ["rev-parse", "--git-dir"]).strip()
    if git_dir:
        gpath = Path(git_dir)
        if not gpath.is_absolute():
            gpath = (repo / gpath).resolve()
        return gpath / "dev-workflow-verify.json"
    return repo / ".dev-workflow-verify.tmp.json"


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Verification basis-hash staleness guard")
    sub = parser.add_subparsers(dest="action", required=True)

    for name in ("stamp", "check"):
        p = sub.add_parser(name)
        p.add_argument("--repo", type=Path, default=Path("."))
        p.add_argument("--design", type=Path, default=None)
        p.add_argument("--state-file", type=Path, default=None)
        p.add_argument("--json", action="store_true", dest="as_json")
        if name == "stamp":
            p.add_argument("--cmd", type=str, default="", help="Verification command that passed")
            p.add_argument(
                "--reviewed",
                action="store_true",
                help="Record that reviewer(s) actually saw this tree (review stamp, not just verification)",
            )

    args = parser.parse_args()
    repo = args.repo.resolve()
    state_file = args.state_file.resolve() if args.state_file else default_state_file(repo)
    current = compute_repo_fingerprint(repo, args.design.resolve() if args.design else None)

    if args.action == "stamp":
        previous = {}
        if state_file.is_file():
            try:
                parsed = json.loads(state_file.read_text(encoding="utf-8"))
                previous = parsed if isinstance(parsed, dict) else {}
            except (json.JSONDecodeError, OSError):
                previous = {}
        record = {
            **current,
            "cmd": args.cmd,
            "stamped_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        # A verification stamp must never silently mint a review stamp: keep the previous
        # review record unless the caller explicitly passes --reviewed.
        for key in ("reviewed_code_hash", "reviewed_head", "reviewed_at"):
            if key in previous:
                record[key] = previous[key]
        if args.reviewed:
            record["reviewed_code_hash"] = current["code_hash"]
            record["reviewed_head"] = head_sha(repo)
            record["reviewed_at"] = record["stamped_at"]
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.as_json:
            print(json.dumps({"status": "STAMPED", **record}, ensure_ascii=False, indent=2))
        else:
            review_note = f" | reviewed={head_sha(repo)}" if args.reviewed else " | reviewed=unchanged"
            print(f"[verify-basis] STAMPED | combined={current['combined_hash']} | design={current['design_basis_hash']} | code={current['code_hash']}{review_note}")
        return 0

    # check
    if not state_file.is_file():
        out = {"status": "STALE", "reason": "no_stamp", "current": current}
        print(json.dumps(out, ensure_ascii=False, indent=2) if args.as_json else "[verify-basis] STALE | reason=no_stamp")
        return 2

    try:
        saved = json.loads(state_file.read_text(encoding="utf-8"))
        if not isinstance(saved, dict):
            raise ValueError(f"expected JSON object, got {type(saved).__name__}")
    except (json.JSONDecodeError, OSError, ValueError) as exc:
        # A truncated state file must degrade, not crash the gate: treat it as STALE.
        out = {"status": "STALE", "reason": "corrupt_state_file", "error": str(exc), "current": current}
        print(
            json.dumps(out, ensure_ascii=False, indent=2)
            if args.as_json
            else "[verify-basis] STALE | reason=corrupt_state_file (re-run tests and re-stamp)"
        )
        return 2
    reasons = []
    if saved.get("design_basis_hash") != current["design_basis_hash"]:
        reasons.append("design_changed")
    if saved.get("code_hash") != current["code_hash"]:
        reasons.append("code_changed")

    reviewed_hash = saved.get("reviewed_code_hash")
    review_reasons: list = []
    if not reviewed_hash:
        review_reasons.append("no_review_stamp")
    elif reviewed_hash != current["code_hash"]:
        review_reasons.append("code_changed_since_review")

    if not reasons:
        if not review_reasons:
            out = {
                "status": "FRESH",
                "combined_hash": current["combined_hash"],
                "stamped_at": saved.get("stamped_at"),
                "cmd": saved.get("cmd", ""),
                "reviewed_head": saved.get("reviewed_head", ""),
            }
            print(
                json.dumps(out, ensure_ascii=False, indent=2)
                if args.as_json
                else f"[verify-basis] FRESH | combined={current['combined_hash']} | reviewed={saved.get('reviewed_head', '')} | cmd={saved.get('cmd', '')}"
            )
            return 0
        out = {"status": "UNREVIEWED", "reasons": review_reasons, "saved": saved, "current": current}
        print(
            json.dumps(out, ensure_ascii=False, indent=2)
            if args.as_json
            else (
                f"[verify-basis] UNREVIEWED | reasons={','.join(review_reasons)}"
                f" | reviewed_head={saved.get('reviewed_head', 'n/a')}"
                f" | reviewed_code={reviewed_hash or 'n/a'}"
                f" | code={current['code_hash']}"
            )
        )
        return 3

    out = {"status": "STALE", "reasons": reasons, "review": review_reasons, "saved": saved, "current": current}
    print(json.dumps(out, ensure_ascii=False, indent=2) if args.as_json else f"[verify-basis] STALE | reasons={','.join(reasons)}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
