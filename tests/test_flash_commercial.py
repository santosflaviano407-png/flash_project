from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.billing_audit import CommercialGuard
from core.engine import FlashAgentEngine
from core.onboarding import OnboardingManager
from core.storage import IsolatedAccountStorage
from evolution.lab import ControlledEvolutionLab


class FlashCommercialSuiteTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.storage = IsolatedAccountStorage(Path(self._tmp.name) / "accounts")
        self.guard = CommercialGuard(self.storage)
        self.engine = FlashAgentEngine(self.storage, guard=self.guard)
        self.lab = ControlledEvolutionLab(self.storage, engine=self.engine, guard=self.guard)
        self.onboarding = OnboardingManager(self.storage)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_autonomous_study_approval_and_audit(self) -> None:
        acc = "acc_suite_1"
        self.guard.set_plan(acc, "pro")
        self.onboarding.configure_account(acc, display_name="Ana", language="pt")

        briefing = self.lab.run_autonomous_study(acc, Path.cwd())
        self.assertGreaterEqual(len(briefing["pending_proposals"]), 1)

        approved = self.lab.approve_proposal(acc)
        self.assertEqual(approved["status"], "executed")
        self.assertEqual(approved["agent_execution"]["agent_status"], "executed")

        events = [e["event_type"] for e in self.guard.list_audit_events(acc)]
        self.assertIn("proposal_approved_executed", events)

    def test_blocks_personal_data_destruction_or_exposure(self) -> None:
        acc = "acc_suite_guard"
        with self.assertRaises(PermissionError):
            self.lab.propose_and_validate(
                account_id=acc,
                skill_name="dangerous_action",
                description="delete_personal and export_secrets",
                code="def run(p):\n    return p",
            )

    def test_multilingual_return_greeting(self) -> None:
        acc = "acc_suite_en"
        self.onboarding.configure_account(acc, display_name="Sam", language="en")
        msg = self.onboarding.build_return_greeting(acc, "All checks green", "Remote HTTPS", 1)
        self.assertIn("Welcome back, Sam", msg)


if __name__ == "__main__":
    unittest.main()
