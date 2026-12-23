import atexit
from contextvars import ContextVar
import threading

from ok import Logger, og
from ok.core.events import communicate
from ok.util.GlobalConfig import basic_options

from src.app_lifecycle import AppLifecycle
from src.companion_apps import WindowsCompanions, resolve_game_target
from src.launch_config import launch_options
from src.tasks.AutoPveBattleTask import AutoPveBattleTask

logger = Logger.get_logger(__name__)


class Globals:

    def __init__(self, exit_event):
        # Disable the framework's app-open launcher, including previously saved settings.
        og.global_config.get_config(basic_options)['Auto Start Game When App Starts'] = False
        settings = og.global_config.get_config(launch_options)
        folder = og.config.get('config_folder', 'configs')
        self.lifecycle = AppLifecycle(
            settings, exit_event,
            WindowsCompanions(settings, folder, lambda: og.executor.ocr_lib()),
            lambda: resolve_game_target(settings.get('Game Path', ''), folder),
            lambda message: communicate.notification.emit(message, '游戏与 UU 自动启动', True, True),
        )
        # This hook also covers the built-in Start button and command-line tasks.
        controller = og.app.start_controller
        self.controller = controller
        original_start_device = controller.start_device

        starting_battle = ContextVar('starting_battle', default=None)
        original_do_start = controller.do_start

        def do_start(task=None, exit_after=False):
            selected = task
            if isinstance(task, int) and 0 <= task < len(og.executor.onetime_tasks):
                selected = og.executor.onetime_tasks[task]
            token = starting_battle.set(selected if isinstance(selected, AutoPveBattleTask) else None)
            try:
                return original_do_start(task, exit_after)
            finally:
                starting_battle.reset(token)

        def start_once(*args, **kwargs):
            if not settings.get('Auto Launch Game and UU'):
                return original_start_device(*args, **kwargs)
            if not self.lifecycle.ensure_started():
                communicate.starting_emulator.emit(True, '游戏与 UU 自动启动失败，请查看日志。', 0)
                return False
            return self.wait_for_game_window()

        def start_device(*args, **kwargs):
            battle = starting_battle.get()
            if battle is None:
                return start_once(*args, **kwargs)
            limit = battle.config.get("Consecutive Failure Limit", 3)
            battle.startup_failures = 0
            for failures in range(limit):
                if exit_event.is_set():
                    return False
                try:
                    if failures:
                        ready = self.lifecycle.restart_for_retry(exit_event.is_set) and self.wait_for_game_window()
                    else:
                        ready = start_once(*args, **kwargs)
                    if ready:
                        battle.startup_failures = failures
                        return True
                    reason = "游戏或 UU 启动失败，请查看日志。"
                except Exception as error:
                    reason = str(error)
                battle.log_warning(f"启动连续失败 {failures + 1}/{limit} 次：{reason}")
                if failures + 1 == limit:
                    communicate.starting_emulator.emit(True, reason, 0)
            return False

        controller.do_start = do_start
        controller.start_device = start_device
        atexit.register(self.lifecycle.shutdown)

        def watch_exit():
            exit_event.wait()
            self.lifecycle.shutdown()

        threading.Thread(target=watch_exit, name='GameUUExit', daemon=True).start()

    def wait_for_game_window(self):
        controller = self.controller
        if not controller._wait_until_device_ready(refresh_first=True):
            return False
        if not controller._wait_until_started_window_stable():
            return False
        communicate.starting_emulator.emit(True, None, 0)
        return True
