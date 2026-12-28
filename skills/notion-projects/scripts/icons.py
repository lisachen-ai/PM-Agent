"""Unique emoji page icons for Notion projects (spec PM_dev/2026-11-26-notion-project-emoji-design.md)."""

POOLS = {
    "工作": ["💼", "🛠️", "📊", "🧩", "⚙️", "🗂️", "🧪", "📐", "🖥️", "🔧", "📦", "🧭"],
    "接案": ["🤝", "💰", "🧾", "📝", "🎨", "📣", "🪄", "🏷️", "📸", "🎬", "✍️", "🧵"],
    "個人": ["🎯", "📚", "🧠", "🌟", "🎓", "🏃", "🧘", "🎸", "🗺️", "🧗", "🔭", "📓"],
    "生活": ["🏠", "🌱", "🍳", "🧺", "🛒", "🐾", "🌿", "🧹", "🎁", "🚲", "☕", "🌙"],
    "通用": ["🔶", "🔷", "🟢", "🟣", "🟠", "🔺", "🔹", "⭐", "🍀", "🌀", "🪐", "🌈"],
}


# Reserved for 構想中 ideas; never handed out as a unique project icon.
IDEA_ICON = "💡"


def pick_icon(domain, used):
    """First unused emoji of the domain's pool, then of the general pool; None when all are used."""
    for emoji in POOLS.get(domain or "", []) + POOLS["通用"]:
        if emoji not in used:
            return emoji
    return None


def has_icon(page):
    """True for any icon type (emoji, uploaded file, external, custom emoji); icon_of reads emoji only."""
    return bool((page or {}).get("icon"))


def icon_of(page):
    icon = (page or {}).get("icon") or {}
    return icon.get("emoji") if icon.get("type") == "emoji" else None
