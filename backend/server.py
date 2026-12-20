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
    if not w3.is_address(address):
        raise HTTPException(status_code=400, detail="Invalid EVM address")

    checksum = w3.to_checksum_address(address)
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

    return {"status": "sent"}


@app.post("/analyze", summary="Analyze Drops & AI Drawer")
async def analyze(req: AnalyzeRequest):
    wallet_info = f"wallet {req.wallet}" if req.wallet else "no wallet connected"
    wallet_eth = None

    if req.wallet and w3.is_connected() and w3.is_address(req.wallet):
        checksum = w3.to_checksum_address(req.wallet)
        wei_balance = w3.eth.get_balance(checksum)
        wallet_eth = str(w3.from_wei(wei_balance, "ether"))

    # এখানে কোনো ভুয়া/হার্ডকোড NFT ড্রপ লিস্ট রাখা হয়নি; লাইভ সোর্স যুক্ত করলে drops-এ আসবে
    drops = []
    watchlist = []

    if req.prompt:
        reply = (
            f"Analyzed '{req.prompt}' ({wallet_info}"
            f"{f', ETH: {wallet_eth}' if wallet_eth is not None else ''}). "
            "No hardcoded drops are injected; connect a live indexer/API to populate feed cards. "
            "Signing remains manual in your wallet."
        )
    else:
        reply = (
            f"Feed check complete for filter='{req.filter}' ({wallet_info}). "
            "Connect a live NFT/indexer API to return dynamic drops."
        )

    return {
        "summary": "Live /analyze endpoint connected (no mock drops)",
        "reply": reply,
        "wallet_eth": wallet_eth,
        "drops": drops,
        "watchlist": watchlist,
    }
