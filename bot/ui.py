"""Centralized UI: all menus, keyboards, message templates, and formatting."""
from pyrogram.types import (
    InlineKeyboardButton as Btn,
    InlineKeyboardMarkup as Inline,
    ReplyKeyboardMarkup as Reply,
    KeyboardButton,
)


# ─── Persistent Reply Keyboard (always visible at bottom) ─────────────────────

MAIN_KEYBOARD = Reply(
    [
        [KeyboardButton("\U0001F4CA Status"), KeyboardButton("\u2699\uFE0F Settings")],
        [KeyboardButton("\U0001F50D Search"), KeyboardButton("\U0001F4DC History")],
    ],
    resize_keyboard=True,
    is_persistent=True,
)


# ─── Main Menu (inline buttons in /start) ─────────────────────────────────────

MAIN_MENU = Inline([
    [Btn("\U0001F4CA Dashboard", callback_data="menu:status"),
     Btn("\u2699\uFE0F Settings", callback_data="menu:settings")],
    [Btn("\U0001F50D Search Torrents", callback_data="menu:search"),
     Btn("\U0001F4DC History", callback_data="menu:history")],
    [Btn("\U0001F4CA Stats", callback_data="menu:stats"),
     Btn("\U0001F5A5 System", callback_data="menu:sysinfo")],
    [Btn("\u2753 Help", callback_data="menu:help")],
])

BACK_TO_MENU = Inline([[Btn("\u25C0 Back to Menu", callback_data="menu:home")]])


# ─── Welcome Message ──────────────────────────────────────────────────────────

WELCOME_TEXT = (
    "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
    "  \U0001F680  <b>UNIVERSAL DOWNLOAD BOT</b>\n"
    "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n\n"
    "Just send me any of these:\n\n"
    "  \U0001F9F2  <b>Magnet link</b>\n"
    "  \U0001F4E6  <b>.torrent file</b>\n"
    "  \U0001F3AC  <b>YouTube / Social media URL</b>\n"
    "  \U0001F517  <b>Any direct download link</b>\n"
    "  \U0001F4CE  <b>Any file</b> \u2014 re-upload with your settings\n\n"
    "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
    "  Use the <b>buttons below</b> or tap the menu."
)

HELP_TEXT = (
    "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
    "  \u2753  <b>COMMANDS</b>\n"
    "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n\n"
    "<b>Downloads:</b>\n"
    "  /search &lt;query&gt; \u2014 Search torrents\n"
    "  /batch + URLs \u2014 Download multiple URLs\n"
    "  /cancel \u2014 Cancel all downloads\n"
    "  /speed [KB/s] \u2014 Set speed limit\n\n"
    "<b>Media Tools:</b>\n"
    "  /rename &lt;name&gt; \u2014 Rename file (reply)\n"
    "  /extract_audio \u2014 Get audio from video (reply)\n"
    "  /compress [MB] \u2014 Compress video (reply)\n"
    "  /screenshot [N] \u2014 Screenshots from video (reply)\n\n"
    "<b>Settings:</b>\n"
    "  /settings \u2014 Upload preferences\n"
    "  /setcaption &lt;text&gt; \u2014 Custom caption\n"
    "  /setthumb \u2014 Set thumbnail (reply to photo)\n\n"
    "<b>Admin:</b>\n"
    "  /users \u2014 User list\n"
    "  /ban &lt;id&gt; / /unban &lt;id&gt;\n"
    "  /broadcast \u2014 Message all users\n"
    "  /sysinfo \u2014 Server info"
)


# ─── Settings Panel ───────────────────────────────────────────────────────────

def settings_keyboard(mode: str, has_thumb: bool, has_caption: bool) -> Inline:
    mode_row = []
    for m in ("document", "video", "audio"):
        label = f"\u2705 {m.title()}" if mode == m else m.title()
        mode_row.append(Btn(label, callback_data=f"setmode:{m}"))

    thumb_label = "\U0001F5BC Thumbnail \u2705" if has_thumb else "\U0001F5BC Thumbnail"
    caption_label = "\U0001F4DD Caption \u2705" if has_caption else "\U0001F4DD Caption"

    return Inline([
        mode_row,
        [Btn(thumb_label, callback_data="settings:thumb"),
         Btn(caption_label, callback_data="settings:caption")],
        [Btn("\u25C0 Menu", callback_data="menu:home")],
    ])


def settings_text(mode: str, caption: str, has_thumb: bool) -> str:
    return (
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
        "  \u2699\uFE0F  <b>UPLOAD SETTINGS</b>\n"
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n\n"
        f"  <b>Mode:</b>        {mode}\n"
        f"  <b>Caption:</b>     {caption or 'filename'}\n"
        f"  <b>Thumbnail:</b>   {'custom' if has_thumb else 'auto'}\n\n"
        "<i>Tap buttons to change settings.</i>"
    )


# ─── Dashboard ────────────────────────────────────────────────────────────────

def dashboard_keyboard() -> Inline:
    return Inline([
        [Btn("\U0001F504 Refresh", callback_data="refresh_dash"),
         Btn("\u25C0 Menu", callback_data="menu:home")],
    ])


# ─── Download Progress ────────────────────────────────────────────────────────

def progress_bar(pct: float, length: int = 20) -> str:
    filled = int(length * pct / 100)
    empty = length - filled
    # Use gradient blocks for smoother look
    if filled == length:
        return "\u2588" * length
    bar = "\u2588" * filled
    # Partial fill for the next block
    remainder = (pct / 100 * length) - filled
    if remainder > 0.75:
        bar += "\u2593"
    elif remainder > 0.5:
        bar += "\u2592"
    elif remainder > 0.25:
        bar += "\u2591"
    else:
        bar += "\u2591"
    bar += " " * max(0, length - len(bar))
    return bar


def torrent_progress_text(name: str, pct: float, dl_speed: str, ul_speed: str,
                          seeds: int, peers: int, size_done: str, size_total: str,
                          ratio: float, eta: str, state: str) -> str:
    bar = progress_bar(pct)
    lines = [
        f"\U0001F4E5 <b>{name}</b>",
        "",
        f"<code>{bar}</code>  <b>{pct:.1f}%</b>",
        "",
        f"  \u2B07 {dl_speed}    \u2B06 {ul_speed}",
        f"  \U0001F465 {seeds} seeds \u00B7 {peers} peers",
        f"  \U0001F4BE {size_done} / {size_total}",
    ]
    if ratio > 0:
        lines.append(f"  \U0001F504 Ratio: {ratio:.2f}")
    if eta:
        lines.append(f"  \u23F1 ETA: {eta}")
    if state == "stalled":
        lines.append("\n  \u26A0\uFE0F <i>Waiting for peers...</i>")
    elif state == "paused":
        lines.append("\n  \u23F8\uFE0F <i>Paused</i>")
    return "\n".join(lines)


def torrent_buttons(hash_prefix: str, paused: bool) -> Inline:
    if paused:
        return Inline([[
            Btn("\u25B6\uFE0F Resume", callback_data=f"resume:{hash_prefix}"),
            Btn("\U0001F5D1 Remove", callback_data=f"remove:{hash_prefix}"),
        ]])
    else:
        return Inline([[
            Btn("\u23F8\uFE0F Pause", callback_data=f"pause:{hash_prefix}"),
            Btn("\U0001F5D1 Remove", callback_data=f"remove:{hash_prefix}"),
        ]])


def ytdlp_progress_text(title: str, pct: float, speed: str, eta: str) -> str:
    bar = progress_bar(pct)
    lines = [
        f"\U0001F3AC <b>{title}</b>",
        "",
        f"<code>{bar}</code>  <b>{pct:.1f}%</b>",
    ]
    if speed:
        lines.append(f"  \u2B07 {speed}")
    if eta:
        lines.append(f"  \u23F1 {eta}")
    return "\n".join(lines)


def upload_progress_text(name: str, pct: float, size_done: str, size_total: str, speed: str) -> str:
    bar = progress_bar(pct)
    return (
        f"\U0001F4E4 <b>Uploading</b>\n\n"
        f"<code>{bar}</code>  <b>{pct:.1f}%</b>\n\n"
        f"  {size_done} / {size_total}\n"
        f"  \u2B06 {speed}"
    )


# ─── Download Complete Card ───────────────────────────────────────────────────

def complete_card(name: str, size: str, files: int, duration: str) -> str:
    return (
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
        f"  \u2705  <b>DOWNLOAD COMPLETE</b>\n"
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n\n"
        f"  <b>{name}</b>\n\n"
        f"  \U0001F4BE Size: {size}\n"
        f"  \U0001F4C1 Files: {files}\n"
        f"  \u23F1 Time: {duration}"
    )


def failed_card(name: str, error: str) -> str:
    return (
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
        f"  \u274C  <b>DOWNLOAD FAILED</b>\n"
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n\n"
        f"  <b>{name}</b>\n"
        f"  {error}"
    )


# ─── File Selection ───────────────────────────────────────────────────────────

def file_selection_text(selected: int, total: int, total_size: str) -> str:
    return (
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
        f"  \U0001F4C1  <b>SELECT FILES</b>\n"
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n\n"
        f"  {selected} / {total} files selected\n"
        f"  \U0001F4BE Total: {total_size}\n\n"
        "<i>Tap files to toggle selection.</i>"
    )


def file_selection_buttons(
    files: list, selected: set, page: int, total_pages: int,
    hash_prefix: str, start_idx: int, end_idx: int, total_size: str,
) -> Inline:
    buttons = []
    for i in range(start_idx, end_idx):
        f = files[i]
        check = "\u2705" if i in selected else "\u2B1C"
        name = f["name"].split("/")[-1]
        # Truncate smartly
        if len(name) > 28:
            name = name[:25] + "..."
        from .progress import format_size
        buttons.append([Btn(
            f"{check} {name} ({format_size(f['size'])})",
            callback_data=f"fsel:{hash_prefix}:{i}",
        )])

    # Navigation
    nav = []
    if page > 0:
        nav.append(Btn("\u25C0 Prev", callback_data=f"fpage:{hash_prefix}:{page-1}"))
    if total_pages > 1:
        nav.append(Btn(f"{page+1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(Btn("Next \u25B6", callback_data=f"fpage:{hash_prefix}:{page+1}"))
    if nav:
        buttons.append(nav)

    # Actions
    buttons.append([Btn(
        f"\u2B07 Download ({len(selected)} files, {total_size})",
        callback_data=f"fstart:{hash_prefix}",
    )])
    buttons.append([
        Btn("\u2611 All", callback_data=f"fsall:{hash_prefix}"),
        Btn("\u2610 None", callback_data=f"fsnone:{hash_prefix}"),
        Btn("\u274C Cancel", callback_data=f"fcancel:{hash_prefix}"),
    ])

    return Inline(buttons)


# ─── Search Results ───────────────────────────────────────────────────────────

def search_results_text(query: str, results: list) -> str:
    from .progress import format_size
    lines = [
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500",
        f"  \U0001F50D  <b>SEARCH: {query}</b>",
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500",
        "",
    ]
    for i, r in enumerate(results):
        lines.append(
            f"<b>{i+1}.</b> {r.title}\n"
            f"     {format_size(r.size)}  \u2022  "
            f"\u2B06{r.seeders}  \u2B07{r.leechers}  \u2022  {r.indexer}"
        )
    return "\n".join(lines)


# ─── Format Selection (yt-dlp) ────────────────────────────────────────────────

def format_selection_text(title: str, duration: str) -> str:
    lines = [
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500",
        f"  \U0001F3AC  <b>{title}</b>",
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500",
    ]
    if duration:
        lines.append(f"  \u23F1 {duration}")
    lines.append("\n<i>Select quality:</i>")
    return "\n".join(lines)


# ─── Photo Upload Choice ─────────────────────────────────────────────────────

def photo_choice_keyboard(msg_id: int) -> Inline:
    return Inline([
        [Btn("\U0001F5BC Save as Thumbnail", callback_data=f"savethumb:{msg_id}"),
         Btn("\U0001F504 Re-upload", callback_data=f"reupphoto:{msg_id}")],
    ])


# ─── History ──────────────────────────────────────────────────────────────────

def history_text(entries: list) -> str:
    from .progress import format_size
    lines = [
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500",
        "  \U0001F4DC  <b>RECENT DOWNLOADS</b>",
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500",
        "",
    ]
    icons = {"completed": "\u2705", "failed": "\u274C", "cancelled": "\u23F9"}
    for e in entries:
        icon = icons.get(e.get("status", ""), "\u2753")
        lines.append(f"  {icon} <b>{e.get('name', '?')}</b>")
        lines.append(f"     {format_size(e.get('size', 0))}")
    return "\n".join(lines)


def stats_text(completed: dict, failed: dict, cancelled: dict) -> str:
    from .progress import format_size
    return (
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
        "  \U0001F4CA  <b>STATISTICS</b>\n"
        "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n\n"
        f"  \u2705 Completed: <b>{completed.get('count', 0)}</b>\n"
        f"     Total: {format_size(completed.get('total_size', 0))}\n"
        f"  \u274C Failed: <b>{failed.get('count', 0)}</b>\n"
        f"  \u23F9 Cancelled: <b>{cancelled.get('count', 0)}</b>"
    )
