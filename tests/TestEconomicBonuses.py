"""回放 12 月 20 日港口故障、四个菜单和已安装的加成。"""

import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
from ok import Box

from src.tasks.AutoPveBattleTask import AutoPveBattleTask
from src.tasks.ScreenRecognitionTestTask import ScreenRecognitionTestTask
from src.tasks.economic_bonuses import BONUS_AMOUNTS, BONUS_OPTIONS, TIERS, UNMOUNTED, find_bonus_row, read_totals
from tests.ocr_support import bind_ocr


def crop(name):
    return cv2.imread(str(Path(__file__).parent / "fixtures" / "economic_bonuses" / f"{name}.png"))


def bonus_frame(totals="base", menu=None):
    frame = np.zeros((1234, 2926, 3), np.uint8)
    frame[340:427, 1020:1980] = crop(totals)
    if menu is not None:
        x = 957 + menu * 240
        frame[458:686, x:x + 372] = crop(("credits", "ship", "commander", "free")[menu])
    return frame


class TestEconomicBonuses(unittest.TestCase):
    def setUp(self):
        self.executor = MagicMock()
        self.executor.scene = None
        self.task = AutoPveBattleTask(self.executor, None)
        self.task.config = dict(self.task.default_config)
        bind_ocr(self.executor)

    def test_only_three_tiers_and_off(self):
        diagnostic = ScreenRecognitionTestTask(self.executor, None)
        self.assertEqual(4, len(BONUS_AMOUNTS))
        self.assertEqual(4, len(BONUS_OPTIONS))
        for key in BONUS_AMOUNTS:
            self.assertNotIn(key, diagnostic.default_config)
            self.assertEqual(UNMOUNTED, self.task.config[key])
            self.assertEqual(list(BONUS_OPTIONS), self.task.config_type[key]["options"])
            for choice in BONUS_OPTIONS:
                self.assertIsNone(self.task.validate_config(key, choice))
            self.assertIsNotNone(self.task.validate_config(key, "Red"))

    def test_port_ignores_icon_color_but_requires_expanded_row(self):
        frame = np.zeros((2160, 5120, 3), np.uint8)
        frame[465:710, 4500:] = crop("port-green")
        for color in (None, (225, 64, 8), (0, 0, 0)):
            if color:
                frame[550:638, 4550:5100] = color
            for scale in (1, .5):
                image = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                match = self.task.find_one("Addon-Selector", frame=image)
                self.assertIsNotNone(match)
                self.assertEqual((round(4825 * scale), round(626 * scale)), match.center())
        frame[639:710] = 0
        self.assertIsNone(self.task.find_one("Addon-Selector", frame=frame))

    def test_ocr_totals_and_every_supported_menu_row(self):
        for name, expected in (("base", (10, 105, 115, 150)), ("gray", (30, 205, 215, 450)),
                               ("green", (50, 305, 315, 750))):
            self.executor.frame = bonus_frame(name)
            self.assertEqual(expected, read_totals(self.task)[0])
        for i, amounts in enumerate(BONUS_AMOUNTS.values()):
            self.executor.frame = bonus_frame(menu=i)
            cards = read_totals(self.task)[1]
            for row, amount in enumerate(amounts):
                with self.subTest(i=i, amount=amount):
                    match = find_bonus_row(self.task, cards[i], amount)
                    self.assertIsNotNone(match)
                    self.assertAlmostEqual(498 + 72 * row, match.center()[1], delta=6)
            self.assertIsNone(find_bonus_row(self.task, cards[(i + 1) % 4], amounts[0]))

    def test_never_select_price_zero_stock_or_stock_from_next_row(self):
        self.executor.frame = bonus_frame()
        card = Box(1100, 370, 88, 40)
        label = Box(1040, 490, 40, 20, .99, "+20%")
        for text, y, ok in (("可用：0", 490, False), ("购买：12", 490, False),
                            ("可用：5", 562, False), ("Available: 1", 490, True)):
            with patch.object(self.task, "ocr", return_value=[label, Box(1220, y, 90, 20, .99, text)]):
                self.assertEqual(ok, bool(find_bonus_row(self.task, card, 20)))
        with patch.object(self.task, "ocr", return_value=[label, Box(1220, 490, 40, 20, .99, "可用："),
                                                         Box(1270, 491, 40, 20, .99, "1 705")]):
            self.assertIsNotNone(find_bonus_row(self.task, card, 20))

    def prepare(self):
        return self.task._prepare_loadout_page("Addon-Selector", "addon", "Remove-All-Buff", "Install-Best-Buff")

    def test_replay_real_menu_and_installed_card_crops(self):
        # 以真实的未安装和绿色截图逐列拼出安装过程中四次预期反馈。
        self.task.config.update(dict.fromkeys(BONUS_AMOUNTS, TIERS[1]))
        self.task._detect_scene = MagicMock(side_effect=["addon", "main"])
        self.task.find_one = lambda name, **kw: name if name == "Install-Best-Buff" else None
        self.task.wait_until = lambda condition, **kw: condition()
        self.task.send_key = MagicMock()
        self.task.sleep = MagicMock()
        self.task.log_info = MagicMock()
        self.executor.frame = bonus_frame()
        installed = bonus_frame("green")
        clicks = []

        def click(box, **kw):
            index, choosing = divmod(len(clicks), 2)
            x, y = box.center()
            if choosing:
                self.assertAlmostEqual(570, y, delta=6)
                self.assertAlmostEqual(1064 + 240 * index, x, delta=12)
            else:
                self.assertAlmostEqual(388, y, delta=6)
                self.assertAlmostEqual(1144 + 240 * index, x, delta=8)
            clicks.append(box.name)
            frame = bonus_frame(menu=None if choosing else index)
            end = 1020 + 240 * (index + choosing)
            frame[340:427, :end] = installed[340:427, :end]
            self.executor.frame = frame

        self.task.click = click
        self.assertTrue(self.prepare())
        self.assertEqual(8, len(clicks))

    def test_mixed_settings_verify_increment_and_return(self):
        self.task.config.update(dict(zip(BONUS_AMOUNTS, (TIERS[2], UNMOUNTED, TIERS[0], TIERS[1]))))
        cards = [Box(1, 1, 5, 5, name=key) for key in BONUS_AMOUNTS]
        totals = [(10, 105, 115, 150), (170, 105, 115, 150), (170, 105, 215, 150), (170, 105, 215, 750)]
        self.task._detect_scene = MagicMock(side_effect=["addon", "main"])
        self.task.find_one = lambda name, **kw: name if name == "Install-Best-Buff" else None
        self.task.wait_until = lambda condition, **kw: condition()
        self.task.click = MagicMock()
        self.task.send_key = MagicMock()
        self.task.sleep = MagicMock()
        self.task.log_info = MagicMock()
        with patch("src.tasks.AutoPveBattleTask.read_totals", side_effect=[(t, cards) for t in totals]), \
             patch("src.tasks.AutoPveBattleTask.find_bonus_row", side_effect=lambda task, card, n: str(n)):
            self.assertTrue(self.prepare())
        self.assertEqual([cards[0], "160", cards[2], "100", cards[3], "600"],
                         [c.args[0] for c in self.task.click.call_args_list])
        self.task.send_key.assert_called_once_with("esc", after_sleep=0)

    def test_missing_row_or_unchanged_total_blocks_battle(self):
        self.task.config["Credits Bonus"] = TIERS[1]
        self.task._detect_scene = MagicMock(return_value="addon")
        self.task.find_one = lambda name, **kw: name if name == "Install-Best-Buff" else None
        self.task.wait_until = lambda condition, **kw: condition()
        self.task.send_key = MagicMock()
        self.task._save_failure_screenshot = MagicMock()
        self.task.log_error = MagicMock()
        for menu in (None, 0):
            self.executor.frame = bonus_frame(menu=menu)
            self.task.click = MagicMock()
            self.assertFalse(self.prepare())
            self.assertEqual(1 if menu is None else 2, self.task.click.call_count)
            self.task.send_key.assert_not_called()
