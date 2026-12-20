import asyncio
import os
from contextlib import asynccontextmanager
from typing import Optional

import discord
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from web3 import Web3

RPC_URL = os.getenv("RPC_URL", "https://ethereum-rpc.publicnode.com")
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
ENABLE_DISCORD_BOT = os.getenv("ENABLE_DISCORD_BOT", "false").lower() == "true"

w3 = Web3(Web3.HTTPProvider(RPC_URL))

intents = discord.Intents.default()
intents.message_content = True
bot = discord.Client(intents=intents)
bot_task: asyncio.Task | None = None


@bot.event
async def on_ready():
    print(f"Discord bot logged in as {bot.user}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot_task
    if ENABLE_DISCORD_BOT and DISCORD_TOKEN:
        bot_task = asyncio.create_task(bot.start(DISCORD_TOKEN))
    yield
    if bot_task and not bot_task.done():
        await bot.close()
        bot_task.cancel()


app = FastAPI(title="MuseAI Agent", version="0.2.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class WebhookPayload(BaseModel):
    webhook_url: str
    message: str


class AnalyzeRequest(BaseModel):
    prompt: Optional[str] = None
    mode: str = "drops_feed"
    filter: str = "all"
    wallet: Optional[str] = None
