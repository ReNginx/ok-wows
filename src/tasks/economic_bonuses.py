"""按游戏显示顺序读取消耗型经济加成。所有操作仅针对前三档。"""

import re
import unicodedata

from ok import Box

from src.tasks.feature_ocr import annotated_box, clipped_box, read_bonus_text


BONUS_AMOUNTS = {
    "Credits Bonus": (20, 40, 160),
    "Ship XP Bonus": (100, 200, 800),
    "Commander XP Bonus": (100, 200, 800),
    "Free XP Bonus": (300, 600, 2400),
}
UNMOUNTED = "Do not mount"
TIERS = ("Common (gray)", "Special (green)", "Rare (blue)")
BONUS_OPTIONS = (UNMOUNTED, *TIERS)


def _compact(text):
    return "".join(unicodedata.normalize("NFKC", text).split()).casefold()


def _percent(text):
    match = re.fullmatch(r"\+?([0-9]{1,5})%", _compact(text))
    return int(match[1]) if match else None


def read_totals(task):
    """返回各槽的总百分比和可点击文字框，保留永久加成作为基准。"""
    frame = task.frame
    anchor = annotated_box("Install-Best-Buff", frame)
    if anchor is None:
        return None
    # 以底部按钮距画面中心的距离还原 UI 缩放，适配不同宽高比。
    middle = frame.shape[1] / 2
    x, y = anchor.center()
    scale = (x - middle) / 330
    region = clipped_box(frame, middle - 425 * scale, y - 165 * scale,
                         middle + 505 * scale, y - 95 * scale)
    labels = sorted((box for box in read_bonus_text(task, frame, region)
                     if box.confidence >= task.threshold and _percent(box.name) is not None),
                    key=lambda box: box.x)
    if len(labels) != 4:
        return None
    for index, label in enumerate(labels):
        if abs(label.center()[0] - (middle + (240 * index - 320) * scale)) > 40 * scale:
            return None
    return tuple(_percent(label.name) for label in labels), labels


def find_bonus_row(task, card, amount):
    """从当前卡片下的菜单中同时确认目标百分比与同一行的可用库存。"""
    frame = task.frame
    anchor = annotated_box("Install-Best-Buff", frame)
    if anchor is None:
        return None
    x = card.center()[0]
    scale = (anchor.center()[0] - frame.shape[1] / 2) / 330
    # 实测菜单宽 360，每行高 72，只读取前三行。
    top = anchor.center()[1] - 52 * scale
    region = clipped_box(frame, x - 180 * scale, top, x + 180 * scale, top + 216 * scale)
    texts = [item for item in read_bonus_text(task, frame, region) if item.confidence >= task.threshold]
    matches = [item for item in texts if _percent(item.name) == amount
               and abs(item.center()[0] - (x - 80 * scale)) < 32 * scale]
    if len(matches) != 1:
        return None
    label = matches[0]
    # 小字号时“可用”和库存数字可能被分成两个框，只合并同一行右侧的文字。
    inventory = sorted((item for item in texts if item.center()[0] > x + 35 * scale
                        and abs(item.center()[1] - label.center()[1]) < 18 * scale),
                       key=lambda item: item.x)
    stock = re.fullmatch(r"(?:可用|available):?([0-9]+)", "".join(_compact(item.name) for item in inventory))
    if not stock or int(stock[1]) == 0:
        return None
    return Box(label.x, label.y, label.width, label.height,
               min(item.confidence for item in [label, *inventory]), f"Bonus +{amount}%")
