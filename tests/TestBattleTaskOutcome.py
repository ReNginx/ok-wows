"""通过真实框架执行循环验证失败不会触发完成信号、退出游戏或退出程序。"""

import time
import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import numpy as np
from ok.task.TaskExecutor import TaskExecutor

from src.tasks.AutoPveBattleTask import AutoPveBattleTask


class TestBattleTaskOutcome(unittest.TestCase):
    def execute_once(self, failure=None, *, exit_setting="config", detail=None):
        executor = MagicMock()
        executor.scene = None
        executor.paused = False
        executor._last_frame_time = time.time()
        executor._frame = np.zeros((12, 24, 3), dtype=np.uint8)
        executor.exit_event.is_set.side_effect = [False, True]
        app = MagicMock()
        app.tr.side_effect = lambda text: text
        task = AutoPveBattleTask(executor, app)
        task.config = dict(task.default_config)
        task.config["Consecutive Failure Limit"] = 1
        task.config["Exit After Task"] = exit_setting == "config"
        task.exit_after_task = exit_setting == "attribute"
        task.config["Close Game After Completion"] = failure is not None
        executor.next_task.return_value = (task, False, False)

        def result(stage):
            if failure == stage:
                if detail:
                    task.log_error(detail)
                return False
            return True

        port_calls = 0

        def port(**kwargs):
            nonlocal port_calls
            port_calls += 1
            return result("startup" if port_calls == 1 else "return_port")

        with ExitStack() as stack:
            for method, stage in (("ensure_in_front", "focus"),
                                  ("_prepare_and_join_first_battle", "prepare"),
                                  ("_run_until_result", "battle"),
                                  ("_transition_battle_end", "transition"),
                                  ("_collect_containers", "containers")):
                stack.enter_context(patch.object(task, method, side_effect=lambda *a, stage=stage, **kw: result(stage)))
            stack.enter_context(patch.object(task, "_return_to_main", side_effect=port))
            stack.enter_context(patch("src.task_failure_capture.save_failure_screenshot"))
            stack.enter_context(patch("ok.task.TaskExecutor.prevent_sleeping"))
            stack.enter_context(patch("ok.task.TaskExecutor.time.sleep"))
            stack.enter_context(patch("ok.task.TaskExecutor.alert_info"))
            events = stack.enter_context(patch("ok.task.TaskExecutor.communicate"))
            TaskExecutor.execute(executor)  # 保留真实 run 和真实框架分支，只隔离游戏操作及等待。
        self.assertFalse(task.running)
        self.assertIsNone(executor.current_task)
        return task, executor, events

    def test_every_failure_stage_blocks_both_framework_exit_settings(self):
        for stage in ("focus", "startup", "prepare", "battle", "transition", "return_port", "containers"):
            for setting in ("config", "attribute"):
                with self.subTest(stage=stage, exit_setting=setting):
                    task, executor, events = self.execute_once(stage, exit_setting=setting)
                    self.assertTrue(task.info["Error"])
                    events.task_done.emit.assert_not_called()
                    events.quit.emit.assert_not_called()
                    executor.device_manager.stop_hwnd.assert_not_called()
                    events.notification.emit.assert_called_once()
                    self.assertEqual(task.info["Error"], events.notification.emit.call_args.args[0])
                    executor.remove_onetime_task.assert_called_once_with(task)

    def test_specific_failure_reason_reaches_framework_notification(self):
        reason = "战斗流程失败：状态=unknown，原因=状态持续 60 秒未推进。"
        task, executor, events = self.execute_once("battle", detail=reason)
        self.assertEqual(reason, task.info["Error"])
        self.assertEqual(reason, events.notification.emit.call_args.args[0])
        events.task_done.emit.assert_not_called()
        executor.device_manager.stop_hwnd.assert_not_called()

    def test_success_still_completes_and_honors_framework_exit_settings(self):
        for setting in ("config", "attribute"):
            with self.subTest(exit_setting=setting):
                task, executor, events = self.execute_once(exit_setting=setting)
                self.assertNotIn("Error", task.info)
                events.task_done.emit.assert_called_once_with(task)
                executor.device_manager.stop_hwnd.assert_called_once_with()
                events.quit.emit.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
