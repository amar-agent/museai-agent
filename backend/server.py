
import asyncio
import os
from contextlib import asynccontextmanager

import discord
import httpx
from fastapi import FastAPI, HTTPException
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


class WebhookPayload(BaseModel):
    webhook_url: str
    message: str


@app.get("/", summary="Health Check")
def health_check():
    return {
        "status": "ok",
        "rpc_connected": w3.is_connected(),
        "discord_bot_enabled": bool(ENABLE_DISCORD_BOT and DISCORD_TOKEN),
    }


@app.get("/web3/balance/{address}", summary="Check EVM Balance")
def get_balance(address: str):
    if not w3.is_connected():
        raise HTTPException(status_code=503, detail="RPC node unavailable")
    if not Web3.is_address(address):
        raise HTTPException(status_code=400, detail="Invalid EVM address")

    checksum = Web3.to_checksum_address(address)
    wei_balance = w3.eth.get_balance(checksum)
    return {
        "address": checksum,
        "balance_wei": str(wei_balance),
        "balance_eth": str(w3.from_wei(wei_balance, "ether")),
    }


@app.post("/discord/notify", summary="Send Discord Webhook Alert")
async def send_discord_notify(payload: WebhookPayload):
    if not payload.webhook_url.startswith("https://discord.com/api/webhooks/"):
        raise HTTPException(status_code=400, detail="Invalid Discord webhook URL")

    async with httpx.AsyncClient(timeout=15) as client:
        res = await client.post(payload.webhook_url, json={"content": payload.message})

    if res.status_code >= 400:
        raise HTTPException(status_code=res.status_code, detail="Discord webhook failed")

    return {"sent": True}
