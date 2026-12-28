# scripts/pm_colors.py
MEMBER_COLORS = [
    {"red": 0.29, "green": 0.56, "blue": 0.85},
    {"red": 0.15, "green": 0.68, "blue": 0.38},
    {"red": 0.90, "green": 0.49, "blue": 0.13},
    {"red": 0.56, "green": 0.27, "blue": 0.68},
    {"red": 0.91, "green": 0.30, "blue": 0.24},
    {"red": 0.09, "green": 0.63, "blue": 0.52},
    {"red": 0.91, "green": 0.12, "blue": 0.55},
    {"red": 0.95, "green": 0.61, "blue": 0.07},
]

MEMBER_COLORS_LIGHT = [
    {"red": 0.88, "green": 0.92, "blue": 0.98},
    {"red": 0.88, "green": 0.97, "blue": 0.91},
    {"red": 1.00, "green": 0.95, "blue": 0.88},
    {"red": 0.95, "green": 0.90, "blue": 0.97},
    {"red": 1.00, "green": 0.92, "blue": 0.92},
    {"red": 0.88, "green": 0.97, "blue": 0.96},
    {"red": 0.99, "green": 0.90, "blue": 0.96},
    {"red": 1.00, "green": 0.97, "blue": 0.88},
]

EP_DARK = [
    {"red": 0.10, "green": 0.14, "blue": 0.49},
    {"red": 0.11, "green": 0.37, "blue": 0.13},
    {"red": 0.90, "green": 0.32, "blue": 0.00},
    {"red": 0.29, "green": 0.08, "blue": 0.55},
    {"red": 0.72, "green": 0.11, "blue": 0.11},
]

EP_LIGHT = [
    {"red": 0.91, "green": 0.92, "blue": 0.97},
    {"red": 0.91, "green": 0.96, "blue": 0.91},
    {"red": 1.00, "green": 0.95, "blue": 0.88},
    {"red": 0.95, "green": 0.90, "blue": 0.96},
    {"red": 1.00, "green": 0.92, "blue": 0.93},
]

_GRAY = {"red": 0.7, "green": 0.7, "blue": 0.7}
_GRAY_LIGHT = {"red": 0.95, "green": 0.95, "blue": 0.95}


def member_color_index(members: list, name: str) -> int:
    for i, m in enumerate(members):
        if m.get("name") == name:
            return i
    return -1


def get_member_color(members: list, name: str) -> dict:
    i = member_color_index(members, name)
    if i < 0:
        return _GRAY
    return MEMBER_COLORS[i % len(MEMBER_COLORS)]


def get_member_color_light(members: list, name: str) -> dict:
    i = member_color_index(members, name)
    if i < 0:
        return _GRAY_LIGHT
    return MEMBER_COLORS_LIGHT[i % len(MEMBER_COLORS_LIGHT)]


def get_ep_dark(ep_index: int) -> dict:
    return EP_DARK[ep_index % len(EP_DARK)]


def get_ep_light(ep_index: int) -> dict:
    return EP_LIGHT[ep_index % len(EP_LIGHT)]
