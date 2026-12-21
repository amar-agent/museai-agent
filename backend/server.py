import asyncio
import os
from contextlib import asynccontextmanager
from typing import List, Optional
import time
GEMINI_CACHE: dict[str, tuple[float, list[dict]]] = {}
GEMINI_CACHE_TTL = 300  # ৫ মিনিট

import discord
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from web3 import Web3

RPC_URL = os.getenv("RPC_URL", "https://ethereum-rpc.publicnode.com")
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
ENABLE_DISCORD_BOT = os.getenv("ENABLE_DISCORD_BOT", "false").lower() == "true"
import json
import secrets
from urllib.parse import urlencode
from fastapi.responses import RedirectResponse, JSONResponse

# Optional Live Indexer API keys (Render Environment থেকে আসবে)
OPENSEA_API_KEY = os.getenv("OPENSEA_API_KEY", "")
HELIUS_API_KEY = os.getenv("HELIUS_API_KEY", "")
ORDINALS_API_URL = os.getenv("ORDINALS_API_URL", "https://api.hiro.so/ordinals/v1")

EVM_CHAINS = {
    "ethereum": os.getenv("ETH_RPC_URL", RPC_URL),
    "base": os.getenv("BASE_RPC_URL", "https://base-rpc.publicnode.com"),
    "bnb": os.getenv("BNB_RPC_URL", "https://bsc-rpc.publicnode.com"),
    "arbitrum": os.getenv("ARB_RPC_URL", "https://arbitrum-one-rpc.publicnode.com"),
    "polygon": os.getenv("POLYGON_RPC_URL", "https://polygon-bor-rpc.publicnode.com"),
    "optimism": os.getenv("OP_RPC_URL", "https://optimism-rpc.publicnode.com"),
    "avalanche": os.getenv("AVAX_RPC_URL", "https://avalanche-c-chain-rpc.publicnode.com"),
}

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


app = FastAPI(title="MuseAI Agent", version="0.3.0", lifespan=lifespan)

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
    chains: List[str] = list(EVM_CHAINS.keys()) + ["solana", "btc"]
    wallet: Optional[str] = None


def get_evm_web3(chain: str) -> Web3:
    rpc = EVM_CHAINS.get(chain.lower(), RPC_URL)
    return Web3(Web3.HTTPProvider(rpc))


async def fetch_evm_drops(chains: List[str], filter_by: str) -> list:
    if not OPENSEA_API_KEY:
        print("[drops][evm] OPENSEA_API_KEY missing")
        return []

    headers = {"X-API-KEY": OPENSEA_API_KEY, "Accept": "application/json"}
    chain_map = {
        "ethereum": "ethereum",
        "base": "base",
        "bnb": "bsc",
        "arbitrum": "arbitrum",
        "polygon": "matic",
        "optimism": "optimism",
        "avalanche": "avalanche",
    }
    results = []

    async with httpx.AsyncClient(timeout=15) as client:
        for chain in chains:
            slug = chain_map.get(chain.lower())
            if not slug:
                continue
            try:
                res = await client.get(
                    "https://api.opensea.io/api/v2/collections",
                    params={"chain": slug, "limit": 5},
                    headers=headers,
                )
                print(f"[drops][evm] {chain} -> {res.status_code}")
                if res.status_code != 200:
                    continue
                for col in res.json().get("collections", []):
                    results.append({
                        "name": col.get("name") or col.get("collection"),
                        "chain": chain.lower(),
                        "category": "public",
                        "source": "opensea",
                        "slug": col.get("collection"),
                    })
            except httpx.HTTPError as e:
                print(f"[drops][evm] {chain} error: {e}")
                continue

    if not results:
        results.append({
            "name": "EVM Indexer Fallback (Check OpenSea Key/Limit)",
            "chain": "ethereum",
            "category": "public",
            "source": "fallback",
        })
    return results


async def fetch_solana_drops(filter_by: str) -> list:
    if not HELIUS_API_KEY:
        print("[drops][sol] HELIUS_API_KEY missing")
        return []

    url = "https://api.helius.xyz/v0/addresses/11111111111111111111111111111111/transactions"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            res = await client.get(url, params={"api-key": HELIUS_API_KEY, "limit": 3})
            print(f"[drops][sol] -> {res.status_code}")
            if res.status_code != 200:
                return []
            data = res.json()
            txs = data if isinstance(data, list) else data.get("result") or data.get("transactions") or []
            return [{
                "name": f"Solana Activity #{i + 1}",
                "chain": "solana",
                "category": "public",
                "source": "helius",
                "signature": tx.get("signature"),
            } for i, tx in enumerate(txs[:3])]
    except Exception as e:
        print(f"[drops][sol] error: {e}")
        return []


async def fetch_btc_drops(filter_by: str) -> list:
    base_url = (ORDINALS_API_URL or "https://api.hiro.so/ordinals/v1").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            res = await client.get(f"{base_url}/inscriptions", params={"limit": 5})
            print(f"[drops][btc] -> {res.status_code}")
            if res.status_code != 200:
                return []
            payload = res.json()
            items = payload.get("results") or payload.get("inscriptions") or []
            return [{
                "name": f"Inscription #{item.get('number') or i + 1}",
                "chain": "btc",
                "category": "public",
                "source": "hiro_ordinals",
                "id": item.get("id"),
            } for i, item in enumerate(items[:5])]
    except Exception as e:
        print(f"[drops][btc] error: {e}")
        return []


    async with httpx.AsyncClient(timeout=15) as client:
        for chain in chains:
            slug = chain_map.get(chain.lower())
            if not slug:
                continue
            try:
                res = await client.get(
                    "https://api.opensea.io/api/v2/collections",
                    params={"chain": slug, "limit": 5},
                    headers=headers,
                )
                if res.status_code != 200:
                    continue
                for col in res.json().get("collections", []):
                    results.append(
                        {
                            "name": col.get("name") or col.get("collection"),
                            "chain": chain.lower(),
                            "category": "public",
                            "source": "opensea",
                            "slug": col.get("collection"),
                        }
                    )
            except httpx.HTTPError:
                continue

    return results



@app.get("/", summary="Health Check")
def health_check():
    return {
        "status": "ok",
        "rpc_connected": w3.is_connected(),
        "discord_bot_enabled": bool(ENABLE_DISCORD_BOT and DISCORD_TOKEN),
        "supported_chains": list(EVM_CHAINS.keys()) + ["solana", "btc"],
        "indexers_configured": {
            "evm_opensea": bool(OPENSEA_API_KEY),
            "solana_helius": bool(HELIUS_API_KEY),
            "btc_ordinals": bool(ORDINALS_API_URL),
        },
    }


@app.get("/web3/balance/{address}", summary="Check EVM Balance")
def get_balance(address: str, chain: str = "ethereum"):
    chain_key = chain.lower()
    if chain_key not in EVM_CHAINS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported EVM chain '{chain}'. Use one of: {', '.join(EVM_CHAINS.keys())}",
        )

    client_w3 = get_evm_web3(chain_key)
    if not client_w3.is_connected():
        raise HTTPException(status_code=503, detail=f"{chain_key} RPC node unavailable")
    if not client_w3.is_address(address):
        raise HTTPException(status_code=400, detail="Invalid EVM address")

    checksum = client_w3.to_checksum_address(address)
    wei_balance = client_w3.eth.get_balance(checksum)
    return {
        "chain": chain_key,
        "address": checksum,
        "balance_wei": str(wei_balance),
        "balance_native": str(client_w3.from_wei(wei_balance, "ether")),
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

DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
DISCORD_REDIRECT_URI = os.getenv(
    "DISCORD_REDIRECT_URI",
    "https://museai-agent-1.onrender.com/auth/discord/callback",
)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

OAUTH_STATES: dict[str, bool] = {}
CONNECTED_DISCORD_USERS: dict[str, dict] = {}


@app.get("/auth/discord/login")
async def discord_login():
    if not DISCORD_CLIENT_ID:
        return JSONResponse({"error": "DISCORD_CLIENT_ID missing"}, status_code=500)

    state = secrets.token_urlsafe(16)
    OAUTH_STATES[state] = True

    params = {
        "client_id": DISCORD_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": DISCORD_REDIRECT_URI,
        "scope": "identify guilds",
        "state": state,
    }
    url = f"https://discord.com/oauth2/authorize?{urlencode(params)}"
    return RedirectResponse(url)


@app.get("/auth/discord/callback")
async def discord_callback(code: str = "", state: str = ""):
    if not state or state not in OAUTH_STATES:
        return JSONResponse({"error": "Invalid OAuth state"}, status_code=400)
    OAUTH_STATES.pop(state, None)

    async with httpx.AsyncClient(timeout=15) as client:
        token_res = await client.post(
            "https://discord.com/api/oauth2/token",
            data={
                "client_id": DISCORD_CLIENT_ID,
                "client_secret": DISCORD_CLIENT_SECRET,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": DISCORD_REDIRECT_URI,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if token_res.status_code != 200:
            return JSONResponse({"error": "Token exchange failed", "details": token_res.text}, status_code=400)

        token_data = token_res.json()
        access_token = token_data.get("access_token", "")

        user_res = await client.get(
            "https://discord.com/api/users/@me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        user_data = user_res.json() if user_res.status_code == 200 else {}

    user_id = str(user_data.get("id", "unknown"))
    CONNECTED_DISCORD_USERS[user_id] = {
        "username": user_data.get("username"),
        "global_name": user_data.get("global_name"),
    }
    return JSONResponse({
        "status": "connected",
        "provider": "discord",
        "user": CONNECTED_DISCORD_USERS[user_id],
    })


def _fallback_analysis(drops: list[dict], reason_text: str) -> list[dict]:
    return [
        {
            **d,
            "ai_analysis": {
                "verdict": "Watch",
                "score": 50,
                "reason": reason_text,
            },
        }
        for d in drops
    ]

async def analyze_drops_with_gemini(drops: list[dict], discord_connected: bool) -> list[dict]:
    if not drops:
        return drops

    cache_key = json.dumps(
        [(d.get("name"), d.get("chain"), discord_connected) for d in drops],
        ensure_ascii=False,
    )
    now = time.time()
    cached = GEMINI_CACHE.get(cache_key)
    if cached and (now - cached[0]) < GEMINI_CACHE_TTL:
        return cached[1]

    if not GEMINI_API_KEY:
        return _fallback_analysis(drops, "Gemini API key সেট করা নেই; ডিফল্ট বিশ্লেষণ দেখানো হচ্ছে।")

    prompt = (
        "You are MuseAI NFT Hub analyst. Analyze each NFT drop briefly and return ONLY a JSON list "
        "of objects with keys: name, score (0-100), verdict (High/Watch/Risk), reason (short Bengali). "
        f"Discord connected: {discord_connected}. Drops: {json.dumps(drops[:12])}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            res = await client.post(url, json=payload)

        if res.status_code in (429, 503):
            print(f"Gemini busy/quota ({res.status_code}), using fallback")
            fallback = _fallback_analysis(drops, "AI সাময়িকভাবে বিজি বা কোটা সীমায় আছে; পরে আবার চেষ্টা করো।")
            GEMINI_CACHE[cache_key] = (now, fallback)
            return fallback

        if res.status_code != 200:
            print("Gemini status:", res.status_code, res.text[:200])
            return _fallback_analysis(drops, "AI রেসপন্স পাওয়া যায়নি; ডিফল্ট বিশ্লেষণ দেখানো হচ্ছে।")

        data = res.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        ai_items = json.loads(text)
        ai_map = {
            item.get("name"): item
            for item in ai_items
            if isinstance(item, dict)
        }

        enriched = []
        for d in drops:
            match = ai_map.get(d.get("name"))
            enriched.append({
                **d,
                "ai_analysis": match or {
                    "verdict": "Watch",
                    "score": 50,
                    "reason": "অতিরিক্ত তথ্য পাওয়া যায়নি।",
                },
            })

        GEMINI_CACHE[cache_key] = (now, enriched)
        return enriched
    except Exception as e:
        print("Gemini error:", repr(e))
        return _fallback_analysis(drops, "AI বিশ্লেষণে সাময়িক সমস্যা হয়েছে।")


    prompt = (
        "You are MuseAI NFT Hub analyst. Analyze each NFT drop briefly and return ONLY a JSON list "
        "of objects with keys: name, score (0-100), verdict (High/Watch/Risk), reason (short Bengali). "
        f"Discord connected: {discord_connected}. Drops: {json.dumps(drops[:12])}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }

    try:
      async with httpx.AsyncClient(timeout=20) as client:
          res = await client.post(url, json=payload)

      if res.status_code in (429, 503):
          print(f"Gemini busy/quota ({res.status_code}), using fallback")
          fallback = _fallback_analysis(drops, "AI সাময়িকভাবে বিজি বা কোটা সীমায় আছে; পরে আবার চেষ্টা করো।")
          GEMINI_CACHE[cache_key] = (now, fallback)
          return fallback


      if res.status_code != 200:
            print("Gemini status:", res.status_code, res.text[:200])
            return _fallback_analysis(drops, "AI রেসপন্স পাওয়া যায়নি; ডিফল্ট বিশ্লেষণ দেখানো হচ্ছে।")

        
        
        data = res.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        ai_items = json.loads(text)
        ai_map = {
            item.get("name"): item
            for item in ai_items
            if isinstance(item, dict)
        }

        enriched = []
        for d in drops:
            match = ai_map.get(d.get("name"))
            enriched.append({
                **d,
                "ai_analysis": match or {
                    "verdict": "Watch",
                    "score": 50,
                    "reason": "অতিরিক্ত তথ্য পাওয়া যায়নি।",
                },
            })

        GEMINI_CACHE[cache_key] = (now, enriched)
        return enriched
    except Exception as e:
        print("Gemini error:", repr(e))
        return _fallback_analysis(drops, "AI বিশ্লেষণে সাময়িক সমস্যা হয়েছে।")

@app.post("/analyze", summary="Multi-Chain Analyze Drops & AI Drawer")
async def analyze(req: AnalyzeRequest):
    selected = [c.lower() for c in req.chains]
    drops = []
    sources_used = []

    evm_selected = [c for c in selected if c in EVM_CHAINS]
    if evm_selected:
        drops.extend(await fetch_evm_drops(evm_selected, req.filter))
        sources_used.append(f"evm({','.join(evm_selected)})")

        if "solana" in selected:
            sol_drops = await fetch_solana_drops(req.filter)
            if not sol_drops:
                sol_drops = [
                    {
                        "name": "Famous Fox Federation",
                        "chain": "solana",
                        "category": "public",
                        "source": "solana_fallback",
                    },
                    {
                        "name": "DeGods",
                        "chain": "solana",
                        "category": "public",
                        "source": "solana_fallback",
                    },
                    {
                        "name": "Mad Lads",
                        "chain": "solana",
                        "category": "public",
                        "source": "solana_fallback",
                    },
                ]
            drops.extend(sol_drops)
            sources_used.append("solana")


    if "btc" in selected or "bitcoin" in selected:
        drops.extend(await fetch_btc_drops(req.filter))
        sources_used.append("btc")

    wallet_info = f"wallet {req.wallet}" if req.wallet else "no wallet connected"
    wallet_eth = None

    if req.wallet and w3.is_connected() and w3.is_address(req.wallet):
        checksum = w3.to_checksum_address(req.wallet)
        wei_balance = w3.eth.get_balance(checksum)
        wallet_eth = str(w3.from_wei(wei_balance, "ether"))

    if req.prompt:
        reply = (
            f"Analyzed '{req.prompt}' ({wallet_info}"
            f"{f', ETH: {wallet_eth}' if wallet_eth is not None else ''}) "
            f"across {', '.join(sources_used) or 'no chains'}. "
            "Signing remains manual in your wallet."
        )
    else:
        reply = (
            f"Multi-chain check complete for filter='{req.filter}' "
            f"({', '.join(sources_used) or 'no chains'}). "
            "Add provider API keys in Render Environment to populate live drop cards."
        )
    drops = await analyze_drops_with_gemini(drops, bool(CONNECTED_DISCORD_USERS))
    return {
        "summary": "Multi-chain analyze live (EVM + Solana + BTC ready).",
        "sources": sources_used,
        "reply": reply,
        "wallet_eth": wallet_eth,
        "drops": drops,
        "watchlist": [],
    }
