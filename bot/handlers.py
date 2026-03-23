"""All Pyrogram handlers: commands, messages, callbacks."""
import asyncio
import logging
import math
import os
import re
import shutil
import tempfile
import time

import psutil
from pyrogram import Client, filters
from pyrogram.types import (
    Message, CallbackQuery,
    InlineKeyboardButton, InlineKeyboardMarkup,
)
from pyrogram.errors import FloodWait, MessageNotModified

from . import config, database
from .torrent_client import TorrentClient
from .queue import DownloadQueue, QueueItem
from .progress import (
    format_size, format_speed, format_eta, format_duration,
    TorrentProgressUpdater,
)
from .uploader import upload_file, upload_files
from .prowlarr import search_torrents
from .ytdlp import extract_info, parse_formats, download as ytdlp_download, is_ytdlp_url
from .direct_dl import download_url

logger = logging.getLogger(__name__)

FILES_PER_PAGE = 8

# ─── Shared State (set by main.py) ───────────────────────────────────────────
torrent_client: TorrentClient = None
download_queue: DownloadQueue = None
download_tasks: dict = {}       # hash/id -> asyncio.Task
pending_torrents: dict = {}     # hash -> file selection state
queued_items: dict = {}         # hash -> QueueItem
search_results: dict = {}       # user_id -> list


async def _is_authorized(user_id: int) -> bool:
    if user_id == config.OWNER_ID:
        return True
    if await database.is_banned(user_id):
        return False
    if not config.AUTHORIZED_USERS:
        return True
    return user_id in config.AUTHORIZED_USERS


async def _check_rate(user_id: int) -> tuple[bool, str]:
    """Check rate limit. Returns (allowed, message)."""
    if user_id == config.OWNER_ID:
        return True, ""
    allowed, remaining = await database.check_rate_limit(user_id)
    if not allowed:
        return False, f"\u23F3 Rate limited. Try again in {remaining} seconds."
    return True, ""


def _find_hash(prefix: str) -> str | None:
    for h in download_tasks:
        if h.startswith(prefix):
            return h
    for h in pending_torrents:
        if h.startswith(prefix):
            return h
    for h in queued_items:
        if h.startswith(prefix):
            return h
    return None


def register(app: Client):
    """Register all handlers on the Pyrogram app."""
    from . import ui

    # ─── /start ───────────────────────────────────────────────────────

    @app.on_message(filters.command("start") & filters.private)
    async def cmd_start(client: Client, message: Message):
        await database.ensure_user(message.from_user.id, message.from_user.first_name)
        if not await _is_authorized(message.from_user.id):
            return await message.reply("Not authorized.")

        await message.reply(
            ui.WELCOME_TEXT,
            reply_markup=ui.MAIN_MENU,
        )
        # Also set the persistent keyboard
        await message.reply(
            "\u2328\uFE0F <i>Quick access buttons enabled.</i>",
            reply_markup=ui.MAIN_KEYBOARD,
        )

    @app.on_message(filters.command("help") & filters.private)
    async def cmd_help(client, message):
        await message.reply(ui.HELP_TEXT, reply_markup=ui.BACK_TO_MENU)

    # ─── Menu Navigation (inline button routing) ─────────────────────

    @app.on_callback_query(filters.regex(r"^menu:"))
    async def cb_menu(client, query: CallbackQuery):
        target = query.data.split(":")[1]
        await query.answer()

        if target == "home":
            await query.edit_message_text(ui.WELCOME_TEXT, reply_markup=ui.MAIN_MENU)
        elif target == "help":
            await query.edit_message_text(ui.HELP_TEXT, reply_markup=ui.BACK_TO_MENU)
        elif target == "settings":
            user = await database.get_user(query.from_user.id)
            mode = user.get("upload_mode", "document") if user else "document"
            caption = user.get("caption") if user else None
            has_thumb = bool(user and user.get("thumbnail"))
            await query.edit_message_text(
                ui.settings_text(mode, caption, has_thumb),
                reply_markup=ui.settings_keyboard(mode, has_thumb, bool(caption)),
            )
        elif target == "status":
            text = await _build_dashboard()
            await query.edit_message_text(text, reply_markup=ui.dashboard_keyboard())
        elif target == "history":
            entries = await database.get_history(query.from_user.id)
            if entries:
                await query.edit_message_text(
                    ui.history_text(entries), reply_markup=ui.BACK_TO_MENU,
                )
            else:
                await query.edit_message_text("No history yet.", reply_markup=ui.BACK_TO_MENU)
        elif target == "stats":
            stats = await database.get_stats(query.from_user.id)
            await query.edit_message_text(
                ui.stats_text(
                    stats.get("completed", {}),
                    stats.get("failed", {}),
                    stats.get("cancelled", {}),
                ),
                reply_markup=ui.BACK_TO_MENU,
            )
        elif target == "sysinfo":
            cpu = psutil.cpu_percent(interval=0.5)
            mem = psutil.virtual_memory()
            disk = shutil.disk_usage(config.DOWNLOAD_DIR if os.path.exists(config.DOWNLOAD_DIR) else "/")
            total = await database.total_users()
            text = (
                "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
                "  \U0001F5A5  <b>SYSTEM INFO</b>\n"
                "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n\n"
                f"  CPU:  <b>{cpu}%</b>\n"
                f"  RAM:  <b>{mem.percent}%</b> ({format_size(mem.used)} / {format_size(mem.total)})\n"
                f"  Disk: <b>{disk.used / disk.total * 100:.1f}%</b> ({format_size(disk.used)} / {format_size(disk.total)})\n"
                f"  Users: <b>{total}</b>\n"
                f"  Active: <b>{len(download_tasks)}</b>  Queued: <b>{download_queue.queue_length}</b>"
            )
            await query.edit_message_text(text, reply_markup=ui.BACK_TO_MENU)
        elif target == "search":
            await query.edit_message_text(
                "Send /search &lt;query&gt; to search for torrents.",
                reply_markup=ui.BACK_TO_MENU,
            )

    # ─── Reply Keyboard Text Handlers ─────────────────────────────────

    @app.on_message(filters.regex(r"^\U0001F4CA Status$") & filters.private)
    async def kb_status(client, message):
        await cmd_status(client, message)

    @app.on_message(filters.regex(r"^\u2699\uFE0F Settings$") & filters.private)
    async def kb_settings(client, message):
        await cmd_settings(client, message)

    @app.on_message(filters.regex(r"^\U0001F50D Search$") & filters.private)
    async def kb_search(client, message):
        await message.reply("Send /search &lt;query&gt; to search for torrents.")

    @app.on_message(filters.regex(r"^\U0001F4DC History$") & filters.private)
    async def kb_history(client, message):
        await cmd_history(client, message)

    # ─── /settings (upload mode) ──────────────────────────────────────

    @app.on_message(filters.command("settings") & filters.private)
    async def cmd_settings(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        user = await database.get_user(message.from_user.id)
        mode = user.get("upload_mode", "document") if user else "document"
        caption = user.get("caption") if user else None
        has_thumb = bool(user and user.get("thumbnail"))

        await message.reply(
            ui.settings_text(mode, caption, has_thumb),
            reply_markup=ui.settings_keyboard(mode, has_thumb, bool(caption)),
        )

    @app.on_callback_query(filters.regex(r"^setmode:"))
    async def cb_set_mode(client, query: CallbackQuery):
        mode = query.data.split(":")[1]
        await database.set_upload_mode(query.from_user.id, mode)
        await query.answer(f"\u2705 Mode: {mode}")
        # Refresh settings panel
        user = await database.get_user(query.from_user.id)
        caption = user.get("caption") if user else None
        has_thumb = bool(user and user.get("thumbnail"))
        await query.edit_message_text(
            ui.settings_text(mode, caption, has_thumb),
            reply_markup=ui.settings_keyboard(mode, has_thumb, bool(caption)),
        )

    @app.on_callback_query(filters.regex(r"^settings:"))
    async def cb_settings_action(client, query: CallbackQuery):
        action = query.data.split(":")[1]
        await query.answer()
        if action == "thumb":
            await query.edit_message_text(
                "Send a photo, then use /setthumb (reply to it) to save.\n"
                "Or use /delthumb to remove.",
                reply_markup=ui.BACK_TO_MENU,
            )
        elif action == "caption":
            await query.edit_message_text(
                "Send /setcaption &lt;your caption&gt; to set.\n"
                "Send /setcaption to reset to filename.",
                reply_markup=ui.BACK_TO_MENU,
            )

    # ─── /setcaption ──────────────────────────────────────────────────

    @app.on_message(filters.command("setcaption") & filters.private)
    async def cmd_setcaption(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        text = message.text.split(None, 1)
        if len(text) < 2:
            await database.set_caption(message.from_user.id, None)
            return await message.reply("\u2705 Caption reset to filename.")
        await database.set_caption(message.from_user.id, text[1])
        await message.reply(f"\u2705 Caption set to: <b>{text[1]}</b>")

    # ─── /setthumb, /delthumb ────────────────────────────────────────

    @app.on_message(filters.command("setthumb") & filters.private)
    async def cmd_setthumb(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        if not message.reply_to_message or not message.reply_to_message.photo:
            return await message.reply("Reply to a photo with /setthumb")
        file_id = message.reply_to_message.photo.file_id
        await database.set_thumbnail(message.from_user.id, file_id)
        await message.reply("\u2705 Thumbnail saved!")

    @app.on_message(filters.command("delthumb") & filters.private)
    async def cmd_delthumb(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        await database.set_thumbnail(message.from_user.id, None)
        await message.reply("\u2705 Thumbnail removed.")

    # ─── /status dashboard ────────────────────────────────────────────

    @app.on_message(filters.command("status") & filters.private)
    async def cmd_status(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        text = await _build_dashboard()
        await message.reply(text, reply_markup=ui.dashboard_keyboard())

    @app.on_callback_query(filters.regex(r"^refresh_dash$"))
    async def cb_refresh_dash(client, query: CallbackQuery):
        await query.answer("Refreshed")
        text = await _build_dashboard()
        try:
            await query.edit_message_text(text, reply_markup=ui.dashboard_keyboard())
        except MessageNotModified:
            pass

    async def _build_dashboard() -> str:
        lines = [
            "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500",
            "  \U0001F4CA  <b>DASHBOARD</b>",
            "\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500",
            "",
        ]

        if download_tasks:
            for h in list(download_tasks.keys()):
                try:
                    s = await asyncio.to_thread(torrent_client.get_status, h)
                    pct = s.progress * 100
                    bar = ui.progress_bar(pct, 15)
                    icon = "\u23F8" if s.is_paused else "\u2B07"
                    lines.append(
                        f"  {icon} <b>{s.name}</b>\n"
                        f"     <code>{bar}</code> {pct:.0f}%\n"
                        f"     {format_speed(s.download_speed)}  \u2022  S:{s.num_seeds} P:{s.num_peers}"
                    )
                except Exception:
                    lines.append(f"  \u2753 <code>{h[:8]}</code>")
        else:
            lines.append("  <i>No active downloads</i>")

        if download_queue.queue_length > 0:
            lines.append(f"\n  \U0001F4CB Queued: <b>{download_queue.queue_length}</b>")

        try:
            info = await asyncio.to_thread(torrent_client.get_global_transfer_info)
            limit = await asyncio.to_thread(torrent_client.get_speed_limit)
            lines.append(
                f"\n\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\n"
                f"  \u2B07 {format_speed(info['dl_speed'])}    \u2B06 {format_speed(info['up_speed'])}"
            )
            if limit > 0:
                lines.append(f"  \U0001F6A6 Limit: {limit} KB/s")
        except Exception:
            pass

        return "\n".join(lines)

    # ─── /cancel ──────────────────────────────────────────────────────

    @app.on_message(filters.command("cancel") & filters.private)
    async def cmd_cancel(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        uid = message.from_user.id
        cancelled = download_queue.cancel_user(uid)
        count = 0
        for h in cancelled:
            task = download_tasks.pop(h, None)
            if task:
                task.cancel()
            try:
                await asyncio.to_thread(torrent_client.cancel, h)
            except Exception:
                pass
            count += 1

        for h, state in list(pending_torrents.items()):
            if state.get("user_id") == uid:
                pending_torrents.pop(h, None)
                try:
                    await asyncio.to_thread(torrent_client.cancel, h)
                except Exception:
                    pass
                count += 1

        await message.reply(f"Cancelled {count} download(s)." if count else "Nothing to cancel.")

    # ─── /speed ───────────────────────────────────────────────────────

    @app.on_message(filters.command("speed") & filters.private)
    async def cmd_speed(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        args = message.text.split()
        if len(args) > 1:
            try:
                limit = int(args[1])
                await asyncio.to_thread(torrent_client.set_speed_limit, limit)
                await message.reply(f"\U0001F6A6 Limit: <b>{'unlimited' if limit == 0 else f'{limit} KB/s'}</b>")
            except ValueError:
                await message.reply("Usage: /speed &lt;KB/s&gt;")
        else:
            limit = await asyncio.to_thread(torrent_client.get_speed_limit)
            await message.reply(f"\U0001F6A6 Limit: <b>{'unlimited' if limit == 0 else f'{limit} KB/s'}</b>")

    # ─── /history, /stats ─────────────────────────────────────────────

    @app.on_message(filters.command("history") & filters.private)
    async def cmd_history(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        entries = await database.get_history(message.from_user.id)
        if not entries:
            return await message.reply("No history yet.")

        await message.reply(ui.history_text(entries))

    @app.on_message(filters.command("stats") & filters.private)
    async def cmd_stats(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        stats = await database.get_stats(message.from_user.id)
        await message.reply(ui.stats_text(
            stats.get("completed", {}),
            stats.get("failed", {}),
            stats.get("cancelled", {}),
        ))

    # ─── /sysinfo ─────────────────────────────────────────────────────

    @app.on_message(filters.command("sysinfo") & filters.private)
    async def cmd_sysinfo(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        cpu = psutil.cpu_percent(interval=1)
        mem = psutil.virtual_memory()
        disk = shutil.disk_usage(config.DOWNLOAD_DIR if os.path.exists(config.DOWNLOAD_DIR) else "/")
        total_users = await database.total_users()

        await message.reply(
            f"<b>\U0001F5A5 System Info</b>\n\n"
            f"CPU: <b>{cpu}%</b>\n"
            f"RAM: <b>{mem.percent}%</b> ({format_size(mem.used)} / {format_size(mem.total)})\n"
            f"Disk: <b>{disk.used / disk.total * 100:.1f}%</b> ({format_size(disk.used)} / {format_size(disk.total)})\n"
            f"Users: <b>{total_users}</b>\n"
            f"Active downloads: <b>{len(download_tasks)}</b>\n"
            f"Queued: <b>{download_queue.queue_length}</b>"
        )

    # ─── /broadcast (owner only) ──────────────────────────────────────

    @app.on_message(filters.command("broadcast") & filters.private)
    async def cmd_broadcast(client, message: Message):
        if message.from_user.id != config.OWNER_ID:
            return await message.reply("Owner only.")
        if not message.reply_to_message:
            return await message.reply("Reply to a message to broadcast it.")

        user_ids = await database.get_all_user_ids()
        sent, failed = 0, 0
        status_msg = await message.reply(f"Broadcasting to {len(user_ids)} users...")

        for uid in user_ids:
            try:
                await message.reply_to_message.copy(uid)
                sent += 1
            except FloodWait as e:
                await asyncio.sleep(e.value * 1.3)
                try:
                    await message.reply_to_message.copy(uid)
                    sent += 1
                except Exception:
                    failed += 1
            except Exception:
                failed += 1

        await status_msg.edit_text(f"\u2705 Broadcast done: {sent} sent, {failed} failed.")

    # ─── /search (Prowlarr) ───────────────────────────────────────────

    @app.on_message(filters.command("search") & filters.private)
    async def cmd_search(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        args = message.text.split(None, 1)
        if len(args) < 2:
            return await message.reply("Usage: /search &lt;query&gt;")

        query = args[1]
        msg = await message.reply(f"\U0001F50D Searching: <b>{query}</b>...")

        try:
            results = await search_torrents(query)
        except Exception as e:
            return await msg.edit_text(f"Search failed: {e}")

        if not results:
            return await msg.edit_text("No results found.")

        search_results[message.from_user.id] = results
        lines = [f"\U0001F50D <b>Results for:</b> {query}\n"]
        buttons = []
        for i, r in enumerate(results):
            lines.append(f"<b>{i+1}.</b> {r.title}\n   {format_size(r.size)} | S:{r.seeders} L:{r.leechers}")
            buttons.append([InlineKeyboardButton(
                f"{i+1}. {r.title[:40]}", callback_data=f"dlsrch:{message.from_user.id}:{i}",
            )])

        await msg.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))

    @app.on_callback_query(filters.regex(r"^dlsrch:"))
    async def cb_search_dl(client, query: CallbackQuery):
        parts = query.data.split(":")
        uid, idx = int(parts[1]), int(parts[2])
        results = search_results.get(uid, [])
        if idx >= len(results):
            return await query.answer("Expired", show_alert=True)
        await query.answer()
        r = results[idx]
        await query.edit_message_text(f"Adding: <b>{r.title}</b>...")

        tag = torrent_client.make_tag(query.message.chat.id, query.message.id)
        try:
            h = await asyncio.to_thread(torrent_client.add_magnet, r.magnet_link, tag=tag)
        except Exception as e:
            return await query.edit_message_text(f"Failed: {e}")

        await _start_file_selection(client, query.message, h, query.from_user.id)

    # ─── Magnet Link Handler ──────────────────────────────────────────

    @app.on_message(filters.regex(r"^magnet:\?"))
    async def handle_magnet(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        await database.ensure_user(message.from_user.id, message.from_user.first_name)
        ok, err = await _check_rate(message.from_user.id)
        if not ok:
            return await message.reply(err)

        magnet = message.text.strip()
        msg = await message.reply("\U0001F517 Adding magnet...")

        tag = torrent_client.make_tag(message.chat.id, msg.id)
        try:
            h = await asyncio.to_thread(torrent_client.add_magnet, magnet, tag=tag)
        except Exception as e:
            return await msg.edit_text(f"\u274C Failed: {e}")

        await _start_file_selection(client, msg, h, message.from_user.id)

    # ─── .torrent File Handler ────────────────────────────────────────

    @app.on_message(filters.document)
    async def handle_document(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return

        doc = message.document
        if not doc or not doc.file_name:
            return

        await database.ensure_user(message.from_user.id, message.from_user.first_name)

        # Route: .torrent files go to torrent handler
        if doc.file_name.lower().endswith(".torrent"):
            msg = await message.reply("\U0001F4E5 Processing .torrent file...")
            tmp = tempfile.mkdtemp()
            path = os.path.join(tmp, doc.file_name)
            try:
                await message.download(file_name=path)
            except Exception as e:
                return await msg.edit_text(f"\u274C Download failed: {e}")

            tag = torrent_client.make_tag(message.chat.id, msg.id)
            try:
                h = await asyncio.to_thread(torrent_client.add_torrent_file, path, tag=tag)
            except Exception as e:
                return await msg.edit_text(f"\u274C Failed: {e}")
            finally:
                try:
                    os.remove(path)
                    os.rmdir(tmp)
                except OSError:
                    pass

            await _start_file_selection(client, msg, h, message.from_user.id)
            return

        # Route: regular file re-upload with user settings
        await _reupload_media(client, message, "document")

    # ─── Video / Audio / Photo Re-upload ──────────────────────────────

    @app.on_message(filters.video)
    async def handle_video_upload(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        await database.ensure_user(message.from_user.id, message.from_user.first_name)
        await _reupload_media(client, message, "video")

    @app.on_message(filters.audio)
    async def handle_audio_upload(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        await database.ensure_user(message.from_user.id, message.from_user.first_name)
        await _reupload_media(client, message, "audio")

    @app.on_message(filters.photo)
    async def handle_photo_upload(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        await database.ensure_user(message.from_user.id, message.from_user.first_name)

        # Offer choice: save as thumbnail or re-upload
        await message.reply(
            "What should I do with this photo?",
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("\U0001F5BC Save as Thumbnail", callback_data=f"savethumb:{message.id}"),
                    InlineKeyboardButton("\U0001F504 Re-upload", callback_data=f"reupphoto:{message.id}"),
                ],
            ]),
        )

    @app.on_callback_query(filters.regex(r"^savethumb:"))
    async def cb_save_thumb(client, query: CallbackQuery):
        msg_id = int(query.data.split(":")[1])
        await query.answer()
        try:
            orig = await client.get_messages(query.message.chat.id, msg_id)
            if orig and orig.photo:
                await database.set_thumbnail(query.from_user.id, orig.photo.file_id)
                await query.edit_message_text("\u2705 Thumbnail saved!")
            else:
                await query.edit_message_text("\u274C Photo not found.")
        except Exception as e:
            await query.edit_message_text(f"\u274C Error: {e}")

    @app.on_callback_query(filters.regex(r"^reupphoto:"))
    async def cb_reup_photo(client, query: CallbackQuery):
        msg_id = int(query.data.split(":")[1])
        await query.answer()
        try:
            orig = await client.get_messages(query.message.chat.id, msg_id)
            if orig and orig.photo:
                await query.edit_message_text("\U0001F504 Re-uploading photo...")
                await _reupload_media(client, orig, "photo")
            else:
                await query.edit_message_text("\u274C Photo not found.")
        except Exception as e:
            await query.edit_message_text(f"\u274C Error: {e}")

    async def _reupload_media(client: Client, message: Message, source_type: str):
        """Download media from user, then re-upload with their settings (caption, thumb, mode)."""
        user = await database.get_user(message.from_user.id)
        upload_mode = user.get("upload_mode", "document") if user else "document"

        # Determine file name and size
        if source_type == "document" and message.document:
            file_name = message.document.file_name or "file"
            file_size = message.document.file_size
        elif source_type == "video" and message.video:
            file_name = message.video.file_name or "video.mp4"
            file_size = message.video.file_size
        elif source_type == "audio" and message.audio:
            file_name = message.audio.file_name or "audio.mp3"
            file_size = message.audio.file_size
        elif source_type == "photo" and message.photo:
            file_name = "photo.jpg"
            file_size = message.photo.file_size
        else:
            return

        if file_size and file_size > config.MAX_FILE_SIZE:
            return await message.reply(f"File too large: {format_size(file_size)} (max {format_size(config.MAX_FILE_SIZE)})")

        msg = await message.reply(
            f"\U0001F504 Re-uploading <b>{file_name}</b> as <b>{upload_mode}</b>...",
        )

        # Download to temp dir
        tmp_dir = tempfile.mkdtemp(dir=config.DOWNLOAD_DIR)
        path = os.path.join(tmp_dir, file_name)

        try:
            await message.download(file_name=path)
        except Exception as e:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return await msg.edit_text(f"\u274C Download failed: {e}")

        if not os.path.exists(path) or os.path.getsize(path) == 0:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return await msg.edit_text("\u274C Downloaded file is empty.")

        try:
            await upload_file(client, message.chat.id, path, msg, message.from_user.id)
            actual_size = os.path.getsize(path)
            await msg.edit_text(
                f"\u2705 Done: <b>{file_name}</b> ({format_size(actual_size)}) \u2192 {upload_mode}"
            )
            await _record_history(message.from_user.id, file_name, actual_size, 1, "completed")
        except Exception as e:
            logger.exception("Re-upload failed")
            await msg.edit_text(f"\u274C Upload failed: {e}")
            await _record_history(message.from_user.id, file_name, 0, 0, "failed", str(e)[:200])
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # ─── URL Handler (yt-dlp + direct) ────────────────────────────────

    @app.on_message(filters.regex(r"https?://"))
    async def handle_url(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        await database.ensure_user(message.from_user.id, message.from_user.first_name)
        ok, err = await _check_rate(message.from_user.id)
        if not ok:
            return await message.reply(err)

        # Extract URL and optional filename
        text = message.text.strip()
        parts = text.split("|")
        url = parts[0].strip()
        custom_name = parts[1].strip() if len(parts) > 1 else None

        # Check if it's a magnet link in disguise
        if url.startswith("magnet:"):
            return await handle_magnet(client, message)

        msg = await message.reply("\U0001F50D Analyzing URL...")

        # Try yt-dlp first for supported sites
        if is_ytdlp_url(url):
            await _handle_ytdlp_url(client, message, msg, url)
        else:
            # Try yt-dlp anyway (it supports many sites)
            info = await extract_info(url)
            if info:
                await _handle_ytdlp_url(client, message, msg, url, info=info)
            else:
                # Fall back to direct download
                await _handle_direct_url(client, message, msg, url, custom_name)

    async def _handle_ytdlp_url(client, message, msg, url, info=None):
        if not info:
            await msg.edit_text("\U0001F50D Extracting formats...")
            info = await extract_info(url)

        if not info:
            return await msg.edit_text("\u274C Could not extract video info.")

        title = info.get("title", "Unknown")
        duration = info.get("duration", 0)
        thumbnail = info.get("thumbnail", "")

        fmts = parse_formats(info)
        if not fmts:
            # No selectable formats, just download best
            await msg.edit_text(f"\u2B07 Downloading: <b>{title}</b>...")
            path = await ytdlp_download(url)
            if path:
                await msg.edit_text(f"\U0001F4E4 Uploading: <b>{title}</b>...")
                await upload_file(client, message.chat.id, path, msg, message.from_user.id)
                await _record_history(message.from_user.id, title, os.path.getsize(path), 1, "completed")
                _cleanup_dir(os.path.dirname(path))
                await msg.edit_text(f"\u2705 Done: <b>{title}</b>")
            else:
                await msg.edit_text("\u274C Download failed.")
            return

        # Show format selection
        duration_str = format_eta(int(duration)) if duration else ""
        text = f"\U0001F3AC <b>{title}</b>\n"
        if duration_str:
            text += f"\u23F1 {duration_str}\n"
        text += "\nSelect quality:"

        buttons = []
        # Store URL + info for callback
        search_results[f"ytdlp_{message.from_user.id}"] = {"url": url, "info": info}

        for i, fmt in enumerate(fmts):
            size_str = f" ({format_size(fmt['filesize'])})" if fmt["filesize"] else ""
            label = f"{fmt['label']}{size_str}"
            buttons.append([InlineKeyboardButton(
                label, callback_data=f"ytfmt:{message.from_user.id}:{fmt['format_id']}",
            )])

        # Add "Best" and "Audio Only" options
        buttons.append([
            InlineKeyboardButton("\U0001F3A5 Best Quality", callback_data=f"ytfmt:{message.from_user.id}:best"),
            InlineKeyboardButton("\U0001F3B5 Audio Only", callback_data=f"ytfmt:{message.from_user.id}:audio"),
        ])

        await msg.edit_text(text, reply_markup=InlineKeyboardMarkup(buttons))

    @app.on_callback_query(filters.regex(r"^ytfmt:"))
    async def cb_ytdlp_format(client, query: CallbackQuery):
        parts = query.data.split(":")
        uid, fmt_id = int(parts[1]), parts[2]
        await query.answer()

        data = search_results.get(f"ytdlp_{uid}")
        if not data:
            return await query.edit_message_text("Session expired. Send the URL again.")

        url = data["url"]
        title = data["info"].get("title", "Unknown")
        audio_only = fmt_id == "audio"

        await query.edit_message_text(f"\u2B07 Downloading: <b>{title}</b>...")

        _last_yt_edit = [0.0]
        async def _yt_progress(pct, speed, eta):
            now = time.monotonic()
            if now - _last_yt_edit[0] < 5:
                return
            text = ui.ytdlp_progress_text(title, pct, speed, eta)
            try:
                await query.edit_message_text(text)
                _last_yt_edit[0] = now
            except MessageNotModified:
                pass
            except FloodWait as e:
                _last_yt_edit[0] = now + e.value * 1.3

        path = await ytdlp_download(url, format_id=fmt_id if not audio_only else "best", audio_only=audio_only, progress_callback=_yt_progress)
        if not path:
            return await query.edit_message_text("\u274C Download failed.")

        size = os.path.getsize(path)
        await query.edit_message_text(f"\U0001F4E4 Uploading: <b>{title}</b> ({format_size(size)})...")
        await upload_file(client, query.message.chat.id, path, query.message, uid)
        await _record_history(uid, title, size, 1, "completed")
        _cleanup_dir(os.path.dirname(path))
        await query.edit_message_text(f"\u2705 Done: <b>{title}</b>")

    async def _handle_direct_url(client, message, msg, url, custom_name=None):
        await msg.edit_text("\u2B07 Downloading file...")

        _dl_last_edit = [0.0]
        async def _progress(current, total):
            nonlocal msg
            now = time.monotonic()
            if now - _dl_last_edit[0] < 5:
                return
            if total <= 0:
                return
            pct = current / total * 100
            speed_est = current / max(1, now - _dl_last_edit[0]) if _dl_last_edit[0] > 0 else 0
            bar = ui.progress_bar(pct, 15)
            text = (
                f"\u2B07 <b>Downloading</b>\n\n"
                f"<code>{bar}</code>  <b>{pct:.1f}%</b>\n\n"
                f"  {format_size(current)} / {format_size(total)}"
            )
            try:
                await msg.edit_text(text)
                _dl_last_edit[0] = now
            except MessageNotModified:
                pass
            except FloodWait as e:
                _dl_last_edit[0] = now + e.value * 1.3

        path = await download_url(url, filename=custom_name, progress_callback=_progress)
        if not path:
            return await msg.edit_text("\u274C Download failed. URL may not be a direct file link.")

        name = os.path.basename(path)
        size = os.path.getsize(path)
        await msg.edit_text(f"\U0001F4E4 Uploading: <b>{name}</b> ({format_size(size)})...")
        await upload_file(client, message.chat.id, path, msg, message.from_user.id)
        await _record_history(message.from_user.id, name, size, 1, "completed")
        try:
            os.remove(path)
        except OSError:
            pass
        await msg.edit_text(f"\u2705 Done: <b>{name}</b>")

    # ─── File Selection (Torrents) ────────────────────────────────────

    async def _start_file_selection(client, msg, torrent_hash, user_id):
        await msg.edit_text("\U0001F50D Resolving metadata...")
        await asyncio.to_thread(torrent_client.resume, torrent_hash)
        has_meta = await asyncio.to_thread(torrent_client.wait_for_metadata, torrent_hash)

        if not has_meta:
            await msg.edit_text("\u23F0 Metadata timeout.")
            try:
                await asyncio.to_thread(torrent_client.cancel, torrent_hash)
            except Exception:
                pass
            return

        await asyncio.to_thread(torrent_client.pause, torrent_hash)
        file_list = await asyncio.to_thread(torrent_client.get_file_list, torrent_hash)

        if not file_list:
            await msg.edit_text("No files in torrent.")
            try:
                await asyncio.to_thread(torrent_client.cancel, torrent_hash)
            except Exception:
                pass
            return

        if len(file_list) == 1:
            return await _begin_torrent(client, torrent_hash, msg, user_id, [file_list[0]["index"]])

        pending_torrents[torrent_hash] = {
            "files": file_list,
            "selected": set(range(len(file_list))),
            "message": msg,
            "user_id": user_id,
            "page": 0,
        }
        await _render_file_page(torrent_hash)

    async def _render_file_page(torrent_hash):
        state = pending_torrents.get(torrent_hash)
        if not state:
            return
        files, selected, page = state["files"], state["selected"], state["page"]
        total_pages = max(1, math.ceil(len(files) / FILES_PER_PAGE))
        h = torrent_hash[:8]
        start_idx = page * FILES_PER_PAGE
        end_idx = min(start_idx + FILES_PER_PAGE, len(files))

        total_size = sum(files[i]["size"] for i in selected)
        text = ui.file_selection_text(len(selected), len(files), format_size(total_size))
        keyboard = ui.file_selection_buttons(
            files, selected, page, total_pages, h,
            start_idx, end_idx, format_size(total_size),
        )
        try:
            await state["message"].edit_text(text, reply_markup=keyboard)
        except MessageNotModified:
            pass

    @app.on_callback_query(filters.regex(r"^fsel:"))
    async def cb_fsel(client, q: CallbackQuery):
        h, idx = q.data.split(":")[1], int(q.data.split(":")[2])
        await q.answer()
        th = _find_hash(h)
        if not th or th not in pending_torrents:
            return
        pending_torrents[th]["selected"].symmetric_difference_update({idx})
        await _render_file_page(th)

    @app.on_callback_query(filters.regex(r"^fpage:"))
    async def cb_fpage(client, q: CallbackQuery):
        h, page = q.data.split(":")[1], int(q.data.split(":")[2])
        await q.answer()
        th = _find_hash(h)
        if not th or th not in pending_torrents:
            return
        pending_torrents[th]["page"] = page
        await _render_file_page(th)

    @app.on_callback_query(filters.regex(r"^fsall:"))
    async def cb_fsall(client, q: CallbackQuery):
        h = q.data.split(":")[1]
        await q.answer()
        th = _find_hash(h)
        if not th or th not in pending_torrents:
            return
        pending_torrents[th]["selected"] = set(range(len(pending_torrents[th]["files"])))
        await _render_file_page(th)

    @app.on_callback_query(filters.regex(r"^fsnone:"))
    async def cb_fsnone(client, q: CallbackQuery):
        h = q.data.split(":")[1]
        await q.answer()
        th = _find_hash(h)
        if not th or th not in pending_torrents:
            return
        pending_torrents[th]["selected"] = set()
        await _render_file_page(th)

    @app.on_callback_query(filters.regex(r"^fcancel:"))
    async def cb_fcancel(client, q: CallbackQuery):
        h = q.data.split(":")[1]
        await q.answer("Cancelled")
        th = _find_hash(h)
        if th:
            pending_torrents.pop(th, None)
            try:
                await asyncio.to_thread(torrent_client.cancel, th)
            except Exception:
                pass
        await q.edit_message_text("\u274C Cancelled.")

    @app.on_callback_query(filters.regex(r"^fstart:"))
    async def cb_fstart(client, q: CallbackQuery):
        h = q.data.split(":")[1]
        await q.answer()
        th = _find_hash(h)
        if not th or th not in pending_torrents:
            return
        state = pending_torrents.pop(th)
        if not state["selected"]:
            await q.edit_message_text("No files selected.")
            try:
                await asyncio.to_thread(torrent_client.cancel, th)
            except Exception:
                pass
            return
        ids = [state["files"][i]["index"] for i in state["selected"]]
        await _begin_torrent(client, th, state["message"], state["user_id"], ids)

    # ─── Torrent Controls ─────────────────────────────────────────────

    @app.on_callback_query(filters.regex(r"^pause:"))
    async def cb_pause(client, q: CallbackQuery):
        h = q.data.split(":")[1]
        th = _find_hash(h)
        if not th:
            return await q.answer("Not found")
        await asyncio.to_thread(torrent_client.pause, th)
        await q.answer("\u23F8 Paused")

    @app.on_callback_query(filters.regex(r"^resume:"))
    async def cb_resume(client, q: CallbackQuery):
        h = q.data.split(":")[1]
        th = _find_hash(h)
        if not th:
            return await q.answer("Not found")
        await asyncio.to_thread(torrent_client.resume, th)
        await q.answer("\u25B6 Resumed")

    @app.on_callback_query(filters.regex(r"^remove:"))
    async def cb_remove(client, q: CallbackQuery):
        h = q.data.split(":")[1]
        th = _find_hash(h)
        if not th:
            return await q.answer("Not found")
        download_queue.cancel(th)
        task = download_tasks.pop(th, None)
        if task:
            task.cancel()
        try:
            await asyncio.to_thread(torrent_client.cancel, th)
        except Exception:
            pass
        await q.answer("Removed")
        await q.edit_message_text("\u274C Removed.")

    @app.on_callback_query(filters.regex(r"^noop$"))
    async def cb_noop(client, q: CallbackQuery):
        await q.answer()

    # ─── Core Torrent Download ────────────────────────────────────────

    async def _begin_torrent(client, torrent_hash, msg, user_id, file_ids):
        await asyncio.to_thread(torrent_client.set_file_priorities, torrent_hash, file_ids)

        # Sequential for video
        video_exts = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v"}
        file_list = await asyncio.to_thread(torrent_client.get_file_list, torrent_hash)
        has_video = any(os.path.splitext(f["name"])[1].lower() in video_exts for f in file_list if f["index"] in file_ids)
        if has_video:
            await asyncio.to_thread(torrent_client.set_sequential, torrent_hash, True)

        item = QueueItem(torrent_hash, msg.chat.id, msg.id, user_id)
        pos = download_queue.enqueue(item)

        if pos == 0:
            await asyncio.to_thread(torrent_client.resume, torrent_hash)
            await msg.edit_text("\u2B07 Downloading...")
            task = asyncio.create_task(_torrent_download_task(client, torrent_hash, item))
            download_tasks[torrent_hash] = task
        else:
            queued_items[torrent_hash] = item
            await msg.edit_text(f"\U0001F4CB Queued at <b>#{pos}</b>")

    async def _torrent_download_task(client, torrent_hash, item):
        msg = None
        try:
            msg = await client.get_messages(item.chat_id, item.message_id)
        except Exception:
            pass

        entry = {"name": "", "hash": torrent_hash, "size": 0, "files_count": 0,
                 "user_id": item.user_id, "status": "completed", "started_at": time.time(),
                 "finished_at": 0, "error": ""}

        try:
            progress = TorrentProgressUpdater(msg, torrent_hash) if msg else None
            status = await torrent_client.wait_for_completion(
                torrent_hash, progress_callback=progress.update if progress else None,
            )
            entry["name"] = status.name
            entry["size"] = status.size

            if config.SEED_RATIO > 0 or config.SEED_TIME > 0:
                if msg:
                    await msg.edit_text(f"\U0001F331 Seeding: <b>{status.name}</b>\nRatio: {status.ratio:.2f}")
                await torrent_client.wait_seed_goal(torrent_hash)

            if msg:
                await msg.edit_text(f"\U0001F4E4 Uploading: <b>{status.name}</b>...")

            file_paths = await asyncio.to_thread(torrent_client.get_files, torrent_hash)
            entry["files_count"] = len(file_paths)

            if file_paths and msg:
                await upload_files(client, item.chat_id, file_paths, msg, item.user_id)
                duration = format_duration(time.time() - item.added_at)
                await client.send_message(
                    item.chat_id,
                    ui.complete_card(status.name, format_size(status.size), len(file_paths), duration),
                )

        except asyncio.CancelledError:
            entry["status"] = "cancelled"
        except TimeoutError:
            entry["status"] = "failed"
            entry["error"] = "Timed out"
            if msg:
                await msg.edit_text("\u23F0 Timed out.")
        except Exception as e:
            entry["status"] = "failed"
            entry["error"] = str(e)[:200]
            logger.exception("Torrent error %s", torrent_hash)
            if msg:
                await msg.edit_text(f"\u274C Failed: {e}")
        finally:
            entry["finished_at"] = time.time()
            await database.add_history(entry)
            download_tasks.pop(torrent_hash, None)
            queued_items.pop(torrent_hash, None)
            download_queue.complete(torrent_hash)
            try:
                await asyncio.to_thread(torrent_client.remove, torrent_hash, True)
            except Exception:
                pass
            await _promote_queue(client)

    async def _promote_queue(client):
        while download_queue.has_slot() and queued_items:
            h = next(iter(queued_items))
            item = queued_items.pop(h)
            download_queue.mark_active(h)

            await asyncio.to_thread(torrent_client.resume, h)
            try:
                msg = await client.get_messages(item.chat_id, item.message_id)
                await msg.edit_text("\u2B07 Downloading (promoted from queue)...")
            except Exception:
                msg = None

            task = asyncio.create_task(_torrent_download_task(client, h, item))
            download_tasks[h] = task

    # ─── Admin Panel ─────────────────────────────────────────────────

    @app.on_message(filters.command("users") & filters.private)
    async def cmd_users(client, message: Message):
        if message.from_user.id != config.OWNER_ID:
            return
        total = await database.total_users()
        users = await database.get_all_users(limit=20)
        lines = [f"<b>\U0001F465 Users ({total} total)</b>\n"]
        for u in users:
            banned = " \U0001F6AB" if u.get("banned") else ""
            lines.append(f"  <code>{u['_id']}</code> \u2014 {u.get('name', '?')}{banned}")
        await message.reply("\n".join(lines))

    @app.on_message(filters.command("ban") & filters.private)
    async def cmd_ban(client, message: Message):
        if message.from_user.id != config.OWNER_ID:
            return
        args = message.text.split()
        if len(args) < 2:
            return await message.reply("Usage: /ban &lt;user_id&gt;")
        try:
            uid = int(args[1])
            await database.ban_user(uid)
            await message.reply(f"\U0001F6AB Banned user <code>{uid}</code>")
        except ValueError:
            await message.reply("Invalid user ID.")

    @app.on_message(filters.command("unban") & filters.private)
    async def cmd_unban(client, message: Message):
        if message.from_user.id != config.OWNER_ID:
            return
        args = message.text.split()
        if len(args) < 2:
            return await message.reply("Usage: /unban &lt;user_id&gt;")
        try:
            uid = int(args[1])
            await database.unban_user(uid)
            await message.reply(f"\u2705 Unbanned user <code>{uid}</code>")
        except ValueError:
            await message.reply("Invalid user ID.")

    # ─── Media Tools ─────────────────────────────────────────────────

    @app.on_message(filters.command("rename") & filters.private)
    async def cmd_rename(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        if not message.reply_to_message or not (
            message.reply_to_message.document or
            message.reply_to_message.video or
            message.reply_to_message.audio
        ):
            return await message.reply("Reply to a file with /rename &lt;new_name&gt;")

        args = message.text.split(None, 1)
        if len(args) < 2:
            return await message.reply("Usage: /rename &lt;new_name.ext&gt;")

        new_name = args[1].strip()
        msg = await message.reply(f"\U0001F504 Downloading and renaming to <b>{new_name}</b>...")

        tmp_dir = tempfile.mkdtemp(dir=config.DOWNLOAD_DIR)
        path = os.path.join(tmp_dir, new_name)

        try:
            await message.reply_to_message.download(file_name=path)
            await msg.edit_text(f"\U0001F4E4 Uploading <b>{new_name}</b>...")
            await upload_file(client, message.chat.id, path, msg, message.from_user.id)
            size = os.path.getsize(path)
            await msg.edit_text(f"\u2705 Renamed and uploaded: <b>{new_name}</b> ({format_size(size)})")
        except Exception as e:
            await msg.edit_text(f"\u274C Error: {e}")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @app.on_message(filters.command("extract_audio") & filters.private)
    async def cmd_extract_audio(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        if not message.reply_to_message or not (
            message.reply_to_message.video or message.reply_to_message.document
        ):
            return await message.reply("Reply to a video with /extract_audio [mp3|aac] [bitrate]")

        from .media_tools import extract_audio

        args = message.text.split()
        fmt = args[1] if len(args) > 1 else "mp3"
        bitrate = args[2] if len(args) > 2 else "192k"

        msg = await message.reply(f"\U0001F3B5 Extracting audio as {fmt} ({bitrate})...")
        tmp_dir = tempfile.mkdtemp(dir=config.DOWNLOAD_DIR)

        try:
            # Download video
            if message.reply_to_message.video:
                fname = message.reply_to_message.video.file_name or "video.mp4"
            else:
                fname = message.reply_to_message.document.file_name or "file"
            path = os.path.join(tmp_dir, fname)
            await message.reply_to_message.download(file_name=path)

            # Extract
            audio_path = await extract_audio(path, fmt, bitrate)
            if not audio_path:
                return await msg.edit_text("\u274C Extraction failed. Is ffmpeg installed?")

            await msg.edit_text(f"\U0001F4E4 Uploading audio...")
            await upload_file(client, message.chat.id, audio_path, msg, message.from_user.id, force_mode="audio")
            await msg.edit_text(f"\u2705 Audio extracted: <b>{os.path.basename(audio_path)}</b>")
        except Exception as e:
            await msg.edit_text(f"\u274C Error: {e}")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @app.on_message(filters.command("compress") & filters.private)
    async def cmd_compress(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        if not message.reply_to_message or not (
            message.reply_to_message.video or message.reply_to_message.document
        ):
            return await message.reply("Reply to a video with /compress [target_MB] [resolution]\nExample: /compress 50 720")

        from .media_tools import compress_video

        args = message.text.split()
        target_mb = int(args[1]) if len(args) > 1 else 50
        resolution = args[2] if len(args) > 2 else None

        msg = await message.reply(f"\U0001F5DC Compressing to ~{target_mb}MB{f' @{resolution}p' if resolution else ''}...")
        tmp_dir = tempfile.mkdtemp(dir=config.DOWNLOAD_DIR)

        try:
            if message.reply_to_message.video:
                fname = message.reply_to_message.video.file_name or "video.mp4"
            else:
                fname = message.reply_to_message.document.file_name or "video.mp4"
            path = os.path.join(tmp_dir, fname)
            await message.reply_to_message.download(file_name=path)

            compressed = await compress_video(path, target_mb, resolution)
            if not compressed:
                return await msg.edit_text("\u274C Compression failed. Is ffmpeg installed?")

            size = os.path.getsize(compressed)
            await msg.edit_text(f"\U0001F4E4 Uploading compressed video ({format_size(size)})...")
            await upload_file(client, message.chat.id, compressed, msg, message.from_user.id)
            await msg.edit_text(f"\u2705 Compressed: {format_size(size)}")
        except Exception as e:
            await msg.edit_text(f"\u274C Error: {e}")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @app.on_message(filters.command("screenshot") & filters.private)
    async def cmd_screenshot(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        if not message.reply_to_message or not (
            message.reply_to_message.video or message.reply_to_message.document
        ):
            return await message.reply("Reply to a video with /screenshot [count|timestamp]\nExamples: /screenshot 4 or /screenshot 00:01:30")

        from .media_tools import take_screenshot, take_screenshots

        args = message.text.split()
        arg = args[1] if len(args) > 1 else "4"

        msg = await message.reply("\U0001F4F8 Generating screenshots...")
        tmp_dir = tempfile.mkdtemp(dir=config.DOWNLOAD_DIR)

        try:
            if message.reply_to_message.video:
                fname = message.reply_to_message.video.file_name or "video.mp4"
            else:
                fname = message.reply_to_message.document.file_name or "video.mp4"
            path = os.path.join(tmp_dir, fname)
            await message.reply_to_message.download(file_name=path)

            if ":" in arg:
                # Single screenshot at timestamp
                ss = await take_screenshot(path, arg)
                if ss:
                    await client.send_photo(message.chat.id, ss, caption=f"Screenshot at {arg}")
                    await msg.edit_text("\u2705 Screenshot taken.")
                else:
                    await msg.edit_text("\u274C Failed. Is ffmpeg installed?")
            else:
                # Multiple screenshots
                count = int(arg)
                screenshots = await take_screenshots(path, min(count, 10))
                if screenshots:
                    for ss in screenshots:
                        await client.send_photo(message.chat.id, ss)
                        await asyncio.sleep(0.5)
                    await msg.edit_text(f"\u2705 {len(screenshots)} screenshots taken.")
                else:
                    await msg.edit_text("\u274C Failed. Is ffmpeg installed?")
        except Exception as e:
            await msg.edit_text(f"\u274C Error: {e}")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @app.on_message(filters.command("batch") & filters.private)
    async def cmd_batch(client, message: Message):
        if not await _is_authorized(message.from_user.id):
            return
        args = message.text.split(None, 1)
        if len(args) < 2:
            return await message.reply("Usage: /batch\nURL1\nURL2\nURL3\n\nOr reply to a message with URLs.")

        text = args[1]
        if not text and message.reply_to_message:
            text = message.reply_to_message.text or ""

        urls = re.findall(r"https?://\S+", text)
        if not urls:
            return await message.reply("No URLs found.")

        msg = await message.reply(f"\U0001F4E6 Processing {len(urls)} URLs...")

        for i, url in enumerate(urls, 1):
            await msg.edit_text(f"\U0001F4E6 [{i}/{len(urls)}] Processing: {url[:60]}...")

            if url.startswith("magnet:"):
                await msg.edit_text(f"[{i}/{len(urls)}] Use magnet links separately.")
                continue

            try:
                if is_ytdlp_url(url):
                    path = await ytdlp_download(url)
                else:
                    info = await extract_info(url)
                    if info:
                        path = await ytdlp_download(url)
                    else:
                        path = await download_url(url)

                if path:
                    name = os.path.basename(path)
                    size = os.path.getsize(path)
                    await msg.edit_text(f"[{i}/{len(urls)}] Uploading: {name}...")
                    await upload_file(client, message.chat.id, path, msg, message.from_user.id)
                    await _record_history(message.from_user.id, name, size, 1, "completed")
                    _cleanup_dir(os.path.dirname(path))
                else:
                    await client.send_message(message.chat.id, f"\u274C Failed: {url[:60]}")
            except Exception as e:
                await client.send_message(message.chat.id, f"\u274C [{i}] Error: {e}")

        await msg.edit_text(f"\u2705 Batch complete ({len(urls)} URLs).")

    # ─── Helpers ──────────────────────────────────────────────────────

    async def _record_history(user_id, name, size, files_count, status, error=""):
        await database.add_history({
            "user_id": user_id, "name": name, "size": size,
            "files_count": files_count, "status": status,
            "started_at": time.time(), "finished_at": time.time(),
            "error": error,
        })

    def _cleanup_dir(dir_path):
        try:
            shutil.rmtree(dir_path, ignore_errors=True)
        except Exception:
            pass
