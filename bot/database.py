import logging
import time
from datetime import datetime
from typing import Optional

import motor.motor_asyncio

from . import config

logger = logging.getLogger(__name__)

_client = motor.motor_asyncio.AsyncIOMotorClient(config.MONGO_URI)
_db = _client[config.MONGO_DB]
users_col = _db["users"]
history_col = _db["history"]


# ─── User Settings ────────────────────────────────────────────────────────────

async def ensure_user(user_id: int, name: str = ""):
    if not await users_col.find_one({"_id": user_id}):
        await users_col.insert_one({
            "_id": user_id,
            "name": name,
            "joined": datetime.utcnow().isoformat(),
            "upload_mode": "document",
            "caption": None,
            "thumbnail": None,
            "banned": False,
            "rate_tokens": config.RATE_LIMIT,
            "rate_reset": time.time(),
        })


async def get_user(user_id: int) -> Optional[dict]:
    return await users_col.find_one({"_id": user_id})


async def set_upload_mode(user_id: int, mode: str):
    await users_col.update_one({"_id": user_id}, {"$set": {"upload_mode": mode}})


async def set_caption(user_id: int, caption: Optional[str]):
    await users_col.update_one({"_id": user_id}, {"$set": {"caption": caption}})


async def set_thumbnail(user_id: int, file_id: Optional[str]):
    await users_col.update_one({"_id": user_id}, {"$set": {"thumbnail": file_id}})


async def get_all_user_ids() -> list[int]:
    cursor = users_col.find({}, {"_id": 1})
    return [doc["_id"] async for doc in cursor]


async def get_all_users(skip: int = 0, limit: int = 20) -> list[dict]:
    cursor = users_col.find().sort("joined", -1).skip(skip).limit(limit)
    return await cursor.to_list(length=limit)


async def total_users() -> int:
    return await users_col.count_documents({})


# ─── Ban / Unban ──────────────────────────────────────────────────────────────

async def ban_user(user_id: int):
    await users_col.update_one({"_id": user_id}, {"$set": {"banned": True}})


async def unban_user(user_id: int):
    await users_col.update_one({"_id": user_id}, {"$set": {"banned": False}})


async def is_banned(user_id: int) -> bool:
    user = await users_col.find_one({"_id": user_id}, {"banned": 1})
    return bool(user and user.get("banned"))


# ─── Rate Limiting ────────────────────────────────────────────────────────────

async def check_rate_limit(user_id: int) -> tuple[bool, int]:
    """Check if user can perform an action. Returns (allowed, remaining_tokens).
    Uses token bucket: RATE_LIMIT tokens per RATE_WINDOW seconds."""
    user = await users_col.find_one({"_id": user_id}, {"rate_tokens": 1, "rate_reset": 1})
    if not user:
        return True, config.RATE_LIMIT

    now = time.time()
    tokens = user.get("rate_tokens", config.RATE_LIMIT)
    reset_at = user.get("rate_reset", now)

    # Refill tokens if window has passed
    if now >= reset_at:
        tokens = config.RATE_LIMIT
        reset_at = now + config.RATE_WINDOW

    if tokens <= 0:
        wait = int(reset_at - now)
        return False, wait

    # Consume a token
    await users_col.update_one(
        {"_id": user_id},
        {"$set": {"rate_tokens": tokens - 1, "rate_reset": reset_at}},
    )
    return True, tokens - 1


# ─── Download History ─────────────────────────────────────────────────────────

async def add_history(entry: dict):
    await history_col.insert_one(entry)
    count = await history_col.count_documents({"user_id": entry["user_id"]})
    if count > 500:
        oldest = history_col.find({"user_id": entry["user_id"]}).sort("started_at", 1).limit(count - 500)
        ids = [doc["_id"] async for doc in oldest]
        if ids:
            await history_col.delete_many({"_id": {"$in": ids}})


async def get_history(user_id: int, limit: int = 10) -> list[dict]:
    cursor = history_col.find({"user_id": user_id}).sort("started_at", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def get_stats(user_id: int) -> dict:
    pipeline = [
        {"$match": {"user_id": user_id}},
        {"$group": {
            "_id": "$status",
            "count": {"$sum": 1},
            "total_size": {"$sum": "$size"},
        }},
    ]
    results = {}
    async for doc in history_col.aggregate(pipeline):
        results[doc["_id"]] = {"count": doc["count"], "total_size": doc["total_size"]}
    return results
