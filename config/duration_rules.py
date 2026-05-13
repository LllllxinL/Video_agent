"""分镜数规则配置

根据 duration 确定分镜数边界，以及每个镜头的时长限制。
"""

# 分镜数边界（min_duration, max_duration, min_shots, max_shots）
# LLM 在边界内根据内容复杂度自由判断
SHOT_COUNT_RULES: list[tuple[int, int, int, int]] = [
    (4, 5, 1, 1),     # 4-5s  → 强制 1 镜
    (6, 7, 1, 1),     # 6-7s  → 强制 1 镜
    (8, 10, 1, 2),    # 8-10s → 1-2 镜（弹性）
    (11, 15, 1, 3),   # 11-15s → 1-3 镜（弹性，含单镜长视频）
]

# 单镜时长硬下限（低于此值信息密度不足）
MIN_SHOT_DURATION: int = 3

# 单镜时长软上限（多镜时建议遵守，单镜模式可超）
SOFT_MAX_SHOT_DURATION: int = 8

# 默认 duration（用户未指定时）
DEFAULT_DURATION: int = 9


def get_shot_range(duration: int) -> tuple[int, int]:
    """根据 duration 返回 (min_shots, max_shots)。

    超出 SHOT_COUNT_RULES 定义范围时按最近边界处理。
    """
    for min_d, max_d, min_s, max_s in SHOT_COUNT_RULES:
        if min_d <= duration <= max_d:
            return min_s, max_s
    if duration < SHOT_COUNT_RULES[0][0]:
        return SHOT_COUNT_RULES[0][2], SHOT_COUNT_RULES[0][3]
    return SHOT_COUNT_RULES[-1][2], SHOT_COUNT_RULES[-1][3]
