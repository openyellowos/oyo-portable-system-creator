from __future__ import annotations

import contextlib
import io
import unittest
from unittest.mock import Mock, patch

from src.core.controller import Controller
from src.main import run_cli


class CliDryRunTests(unittest.TestCase):
    def test_cli_dry_run_validates_estimate_without_running_device_workflow(self) -> None:
        class Workflow:
            def __init__(self) -> None:
                self.validated = []

            def precheck(self, state) -> None:
                self.validated.append(state)
                state.metadata["source_path"] = "/temporary-source"
                state.metadata["copy_bytes"] = 1234
                state.used_bytes = 1234
                state.required_bytes = 2345

            def run_create(self, _state):
                raise AssertionError("CLI --dry-run must not run create workflow")

            def run_backup(self, _state):
                raise AssertionError("CLI --dry-run must not run backup workflow")

        for mode in ("create", "backup"):
            with self.subTest(mode=mode):
                workflow = Workflow()
                controller = Controller(workflow)  # type: ignore[arg-type]
                output = io.StringIO()
                with patch("src.main.build_controller", return_value=controller):
                    with contextlib.redirect_stdout(output):
                        result = run_cli([mode, "--target", "/dev/fake", "--dry-run"])

                self.assertEqual(result, 0)
                self.assertEqual(len(workflow.validated), 1)
                self.assertEqual(workflow.validated[0].mode, mode)
                self.assertIn("required_bytes=2345", output.getvalue())


class CliDestructiveConfirmationTests(unittest.TestCase):
    def test_create_and_backup_refuse_without_yes_before_building_controller(self) -> None:
        for mode in ("create", "backup"):
            with self.subTest(mode=mode):
                with patch("src.main.build_controller") as build_controller:
                    with contextlib.redirect_stderr(io.StringIO()) as err:
                        result = run_cli([mode, "--target", "/dev/sdz"])
                self.assertEqual(result, 2)
                self.assertIn("erases ALL DATA", err.getvalue())
                self.assertIn("/dev/sdz", err.getvalue())
                build_controller.assert_not_called()

    def test_force_alone_does_not_bypass_yes_gate(self) -> None:
        with patch("src.main.build_controller") as build_controller:
            with contextlib.redirect_stderr(io.StringIO()) as err:
                result = run_cli(["create", "--target", "/dev/sdz", "--force"])
        self.assertEqual(result, 2)
        self.assertIn("deprecated", err.getvalue())
        self.assertIn("erases ALL DATA", err.getvalue())
        build_controller.assert_not_called()

    def test_yes_enables_controller_but_preserves_all_workflow_safety_checks(self) -> None:
        for mode in ("create", "backup"):
            with self.subTest(mode=mode):
                controller = Mock()
                with patch("src.main.build_controller", return_value=controller):
                    with contextlib.redirect_stdout(io.StringIO()):
                        result = run_cli([mode, "--target", "/dev/sdz", "--yes"])
                self.assertEqual(result, 0)
                controller.run.assert_called_once()
                state = controller.run.call_args.args[0]
                self.assertEqual(state.mode, mode)
                self.assertTrue(state.options["yes"])
                self.assertFalse(state.options["force"])

    def test_yes_and_force_warn_force_cannot_bypass_checks(self) -> None:
        controller = Mock()
        with patch("src.main.build_controller", return_value=controller):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                with contextlib.redirect_stdout(io.StringIO()):
                    result = run_cli(["create", "--target", "/dev/sdz", "--yes", "--force"])
        self.assertEqual(result, 0)
        self.assertIn("does not bypass device checks", err.getvalue())
        controller.run.assert_called_once()



if __name__ == "__main__":
    unittest.main()
