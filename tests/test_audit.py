"""Regression tests for EchoBack audit CLI, explicit reflect, and structure routing.

All tests isolate HOME/USERPROFILE and PRESSURE_REPAIR_RULES_FILE to temporary
directories. CI requires zero skips, so none are used here.
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from typing import Optional


REPO_ROOT = Path(__file__).resolve().parents[1]
# Pinned main baseline at branch creation. Never use mutable HEAD here: committing
# forbidden changes onto the feature branch must NOT make "unmodified" pass.
BASELINE_COMMIT = "6cc6572809981a0146ef12a8a1372fc9fa73413a"
SCRIPT_PATH = REPO_ROOT / "skills" / "echoback" / "scripts" / "repair_rules.py"
HELPER_COPIES = (
    "skills/echoback/scripts/repair_rules.py",
    "adapters/workbuddy/skills/echoback/scripts/repair_rules.py",
    "adapters/antigravity/skills/echoback/scripts/repair_rules.py",
    "adapters/dsh/skill/echoback/scripts/repair_rules.py",
)
SKILL_PATHS = (
    "skills/echoback/SKILL.md",
    "adapters/antigravity/skills/echoback/SKILL.md",
    "adapters/dsh/skill/echoback/SKILL.md",
    "adapters/workbuddy/skills/echoback/SKILL.md",
)
NOW = "2026-12-31T00:00:00Z"
DAY = "2026-12-30T00:00:00Z"
OLD_DAY = "2026-01-01T00:00:00Z"

EXPECTED_PUBLIC_RULE_KEYS = {
    "id", "project_id", "project_name", "when", "then", "status", "scope", "risk",
    "created_at", "updated_at", "origin", "source", "seen_count", "always",
    "reinforce_count", "hits", "tags", "file_globs", "supersedes",
    "last_triggered_at",
}
EXPECTED_SYMBOLIC_ACTIONS = {
    "review_candidates",
    "review_rules",
    "review_scope",
    "complete_when",
    "review_metadata",
    "review_tags",
    "review_file_globs",
    "review_supersedes",
    "review_disable",
    "review_merge",
}


def _load_repair_rules():
    import importlib.util

    spec = importlib.util.spec_from_file_location("echoback_audit_rr", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RR = _load_repair_rules()


def _normalize_newlines_bytes(payload: bytes) -> bytes:
    """Normalize CRLF and lone CR to LF so comparisons ignore checkout EOL."""
    return payload.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


class AuditRulesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved_env = os.environ.copy()
        self._temp = tempfile.TemporaryDirectory()
        root = Path(self._temp.name)
        self.home = root / "home"
        self.home.mkdir()
        self.project_a = root / "project-a"
        self.project_b = root / "project-b"
        (self.project_a / ".git").mkdir(parents=True)
        (self.project_b / ".git").mkdir(parents=True)

        for key in (
            "PRESSURE_REPAIR_RULES_FILE",
            "PLUGIN_DATA",
            "CLAUDE_PLUGIN_DATA",
            "CODEX_HOME",
            "PLUGIN_ROOT",
            "CLAUDE_PLUGIN_ROOT",
            "CODEBUDDY_PLUGIN_ROOT",
        ):
            os.environ.pop(key, None)
        os.environ["HOME"] = str(self.home)
        os.environ["USERPROFILE"] = str(self.home)
        os.environ["HOMEDRIVE"] = self.home.drive or "C:"
        os.environ["HOMEPATH"] = str(self.home)[len(self.home.drive):] or "\\"
        self.store_path = self.home / "store" / "rules.json"
        os.environ["PRESSURE_REPAIR_RULES_FILE"] = str(self.store_path)

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._saved_env)
        self._temp.cleanup()

    # --- Helpers --------------------------------------------------------

    def run_main(self, args: list[str]) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = RR.main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def make_rule(
        self,
        rid: str,
        *,
        when: Optional[str] = None,
        then: Optional[str] = None,
        status: str = "on",
        project: Optional[Path] = None,
        scope: str = "project",
        created_at: str = DAY,
        updated_at: str = DAY,
        **extra,
    ) -> dict:
        proj = project or self.project_a
        rule = {
            "id": rid,
            "project_id": RR.project_ids(str(proj))[0],
            "project_name": proj.name,
            "when": when if when is not None else f"when handling {rid} workflow",
            "then": then if then is not None else f"distinct action {rid}",
            "status": status,
            "scope": scope,
            "created_at": created_at,
            "updated_at": updated_at,
            "origin": "user",
            "source": "user",
            "seen_count": 1,
            "always": False,
            "reinforce_count": 1,
            "hits": 1,
        }
        rule.update(extra)
        return rule

    def seed_store(self, rules: list[dict], version: int = 1) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self.store_path.write_text(
            json.dumps({"version": version, "rules": rules}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def audit(self, **kwargs) -> dict:
        kwargs.setdefault("now", NOW)
        return RR.audit_report(str(self.project_a), **kwargs)

    def findings_by_code(self, report: dict, code: str) -> list[dict]:
        return [f for f in report["findings"] if f["code"] == code]

    # --- Basic CLI contract, read-only guarantees ----------------------

    def test_clean_store_has_no_findings_and_exit_zero(self) -> None:
        self.seed_store([
            self.make_rule("rule-clean1", last_triggered_at=DAY),
            self.make_rule("rule-clean2", scope="global", last_triggered_at=DAY),
        ])
        report = self.audit()
        self.assertTrue(report["ok"])
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["summary"]["findings"], 0)
        self.assertEqual(report["summary"]["by_severity"], {"warning": 0, "info": 0})
        self.assertEqual(report["summary"]["by_code"], {})
        self.assertEqual(report["summary"]["total"], 2)
        self.assertEqual(report["summary"]["scopes"], {"project": 1, "global": 1})

        code, out, err = self.run_main(["audit", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        self.assertIn("EchoBack rule hygiene audit", out)
        self.assertIn("No hygiene findings in the audited scope.", out)
        self.assertFalse(out.lstrip().startswith("{"))

        code, out, err = self.run_main(["audit", "--project", str(self.project_a), "--json"])
        self.assertEqual(code, 0, err)
        parsed = json.loads(out)
        self.assertEqual(parsed["summary"]["findings"], 0)
        self.assertEqual(set(parsed), {
            "ok", "project", "store", "show_all", "thresholds",
            "summary", "findings", "guidance",
        })
        self.assertEqual(set(parsed["summary"]), {
            "total", "store_total", "counts", "scopes",
            "findings", "by_severity", "by_code",
        })

    def test_missing_store_not_created_and_parent_dir_not_created(self) -> None:
        self.assertFalse(self.store_path.exists())
        self.assertFalse(self.store_path.parent.exists())
        code, out, err = self.run_main(["audit", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        self.assertIn("exists=no", out)
        self.assertFalse(self.store_path.exists())
        self.assertFalse(self.store_path.parent.exists())

        code, out, err = self.run_main(["audit", "--project", str(self.project_a), "--json"])
        self.assertEqual(code, 0, err)
        parsed = json.loads(out)
        self.assertFalse(parsed["store"]["exists"])
        self.assertEqual(parsed["summary"]["store_total"], 0)
        self.assertFalse(self.store_path.parent.exists())

    def test_strict_zero_writes_no_locks_no_logs_no_legacy_migration(self) -> None:
        os.environ.pop("PRESSURE_REPAIR_RULES_FILE", None)
        self.assertEqual(RR._store_location()[1], "default")
        home_store = Path.home() / ".echoback" / "rules.json"
        self.assertTrue(str(home_store).startswith(str(self.home)))
        home_store.parent.mkdir(parents=True)
        home_store.write_text(
            json.dumps({
                "version": 1,
                "rules": [
                    self.make_rule("rule-dup-a", when="same trigger", then="same action", hits=0, created_at=OLD_DAY),
                    self.make_rule("rule-dup-b", when="same trigger", then="same action", hits=0, created_at=OLD_DAY),
                    self.make_rule("rule-oldcand", when="", then="stale pending thing", status="suggested", created_at=OLD_DAY),
                ],
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        before_bytes = home_store.read_bytes()
        before_mtime = home_store.stat().st_mtime_ns

        legacy_dir = self.home / "legacy-sandbox"
        legacy_dir.mkdir()
        legacy_store = legacy_dir / "rules.json"
        legacy_store.write_text(
            json.dumps({"version": 1, "rules": [self.make_rule("rule-legacy")]}),
            encoding="utf-8",
        )
        legacy_before = legacy_store.read_bytes()
        os.environ["CLAUDE_PLUGIN_DATA"] = str(legacy_dir)

        for args in (
            ["audit", "--project", str(self.project_a)],
            ["audit", "--project", str(self.project_a), "--json"],
            ["audit", "--project", str(self.project_a), "--json", "--all"],
        ):
            code, out, err = self.run_main(args)
            self.assertEqual(code, 0, err)
            self.assertTrue(out)
            self.assertGreater(json.loads(out)["summary"]["findings"] if "--json" in args else 1, 0)

        self.assertEqual(home_store.read_bytes(), before_bytes)
        self.assertEqual(home_store.stat().st_mtime_ns, before_mtime)
        self.assertEqual(legacy_store.read_bytes(), legacy_before)
        self.assertFalse((legacy_dir / "rules.json.migrated").exists())
        entries = sorted(p.name for p in home_store.parent.iterdir())
        self.assertEqual(entries, ["rules.json"])
        self.assertFalse((home_store.parent / "injection.log").exists())
        self.assertFalse((home_store.parent / "session-mutes.json").exists())

    def test_exit_code_zero_even_with_warnings_and_info(self) -> None:
        self.seed_store([
            self.make_rule("rule-warn", when="", then="missing trigger", supersedes="rule-missing", created_at=OLD_DAY, last_triggered_at=OLD_DAY),
            self.make_rule("rule-info", status="suggested", when="", then="old candidate", created_at=OLD_DAY),
        ])
        for extra in ([], ["--json"]):
            code, out, err = self.run_main(["audit", "--project", str(self.project_a), *extra])
            self.assertEqual(code, 0, err)
            self.assertNotIn('"error"', err)
        report = self.audit()
        self.assertGreater(report["summary"]["by_severity"]["warning"], 0)
        self.assertGreater(report["summary"]["by_severity"]["info"], 0)

    def test_corrupt_or_unsupported_store_exits_nonzero_and_untouched(self) -> None:
        bad_payloads = [
            "{ not valid json",
            "[]",
            '{"version": 1, "rules": "nope"}',
            '{"version": 1, "rules": [{"id": "rule-x"}]}',
            json.dumps({"version": 1, "rules": [dict(self.make_rule("rule-x"), when=123)]}),
            json.dumps({"version": 1, "rules": [dict(self.make_rule("rule-x"), status="weird")]}),
            json.dumps({"version": 1, "rules": [dict(self.make_rule("rule-x"), scope="team")]}),
            '{"version": 2, "rules": []}',
            '{"version": "1", "rules": []}',
            '{"version": 1, "rules": [], "extra": NaN}',
        ]
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        for payload in bad_payloads:
            with self.subTest(payload=payload[:40]):
                self.store_path.write_text(payload, encoding="utf-8")
                for extra in ([], ["--json"]):
                    code, out, err = self.run_main(["audit", "--project", str(self.project_a), *extra])
                    self.assertNotEqual(code, 0)
                    self.assertEqual(out, "")
                    self.assertIn("error", err)
                self.assertEqual(self.store_path.read_text(encoding="utf-8"), payload)
                self.assertFalse(Path(str(self.store_path) + ".lock").exists())

    def test_invalid_thresholds_and_arguments_exit_nonzero(self) -> None:
        self.seed_store([])
        rule_error_args = [
            ["--candidate-days", "-1"],
            ["--stale-days", "-5"],
            ["--zero-hits-days", "-1"],
            ["--max-rules", "0"],
            ["--similarity", "0"],
            ["--similarity", "-0.2"],
            ["--similarity", "1.5"],
            ["--similarity", "nan"],
            ["--similarity", "inf"],
            ["--now", "not-a-date"],
            ["--now", ""],
        ]
        for extra in rule_error_args:
            with self.subTest(extra=extra):
                code, out, err = self.run_main(["audit", "--project", str(self.project_a), *extra])
                self.assertEqual(code, 1)
                self.assertEqual(out, "")
                self.assertIn("error", err)

        for extra in (["--candidate-days", "abc"], ["--unknown-flag"]):
            with self.subTest(extra=extra):
                with self.assertRaises(SystemExit) as ctx:
                    self.run_main(["audit", *extra])
                self.assertEqual(ctx.exception.code, 2)

        # Programmatic type guards reject booleans too.
        for kwargs in (
            {"candidate_days": True},
            {"stale_days": False},
            {"similarity": True},
            {"max_rules": 0},
            {"now": ""},
            {"now": 123},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(RR.RuleError):
                    self.audit(**kwargs)

    # --- Candidate queue & candidate aging ------------------------------

    def test_candidate_queue_near_limit_and_full_and_global_counting(self) -> None:
        for count in (0, 3):
            with self.subTest(count=count):
                rules = [
                    self.make_rule(f"rule-cand{i}", status="suggested", when="", created_at=DAY)
                    for i in range(count)
                ]
                self.seed_store(rules)
                report = self.audit()
                self.assertEqual(self.findings_by_code(report, "candidate_queue_near_limit"), [])
                self.assertEqual(self.findings_by_code(report, "candidate_queue_full"), [])

        rules = [
            self.make_rule(f"rule-cand{i}", status="suggested", when="", created_at=DAY, scope="global" if i == 0 else "project")
            for i in range(4)
        ]
        self.seed_store(rules)
        near = self.audit()
        near_findings = self.findings_by_code(near, "candidate_queue_near_limit")
        self.assertEqual(len(near_findings), 1)
        self.assertEqual(near_findings[0]["severity"], "info")
        self.assertEqual(near_findings[0]["suggested_action"], "review_candidates")
        self.assertEqual(near_findings[0]["rule_ids"], sorted(r["id"] for r in rules))

        rules.append(self.make_rule("rule-cand4", status="suggested", when="", created_at=DAY))
        self.seed_store(rules)
        full = self.audit()
        full_findings = self.findings_by_code(full, "candidate_queue_full")
        self.assertEqual(len(full_findings), 1)
        self.assertEqual(full_findings[0]["severity"], "warning")
        self.assertEqual(len(full_findings[0]["rule_ids"]), 5)
        self.assertEqual(self.findings_by_code(full, "candidate_queue_near_limit"), [])

    def test_stale_candidate_threshold_boundary_and_future_guard(self) -> None:
        rules = [
            self.make_rule("rule-exact7", status="suggested", when="ctx", then="act a", created_at="2026-12-24T00:00:00Z"),
            self.make_rule("rule-under7", status="suggested", when="ctx", then="act b", created_at="2026-12-24T01:00:00Z"),
            self.make_rule("rule-future", status="suggested", when="ctx", then="act c", created_at="2027-01-05T00:00:00Z"),
        ]
        self.seed_store(rules)
        default_report = self.audit()
        stale_ids = [f["rule_ids"][0] for f in self.findings_by_code(default_report, "stale_candidate")]
        self.assertEqual(stale_ids, ["rule-exact7"])

        wider = self.audit(candidate_days=30)
        self.assertEqual(self.findings_by_code(wider, "stale_candidate"), [])
        zero_threshold = self.audit(candidate_days=0)
        zero_ids = {f["rule_ids"][0] for f in self.findings_by_code(zero_threshold, "stale_candidate")}
        self.assertEqual(zero_ids, {"rule-exact7", "rule-under7"})

    # --- Stale / zero-hit active rules ----------------------------------

    def test_missing_or_null_last_triggered_never_counts_as_stale(self) -> None:
        r_missing = self.make_rule("rule-nolast", created_at=OLD_DAY, hits=5)
        r_null = self.make_rule("rule-nulllast", created_at=OLD_DAY, hits=5, last_triggered_at=None)
        r_old = self.make_rule("rule-oldlast", created_at=OLD_DAY, hits=5, last_triggered_at=OLD_DAY)
        r_recent = self.make_rule("rule-recentlast", created_at=OLD_DAY, hits=5, last_triggered_at="2026-12-30T12:00:00Z")
        r_future = self.make_rule("rule-futurelast", created_at=OLD_DAY, hits=5, last_triggered_at="2027-02-01T00:00:00Z")
        self.seed_store([r_missing, r_null, r_old, r_recent, r_future])

        report = self.audit()
        stale = self.findings_by_code(report, "stale_active_rule")
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["rule_ids"], ["rule-oldlast"])
        self.assertEqual(stale[0]["severity"], "info")
        self.assertEqual(stale[0]["suggested_action"], "review_disable")
        self.assertEqual(self.findings_by_code(report, "never_triggered_active"), [])

    def test_superseded_active_rules_skipped_and_always_redline_caveat(self) -> None:
        old_shadowed = self.make_rule("rule-shadowed", hits=0, created_at=OLD_DAY, last_triggered_at=OLD_DAY)
        old_live = self.make_rule("rule-live-old", hits=0, created_at=OLD_DAY, last_triggered_at=OLD_DAY)
        redline = self.make_rule("rule-redline", hits=0, created_at=OLD_DAY, last_triggered_at=OLD_DAY, always=True)
        replacement = self.make_rule("rule-repl", supersedes="rule-shadowed", hits=5, created_at=DAY, last_triggered_at=DAY)
        self.seed_store([old_shadowed, old_live, redline, replacement])

        report = self.audit()
        stale_ids = {f["rule_ids"][0] for f in self.findings_by_code(report, "stale_active_rule")}
        zero_ids = {f["rule_ids"][0] for f in self.findings_by_code(report, "never_triggered_active")}
        self.assertNotIn("rule-shadowed", stale_ids | zero_ids)
        self.assertIn("rule-live-old", stale_ids & zero_ids)
        self.assertIn("rule-redline", stale_ids & zero_ids)

        for f in report["findings"]:
            if f["rule_ids"] == ["rule-redline"]:
                self.assertEqual(f["severity"], "info")
                self.assertIn("always=true", f["message"])

    def test_never_triggered_zero_hit_conditions(self) -> None:
        recently_triggered = self.make_rule(
            "rule-recent", hits=0, created_at=OLD_DAY, last_triggered_at="2026-12-29T00:00:00Z"
        )
        too_new = self.make_rule("rule-new", hits=0, created_at="2026-12-25T00:00:00Z")
        has_hits = self.make_rule("rule-hits", hits=3, created_at=OLD_DAY)
        zero_hits_old = self.make_rule("rule-zero", hits=0, created_at=OLD_DAY)
        self.seed_store([recently_triggered, too_new, has_hits, zero_hits_old])

        report = self.audit()
        ids = {f["rule_ids"][0] for f in self.findings_by_code(report, "never_triggered_active")}
        self.assertEqual(ids, {"rule-zero"})

        custom = self.audit(zero_hits_days=5)
        custom_ids = {f["rule_ids"][0] for f in self.findings_by_code(custom, "never_triggered_active")}
        self.assertEqual(custom_ids, {"rule-new", "rule-zero"})

    # --- Duplicates & similarity guards ---------------------------------

    def test_exact_and_near_duplicates_and_opposite_signature_guards(self) -> None:
        exact_a = self.make_rule("rule-ex-a", when="Same Trigger", then="Keep API Stable")
        exact_b = self.make_rule("rule-ex-b", when="same trigger", then="keep api stable", status="suggested")
        near_a = self.make_rule("rule-nr-a", when="when editing python files", then="always run pytest before committing code changes")
        near_b = self.make_rule("rule-nr-b", when="when editing python files", then="always run pytest before committing code edits")
        pos = self.make_rule("rule-pos", when="use tabs for indentation", then="use tabs for indentation")
        neg = self.make_rule("rule-neg", when="never use tabs for indentation", then="never use tabs for indentation")
        num3 = self.make_rule("rule-num3", when="when running tests", then="retry at most 3 times on failure")
        num5 = self.make_rule("rule-num5", when="when running tests", then="retry at most 5 times on failure")
        dismissed_dup = self.make_rule("rule-dis", when="Same Trigger", then="Keep API Stable", status="dismissed")
        off_dup = self.make_rule("rule-off", when="Same Trigger", then="Keep API Stable", status="off")
        self.seed_store([exact_a, exact_b, near_a, near_b, pos, neg, num3, num5, dismissed_dup, off_dup])

        # Sanity-check why the signature guard matters: raw text similarity is 1.0.
        self.assertAlmostEqual(RR.rule_similarity(pos, neg), 1.0, places=9)
        self.assertAlmostEqual(RR.rule_similarity(num3, num5), 1.0, places=9)

        report = self.audit()
        exact_findings = self.findings_by_code(report, "duplicate_rules")
        self.assertEqual(len(exact_findings), 1)
        self.assertEqual(exact_findings[0]["rule_ids"], ["rule-ex-a", "rule-ex-b"])
        self.assertEqual(exact_findings[0]["severity"], "warning")
        self.assertEqual(exact_findings[0]["suggested_action"], "review_merge")

        near_findings = self.findings_by_code(report, "near_duplicate_rules")
        self.assertEqual(len(near_findings), 1)
        self.assertEqual(near_findings[0]["rule_ids"], ["rule-nr-a", "rule-nr-b"])
        self.assertEqual(near_findings[0]["severity"], "info")
        self.assertEqual(near_findings[0]["suggested_action"], "review_merge")

    def test_duplicate_similarity_threshold_and_same_rule_kind_or_branch(self) -> None:
        zh_a = self.make_rule("rule-zh-a", when="", then="以后写 SQL 时不要拼接字符串，必须参数化查询")
        zh_b = self.make_rule("rule-zh-b", when="", then="以后写 SQL 的时候不要拼接字符串，必须参数化")
        # Avoid missing_when info noise from affecting duplicate assertions; filter by code anyway.
        self.seed_store([zh_a, zh_b])
        sim = RR.rule_similarity(zh_a, zh_b)
        self.assertGreater(sim, 0.8)
        self.assertLess(sim, 0.85)

        default_report = self.audit()
        self.assertEqual(self.findings_by_code(default_report, "near_duplicate_rules"), [])
        lowered = self.audit(similarity=0.8)
        self.assertEqual(len(self.findings_by_code(lowered, "near_duplicate_rules")), 1)

        # _same_rule_kind (sim >= 0.9 and same signature) still catches a 0.905 pair
        # even when --similarity is raised to 0.95.
        nr_a = self.make_rule("rule-k1", when="when editing python files", then="always run pytest before committing code changes")
        nr_b = self.make_rule("rule-k2", when="when editing python files", then="always run pytest before committing code edits")
        self.seed_store([nr_a, nr_b])
        self.assertTrue(RR._same_rule_kind(nr_a, nr_b))
        self.assertLess(RR.rule_similarity(nr_a, nr_b), 0.95)
        high_threshold = self.audit(similarity=0.95)
        self.assertEqual(len(self.findings_by_code(high_threshold, "near_duplicate_rules")), 1)

    def test_audit_similarity_cache_matches_rule_similarity_exactly(self) -> None:
        samples = [
            self.make_rule("rule-a", when="when a", then="do something"),
            self.make_rule("rule-b", when="when a", then="do something!"),
            self.make_rule("rule-c", when="", then="do something completely different and much longer than before"),
            self.make_rule("rule-d", when="same", then="same"),
            self.make_rule("rule-e", when="编辑代码", then="修改前保留已验证的段落内容"),
            self.make_rule("rule-f", when="", then="修改前保留已验证的段落内容"),
        ]
        cache = {}
        for i, left in enumerate(samples):
            for right in samples[i:]:
                self.assertEqual(
                    RR._audit_similarity_pair(left, right, cache),
                    RR.rule_similarity(left, right),
                )

    def test_cross_project_rules_only_compared_with_all(self) -> None:
        a = self.make_rule("rule-pa", when="same trigger", then="same action", project=self.project_a)
        b = self.make_rule("rule-pb", when="same trigger", then="same action", project=self.project_b)
        g = self.make_rule("rule-glob", when="global trigger", then="global action", scope="global", project=self.project_b)
        self.seed_store([a, b, g])

        local = self.audit()
        self.assertEqual(local["summary"]["total"], 2)
        self.assertEqual(local["summary"]["store_total"], 3)
        self.assertEqual(self.findings_by_code(local, "duplicate_rules"), [])

        across = self.audit(show_all=True)
        self.assertEqual(across["summary"]["total"], 3)
        dup_ids = [f["rule_ids"] for f in self.findings_by_code(across, "duplicate_rules")]
        self.assertEqual(dup_ids, [["rule-pa", "rule-pb"]])

    # --- Supersedes links -------------------------------------------------

    @mock.patch.object(RR.sys, "platform", "linux")
    def test_supersedes_all_link_hygiene_cases(self, _platform=None) -> None:
        # Explicit non-macOS context: this method asserts exact "none" and
        # cross-project inapplicable_supersedes_target warnings (no macOS aliases).
        target_off = self.make_rule("rule-target-off", status="off")
        target_sugg = self.make_rule("rule-target-sugg", status="suggested")
        target_other_proj = self.make_rule("rule-target-b", project=self.project_b)
        target_global = self.make_rule("rule-target-g", scope="global")
        target_ok = self.make_rule("rule-target-ok")

        r_missing = self.make_rule("rule-sup-missing", supersedes="rule-doesnotexist", last_triggered_at=DAY)
        r_self = self.make_rule("rule-sup-self", last_triggered_at=DAY)
        r_self["supersedes"] = r_self["id"]
        r_off = self.make_rule("rule-sup-off", supersedes="rule-target-off")
        r_sugg = self.make_rule("rule-sup-sugg", supersedes="rule-target-sugg")
        r_cross = self.make_rule("rule-sup-cross", supersedes="rule-target-b")
        r_partial = self.make_rule("rule-sup-partial", supersedes="rule-target-g")
        r_ok = self.make_rule("rule-sup-ok", supersedes="rule-target-ok")

        self.seed_store([
            target_off, target_sugg, target_other_proj, target_global, target_ok,
            r_missing, r_self, r_off, r_sugg, r_cross, r_partial, r_ok,
        ])
        report = self.audit()

        by_code = lambda code: self.findings_by_code(report, code)
        self.assertEqual(by_code("broken_supersedes")[0]["rule_ids"], ["rule-sup-missing"])
        self.assertEqual(by_code("broken_supersedes")[0]["severity"], "warning")
        self.assertEqual(by_code("self_supersedes")[0]["rule_ids"], ["rule-sup-self"])
        self.assertEqual(by_code("self_supersedes")[0]["severity"], "warning")

        inactive_targets = sorted(f["rule_ids"][1] for f in by_code("inactive_supersedes_target"))
        self.assertEqual(inactive_targets, ["rule-target-off", "rule-target-sugg"])
        self.assertEqual(by_code("inapplicable_supersedes_target")[0]["rule_ids"], ["rule-sup-cross", "rule-target-b"])
        self.assertEqual(by_code("partial_supersedes_scope")[0]["rule_ids"], ["rule-sup-partial", "rule-target-g"])

        for f in report["findings"]:
            if f["suggested_action"] == "review_supersedes":
                self.assertNotIn("rule-sup-ok", f["rule_ids"])

    # --- Shape, scope, metadata, tags/globs, size -------------------------

    def test_missing_when_severities_and_dismissed_skipped(self) -> None:
        self.seed_store([
            self.make_rule("rule-mw-on", when="", status="on", last_triggered_at=DAY),
            self.make_rule("rule-mw-off", when="   ", status="off"),
            self.make_rule("rule-mw-sugg", when="", status="suggested"),
            self.make_rule("rule-mw-dis", when="", status="dismissed"),
        ])
        report = self.audit()
        mw = self.findings_by_code(report, "missing_when")
        self.assertEqual(len(mw), 3)
        by_id = {f["rule_ids"][0]: f for f in mw}
        self.assertEqual(by_id["rule-mw-on"]["severity"], "warning")
        self.assertEqual(by_id["rule-mw-off"]["severity"], "warning")
        self.assertEqual(by_id["rule-mw-sugg"]["severity"], "info")
        for f in mw:
            self.assertEqual(f["suggested_action"], "complete_when")

    def test_legacy_scope_and_blank_project_identifiers_never_rewritten(self) -> None:
        legacy = self.make_rule("rule-legacy", last_triggered_at=DAY)
        del legacy["scope"]
        blank_pid = self.make_rule("rule-blankpid", project_id="", last_triggered_at=DAY)
        blank_pname = self.make_rule("rule-blankpname", project_name="", last_triggered_at=DAY)
        glob_origin = self.make_rule("rule-gorigin", scope="global", project_id="proj-otherorig", last_triggered_at=DAY)
        self.seed_store([legacy, blank_pid, blank_pname, glob_origin])

        report = self.audit()
        legacy_f = self.findings_by_code(report, "legacy_implicit_scope")
        self.assertEqual(len(legacy_f), 1)
        self.assertEqual(legacy_f[0]["rule_ids"], ["rule-legacy"])
        self.assertEqual(legacy_f[0]["severity"], "info")

        mismatch_ids = {f["rule_ids"][0] for f in self.findings_by_code(report, "scope_project_mismatch")}
        self.assertEqual(mismatch_ids, {"rule-blankpid", "rule-blankpname"})

        raw_after = json.loads(self.store_path.read_text(encoding="utf-8"))
        legacy_after = next(r for r in raw_after["rules"] if r["id"] == "rule-legacy")
        self.assertNotIn("scope", legacy_after)

    def test_invalid_metadata_detection_and_valid_coercions_ignored(self) -> None:
        self.seed_store([
            self.make_rule("rule-m1", tags="test", last_triggered_at=DAY),
            self.make_rule("rule-m2", tags=["ok", "  "], last_triggered_at=DAY),
            self.make_rule("rule-m3", file_globs=[123], last_triggered_at=DAY),
            self.make_rule("rule-m4", supersedes="   ", last_triggered_at=DAY),
            self.make_rule("rule-m5", last_triggered_at="yesterday", hits=0, created_at=OLD_DAY),
            self.make_rule("rule-m6", last_triggered_at="", hits=0, created_at=OLD_DAY),
            self.make_rule("rule-m7", created_at="bad-date", last_triggered_at=DAY),
            self.make_rule("rule-m8", hits=-1, last_triggered_at=DAY),
            self.make_rule("rule-m9", reinforce_count=True, last_triggered_at=DAY),
            self.make_rule("rule-mmulti", tags="bad", hits=-2, last_triggered_at=DAY),
            self.make_rule("rule-validstr", hits="2", seen_count="3", reinforce_count="1", last_triggered_at=DAY),
        ])
        report = self.audit()
        meta = self.findings_by_code(report, "invalid_metadata")
        ids = [f["rule_ids"][0] for f in meta]
        self.assertEqual(
            sorted(ids),
            ["rule-m1", "rule-m2", "rule-m3", "rule-m4", "rule-m5", "rule-m6",
             "rule-m7", "rule-m8", "rule-m9", "rule-mmulti"],
        )
        self.assertNotIn("rule-validstr", ids)
        multi = next(f for f in meta if f["rule_ids"] == ["rule-mmulti"])
        self.assertIn("tags is not a list", multi["message"])
        self.assertIn("hits", multi["message"])
        # Unparseable last_triggered_at must never be turned into "stale" or "no recent trigger".
        codes_for = lambda rid: {f["code"] for f in report["findings"] if rid in f["rule_ids"]}
        self.assertEqual(codes_for("rule-m5"), {"invalid_metadata"})
        self.assertEqual(codes_for("rule-m6"), {"invalid_metadata"})
        # hits=-1 is NOT 0 hits, so zero-hit finding must not be emitted.
        self.assertEqual(codes_for("rule-m8"), {"invalid_metadata"})

    def test_invalid_metadata_never_drives_zero_hit_or_stale_inference(self) -> None:
        rules = []
        # Rules 0..6 have invalid hits and valid recent last_triggered_at (only invalid_metadata expected).
        invalid_hits_cases = [
            ("rule-h0", -1),
            ("rule-h1", "-1"),
            ("rule-h2", True),
            ("rule-h3", "abc"),
            ("rule-h4", -1.5),
            ("rule-h5", None),
            ("rule-h6", []),
        ]
        for rid, value in invalid_hits_cases:
            rules.append(self.make_rule(rid, hits=value, last_triggered_at=DAY, created_at=OLD_DAY))
        # Invalid hits with old valid last_triggered_at: stale from valid timestamp is fine, zero-hit is not.
        rules.append(self.make_rule("rule-h-old", hits="-1", last_triggered_at=OLD_DAY, created_at=OLD_DAY))
        # Invalid last_triggered_at with hits=0: neither stale nor zero-hit may be emitted.
        for idx, value in enumerate(("yesterday", "2026-13-40T99:99:99Z", "", 12345, ["2026-01-01"])):
            rules.append(self.make_rule(f"rule-l{idx}", last_triggered_at=value, hits=0, created_at=OLD_DAY))
        # Invalid created_at with hits=0: zero-hit must not be emitted.
        rules.append(self.make_rule("rule-c-bad", created_at="unknown", hits=0))
        # Healthy control with genuinely zero hits and old age: both fire.
        rules.append(self.make_rule("rule-ok-zero", hits=0, created_at=OLD_DAY, last_triggered_at=OLD_DAY))
        self.seed_store(rules)

        report = self.audit()
        tracked_codes = {"invalid_metadata", "never_triggered_active", "stale_active_rule"}
        codes_for = lambda rid: {
            f["code"] for f in report["findings"]
            if rid in f["rule_ids"] and f["code"] in tracked_codes
        }
        for rid, _ in invalid_hits_cases:
            self.assertIn("invalid_metadata", codes_for(rid), rid)
            self.assertNotIn("never_triggered_active", codes_for(rid), rid)
            self.assertNotIn("stale_active_rule", codes_for(rid), rid)
        self.assertIn("invalid_metadata", codes_for("rule-h-old"))
        self.assertNotIn("never_triggered_active", codes_for("rule-h-old"))
        self.assertIn("stale_active_rule", codes_for("rule-h-old"))
        for idx in range(5):
            self.assertEqual(codes_for(f"rule-l{idx}"), {"invalid_metadata"})
        self.assertEqual(codes_for("rule-c-bad"), {"invalid_metadata"})
        self.assertIn("never_triggered_active", codes_for("rule-ok-zero"))
        self.assertIn("stale_active_rule", codes_for("rule-ok-zero"))

    def test_duplicate_tags_globs_and_unmatchable_glob_behavior(self) -> None:
        tag_rule = self.make_rule("rule-tags", tags=["Test", "test", "tests"], last_triggered_at=DAY)
        clean_tags = self.make_rule("rule-clean-tags", tags=["test", "doc"], last_triggered_at=DAY)
        slash_dup = self.make_rule("rule-globdup", file_globs=["src\\*.py", "src/*.py"], last_triggered_at=DAY)
        dot_glob = self.make_rule("rule-dotglob", file_globs=["./src/*.py"], last_triggered_at=DAY)
        dot_glob_off = self.make_rule("rule-dotglob-off", file_globs=["./src/*.py"], status="off")
        self.seed_store([tag_rule, clean_tags, slash_dup, dot_glob, dot_glob_off])

        self.assertEqual(RR._canonical_tag("tests"), "test")
        # Prove ./ globs genuinely fail against normalized project-relative paths.
        self.assertEqual(RR._match_file_globs(["./src/*.py"], ["src/a.py"], None), 0)
        self.assertEqual(RR._match_file_globs(["src/*.py"], ["src/a.py"], None), 1)

        report = self.audit()
        tag_f = self.findings_by_code(report, "duplicate_tags")
        self.assertEqual(len(tag_f), 1)
        self.assertEqual(tag_f[0]["rule_ids"], ["rule-tags"])
        self.assertIn("2 duplicate", tag_f[0]["message"])
        self.assertNotIn("tests", tag_f[0]["message"])

        glob_dup_f = self.findings_by_code(report, "duplicate_file_globs")
        self.assertEqual([f["rule_ids"] for f in glob_dup_f], [["rule-globdup"]])
        unmatch_f = self.findings_by_code(report, "unmatchable_file_glob")
        self.assertEqual([f["rule_ids"] for f in unmatch_f], [["rule-dotglob"]])
        self.assertEqual(unmatch_f[0]["severity"], "warning")

    def test_rule_count_high_threshold(self) -> None:
        self.seed_store([self.make_rule(f"rule-sz{i}") for i in range(3)])
        self.assertEqual(self.findings_by_code(self.audit(max_rules=3), "rule_count_high"), [])
        high = self.findings_by_code(self.audit(max_rules=2), "rule_count_high")
        self.assertEqual(len(high), 1)
        self.assertEqual(high[0]["severity"], "info")
        self.assertEqual(high[0]["rule_ids"], [])
        self.assertEqual(high[0]["suggested_action"], "review_rules")

    # --- Privacy, determinism, CLI formats, subprocess --------------------

    def test_no_rule_text_or_tag_text_leaks_into_findings_or_cli(self) -> None:
        secret_when = "SECRET_WHEN_MARKER_9f8e do not leak me"
        secret_then = "SECRET_THEN_MARKER_7c6b password=abc123 token"
        secret_tag = "SECRET_TAG_MARKER_55aa"
        secret_glob = "SECRET_GLOB_MARKER_44d0"
        secret_dot_glob = "./SECRET_DOT_GLOB_MARKER_88b3/*.py"
        secret_missing_target = "SECRET_MISSING_TARGET_ID_66cc"
        r1 = self.make_rule(
            "rule-sec-a", when=secret_when, then=secret_then,
            tags=[secret_tag, secret_tag.upper()],
            file_globs=[secret_dot_glob, secret_dot_glob, secret_glob],
            supersedes="rule-gone", created_at=OLD_DAY, last_triggered_at=OLD_DAY, hits=0,
        )
        r2 = self.make_rule(
            "rule-sec-b", when=secret_when, then=secret_then,
            tags=[secret_tag, secret_tag.lower()], file_globs=[secret_glob],
        )
        r3 = self.make_rule("rule-sec-c", supersedes=secret_missing_target, last_triggered_at=DAY)
        self.seed_store([r1, r2, r3])

        report = self.audit(show_all=True)
        # Make sure the sensitive-bearing branches actually fired (non-vacuous test).
        fired_codes = {f["code"] for f in report["findings"]}
        for expected_code in (
            "duplicate_tags", "duplicate_file_globs", "unmatchable_file_glob",
            "broken_supersedes", "duplicate_rules", "never_triggered_active",
            "stale_active_rule",
        ):
            self.assertIn(expected_code, fired_codes, expected_code)

        secrets = (
            secret_when, secret_then, secret_tag, secret_tag.upper(), secret_tag.lower(),
            secret_glob, secret_dot_glob, "SECRET_DOT_GLOB_MARKER_88b3",
            secret_missing_target, "SECRET_MISSING_TARGET_ID_66cc",
        )
        serialized_json = json.dumps(report, ensure_ascii=False)
        human_text = RR.format_audit_report(report)
        for secret in secrets:
            self.assertNotIn(secret, serialized_json)
            self.assertNotIn(secret, human_text)

        for f in report["findings"]:
            self.assertEqual(set(f), {"code", "severity", "rule_ids", "message", "suggested_action"})
            self.assertIn(f["severity"], ("warning", "info"))
            self.assertEqual(f["rule_ids"], sorted(set(f["rule_ids"])))
            self.assertIn(f["suggested_action"], EXPECTED_SYMBOLIC_ACTIONS)

        for extra in ([], ["--json"]):
            code, out, err = self.run_main(["audit", "--project", str(self.project_a), "--all", "--now", NOW, *extra])
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            for secret in secrets:
                self.assertNotIn(secret, out)
                self.assertNotIn(secret, err)

    def test_determinism_byte_stability_and_order_independence(self) -> None:
        rules = [
            self.make_rule("rule-d3", when="", then="same dup text", status="suggested", created_at=OLD_DAY, tags=["A", "a"]),
            self.make_rule("rule-d1", when="same trig", then="same dup text", created_at=OLD_DAY, last_triggered_at=OLD_DAY, hits=0, supersedes="rule-ghost"),
            self.make_rule("rule-d2", when="same trig", then="same dup text", created_at=OLD_DAY, last_triggered_at=OLD_DAY, hits=0),
            self.make_rule("rule-d4", scope="project", project_id="proj-otherx", project_name="other", last_triggered_at=DAY),
            self.make_rule("rule-d5", supersedes="rule-d1", last_triggered_at=DAY),
        ]
        self.seed_store(rules)
        code1, json1, _ = self.run_main(["audit", "--project", str(self.project_a), "--json", "--now", NOW])
        code2, json2, _ = self.run_main(["audit", "--project", str(self.project_a), "--json", "--now", NOW])
        _, human1, _ = self.run_main(["audit", "--project", str(self.project_a), "--now", NOW])
        _, human2, _ = self.run_main(["audit", "--project", str(self.project_a), "--now", NOW])
        self.assertEqual((code1, code2), (0, 0))
        self.assertEqual(json1, json2)
        self.assertEqual(human1, human2)

        # Permuting store rules array order must not change findings/output.
        reversed_rules = list(reversed(rules))
        self.seed_store(reversed_rules)
        _, json3, _ = self.run_main(["audit", "--project", str(self.project_a), "--json", "--now", NOW])
        _, human3, _ = self.run_main(["audit", "--project", str(self.project_a), "--now", NOW])
        self.assertEqual(json1, json3)
        self.assertEqual(human1, human3)

        # Without --now: no wall-clock field leaks, immediate runs are identical.
        _, wall1, _ = self.run_main(["audit", "--project", str(self.project_a), "--json"])
        _, wall2, _ = self.run_main(["audit", "--project", str(self.project_a), "--json"])
        self.assertEqual(wall1, wall2)
        self.assertNotIn(NOW, json1)
        self.assertNotIn("2026-12-31T", json1)

    def test_project_selection_and_all_flag(self) -> None:
        self.seed_store([
            self.make_rule("rule-a1", project=self.project_a, when="", status="on", last_triggered_at=DAY),
            self.make_rule("rule-b1", project=self.project_b, when="", status="on", last_triggered_at=DAY),
            self.make_rule("rule-g1", scope="global", project=self.project_b, when="", status="on", last_triggered_at=DAY),
        ])
        code, out, err = self.run_main(["audit", "--project", str(self.project_b), "--json"])
        self.assertEqual(code, 0, err)
        b_only = json.loads(out)
        self.assertEqual(b_only["summary"]["total"], 2)
        self.assertEqual(b_only["project"]["id"], RR.project_ids(str(self.project_b))[0])

        code, out, err = self.run_main(["audit", "--project", str(self.project_a), "--all", "--json"])
        self.assertEqual(code, 0, err)
        all_report = json.loads(out)
        self.assertTrue(all_report["show_all"])
        self.assertEqual(all_report["summary"]["total"], 3)

    def test_audit_help_and_parser_flags(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            self.run_main(["audit", "--help"])
        self.assertEqual(ctx.exception.code, 0)
        parser = RR.build_parser()
        args = parser.parse_args([
            "audit", "--all", "--json", "--project", str(self.project_a),
            "--candidate-days", "3", "--stale-days", "10", "--zero-hits-days", "20",
            "--similarity", "0.9", "--max-rules", "10", "--now", NOW,
        ])
        self.assertEqual(args.command, "audit")
        self.assertTrue(args.all)
        self.assertTrue(args.json)
        self.assertEqual(args.candidate_days, 3)
        self.assertEqual(args.stale_days, 10)
        self.assertEqual(args.zero_hits_days, 20)
        self.assertEqual(args.similarity, 0.9)
        self.assertEqual(args.max_rules, 10)

    def test_subprocess_exit_codes_and_identical_output_across_four_copies(self) -> None:
        rules = [
            self.make_rule("rule-sub-a", when="", then="dup text here", created_at=OLD_DAY, last_triggered_at=OLD_DAY, hits=0),
            self.make_rule("rule-sub-b", when="", then="dup text here", created_at=OLD_DAY),
        ]
        self.seed_store(rules)
        env = dict(os.environ, PRESSURE_REPAIR_RULES_FILE=str(self.store_path), PYTHONIOENCODING="utf-8")
        outputs = []
        for rel in HELPER_COPIES:
            script = str(REPO_ROOT / rel)
            proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", script, "audit", "--project", str(self.project_a), "--json", "--now", NOW],
                capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.project_a), timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertGreater(json.loads(proc.stdout)["summary"]["findings"], 0)
            outputs.append(proc.stdout)
        self.assertEqual(len(set(outputs)), 1)

        # Human mode default via subprocess exits 0 and is non-JSON.
        human_proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(SCRIPT_PATH), "audit", "--project", str(self.project_a)],
            capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.project_a), timeout=30,
        )
        self.assertEqual(human_proc.returncode, 0)
        self.assertTrue(human_proc.stdout.startswith("EchoBack rule hygiene audit"))

        # Corrupt store exits 1 in real subprocess.
        self.store_path.write_text("{broken", encoding="utf-8")
        bad_proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(SCRIPT_PATH), "audit", "--json"],
            capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.project_a), timeout=30,
        )
        self.assertEqual(bad_proc.returncode, 1)
        self.assertIn("error", json.loads(bad_proc.stderr))

        # Invalid int literal exits 2 (argparse); negative threshold exits 1 (RuleError).
        for value, expected_rc in (("abc", 2), ("-1", 1)):
            proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(SCRIPT_PATH), "audit", "--stale-days", value],
                capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(self.project_a), timeout=30,
            )
            self.assertEqual(proc.returncode, expected_rc, proc.stderr)

    # --- Product invariants & static safety checks ------------------------

    # --- Supersedes scope semantics (DSH review issues 1 & 2) ---------------

    def _retrievable_ids_for(self, root: Path) -> list[str]:
        store = json.loads(self.store_path.read_text(encoding="utf-8"))
        allowed = set(RR._project_ids_for_root(root))
        return [r["id"] for r in RR._active_retrievable_rules(store, allowed, set())]

    @staticmethod
    def _sup_findings(report: dict, rid: Optional[str] = None) -> list[dict]:
        return [
            f for f in report["findings"]
            if f["suggested_action"] == "review_supersedes"
            and (rid is None or rid in f["rule_ids"])
        ]

    @mock.patch.object(RR.sys, "platform", "linux")
    def test_supersede_scope_relation_truth_table(self, _platform=None) -> None:
        # Non-macOS branch: distinct project_ids without aliases are exact "none".
        pid_a = RR.project_ids(str(self.project_a))[0]
        pid_b = RR.project_ids(str(self.project_b))[0]
        g = {"scope": "global", "project_id": pid_a}
        pa = {"scope": "project", "project_id": pid_a}
        pb = {"scope": "project", "project_id": pid_b}
        cases = [
            (g, g, "full"),
            (g, pa, "full"),
            (g, pb, "full"),   # global superseder covers target wherever target applies
            (pa, g, "partial"),
            (pa, pa, "full"),
            (pa, pb, "none"),
            (pb, pa, "none"),
            ({"scope": "project", "project_id": ""}, pb, "none"),
            ({"scope": "project", "project_id": ""}, g, "none"),
            (pa, {"scope": "project", "project_id": ""}, "none"),
        ]
        for sup, target, expected in cases:
            with self.subTest(platform="linux", sup=sup, target=target):
                self.assertEqual(RR._supersede_scope_relation(sup, target), expected)

        # Helper ignores self-supersede even when a self link is present in map.
        target_rule = self.make_rule("rule-self-s", scope="global")
        links = {"rule-self-s": [target_rule]}
        self.assertFalse(RR._is_fully_superseded_on_rule(target_rule, links))

        # Explicit macOS branch: unresolved distinct project_ids are "unknown",
        # never misreported as proven "none"; blank pids remain "none" and
        # known alias groups / global scopes remain deterministic.
        with mock.patch.object(RR.sys, "platform", "darwin"):
            mac_cases = [
                (pa, pb, {}, "unknown"),
                (pb, pa, {}, "unknown"),
                (pa, pb, {pid_a: "g-one", pid_b: "g-two"}, "unknown"),
                (pa, pb, {pid_a: "g-same", pid_b: "g-same"}, "full"),
                (pa, pa, {}, "full"),
                (g, pb, {}, "full"),
                (pa, g, {}, "partial"),
                ({"scope": "project", "project_id": ""}, pb, {}, "none"),
                (pa, {"scope": "project", "project_id": ""}, {}, "none"),
            ]
            for sup, target, groups, expected in mac_cases:
                with self.subTest(platform="darwin", sup=sup, target=target, groups=groups):
                    self.assertEqual(
                        RR._supersede_scope_relation(sup, target, groups), expected
                    )

    def test_issue1_global_superseder_of_other_project_target_not_flagged(self) -> None:
        # Exact review case 1: global rule-G (origin A) supersedes project-B target.
        g = self.make_rule(
            "rule-G", scope="global", project=self.project_a,
            supersedes="rule-B-target", last_triggered_at=DAY,
        )
        t = self.make_rule("rule-B-target", project=self.project_b, last_triggered_at=DAY)
        self.seed_store([g, t])

        # Precondition: in B, target really is suppressed by global rule-G.
        self.assertEqual(self._retrievable_ids_for(self.project_b), ["rule-G"])

        for root, show_all in (
            (self.project_a, False),
            (self.project_b, False),
            (self.project_a, True),
            (self.project_b, True),
        ):
            with self.subTest(root=root.name, show_all=show_all):
                report = RR.audit_report(str(root), show_all=show_all, now=NOW)
                self.assertEqual(self._sup_findings(report), [])
                self.assertEqual(self.findings_by_code(report, "inapplicable_supersedes_target"), [])

        # Also global -> global supersedes is effective and not flagged.
        g2 = self.make_rule("rule-G2", scope="global", last_triggered_at=DAY)
        g1 = self.make_rule("rule-G1", scope="global", supersedes="rule-G2", last_triggered_at=DAY)
        self.seed_store([g1, g2])
        self.assertEqual(self._sup_findings(self.audit(show_all=True)), [])

    @mock.patch.object(RR.sys, "platform", "linux")
    def test_issue1_same_project_links_with_all_not_flagged_and_cross_still_flagged(self, _platform=None) -> None:
        # Explicit non-macOS context: asserts cross-project inapplicable warnings
        # and --all cwd-independent findings for proven cross-project links.
        # Review case 2: B -> B same-project link must be valid from anywhere (including --all).
        s_b = self.make_rule("rule-B-old", project=self.project_b, supersedes="rule-B-target", last_triggered_at=DAY)
        t_b = self.make_rule("rule-B-target", project=self.project_b, last_triggered_at=DAY)
        self.seed_store([s_b, t_b])
        self.assertNotIn("rule-B-target", self._retrievable_ids_for(self.project_b))

        self.assertEqual(self._sup_findings(self.audit(show_all=True)), [])
        self.assertEqual(self._sup_findings(RR.audit_report(str(self.project_b), now=NOW)), [])
        self.assertEqual(self._sup_findings(self.audit(show_all=False)), [])

        # Genuine cross-project project->project supersede: B superseder -> A target.
        t_a = self.make_rule("rule-A-target", project=self.project_a, last_triggered_at=DAY)
        s_b_cross = self.make_rule("rule-B-cross", project=self.project_b, supersedes="rule-A-target", last_triggered_at=DAY)
        self.seed_store([s_b, t_b, t_a, s_b_cross])
        # In A, B's cross-project rule does NOT hide A's target.
        self.assertIn("rule-A-target", self._retrievable_ids_for(self.project_a))

        from_b = RR.audit_report(str(self.project_b), now=NOW)
        cross_b = self.findings_by_code(from_b, "inapplicable_supersedes_target")
        self.assertEqual(len(cross_b), 1)
        expected_ids = sorted([s_b_cross["id"], t_a["id"]])
        self.assertEqual(cross_b[0]["rule_ids"], expected_ids)
        self.assertEqual(cross_b[0]["severity"], "warning")
        # Owner of superseder (project B) does NOT see the unrelated valid B->B link.
        self.assertEqual(len(self._sup_findings(from_b)), 1)

        # --all from A and --all from B produce the exact same findings list.
        all_from_a = RR.audit_report(str(self.project_a), show_all=True, now=NOW)
        all_from_b = RR.audit_report(str(self.project_b), show_all=True, now=NOW)
        self.assertEqual(all_from_a["findings"], all_from_b["findings"])
        cross_all = self.findings_by_code(all_from_a, "inapplicable_supersedes_target")
        self.assertEqual(len(cross_all), 1)
        self.assertEqual(cross_all[0]["rule_ids"], expected_ids)

    def test_issue2_cross_project_superseder_never_hides_active_stale_or_zero_hit(self) -> None:
        # Exact review case 3: global rule-G active in A; project-B rule supersedes it.
        g = self.make_rule(
            "rule-G", scope="global", project=self.project_b,
            created_at=OLD_DAY, last_triggered_at=OLD_DAY, hits=0,
        )
        b_sup = self.make_rule(
            "rule-B-sup", project=self.project_b, supersedes="rule-G", last_triggered_at=DAY,
        )
        self.seed_store([g, b_sup])

        # Precondition: rule-G is still retrievable in project A.
        self.assertIn("rule-G", self._retrievable_ids_for(self.project_a))

        def active_codes(report: dict) -> set[str]:
            return {
                f["code"] for f in report["findings"]
                if "rule-G" in f["rule_ids"]
                and f["code"] in ("never_triggered_active", "stale_active_rule")
            }

        for root, show_all in (
            (self.project_a, False),
            (self.project_a, True),
            (self.project_b, True),
        ):
            with self.subTest(root=root.name, show_all=show_all):
                report = RR.audit_report(str(root), show_all=show_all, now=NOW)
                self.assertEqual(active_codes(report), {"never_triggered_active", "stale_active_rule"})
        # From B (where B superseder does suppress G locally), still report because G lives elsewhere.
        from_b = RR.audit_report(str(self.project_b), now=NOW)
        self.assertEqual(active_codes(from_b), {"never_triggered_active", "stale_active_rule"})
        self.assertEqual(len(self.findings_by_code(from_b, "partial_supersedes_scope")), 1)

        # Control: without the superseder, the stale/zero-hit findings are identical.
        self.seed_store([g])
        control = RR.audit_report(str(self.project_a), now=NOW)
        self.assertEqual(active_codes(control), active_codes(self.audit()))

    def test_stale_skip_only_when_superseder_covers_all_target_contexts(self) -> None:
        old_global = self.make_rule("rule-old-global", scope="global", hits=0, created_at=OLD_DAY, last_triggered_at=OLD_DAY)
        old_a = self.make_rule("rule-old-a", scope="project", project=self.project_a, hits=0, created_at=OLD_DAY, last_triggered_at=OLD_DAY)
        sup_a_project = self.make_rule("rule-sup-a", scope="project", project=self.project_a, supersedes="rule-old-a", last_triggered_at=DAY)
        self.seed_store([old_global, old_a, sup_a_project])

        # Global old target still active outside project A -> NOT skipped; A target fully covered -> skipped.
        report_a = self.audit()
        stale_ids = {f["rule_ids"][0] for f in self.findings_by_code(report_a, "stale_active_rule")}
        self.assertIn("rule-old-global", stale_ids)
        self.assertNotIn("rule-old-a", stale_ids)

        # Adding an on global superseder of old_global covers all its contexts -> now skipped.
        sup_global = self.make_rule("rule-sup-g", scope="global", supersedes="rule-old-global", last_triggered_at=DAY)
        self.seed_store([old_global, old_a, sup_a_project, sup_global])
        self.assertNotIn("rule-old-global", self._retrievable_ids_for(self.project_a))
        report_a2 = self.audit()
        report_all2 = self.audit(show_all=True)
        for rep in (report_a2, report_all2):
            stale_ids2 = {f["rule_ids"][0] for f in self.findings_by_code(rep, "stale_active_rule")}
            zero_ids2 = {f["rule_ids"][0] for f in self.findings_by_code(rep, "never_triggered_active")}
            self.assertNotIn("rule-old-global", stale_ids2 | zero_ids2)
            self.assertNotIn("rule-old-a", stale_ids2 | zero_ids2)

        # Non-'on' superseder (off/dismissed) never causes stale/zero-hit skipping.
        sup_global_off = dict(sup_global, status="off")
        self.seed_store([old_global, old_a, sup_a_project, sup_global_off])
        rep_off = self.audit()
        stale_off_ids = {f["rule_ids"][0] for f in self.findings_by_code(rep_off, "stale_active_rule")}
        self.assertIn("rule-old-global", stale_off_ids)

    # --- macOS legacy project_id alias equivalence (review2 issue A) -------

    def _make_mac_pair(self, root: Path, sup_pid: str, tgt_pid: str) -> tuple[dict, dict]:
        tgt = self.make_rule(
            "rule-mac-target",
            project=root,
            created_at=OLD_DAY,
            updated_at=OLD_DAY,
            last_triggered_at=OLD_DAY,
            hits=0,
        )
        tgt["project_id"] = tgt_pid
        tgt["project_name"] = root.name
        sup = self.make_rule(
            "rule-mac-sup",
            project=root,
            created_at=DAY,
            last_triggered_at=DAY,
            hits=5,
            supersedes="rule-mac-target",
        )
        sup["project_id"] = sup_pid
        sup["project_name"] = root.name
        return sup, tgt

    def test_macos_mixed_legacy_current_ids_supersedes_match_retrieval(self) -> None:
        mac_project = Path(self._temp.name) / "MacCaseProj"
        (mac_project / ".git").mkdir(parents=True)
        with mock.patch.object(RR.sys, "platform", "darwin"):
            ids = RR.project_ids(str(mac_project))
            self.assertEqual(len(ids), 2, "macOS mixed-case path must expose legacy alias id")
            current_id, legacy_id = ids[0], ids[1]
            self.assertNotEqual(current_id, legacy_id)

            for label, sup_pid, tgt_pid in (
                ("current superseder -> legacy target", current_id, legacy_id),
                ("legacy superseder -> current target", legacy_id, current_id),
            ):
                with self.subTest(case=label):
                    sup, tgt = self._make_mac_pair(mac_project, sup_pid, tgt_pid)
                    self.seed_store([sup, tgt])
                    store = json.loads(self.store_path.read_text(encoding="utf-8"))
                    retrievable = [
                        r["id"] for r in RR._active_retrievable_rules(
                            store, set(RR.project_ids(str(mac_project))), set()
                        )
                    ]
                    # Ground truth from real retrieval: target is superseded in this project.
                    self.assertEqual(retrievable, ["rule-mac-sup"], label)

                    for show_all in (False, True):
                        report = RR.audit_report(
                            str(mac_project), show_all=show_all, now=NOW
                        )
                        self.assertEqual(self._sup_findings(report), [], (label, show_all))
                        codes = {f["code"] for f in report["findings"]}
                        self.assertNotIn("inapplicable_supersedes_target", codes)
                        self.assertNotIn("stale_active_rule", codes)
                        self.assertNotIn("never_triggered_active", codes)

            # Reverse ground-truth sanity: without superseder, legacy-id target is NOT stale-hidden
            # and IS audited normally (retrieval still returns it).
            sup, tgt = self._make_mac_pair(mac_project, current_id, legacy_id)
            tgt_only = dict(tgt, supersedes=None)
            tgt_only.pop("supersedes", None)
            self.seed_store([tgt_only])
            store = json.loads(self.store_path.read_text(encoding="utf-8"))
            retrievable = [
                r["id"] for r in RR._active_retrievable_rules(
                    store, set(RR.project_ids(str(mac_project))), set()
                )
            ]
            self.assertEqual(retrievable, ["rule-mac-target"])
            solo_report = RR.audit_report(str(mac_project), now=NOW)
            solo_codes = {f["code"] for f in solo_report["findings"]}
            self.assertIn("stale_active_rule", solo_codes)
            self.assertIn("never_triggered_active", solo_codes)

    def test_macos_unresolved_hash_pairs_do_not_false_warn_or_hide_stale(self) -> None:
        mac_project = Path(self._temp.name) / "MacCaseProj"
        mac_other = Path(self._temp.name) / "OtherMacProj"
        (mac_project / ".git").mkdir(parents=True)
        (mac_other / ".git").mkdir(parents=True)

        with mock.patch.object(RR.sys, "platform", "darwin"):
            mac_ids = RR.project_ids(str(mac_project))
            current_id, legacy_id = mac_ids[0], mac_ids[1]
            sup, tgt = self._make_mac_pair(mac_project, current_id, legacy_id)
            self.seed_store([sup, tgt])

            # --all from a DIFFERENT project A: B's legacy/current pair is not in A's alias set.
            # inapplicable_supersedes_target false warning must still never be emitted.
            from_a_all = RR.audit_report(str(self.project_a), show_all=True, now=NOW)
            self.assertEqual(
                self.findings_by_code(from_a_all, "inapplicable_supersedes_target"), []
            )

            # Resolved alias pair maps to "full".
            pair_rel = RR._supersede_scope_relation(
                sup, tgt, RR._audit_project_alias_groups([sup, tgt], RR.project_ids(str(mac_project)))
            )
            self.assertEqual(pair_rel, "full")

            # Two distinct project_ids on macOS with no known alias group:
            # relation is "unknown" -> never a proven warning, never hides active stale rules.
            other_ids = RR.project_ids(str(mac_other))
            s_other = dict(sup, id="rule-other-sup", project_id=current_id, supersedes="rule-mac-other-target")
            t_other = dict(tgt, id="rule-mac-other-target", project_id=other_ids[0])
            groups = RR._audit_project_alias_groups(
                [s_other, t_other], RR.project_ids(str(mac_project))
            )
            rel_unknown = RR._supersede_scope_relation(s_other, t_other, groups)
            self.assertEqual(rel_unknown, "unknown")
            links = {"rule-mac-other-target": [s_other]}
            self.assertFalse(
                RR._is_fully_superseded_on_rule(t_other, links, groups),
                "unknown scope relation must never hide stale/zero-hit findings",
            )

        # Non-macOS platforms have no legacy alias sets: distinct ids are exact "none".
        with mock.patch.object(RR.sys, "platform", "linux"):
            self.assertEqual(
                RR._supersede_scope_relation(
                    sup, dict(tgt, project_id="proj-other123"), {}
                ),
                "none",
            )

    def test_macos_unknown_audit_report_keeps_conservative_stale_without_warning(self) -> None:
        mac_a = Path(self._temp.name) / "MacAlphaProj"
        mac_b = Path(self._temp.name) / "MacBetaProj"
        (mac_a / ".git").mkdir(parents=True)
        (mac_b / ".git").mkdir(parents=True)
        with mock.patch.object(RR.sys, "platform", "darwin"):
            pid_a = RR.project_ids(str(mac_a))[0]
            pid_b = RR.project_ids(str(mac_b))[0]
            target = self.make_rule(
                "rule-unres-target", project=mac_a, project_id=pid_a,
                project_name=mac_a.name, hits=0, created_at=OLD_DAY, last_triggered_at=OLD_DAY,
            )
            superseder = self.make_rule(
                "rule-unres-sup", project=mac_b, project_id=pid_b,
                project_name=mac_b.name, supersedes="rule-unres-target", last_triggered_at=DAY,
            )
            self.seed_store([target, superseder])
            for show_all in (False, True):
                report = RR.audit_report(str(mac_a), show_all=show_all, now=NOW)
                # Unknown cross-project hash pair: no inapplicable warning...
                self.assertEqual(
                    self.findings_by_code(report, "inapplicable_supersedes_target"), []
                )
                self.assertEqual(self._sup_findings(report), [])
                # ...and never hide target's conservative stale / zero-hit findings.
                codes = {f["code"] for f in report["findings"]}
                self.assertIn("stale_active_rule", codes)
                self.assertIn("never_triggered_active", codes)
            # CLI --json path also stays exit 0 and matches under macOS platform semantics.
            code, out, err = self.run_main([
                "audit", "--project", str(mac_a), "--json", "--now", NOW,
            ])
            self.assertEqual(code, 0, err)
            parsed = json.loads(out)
            self.assertEqual(
                [f for f in parsed["findings"] if f["code"] == "inapplicable_supersedes_target"],
                [],
            )

    def test_alias_groups_deterministic_and_order_independent(self) -> None:
        r1 = self.make_rule("rule-g1", project_id="proj-bbbb", scope="project")
        r2 = self.make_rule("rule-g2", project_id="proj-aaaa", scope="project")
        r3 = self.make_rule("rule-g3", project_id="proj-cccc", scope="project")
        allowed = {"proj-aaaa", "proj-bbbb"}
        g1 = RR._audit_project_alias_groups([r1, r2, r3], allowed)
        g2 = RR._audit_project_alias_groups([r3, r2, r1], set(reversed(list(allowed))))
        self.assertEqual(g1, g2)
        self.assertEqual(g1["proj-aaaa"], g1["proj-bbbb"])
        self.assertEqual(g1["proj-aaaa"], "proj-aaaa")  # deterministic smallest representative
        self.assertEqual(g1["proj-cccc"], "proj-cccc")

    def test_product_invariants_schema_budget_and_stdlib_only(self) -> None:
        self.assertEqual(RR.STORE_VERSION, 1)
        self.assertEqual(RR.MAX_RESIDENT_RULES, 2)
        self.assertEqual(RR.MAX_DYNAMIC_RULES, 6)
        self.assertEqual(RR.MAX_SUGGESTED_RULES, 5)
        self.assertEqual(RR.MAX_INJECTION_RULES, 8)
        self.assertEqual(set(RR.STRING_RULE_FIELDS), {
            "id", "project_id", "project_name", "when", "then",
            "status", "created_at", "updated_at",
        })
        sample_public = RR._public_rule(self.make_rule("rule-pub"))
        self.assertEqual(set(sample_public), EXPECTED_PUBLIC_RULE_KEYS)

        tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"))
        allowed_imports = {
            "__future__", "argparse", "contextlib", "datetime", "hashlib", "json",
            "math", "os", "re", "sys", "tempfile", "time", "unicodedata",
            "pathlib", "typing",
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0], allowed_imports, alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split(".")[0], allowed_imports, node.module)
            if isinstance(node, ast.FunctionDef) and node.name in ("audit_report", "format_audit_report"):
                names = {
                    sub.func.id if isinstance(sub.func, ast.Name) else (
                        sub.func.attr if isinstance(sub.func, ast.Attribute) else ""
                    )
                    for sub in ast.walk(node)
                    if isinstance(sub, ast.Call)
                }
                self.assertNotIn("_write_store", names)
                self.assertNotIn("_store_lock", names)
                self.assertNotIn("open", names)
                self.assertNotIn("write_text", names)


class ReflectAndRoutingDocsTests(unittest.TestCase):
    """Skill/documentation contracts for R1 docs, R2 explicit reflect, R3 routing."""

    def _read(self, rel: str) -> str:
        return (REPO_ROOT / rel).read_text(encoding="utf-8")

    def _git_baseline_text(self, rel: str) -> str:
        proc = subprocess.run(
            ["git", "show", f"{BASELINE_COMMIT}:{rel}"],
            cwd=str(REPO_ROOT), capture_output=True, check=True, timeout=30,
        )
        return proc.stdout.decode("utf-8").replace("\r\n", "\n")

    def _git_blob_sha(self, ref: str, rel: str) -> str:
        proc = subprocess.run(
            ["git", "rev-parse", f"{ref}:{rel}"],
            cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8",
            check=True, timeout=30,
        )
        return proc.stdout.strip()

    def test_four_helper_copies_byte_identical(self) -> None:
        blobs = {(REPO_ROOT / rel).read_bytes() for rel in HELPER_COPIES}
        self.assertEqual(len(blobs), 1)

    def test_four_skill_cores_and_description_updated(self) -> None:
        import re

        cores = []
        descriptions = []
        for rel in SKILL_PATHS:
            text = self._read(rel)
            core = re.split(r"\n## (?:Antigravity|DSH|WorkBuddy) adapter notes\n", text, maxsplit=1)[0]
            core = core.replace("PreInvocation", "UserPromptSubmit").strip()
            cores.append(core)
            desc_line = next(line for line in text.splitlines() if line.startswith("description: "))
            descriptions.append(desc_line)
            self.assertIn("## Structure-first routing gate", text)
            self.assertIn("## Explicit rule reflection (opt-in)", text)
            self.assertIn("## Approved rework rules", text)
            self.assertIn("## Activate only for recovery", text)
            self.assertIn("## Repair one verifiable unit", text)

        self.assertEqual(len(set(cores)), 1)
        self.assertEqual(len(set(descriptions)), 1)
        desc = descriptions[0]
        self.assertIn("opt-in explicit rule-reflection mode", desc)
        self.assertIn("never automatic background learning", desc)
        self.assertIn("Use recovery for rework", desc)

        # Antigravity hook name still matches its adapter while cores remain identical.
        ag_text = self._read("adapters/antigravity/skills/echoback/SKILL.md")
        self.assertIn("`PreInvocation` hook", ag_text)
        self.assertNotIn("`UserPromptSubmit` hook", ag_text)

    def test_skill_audit_usage_and_findings_not_approvals(self) -> None:
        skill = self._read("skills/echoback/SKILL.md")
        start = skill.index("- Run `audit [")
        end = skill.index("- Use `sync`")
        audit_flat = " ".join(skill[start:end].split())
        audit_lower = audit_flat.lower()
        for token in (
            "--project", "--all", "--json", "--candidate-days", "--stale-days",
            "--zero-hits-days", "--similarity", "--max-rules", "--now",
            "review_merge", "review_disable", "complete_when",
            "findings are not approvals", "list", "legacy",
            "never", "exit code", "0", "non-zero", "ci failure",
            "never auto-disable, auto-merge, or", "missing/null", "constraint signatures",
        ):
            self.assertIn(token, audit_lower, token)

        guidance = "\n".join(RR.AUDIT_GUIDANCE)
        self.assertIn("read-only and advisory", guidance)
        self.assertIn("Findings are not approvals", guidance)
        self.assertIn("list", guidance)
        self.assertIn("Structure-first routing", guidance)
        self.assertIn("2 resident + 6 dynamic", guidance)

    def test_skill_explicit_reflect_workflow_contract(self) -> None:
        skill = self._read("skills/echoback/SKILL.md")
        start = skill.index("## Explicit rule reflection (opt-in)")
        end = skill.index("## Stop at a real capability boundary")
        section = skill[start:end]
        flat = " ".join(section.split())

        for token in (
            "复盘一下可复用规则",
            "reflect EchoBack",
            "opt-in only",
            "Never run it automatically at session end",
            "background learning",
            "current session conversation context",
            "`list`",
            "explicit user preferences",
            "decisions the user confirmed",
            "reusable codebase or tool gotchas",
            "durability test",
            "another task",
            "at most 3 candidates",
            "0 is a valid result",
            "`when`",
            "`then`",
            "scope",
            "`--tag`",
            "`--file-glob`",
            "`--supersedes`",
            "suggested` candidate id",
            "one summary",
            "Persist **nothing before approval**",
            "rules.json",
            'python "$RULES" add --when',
            'python "$RULES" approve <id>',
            "off`, `dismissed`, or deleted",
        ):
            self.assertIn(token, flat, token)
        self.assertIn("另一个任务也会用到吗", "".join(section.split()))
        self.assertIn("Do not read other sessions' files or transcripts", flat)
        self.assertIn("never write transcript text or verbatim quotes", flat.lower())
        self.assertIn("never activate a `suggested` candidate without `approve`", flat)

    def test_reflect_always_path_and_privacy_contract_all_four_skills(self) -> None:
        for rel in SKILL_PATHS:
            with self.subTest(skill=rel):
                text = self._read(rel)
                start = text.index("## Explicit rule reflection (opt-in)")
                end = text.index("## Stop at a real capability boundary")
                section = text[start:end]
                flat = " ".join(section.split())
                lower = flat.lower()

                # Issue 4: always shown (default false) and --always gated on confirmation.
                draft_list = section[section.index("For each draft show:"):section.index("5. Present all drafts")]
                self.assertIn("`always`", draft_list)
                self.assertIn("`always: false`", draft_list)
                self.assertIn("`always: true`", draft_list)
                self.assertNotIn("[--always]", section)
                self.assertIn("pass `--always` only when that displayed draft explicitly stated `always: true` and the user confirmed it", flat)
                self.assertIn("never pass `--always` on `approve` unless the displayed draft explicitly stated `always: true` and the user confirmed it", flat)
                self.assertIn("including an unshown `always: true` flag", flat)

                # Issue 5: helper path resolved from skill directory via $RULES, not project-relative.
                self.assertIn("this skill directory", flat)
                self.assertIn('RULES="/absolute/path/to/skills/echoback/scripts/repair_rules.py"', flat)
                self.assertIn('python "$RULES" list --project .', flat)
                self.assertIn('python "$RULES" add --when', flat)
                self.assertIn('python "$RULES" approve <id>', flat)
                self.assertNotIn("python scripts/repair_rules.py", text)
                self.assertNotIn("`scripts/repair_rules.py list", text)

                # Issue 6: no verbatim quotes at all, no transcript text in rules or on disk.
                self.assertIn("never write transcript text or verbatim quotes (even non-sensitive ones) into rules or to disk", lower)
                self.assertIn("distilled, paraphrased `when`/`then`", lower)
                self.assertIn("never a verbatim quote", lower)
                self.assertNotIn("verbatim sensitive quotes", section)

        # Verify the documented helper invocation works from an ordinary non-repo project cwd.
        with tempfile.TemporaryDirectory() as temp_name:
            cwd_dir = Path(temp_name) / "ordinary-project"
            cwd_dir.mkdir()
            store_file = Path(temp_name) / "rules.json"
            env = dict(
                os.environ,
                RULES=str(SCRIPT_PATH),
                PRESSURE_REPAIR_RULES_FILE=str(store_file),
                PYTHONIOENCODING="utf-8",
            )
            proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(SCRIPT_PATH), "list", "--project", "."],
                cwd=str(cwd_dir), env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("count", json.loads(proc.stdout))
            self.assertFalse(store_file.exists())

    def test_structure_first_gate_in_reflect_approval_and_audit(self) -> None:
        skill = self._read("skills/echoback/SKILL.md")
        start = skill.index("## Structure-first routing gate")
        end = skill.index("## Explicit rule reflection (opt-in)")
        gate = " ".join(skill[start:end].split())
        for token in (
            "test", "lint", "type check", "schema", "config", "hook",
            "generator", "runtime assertion",
            "file path, command, or check",
            "One-off event", "Mechanical rule", "Systemic process",
            "Recurring judgment preference",
            "Fallback rule", "fallback rule", "reason",
            "Never edit project config", "install linters",
            "judgment prompt, never a deterministic blocker",
            "Never auto-approve, auto-merge, auto-disable, or auto-delete",
        ):
            self.assertIn(token, gate, token)
        self.assertIn("Never reject a genuine user preference solely because a test", gate)

        # Context 1: candidate approval flow references the gate.
        cand_start = skill.index("The plugin `UserPromptSubmit` hook listens")
        cand_end = skill.index("Injection is hybrid with a hard budget")
        cand_block = " ".join(skill[cand_start:cand_end].split())
        self.assertIn("Before approving a candidate, apply the structure-first routing gate", cand_block)

        # Context 2: audit bullet references the gate.
        audit_start = skill.index("- Run `audit [")
        audit_end = skill.index("- Use `sync`")
        self.assertIn("apply the structure-first routing gate", " ".join(skill[audit_start:audit_end].split()))

        # Context 3: reflection pass includes the gate result per draft.
        refl_start = skill.index("## Explicit rule reflection (opt-in)")
        refl_end = skill.index("## Stop at a real capability boundary")
        self.assertIn("structure-first routing gate", skill[refl_start:refl_end].lower())

    def test_readmes_and_contracts_cover_r1_r2_r3_both_languages(self) -> None:
        en_readme = self._read("README.md")
        zh_readme = self._read("README.zh-CN.md")
        en_contract = self._read("docs/1.0-contract.md")
        zh_contract = self._read("docs/1.0-contract.zh-CN.md")

        self.assertIn("`python \"$RULES\" audit", en_readme)
        self.assertIn("`python \"$RULES\" audit", zh_readme)
        self.assertIn("### Rule hygiene audit (`audit`)", en_readme)
        self.assertIn("### 规则卫生审计（`audit`）", zh_readme)
        for text in (en_readme, zh_readme):
            self.assertIn("suggested_action", text)
            self.assertIn("review_merge", text)
            self.assertIn("review_disable", text)
            self.assertIn("complete_when", text)
            self.assertIn("--stale-days", text)
            self.assertIn("--candidate-days", text)
            self.assertIn("--max-rules", text)
            self.assertIn("reflect EchoBack", text)
            self.assertIn("fallback", text.lower())
            self.assertIn("version: 1", text)
        en_readme_flat = " ".join(en_readme.split())
        en_contract_flat = " ".join(en_contract.split())
        self.assertIn("Nothing is persisted before approval", en_readme_flat)
        self.assertIn("always exits 0", en_readme_flat)
        self.assertIn("复盘一下可复用规则", en_readme_flat)
        self.assertIn("批准前零持久化", zh_readme)
        self.assertIn("另一个任务也会用到吗", "".join(zh_readme.split()))
        self.assertIn("发现不等于批准", zh_readme)

        for contract in (en_contract, zh_contract):
            self.assertIn("`audit`", contract)
            self.assertIn("`--json`", contract)
            self.assertIn("`suggested_action`", contract)
            self.assertIn("rule_ids", contract)
            self.assertIn("by_severity", contract)
            self.assertIn("by_code", contract)
            self.assertIn("version: 1", contract)
        self.assertIn("`unmute`, `status`, `doctor`, `sync`, and `audit`.", en_contract_flat)
        self.assertIn("和只读命令`audit`。", "".join(zh_contract.split()))
        self.assertIn("Nothing is persisted before approval", en_contract_flat)
        self.assertIn("findings never fail CI", en_contract_flat)
        self.assertIn("批准前零持久化", "".join(zh_contract.split()))
        self.assertIn("有finding也不会导致CI失败", "".join(zh_contract.split()))

        # Legacy strings asserted by pre-existing tests remain present.
        self.assertIn("never deletes or dismisses other suggested candidates", en_contract)
        self.assertIn("不会删除或忽略其它 suggested 候选", zh_contract)
        self.assertIn("question-only or pure one-off", en_contract)
        self.assertIn("纯疑问或纯一次性", zh_contract)

    def test_changelogs_unreleased_updated_without_touching_history_or_versions(self) -> None:
        en_ch = self._read("CHANGELOG.md")
        zh_ch = self._read("CHANGELOG.zh-CN.md")
        en_unrel = en_ch.split("## [0.8.6]", 1)[1].split("## [0.8.5]", 1)[0]
        zh_unrel = zh_ch.split("## [0.8.6]", 1)[1].split("## [0.8.5]", 1)[0]
        for text in (en_unrel, zh_unrel):
            self.assertIn("audit", text)
            self.assertIn("reflect", text)
            self.assertIn("version: 1", text)
        self.assertIn("structure-first", en_unrel.lower())
        self.assertIn("结构优先", zh_unrel)
        self.assertIn("复盘一下可复用规则", zh_unrel)

        # Historical assertions preserved (0.8.5 and test count strings).
        self.assertIn("## [0.8.5]", en_ch)
        self.assertIn("## [0.8.5]", zh_ch)
        self.assertIn("(152 tests)", en_ch)
        self.assertIn("（152 个测试）", zh_ch)
        self.assertIn("228 regression tests", self._read("README.md"))

        # Released 0.8.6: manifests and package.json still match pinned main baseline.
        for rel in (
            "package.json",
            ".claude-plugin/plugin.json",
            ".codex-plugin/plugin.json",
            "adapters/dsh/package.json",
            "adapters/antigravity/plugin.json",
            "adapters/workbuddy/.codebuddy-plugin/plugin.json",
        ):
            current = json.loads(self._read(rel))
            baseline = json.loads(self._git_baseline_text(rel))
            current.pop("version", None)
            baseline.pop("version", None)
            self.assertEqual(
                json.dumps(current, sort_keys=True).replace("0.8.6", "0.8.5"),
                json.dumps(baseline, sort_keys=True),
                rel,
            )
        self.assertEqual(json.loads(self._read("package.json"))["version"], "0.8.6")

        # No hook additions. (.github/workflows/ci.yml unpinned 2027-01-01:
        # fetch-depth 0 so the pinned-baseline git checks below can reach
        # 6cc6572 under CI checkout; adapters/dsh/index.js unpinned
        # 2027-01-01: dynamic budget 3->6)
        for rel in (
            "hooks/hooks.json",
            "hooks/codex-hooks.json",
        ):
            self.assertEqual(
                self._read(rel).replace("\r\n", "\n"),
                self._git_baseline_text(rel),
                rel,
            )

    def test_unmodified_paths_match_pinned_baseline_in_worktree_index_and_head(self) -> None:
        # Prove BASELINE_COMMIT is an ancestor of HEAD and matches original main baseline.
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", BASELINE_COMMIT, "HEAD"],
            cwd=str(REPO_ROOT), check=True, timeout=30,
        )
        # Manifests unpinned at 0.8.6 release (version bump only, checked above).
        # ci.yml unpinned 2027-01-01 (fetch-depth 0, see above).
        protected = (
            "hooks/hooks.json",
            "hooks/codex-hooks.json",
        )
        for rel in protected:
            base_blob = self._git_blob_sha(BASELINE_COMMIT, rel)
            # Must hold for HEAD tree (catches commits on feature branch),
            # index/worktree (catches uncommitted changes).
            self.assertEqual(self._git_blob_sha("HEAD", rel), base_blob, f"HEAD:{rel}")
            # Worktree comparison must not depend on checkout EOL or git clean-filter
            # config/version (CRLF worktree vs LF git blob). Compare normalized bytes.
            baseline_bytes = subprocess.run(
                ["git", "show", f"{BASELINE_COMMIT}:{rel}"],
                cwd=str(REPO_ROOT), capture_output=True, check=True, timeout=30,
            ).stdout
            worktree_bytes = (REPO_ROOT / rel).read_bytes()
            self.assertEqual(
                _normalize_newlines_bytes(worktree_bytes),
                _normalize_newlines_bytes(baseline_bytes),
                f"worktree:{rel}",
            )
            index_out = subprocess.run(
                ["git", "ls-files", "-s", "--", rel],
                cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8",
                check=True, timeout=30,
            ).stdout.split()
            self.assertEqual(index_out[1], base_blob, f"index:{rel}")

    def test_newline_normalization_handles_crlf_cr_and_lf_worktrees(self) -> None:
        lf = b"{\n  \"version\": \"0.8.5\",\n  \"items\": [\n    1\n  ]\n}\n"
        crlf = lf.replace(b"\n", b"\r\n")
        cr_only = lf.replace(b"\n", b"\r")
        mixed = b"a\r\nb\rc\nd\r\ne"
        self.assertEqual(_normalize_newlines_bytes(lf), lf)
        self.assertEqual(_normalize_newlines_bytes(crlf), lf)
        self.assertEqual(_normalize_newlines_bytes(cr_only), lf)
        self.assertEqual(_normalize_newlines_bytes(mixed), b"a\nb\nc\nd\ne")
        # Content comparison in worktree baseline check uses the same normalization.
        for candidate in (lf, crlf, cr_only):
            self.assertEqual(
                _normalize_newlines_bytes(candidate), _normalize_newlines_bytes(lf)
            )
        self.assertNotEqual(
            _normalize_newlines_bytes(lf + b"changed\n"),
            _normalize_newlines_bytes(crlf),
        )


if __name__ == "__main__":
    unittest.main()
