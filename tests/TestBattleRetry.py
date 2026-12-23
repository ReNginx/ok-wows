import unittest
from unittest.mock import MagicMock, call, patch

from ok.task.exceptions import TaskDisabledException
from src.tasks.AutoPveBattleTask import AutoPveBattleTask


class TestBattleRetry(unittest.TestCase):
    def setUp(self):
        self.task = AutoPveBattleTask(MagicMock(), None)
        self.task.config = dict(self.task.default_config)
        self.task._enabled = True
        self.task.executor.exit_event.is_set.return_value = False
        self.task.ensure_in_front = MagicMock(return_value=True)
        self.task._prepare_and_join_first_battle = MagicMock(return_value=True)
        self.task._return_to_main = MagicMock(return_value=True)
        self.task._finish_successfully = MagicMock()
        self.task._run_until_result = MagicMock()
        self.app = self.enterContext(patch('src.tasks.AutoPveBattleTask.og'))
        self.restart = self.app.my_app.lifecycle.restart_for_retry

    def test_third_failure_stops_without_fourth_attempt(self):
        self.task._run_until_result.side_effect = RuntimeError("battle failed")
        with self.assertRaisesRegex(RuntimeError, "battle failed"):
            self.task.run()
        self.assertEqual(3, self.task._run_until_result.call_count)
        self.assertEqual(2, self.restart.call_count)
        self.task._finish_successfully.assert_not_called()

    def test_repeated_restart_errors_consume_remaining_attempts(self):
        self.task._run_until_result.side_effect = RuntimeError("first failure")
        self.restart.side_effect = RuntimeError("restart failed")
        with self.assertRaisesRegex(RuntimeError, "restart failed"):
            self.task.run()
        self.assertEqual(2, self.restart.call_count)
        self.task._run_until_result.assert_called_once()

    def test_startup_failures_share_the_first_battle_budget(self):
        self.task.startup_failures = 2
        self.task._run_until_result.side_effect = RuntimeError("battle failed")
        with self.assertRaisesRegex(RuntimeError, "battle failed"):
            self.task.run()
        self.restart.assert_not_called()
        self.assertEqual(0, self.task.startup_failures)

    def test_success_resets_streak_and_preserves_battle_count(self):
        self.task.config.update({"Battle Count": 2, "Consecutive Failure Limit": 2})
        self.task._run_until_result.side_effect = [False, "continued", False, "left"]
        self.task._return_to_main.side_effect = [True, "active_battle", "active_battle"]
        self.task.run()
        self.assertNotIn("Error", self.task.info)
        self.assertEqual([call(True), call(True), call(False), call(False)],
                         self.task._run_until_result.call_args_list)
        self.assertEqual(2, self.restart.call_count)
        self.task._prepare_and_join_first_battle.assert_called_once()
        self.task._finish_successfully.assert_called_once()

    def test_retries_only_cleanup_after_last_battle(self):
        self.task._run_until_result.return_value = "left"
        self.task._finish_successfully.side_effect = [RuntimeError("containers"), None]
        self.task.run()
        self.task._run_until_result.assert_called_once()
        self.restart.assert_called_once()
        self.assertEqual(2, self.task._finish_successfully.call_count)

    def test_manual_stop_skips_recovery(self):
        self.task._run_until_result.side_effect = TaskDisabledException
        with self.assertRaises(TaskDisabledException):
            self.task.run()
        self.restart.assert_not_called()
