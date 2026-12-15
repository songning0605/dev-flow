#!/usr/bin/env python3
"""Cross-platform self-test for standalone dev-workflow plugin (Windows / macOS / Linux)."""

import json
import os
import platform
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def check_json_files() -> None:
    print("=== 1. Validating JSON manifests & configs ===")
    files = [
        ".claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
        ".cursor-plugin/marketplace.json",
        ".agents/plugins/marketplace.json",
        ".cursor-plugin/plugin.json",
        ".codex-plugin/plugin.json",
        "gemini-extension.json",
        "package.json",
        "hooks/hooks.json",
        "hooks/hooks-cursor.json",
        "upstream.lock",
        "vendor-manifest.json",
        "custom/patches/patches.json",
    ]
    for rel in files:
        path = PLUGIN_ROOT / rel
        assert path.is_file(), f"MISSING: {rel}"
        json.loads(path.read_text(encoding="utf-8"))
        print(f"OK: {rel}")


def check_skills_frontmatter() -> None:
    print("=== 2. Validating all 18 bundled SKILL.md frontmatters ===")
    manifest = json.loads((PLUGIN_ROOT / "vendor-manifest.json").read_text(encoding="utf-8"))
    expected = sorted(set(manifest["vendored_skills"] + [
        "dev-workflow", "save-design", "improving-design", "legacy-impl", "deep-review", "retro-evolve"
    ]))
    for skill in expected:
        path = PLUGIN_ROOT / "skills" / skill / "SKILL.md"
        assert path.is_file(), f"MISSING: {path}"
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        assert text.startswith("---\n"), f"{skill}: missing frontmatter start"
        end = text.index("\n---\n", 4)
        fm = text[4:end]
        assert f"name: {skill}" in fm, f"{skill}: missing name field"
        assert "description:" in fm, f"{skill}: missing description field"
    print(f"OK: verified all {len(expected)} skills")


def check_no_external_namespace() -> None:
    print("=== 3. Verifying zero leftover 'superpowers:' namespace references ===")
    leaks = []
    for p in (PLUGIN_ROOT / "skills").rglob("*.md"):
        txt = p.read_text(encoding="utf-8")
        if "superpowers:" in txt:
            leaks.append(str(p.relative_to(PLUGIN_ROOT / "skills")))
    assert not leaks, f"Found unrewritten superpowers: references in: {leaks}"
    print("OK: zero external superpowers: references (100% standalone)")


def check_patches() -> None:
    print("=== 4. Verifying legacy & workflow patches took effect ===")
    checks = [
        ("skills/brainstorming/SKILL.md", "dev-workflow:save-design"),
        ("skills/brainstorming/SKILL.md", "Legacy Archeology"),
        ("skills/subagent-driven-development/implementer-prompt.md", "Strict Scope Lock (Legacy Safety)"),
        ("skills/finishing-a-development-branch/SKILL.md", "Design & Key Decisions"),
    ]
    for rel, needle in checks:
        txt = (PLUGIN_ROOT / rel).read_text(encoding="utf-8")
        assert needle in txt, f"Patch verification failed: '{needle}' not found in {rel}"
    print("OK: all patches verified in built skills/")


def run_hook(extra_env: dict) -> str:
    env = os.environ.copy()
    env.update(extra_env)
    hooks_dir = PLUGIN_ROOT / "hooks"
    if platform.system() == "Windows":
        # Run with cwd=hooks_dir so paths containing parentheses/spaces like "foo(1)"
        # never get split by cmd.exe metacharacter parsing.
        cmd = ["cmd.exe", "/d", "/c", "run-hook.cmd", "session-start"]
    else:
        cmd = ["sh", str(hooks_dir / "run-hook.cmd"), "session-start"]
    proc = subprocess.run(cmd, cwd=str(hooks_dir), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    assert proc.returncode == 0, f"Hook failed (rc={proc.returncode}): {proc.stderr}"
    return proc.stdout.strip()


def check_hooks() -> None:
    print("=== 5. Testing SessionStart hook JSON across platforms ===")
    cases = [
        ("Claude Code", {"CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT), "CURSOR_PLUGIN_ROOT": "", "COPILOT_CLI": ""}, lambda d: d["hookSpecificOutput"]["additionalContext"]),
        ("Cursor", {"CURSOR_PLUGIN_ROOT": str(PLUGIN_ROOT), "CLAUDE_PLUGIN_ROOT": "", "COPILOT_CLI": ""}, lambda d: d["additional_context"]),
        ("SDK/Copilot", {"CLAUDE_PLUGIN_ROOT": "", "CURSOR_PLUGIN_ROOT": "", "COPILOT_CLI": "1"}, lambda d: d["additionalContext"]),
    ]
    for label, env_patch, extractor in cases:
        out = run_hook(env_patch)
        if not out and platform.system() == "Windows":
            print(f"SKIP ({label}): Git Bash not found on Windows; hook exited cleanly (rc=0). Install Git for Windows to enable SessionStart auto-injection.")
            return
        data = json.loads(out)
        ctx = extractor(data)
        assert "dev-workflow" in ctx, f"{label}: missing dev-workflow in hook output"
        print(f"OK: {label} SessionStart JSON")



def check_pi_extension() -> None:
    print("=== 6. Checking Pi package & extension ===")
    pkg = json.loads((PLUGIN_ROOT / "package.json").read_text(encoding="utf-8"))
    assert "pi-package" in pkg.get("keywords", []), "package.json missing pi-package keyword"
    assert pkg.get("pi", {}).get("extensions") == ["./.pi/extensions/dev-workflow.ts"]
    assert pkg.get("pi", {}).get("skills") == ["./skills"]
    assert (PLUGIN_ROOT / ".pi" / "extensions" / "dev-workflow.ts").is_file()
    assert (PLUGIN_ROOT / "skills" / "dev-workflow" / "references" / "pi-tools.md").is_file()
    print("OK: Pi package.json, .pi/extensions/dev-workflow.ts, and pi-tools.md present")
    # Run Node native test suite if Node >= 22.6 is available
    try:
        ver = subprocess.check_output(["node", "-v"], text=True, encoding="utf-8", errors="replace").strip().lstrip("v")
        major, minor = (int(x) for x in ver.split(".")[:2])
        if (major, minor) >= (22, 6):
            res = subprocess.run(
                ["node", "--test", str(PLUGIN_ROOT / "tests" / "pi" / "test-pi-extension.mjs")],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            assert res.returncode == 0, f"Pi extension test failed:\n{res.stdout}\n{res.stderr}"
            print("OK: node --test tests/pi/test-pi-extension.mjs passed")
        else:
            print(f"SKIP: Node {ver} (< 22.6); skipping TypeScript execution of test-pi-extension.mjs")
    except FileNotFoundError:
        print("SKIP: node not found; skipping test-pi-extension.mjs execution")



def check_codex_adaptation() -> None:
    print("=== 7. Checking Codex App/CLI adaptation & Windows .gitattributes ===")
    codex_pkg = json.loads((PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    iface = codex_pkg.get("interface", {})
    assert iface.get("displayName"), ".codex-plugin/plugin.json missing interface.displayName"
    assert iface.get("composerIcon"), ".codex-plugin/plugin.json missing interface.composerIcon"
    assert iface.get("logo"), ".codex-plugin/plugin.json missing interface.logo"
    assert (PLUGIN_ROOT / iface["composerIcon"]).is_file(), f"Missing icon: {iface['composerIcon']}"
    assert (PLUGIN_ROOT / iface["logo"]).is_file(), f"Missing logo: {iface['logo']}"
    assert (PLUGIN_ROOT / "skills" / "dev-workflow" / "references" / "codex-tools.md").is_file()
    assert (PLUGIN_ROOT / ".gitattributes").is_file()
    hook_file = codex_pkg.get("hooks")
    assert hook_file == "./hooks/hooks-codex.json", "Codex manifest must select its dedicated hook config"
    hooks = json.loads((PLUGIN_ROOT / hook_file).read_text(encoding="utf-8"))["hooks"]["SessionStart"]
    assert len(hooks) == 1
    assert hooks[0]["matcher"] == "startup|resume|clear|compact|fork"
    handlers = hooks[0]["hooks"]
    assert len(handlers) == 1
    handler = handlers[0]
    assert handler["type"] == "command"
    assert handler["async"] is False
    for command in (handler["command"], handler["commandWindows"]):
        assert "DEV_WORKFLOW_CLIENT=codex" in command
        assert "${PLUGIN_ROOT}" in command and "session-start" in command
    for event_source in ("startup", "resume", "clear", "compact", "fork"):
        assert event_source in hooks[0]["matcher"].split("|")
    print("OK: Codex App/CLI manifest, lifecycle hook, icons, codex-tools.md, and .gitattributes verified")

    # Codex sets PLUGIN_ROOT and consumes hookEventName/additionalContext. Its
    # hook must not emit the generic/SDK shape or require Claude's Skill tool.
    out = run_hook({"DEV_WORKFLOW_CLIENT": "codex", "PLUGIN_ROOT": str(PLUGIN_ROOT), "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT)})
    if out:
        data = json.loads(out)
        assert "hookSpecificOutput" in data, "Codex picked wrong SessionStart JSON shape"
        ctx = data["hookSpecificOutput"]["additionalContext"]
        assert data["hookSpecificOutput"]["hookEventName"] == "SessionStart"
        assert "dev-workflow-context" in ctx
        assert "Read the relevant bundled skill files" in ctx
        assert "Invoke atomic skills via the Skill tool" not in ctx
        print("OK: Codex SessionStart JSON with PLUGIN_ROOT")
    elif platform.system() == "Windows":
        print("SKIP: Codex hook runtime check (Git Bash unavailable)")



def check_plan_b_evolution() -> None:
    print("=== 8. Testing Plan B evolution (review-lenses, log-metric.py, retro-evolve) ===")
    import tempfile
    assert (PLUGIN_ROOT / "skills" / "deep-review" / "review-lenses.md").is_file()
    assert "Fast Probe Cap" in (PLUGIN_ROOT / "skills" / "dev-workflow" / "SKILL.md").read_text(encoding="utf-8")
    review_skill_text = (PLUGIN_ROOT / "skills" / "deep-review" / "SKILL.md").read_text(encoding="utf-8")
    assert "[Handoff Gate]" in review_skill_text
    assert "Post-Fix Re-Review Loop" in review_skill_text, "deep-review: bounded whole-branch re-review loop missing"
    assert "Review round <N>/5" in review_skill_text, "deep-review: per-round findings ledger line missing"
    assert "Maximum 5 rounds" in review_skill_text, "deep-review: re-review round cap missing"
    step3 = review_skill_text.split("## Step 3", 1)[1].split("## Step 4", 1)[0]
    assert step3.index("[Review Stamp]") < step3.index("[Report Gate]"), (
        "deep-review: the review seal must precede the delivery report, otherwise the report can only read UNREVIEWED"
    )
    assert step3.index("gen-report.py") < step3.index("finishing-a-development-branch"), (
        "deep-review: the delivery report must precede the branch handoff (Option 1 deletes the branch)"
    )
    assert (PLUGIN_ROOT / "skills" / "retro-evolve" / "SKILL.md").is_file()
    logger = PLUGIN_ROOT / "scripts" / "log-metric.py"
    assert logger.is_file()
    with tempfile.TemporaryDirectory(prefix="dw_metrics_") as td:
        mfile = Path(td) / "metrics.jsonl"
        for i in range(4):
            res = subprocess.run(
                [
                    sys.executable, str(logger), "--file", str(mfile), "log",
                    "--repo-mode", "legacy",
                    "--init-d", "D2", "--final-d", "D3",
                    "--init-r", "R1", "--final-r", "R2",
                    "--escalations", "SCOPE_EXPANDED",
                    "--hit-perspectives", "free-form,legacy-compat",
                    "--ruling-count", "1",
                    "--friction-tags", "hidden-caller,legacy-mock",
                ],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            assert res.returncode == 0, f"log-metric.py log failed: {res.stderr}"
        tail_res = subprocess.run(
            [sys.executable, str(logger), "--file", str(mfile), "tail", "-n", "2"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert tail_res.returncode == 0
        arr = json.loads(tail_res.stdout)
        assert len(arr) == 2 and arr[-1]["final_d"] == "D3"
        rot_res = subprocess.run(
            [sys.executable, str(logger), "--file", str(mfile), "rotate", "--keep", "1"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert rot_res.returncode == 0
        remaining = [ln for ln in mfile.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(remaining) == 1

        # Negative cases: cross-field invariants must fail cleanly (rc=1, one-line ERROR, no traceback)
        bad_cases = [
            ("D0 with perspectives", ["--init-d", "D0", "--final-d", "D0", "--init-r", "R0", "--final-r", "R0", "--hit-perspectives", "free-form"], "final-d=D0"),
            ("D1 with yagni", ["--init-d", "D1", "--final-d", "D1", "--init-r", "R0", "--final-r", "R0", "--hit-perspectives", "yagni"], "final-d=D1"),
            ("D_ESCALATED without escalation", ["--init-d", "D2", "--final-d", "D2", "--init-r", "R1", "--final-r", "R1", "--escalations", "D_ESCALATED"], "D_ESCALATED requires"),
            ("SCOPE_EXPANDED with downgrade", ["--init-d", "D1", "--final-d", "D1", "--init-r", "R2", "--final-r", "R1", "--escalations", "SCOPE_EXPANDED"], "requires final-r >= init-r"),
        ]
        for label, extra, expected in bad_cases:
            bad = subprocess.run(
                [sys.executable, str(logger), "--file", str(Path(td) / "bad.jsonl"), "log", "--repo-mode", "legacy", *extra],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            assert bad.returncode == 1, f"{label}: expected rc=1, got {bad.returncode}"
            assert "Traceback" not in bad.stderr, f"{label}: raw traceback leaked to stderr"
            assert bad.stderr.count("ERROR:") == 1, f"{label}: expected one clean ERROR line, got {bad.stderr!r}"
            assert expected in bad.stderr, f"{label}: the wrong invariant fired ({bad.stderr.strip()})"
            assert not (Path(td) / "bad.jsonl").exists(), f"{label}: invalid metric was still written"
    print("OK: review-lenses.md, retro-evolve, and bounded log-metric.py (log/tail/rotate + 4 invariant rejections) passed")




def check_dsh_fusion_tools() -> None:
    print("=== 9. Testing dsh-dev-hub fusion scripts (repo-recon, check-design, verify-basis, gen-report) ===")
    import tempfile
    for name in ("repo-recon.py", "check-design.py", "verify-basis.py", "gen-report.py"):
        assert (PLUGIN_ROOT / "scripts" / name).is_file(), f"MISSING script: {name}"
    with tempfile.TemporaryDirectory(prefix="dw_fusion_") as td:
        repo = Path(td) / "repo"
        (repo / "src" / "orders").mkdir(parents=True)
        (repo / "node_modules" / "pkg").mkdir(parents=True)
        (repo / "src" / "orders" / "payment_guard.py").write_text(
            "def prevent_duplicate_charge(order_id):\n    return f'guard:{order_id}'\n",
            encoding="utf-8",
        )
        (repo / "node_modules" / "pkg" / "payment_guard.js").write_text("duplicate_charge", encoding="utf-8")

        # 9.1 repo-recon.py: IDF ranking + skip node_modules + intent detection
        recon_res = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "repo-recon.py"), "--repo", str(repo), "--query", "修复 payment_guard 重复扣款 bug", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        rdata = json.loads(recon_res.stdout)
        assert rdata["intent"] == "bug", f"Expected bug intent, got {rdata['intent']}"
        assert rdata["files"] and rdata["files"][0]["path"] == "src/orders/payment_guard.py"
        assert all("node_modules" not in f["path"] for f in rdata["files"])

        # 9.2 check-design.py: reject raw echo & accept valid design
        bad_design = repo / "bad-design.md"
        bad_design.write_text("# Design: Bad\n- **Mode:** Legacy\n## 1. Intent & Why\n修复 payment_guard 重复扣款 bug\n", encoding="utf-8")
        bad_res = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "check-design.py"), str(bad_design), "--raw", "修复 payment_guard 重复扣款 bug"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert bad_res.returncode == 1, "Expected check-design.py to fail on raw echo and missing sections"

        good_design = repo / "docs" / "designs" / "2026-11-22-payment-guard-design.md"
        good_design.parent.mkdir(parents=True, exist_ok=True)
        good_design.write_text(
            "# Design: Payment Guard\n- **Mode:** Legacy\n"
            "## 1. Intent & Why\nEliminate double-charge race conditions caused by non-idempotent webhook retries.\n"
            "## 2. Goals, Non-Goals & Anti-Goals\n- **Goals:** Idempotency key lock\n- **Non-Goals:** Billing UI\n"
            "## 3. Current State & Isolation Seam\n- `src/orders/payment_guard.py`\n"
            "## 4. Approaches Considered\nOption A selected.\n"
            "## 5. Detailed Design & Interfaces\n- **Files to Modify (Scope Lock):** `src/orders/payment_guard.py`\n"
            "## 6. Blast Radius, Compatibility & Rollback\n- **Rollback Strategy:** Revert commit.\n"
            "## 7. Verification & Test Strategy\n- Characterization test + TDD.\n",
            encoding="utf-8",
        )
        good_res = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "check-design.py"), str(good_design), "--raw", "修复 payment_guard 重复扣款 bug", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        gdata = json.loads(good_res.stdout)
        assert gdata["ok"] is True and len(gdata["design_basis_hash"]) == 16
        assert "src/orders/payment_guard.py" in gdata["scope_files"]

        # 9.2b check-design.py: Scope Lock paths are normalized (Windows separators,
        # leading ./ and line-range suffixes) so gen-report.py cannot false-flag them;
        # placeholders inside fenced code blocks are not warnings.
        norm_design = repo / "norm-design.md"
        norm_design.write_text(
            good_design.read_text(encoding="utf-8").replace(
                "- **Files to Modify (Scope Lock):** `src/orders/payment_guard.py`",
                "- **Files to Modify (Scope Lock):** `src/orders/payment_guard.py:120-145` `./src/orders/payment_guard.py` "
                "`\\src\\orders\\payment_guard.py`\n"
                "```python\n# TODO: placeholder inside a code fence -> must NOT warn\n...\n```",
            ),
            encoding="utf-8",
        )
        norm_res = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "check-design.py"), str(norm_design), "--json"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        ndata = json.loads(norm_res.stdout)
        assert ndata["scope_files"] == ["src/orders/payment_guard.py"], ndata["scope_files"]
        assert ndata["ok"] is True
        assert not [w for w in ndata["warnings"] if "placeholder" in w], ndata["warnings"]

        # 9.2c a stale/never-refreshed header Basis Hash must fail the gate (this is what
        # makes improving-design's "refresh before commit" rule enforceable).
        stale_hash_design = repo / "stale-hash-design.md"
        stale_hash_design.write_text(
            "# Design: Stale\n- **Mode:** Legacy\n- **Basis Hash:** `deadbeefdeadbeef`\n"
            + norm_design.read_text(encoding="utf-8").split("\n", 1)[1],
            encoding="utf-8",
        )
        stale_res = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "check-design.py"), str(stale_hash_design)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert stale_res.returncode == 1 and "stale" in stale_res.stdout, stale_res.stdout

        # 9.3 verify-basis.py & gen-report.py in a real temp git repo
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "src/orders/payment_guard.py"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)
        base_sha = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

        # Stamp -> FRESH (a review seal is required: since the machine-enforced
        # post-review change lock, check() reports UNREVIEWED without one)
        subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "verify-basis.py"), "stamp", "--repo", str(repo), "--design", str(good_design), "--cmd", "pytest", "--reviewed"],
            check=True, capture_output=True,
        )
        fresh = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "verify-basis.py"), "check", "--repo", str(repo), "--design", str(good_design)],
            capture_output=True, text=True, check=False,
        )
        assert fresh.returncode == 0 and "FRESH" in fresh.stdout

        # Modify code + add out-of-scope + noise -> STALE + report flags
        (repo / "src" / "orders" / "payment_guard.py").write_text("def prevent_duplicate_charge(order_id): return True\n", encoding="utf-8")
        (repo / "src" / "orders" / "extra.py").write_text("x = 1\n", encoding="utf-8")
        (repo / ".DS_Store").write_text("noise", encoding="utf-8")
        stale = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "verify-basis.py"), "check", "--repo", str(repo), "--design", str(good_design)],
            capture_output=True, text=True, check=False,
        )
        assert stale.returncode == 2 and "STALE" in stale.stdout

        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "feat: guard"], check=True)
        subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "verify-basis.py"), "stamp", "--repo", str(repo), "--design", str(good_design), "--cmd", "pytest"],
            check=True, capture_output=True,
        )
        rep = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "gen-report.py"), "--repo", str(repo), "--base", base_sha, "--head", "HEAD", "--design", str(good_design), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        rep_data = json.loads(rep.stdout)
        assert ".DS_Store" in rep_data["noise_excluded"]
        assert "src/orders/extra.py" in rep_data["out_of_scope"]
        assert rep_data["verify_status"] == "FRESH"
        assert rep_data["review_status"].startswith("UNREVIEWED"), rep_data["review_status"]

        # Sealing with --reviewed must flip the report to REVIEWED on the same tree.
        subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "verify-basis.py"), "stamp", "--repo", str(repo), "--design", str(good_design), "--cmd", "pytest", "--reviewed"],
            check=True, capture_output=True,
        )
        sealed = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "gen-report.py"), "--repo", str(repo), "--base", base_sha, "--head", "HEAD", "--design", str(good_design), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        assert json.loads(sealed.stdout)["review_status"] == "REVIEWED", sealed.stdout
    for rel, gate_tag in [
        ("skills/dev-workflow/SKILL.md", "[Recon Gate]"),
        ("skills/brainstorming/SKILL.md", "[Recon Gate]"),
        ("skills/save-design/SKILL.md", "[Design Gate]"),
        ("skills/legacy-impl/SKILL.md", "[Verify Stamp]"),
        ("skills/deep-review/SKILL.md", "[Verify Check]"),
        ("skills/deep-review/SKILL.md", "[Report Gate]"),
        ("skills/deep-review/SKILL.md", "[Review Stamp]"),
    ]:
        assert gate_tag in (PLUGIN_ROOT / rel).read_text(encoding="utf-8"), f"Missing {gate_tag} in {rel}"
    print("OK: dsh-dev-hub fusion scripts (repo-recon, check-design, verify-basis, gen-report) passed")


def check_script_hardening() -> None:
    print("=== 10. Testing script hardening (fences, scope parsing, corrupt state, fingerprint, intent, dirty worktree, dotted dirs, metrics, drift) ===")
    import tempfile
    S = PLUGIN_ROOT / "scripts"
    head_tpl = (
        "# Design: Fence\n- **Date:** 2026-01-01\n- **Mode:** Legacy\n- **Intent:** `feature`\n"
        "- **Calibrated Depth:** Design `D2` | Review `R2`\n- **Basis Hash:** `{h}`\n- **Status:** Approved\n"
    )
    doc_prefix = (
        "## 1. Intent & Why\nEliminate double-charge races.\n"
        "## 2. Goals, Non-Goals & Anti-Goals\n- **Goals:** idempotency\n- **Non-Goals:** UI\n"
        "## 3. Current State & Isolation Seam\n- `src/a.py` duty\n"
        "## 4. Approaches Considered\nOption A.\n"
        "## 5. Detailed Design & Interfaces\n"
    )
    doc_suffix = (
        "## 6. Blast Radius, Compatibility & Rollback\n- **Rollback Strategy:** revert.\n"
        "## 7. Verification & Test Strategy\n- TDD.\n"
    )

    def design_data(path, sec5):
        h = "0" * 16
        data = None
        for _ in range(4):
            path.write_text(head_tpl.format(h=h) + doc_prefix + sec5 + "\n" + doc_suffix, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(S / "check-design.py"), str(path), "--json"],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            data = json.loads(proc.stdout)
            h = data["design_basis_hash"]
            if data["ok"]:
                return data
        raise AssertionError(f"design fixture rejected: {data['errors']}")

    with tempfile.TemporaryDirectory(prefix="dw_hard_") as td:
        tdp = Path(td)
        repo = tdp / "repo"
        (repo / "src" / "orders").mkdir(parents=True)
        (repo / "src" / "orders" / "a.py").write_text("def f(): return 1\n", encoding="utf-8")
        for cmd in (["init", "-q"], ["config", "user.email", "t@e.com"], ["config", "user.name", "T"], ["add", "-A"], ["commit", "-qm", "init"]):
            subprocess.run(["git", *cmd], cwd=repo, check=True, capture_output=True)
        base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        design = tdp / "design.md"

        # 10.1 a fenced "## ..." inside Detailed Design must not truncate Scope Lock or the basis hash
        sec5_fence = (
            "- **Interfaces:** see below\n```markdown\n## Design & Key Decisions\n"
            "- **Design Doc:** `docs/designs/x.md`\n```\n"
            "- **Files to Modify (Scope Lock):** `src/orders/a.py`"
        )
        d1 = design_data(design, sec5_fence)
        assert d1["scope_files"] == ["src/orders/a.py"], d1["scope_files"]
        d1b = design_data(tdp / "design-b.md", sec5_fence.replace("docs/designs/x.md", "docs/designs/OTHER.md"))
        assert d1b["design_basis_hash"] != d1["design_basis_hash"], "text after a fenced '## ' line is excluded from the basis hash"

        # 10.2 prose/subheadings after the scope list must not leak identifiers into Scope Lock
        sec5_prose = (
            "- **Files to Create:** `src/new.py`\n\n### 5.2 Details\n"
            "Call `user.get_name()`, read `config.timeout`, see `http://example.com/x`."
        )
        d2 = design_data(design, sec5_prose)
        assert d2["scope_files"] == ["src/new.py"], d2["scope_files"]

        # 10.3 a corrupt state file degrades to STALE instead of crashing the gates
        subprocess.run(
            [sys.executable, str(S / "verify-basis.py"), "stamp", "--repo", str(repo), "--design", str(design), "--cmd", "pytest"],
            check=True, capture_output=True,
        )
        (repo / ".git" / "dev-workflow-verify.json").write_text('{"code_hash": "dead', encoding="utf-8")
        bad_state = subprocess.run(
            [sys.executable, str(S / "verify-basis.py"), "check", "--repo", str(repo), "--design", str(design)],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert bad_state.returncode == 2 and "corrupt" in bad_state.stdout and "Traceback" not in bad_state.stderr, bad_state.stdout + bad_state.stderr
        bad_report = subprocess.run(
            [sys.executable, str(S / "gen-report.py"), "--repo", str(repo), "--base", base, "--head", "HEAD", "--design", str(design), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert bad_report.returncode == 0 and "Traceback" not in bad_report.stderr, bad_report.stderr
        assert json.loads(bad_report.stdout)["verify_status"] != "FRESH"

        # 10.4 a >512KB untracked file must still change the fingerprint
        (repo / ".git" / "dev-workflow-verify.json").unlink()
        big = repo / "src" / "orders" / "fixture.dat"
        big.write_text("A" * (600 * 1024), encoding="utf-8")
        subprocess.run(
            [sys.executable, str(S / "verify-basis.py"), "stamp", "--repo", str(repo), "--design", str(design), "--cmd", "pytest", "--reviewed"],
            check=True, capture_output=True,
        )
        big.write_text("B" * (600 * 1024), encoding="utf-8")
        big_check = subprocess.run(
            [sys.executable, str(S / "verify-basis.py"), "check", "--repo", str(repo), "--design", str(design), "--json"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert big_check.returncode == 2 and "code_changed" in big_check.stdout, big_check.stdout

        # 10.5 intent detection: word boundaries and read-only analysis priority
        def intent(query):
            proc = subprocess.run(
                [sys.executable, str(S / "repo-recon.py"), "--repo", str(repo), "--query", query, "--json"],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            return json.loads(proc.stdout)["intent"]

        assert intent("add url prefix support") == "feature", "'­fix' matched inside 'prefix'"
        assert intent("只读分析一下为什么报错") == "analysis"
        assert intent("修复 payment_guard 重复扣款 bug") == "bug"

        # 10.6 uncommitted out-of-scope files must appear in the scope audit
        big.unlink()
        (repo / "src" / "orders" / "stray.py").write_text("x=1\n", encoding="utf-8")
        dirty_report = subprocess.run(
            [sys.executable, str(S / "gen-report.py"), "--repo", str(repo), "--base", base, "--head", "HEAD", "--design", str(design), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        assert "src/orders/stray.py" in json.loads(dirty_report.stdout)["out_of_scope"], json.loads(dirty_report.stdout)["out_of_scope"]

        # 10.7 a dotted directory in Scope Lock matches its children
        (repo / "src" / "orders" / "stray.py").unlink()
        (repo / "packages" / "foo.bar").mkdir(parents=True)
        (repo / "packages" / "foo.bar" / "mod.py").write_text("y=1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "feat: dotted dir"], cwd=repo, check=True, capture_output=True)
        design_data(design, "- **Files to Create:** `packages/foo.bar/`")
        dot_report = subprocess.run(
            [sys.executable, str(S / "gen-report.py"), "--repo", str(repo), "--base", base, "--head", "HEAD", "--design", str(design), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        assert "packages/foo.bar/mod.py" not in json.loads(dot_report.stdout)["out_of_scope"]

        # 10.8 metric log: corrupt lines, negative keep, and the 500-byte budget
        metrics = tdp / "metrics.jsonl"
        base_log = [sys.executable, str(S / "log-metric.py"), "--file", str(metrics), "log", "--repo-mode", "legacy", "--init-d", "D2", "--final-d", "D2", "--init-r", "R2", "--final-r", "R2"]
        assert subprocess.run(base_log, capture_output=True, encoding="utf-8", check=False).returncode == 0
        metrics.write_text(metrics.read_text(encoding="utf-8") * 2 + "{oops\n", encoding="utf-8")
        tail = subprocess.run([sys.executable, str(S / "log-metric.py"), "--file", str(metrics), "tail", "-n", "5"], capture_output=True, text=True, encoding="utf-8", check=False)
        assert tail.returncode == 0 and "Traceback" not in tail.stderr, tail.stderr
        rot = subprocess.run([sys.executable, str(S / "log-metric.py"), "--file", str(metrics), "rotate", "--keep", "-1"], capture_output=True, text=True, encoding="utf-8", check=False)
        assert rot.returncode != 0 and "Traceback" not in rot.stderr and "keep" in rot.stderr, rot.stderr
        cjk = "摩" * 32
        budget = subprocess.run(
            [sys.executable, str(S / "log-metric.py"), "--file", str(tdp / "cjk.jsonl"), "log", "--repo-mode", "legacy",
             "--init-d", "D2", "--final-d", "D3", "--init-r", "R1", "--final-r", "R2",
             "--escalations", "SCOPE_EXPANDED,DESIGN_DEVIATION,NO_CHAR_TEST",
             "--hit-perspectives", "free-form,legacy-compat,minimal-diff",
             "--ruling-count", "3", "--friction-tags", f"{cjk},{cjk},{cjk}"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert budget.returncode == 0, budget.stderr
        emitted = (tdp / "cjk.jsonl").read_text(encoding="utf-8").splitlines()[-1]
        assert len(emitted.encode("utf-8")) <= 500, len(emitted.encode("utf-8"))

        # 10.10 bold-label and numbered Scope Lock lists (real designs use `**新建**：` / `**修改**：`)
        d10 = design_data(design, "### 5.8 Files to Create / Files to Modify（Scope Lock）\n**新建**：`src/new.py`\n**修改（包）**：`packages/foo.bar/`\n1. `src/orders/a.py`")
        assert d10["scope_files"] == ["src/new.py", "packages/foo.bar/", "src/orders/a.py"], d10["scope_files"]

        # 10.11 the path/content separator keeps the untracked digest unambiguous
        # (same repo/HEAD, two untracked layouts whose naive concatenation would collide)
        import importlib.util
        spec = importlib.util.spec_from_file_location("vb_mod", S / "verify-basis.py")
        vb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vb)
        (repo / "ab").write_text("c", encoding="utf-8")
        h_ab = vb.compute_repo_fingerprint(repo, None)["code_hash"]
        (repo / "ab").unlink()
        (repo / "a").write_text("bc", encoding="utf-8")
        h_a = vb.compute_repo_fingerprint(repo, None)["code_hash"]
        (repo / "a").unlink()
        assert h_ab != h_a, "untracked path and content are not separated in the digest"

        # 10.12 intent: inflections still count as bugs; a feature request mentioning 只读 stays a feature
        assert intent("several errors in the retry path") == "bug"
        assert intent("the app crashes on startup") == "bug"
        assert intent("debug the flaky ci pipeline") == "bug"
        assert intent("the debugger shows a wrong value") == "bug"
        assert intent("新增只读态审批面板") == "feature"
        assert intent("read-only review of the crash log") == "analysis"
        assert intent("no code changes: explain the 404 error") == "analysis"
        assert intent("refactor auth module so we can debug") == "refactor"
        assert intent("只读模式下数据错乱，修一下") == "bug"
        assert intent("排查只读模式下的 500") == "analysis"
        assert intent("把日志只读模式改成可写") == "feature"
        assert intent("数据库只读账号写入失败") == "bug"
        assert intent("X 挂了 排查") == "analysis"
        assert intent("add read-only mode for the audit table") == "feature"
        assert intent("update the README read-only section") == "feature"
        assert intent("更新 README 只读 章节") == "feature"
        # Single-char CJK substrings ("加载"/"改动"/"加密") and "不要修改" must not shadow analysis
        assert intent("分析一下为什么加载失败") == "analysis"
        assert intent("分析一下这次改动的影响面") == "analysis"
        assert intent("评估一下加密方案") == "analysis"
        assert intent("只读分析一下为什么报错，不要修改代码") == "analysis"
        # CJK-adjacent ASCII defect keywords must still match, while digits like 5000/500ms must not
        assert intent("处理crash问题") == "bug"
        assert intent("看下error日志") == "bug"
        assert intent("接口返回500了") == "bug"
        assert intent("优化500ms延迟") == "feature"
        assert intent("返回5000条数据") == "feature"

        # 10.17 a glob Scope Lock entry must actually allow its matches (no false OUT-OF-SCOPE)
        repo2 = tdp / "repo-glob"
        (repo2 / "src" / "orders").mkdir(parents=True)
        (repo2 / "src" / "orders" / "a.py").write_text("x = 1\n", encoding="utf-8")
        for cmd in (["init", "-q"], ["config", "user.email", "t@e.com"], ["config", "user.name", "T"], ["add", "-A"], ["commit", "-qm", "init"]):
            subprocess.run(["git", *cmd], cwd=repo2, check=True, capture_output=True)
        glob_base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo2, capture_output=True, text=True).stdout.strip()
        (repo2 / "src" / "orders" / "a.py").write_text("x = 2\n", encoding="utf-8")
        subprocess.run(["git", "commit", "-qam", "edit"], cwd=repo2, check=True, capture_output=True)
        p17 = tdp / "design-glob.md"
        d17 = design_data(p17, "### 5.8 Scope Lock\n- **Files to Modify:** `src/**`")
        assert d17["scope_files"] == ["src/**"], d17["scope_files"]
        glob_report = subprocess.run(
            [sys.executable, str(S / "gen-report.py"), "--repo", str(repo2), "--base", glob_base, "--head", "HEAD", "--design", str(p17), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert glob_report.returncode == 0, glob_report.stderr
        assert json.loads(glob_report.stdout)["out_of_scope"] == [], json.loads(glob_report.stdout)["out_of_scope"]

        # 10.18 glob segments: `src/*` must not cross a `/`, and a bare artifact name is not a dir prefix
        p18 = tdp / "design-glob-strict.md"
        d18 = design_data(p18, "### 5.8 Scope Lock\n- **Files to Modify:** `src/*`")
        assert d18["scope_files"] == ["src/*"], d18["scope_files"]
        strict_report = subprocess.run(
            [sys.executable, str(S / "gen-report.py"), "--repo", str(repo2), "--base", glob_base, "--head", "HEAD", "--design", str(p18), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert strict_report.returncode == 0, strict_report.stderr
        assert "src/orders/a.py" in json.loads(strict_report.stdout)["out_of_scope"], json.loads(strict_report.stdout)["out_of_scope"]

        # 10.18b `?` single-character glob wildcard in Scope Lock
        p18b = tdp / "design-glob-qmark.md"
        d18b = design_data(p18b, "### 5.8 Scope Lock\n- **Files to Modify:** `src/orders/?.py`")
        assert d18b["scope_files"] == ["src/orders/?.py"], d18b["scope_files"]
        qmark_report = subprocess.run(
            [sys.executable, str(S / "gen-report.py"), "--repo", str(repo2), "--base", glob_base, "--head", "HEAD", "--design", str(p18b), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert qmark_report.returncode == 0, qmark_report.stderr
        assert json.loads(qmark_report.stdout)["out_of_scope"] == [], json.loads(qmark_report.stdout)["out_of_scope"]

        # 10.18c `**/` must match zero intermediate directory segments (`src/**/*.py` matches `src/top.py`)
        (repo2 / "src" / "top.py").write_text("y = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "src/top.py"], cwd=repo2, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "add top"], cwd=repo2, check=True, capture_output=True)
        p18c = tdp / "design-glob-zero-dir.md"
        d18c = design_data(p18c, "### 5.8 Scope Lock\n- **Files to Modify:** `src/**/*.py`")
        assert d18c["scope_files"] == ["src/**/*.py"], d18c["scope_files"]
        zero_dir_report = subprocess.run(
            [sys.executable, str(S / "gen-report.py"), "--repo", str(repo2), "--base", glob_base, "--head", "HEAD", "--design", str(p18c), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        assert zero_dir_report.returncode == 0, zero_dir_report.stderr
        assert json.loads(zero_dir_report.stdout)["out_of_scope"] == [], json.loads(zero_dir_report.stdout)["out_of_scope"]

        # 10.19 subsection heading & code fence must close Scope Lock block; short member names must not leak
        d19 = design_data(
            tdp / "design-subsec.md",
            "- **Files to Modify (Scope Lock):** `src/a.py`\n\n### 5.2 Details\nUse `user.id`, `req.body`, `res.data`.\n```python\nx = item.name\n```",
        )
        assert d19["scope_files"] == ["src/a.py"], d19["scope_files"]

        # 10.20 non-dict JSON state file (e.g. `[]` or `null`) must degrade to STALE, never crash
        for bad_json in ("[]", "null"):
            nondict_sf = tdp / f"nondict-{bad_json}.json"
            nondict_sf.write_text(bad_json, encoding="utf-8")
            nd_chk = subprocess.run(
                [sys.executable, str(S / "verify-basis.py"), "check", "--repo", str(repo2), "--state-file", str(nondict_sf)],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            assert nd_chk.returncode == 2 and "STALE" in nd_chk.stdout, (bad_json, nd_chk.returncode, nd_chk.stdout, nd_chk.stderr)
            nd_rep = subprocess.run(
                [sys.executable, str(S / "gen-report.py"), "--repo", str(repo2), "--base", glob_base, "--head", "HEAD", "--state-file", str(nondict_sf), "--json"],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            assert nd_rep.returncode == 0 and json.loads(nd_rep.stdout)["verify_status"] == "STALE", (bad_json, nd_rep.stdout, nd_rep.stderr)

        # 10.15 bare filenames with unusual extensions stay in Scope Lock (no silent drop)
        d15 = design_data(design, "### 5.8 Files to Create / Files to Modify（Scope Lock）\n- **Files to Create:** `src/new.py` `schema.proto` `main.tf` `App.swift`")
        assert d15["scope_files"] == ["src/new.py", "schema.proto", "main.tf", "App.swift"], d15["scope_files"]
        d15c = design_data(tdp / "design-dirs.md", "### 5.8 Scope Lock\n- **Files to Modify:** `src/` `apps/` `Makefile` `Dockerfile`")
        assert d15c["scope_files"] == ["src/", "apps/", "Makefile", "Dockerfile"], d15c["scope_files"]
        d15b = design_data(tdp / "design-tokens.md", "### 5.8 Scope Lock\n- **Files to Modify:** `src/a.py` `config.timeout` `Table.fontSize`")
        assert d15b["scope_files"] == ["src/a.py"], d15b["scope_files"]
        assert any("not treated as file paths" in w for w in d15b["warnings"]), d15b["warnings"]

        # 10.16 brace-expanded scope entries become matchable paths
        d16 = design_data(tdp / "design-brace.md", "### 5.8 Scope Lock\n- **Files to Modify:** `src/{a,b}.ts` `pkg/{x/{p,q}.tsx,y.ts}`")
        assert sorted(d16["scope_files"]) == sorted(["src/a.ts", "src/b.ts", "pkg/x/p.tsx", "pkg/x/q.tsx", "pkg/y.ts"]), d16["scope_files"]

        # 10.13 a non-ASCII uncommitted path must survive the scope audit unmangled
        (repo / "文档").mkdir()
        (repo / "文档" / "方案.md").write_text("z=1\n", encoding="utf-8")
        cjk_report = subprocess.run(
            [sys.executable, str(S / "gen-report.py"), "--repo", str(repo), "--base", base, "--head", "HEAD", "--design", str(design), "--depth", "D2 / R2", "--json"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        assert "文档/方案.md" in json.loads(cjk_report.stdout)["out_of_scope"], json.loads(cjk_report.stdout)["out_of_scope"]
        (repo / "文档" / "方案.md").unlink()
        (repo / "文档").rmdir()

        # 10.14 a design with no parseable Scope Lock must disable the audit loudly
        design_data(design, "No concrete files listed yet.")
        empty_scope = subprocess.run(
            [sys.executable, str(S / "gen-report.py"), "--repo", str(repo), "--base", base, "--head", "HEAD", "--design", str(design), "--depth", "D2 / R2"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        assert "no parseable Scope Lock entries" in empty_scope.stdout, empty_scope.stdout

        # 10.9 skill/doc section-number drift: Decision Log must be referenced by its real number
        tmpl = (PLUGIN_ROOT / "skills" / "save-design" / "design-template.md").read_text(encoding="utf-8")
        decision_no = [ln.split()[1].rstrip(".") for ln in tmpl.splitlines() if ln.startswith("## ") and "Decision Log" in ln]
        assert decision_no, "design template lost its Decision Log section"
        for rel in ("custom/skills/improving-design/SKILL.md", "skills/improving-design/SKILL.md"):
            skill_text = (PLUGIN_ROOT / rel).read_text(encoding="utf-8")
            assert f"Section {decision_no[0]}: Decision Log" in skill_text, f"{rel} must point at Section {decision_no[0]}"
        assert (PLUGIN_ROOT / "custom/skills/improving-design/SKILL.md").read_bytes() == (
            PLUGIN_ROOT / "skills/improving-design/SKILL.md"
        ).read_bytes(), "improving-design: custom/ and skills/ copies drifted"

        # 10.21 bold-labelled path bullets stay inside Scope Lock (`- **订单**: `x.py`` is an entry,
        #      while a bold bullet carrying no path (`- **Key Interfaces:**`) still ends the block
        d21 = design_data(
            tdp / "design-bold-bullets.md",
            "- **Files to Modify (Scope Lock):**\n"
            "- **订单**: `src/order.py`\n"
            "- **权限**: `src/perm.py`\n"
            "  - **子模块**: `src/sub/mod.py`\n"
            "- **Key Interfaces:** `ChargeResult`\n",
        )
        assert d21["scope_files"] == ["src/order.py", "src/perm.py", "src/sub/mod.py"], d21["scope_files"]
        # the bullet that closes the block is the next template section, not a Scope Lock entry:
        # its identifiers must not spray into the aggregate "not treated as file paths" warning.
        d21b = design_data(
            tdp / "design-bold-keys.md",
            "- **Files to Modify (Scope Lock):** `src/a.py`\n"
            "- **Key Interfaces / Data Contracts / State Transitions:** `OrderService.charge()` returns `ChargeResult`\n",
        )
        assert d21b["scope_files"] == ["src/a.py"], d21b["scope_files"]
        assert not [w for w in d21b["warnings"] if "not treated as file paths" in w], d21b["warnings"]

        # 10.22 a fenced file list inside the Scope Lock area is parsed (the fence must not close the block)
        d22 = design_data(
            tdp / "design-fenced-scope.md",
            "- **Files to Modify (Scope Lock):**\n```text\n`src/a.py`\n`src/b.py`\n```\n"
            "### 5.2 Details\nExample call: `x.y()`\n",
        )
        assert d22["scope_files"] == ["src/a.py", "src/b.py"], d22["scope_files"]

        # 10.23 an unclosed fence must be named as the cause of a "missing required section" error
        p23 = tdp / "design-unclosed.md"
        p23.write_text(
            head_tpl.format(h="0" * 16) + doc_prefix
            + "- **Files to Modify (Scope Lock):** `src/a.py`\n```python\nx = 1\n" + doc_suffix,
            encoding="utf-8",
        )
        r23 = json.loads(subprocess.run(
            [sys.executable, str(S / "check-design.py"), str(p23), "--json"],
            capture_output=True, text=True, encoding="utf-8", check=False,
        ).stdout)
        assert r23["ok"] is False, r23["errors"]
        assert any("Unclosed code fence" in w and "ignored" in w for w in r23["warnings"]), r23["warnings"]
    print("OK: script hardening (fences, scope parsing, corrupt state, fingerprint, intent, dirty worktree, dotted dirs, metrics, drift) passed")


def main() -> int:
    check_json_files()
    check_skills_frontmatter()
    check_no_external_namespace()
    check_patches()
    check_hooks()
    check_pi_extension()
    check_codex_adaptation()
    check_plan_b_evolution()
    check_dsh_fusion_tools()
    check_script_hardening()
    print("=== ALL STANDALONE CHECKS PASSED ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
