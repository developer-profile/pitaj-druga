"""
drug.rs AI gateway — full auth + chat history
Endpoints:
  POST /auth/register       { email, password }
  POST /auth/login          { email, password } → { access_token, refresh_token }
  POST /auth/refresh        { refresh_token }   → { access_token, refresh_token }
  POST /auth/logout         (Bearer access)
  GET  /auth/me             (Bearer access)     → user info
  PUT  /auth/me             (Bearer access)     { display_name?, newsletter? }
  POST /auth/change-password(Bearer access)     { old_password, new_password }
  POST /auth/forgot-password{ email }           → sends magic link
  POST /auth/reset-password { token, password }
  GET  /chat/history        (Bearer access)     → last 50 messages
  DELETE /chat/history      (Bearer access)     → clear history
  POST /chat                (Bearer access)     { messages } → streaming
  GET  /tags                (Bearer access)     → ollama model list
"""
import asyncio, os, time, secrets, hashlib
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta

import asyncpg, jwt, redis.asyncio as aioredis, httpx, bcrypt as _bcrypt
from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.responses import StreamingResponse, JSONResponse

# ── config ────────────────────────────────────────────────────────────────────
DB_URL        = os.environ["DB_URL"]
JWT_SECRET    = os.environ["JWT_SECRET"]
REFRESH_SECRET= os.environ["REFRESH_SECRET"]
REDIS_URL     = os.environ["REDIS_URL"]
BEARER_TOKEN  = os.environ["BEARER_TOKEN"]   # kept for ansible smoke tests
OLLAMA_BASE   = "http://127.0.0.1:11434"
MAX_BODY      = 32_768
ACCESS_TTL    = 3600        # 1 hour
REFRESH_TTL   = 30 * 86400  # 30 days
RATE_LIMIT    = 20          # requests per minute per user

def _hash_pw(pw: str) -> str:
    return _bcrypt.hashpw(pw.encode()[:72], _bcrypt.gensalt()).decode()

def _verify_pw(pw: str, hashed: str) -> bool:
    return _bcrypt.checkpw(pw.encode()[:72], hashed.encode())

# ── startup / shutdown ────────────────────────────────────────────────────────
pool: asyncpg.Pool = None
redis: aioredis.Redis = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global pool, redis
    pool  = await asyncpg.create_pool(DB_URL, min_size=2, max_size=10)
    redis = aioredis.from_url(REDIS_URL, decode_responses=True)
    await _init_db()
    yield
    await pool.close()
    await redis.aclose()

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

# ── DB schema ─────────────────────────────────────────────────────────────────
async def _init_db():
    async with pool.acquire() as c:
        await c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id            SERIAL PRIMARY KEY,
            email         TEXT UNIQUE NOT NULL,
            pw_hash       TEXT NOT NULL,
            display_name  TEXT,
            newsletter    BOOLEAN DEFAULT FALSE,
            created_at    TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS refresh_tokens (
            token_hash    TEXT PRIMARY KEY,
            user_id       INT REFERENCES users(id) ON DELETE CASCADE,
            expires_at    TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chat_history (
            id         SERIAL PRIMARY KEY,
            user_id    INT REFERENCES users(id) ON DELETE CASCADE,
            role       TEXT NOT NULL,
            content    TEXT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS reset_tokens (
            token_hash TEXT PRIMARY KEY,
            user_id    INT REFERENCES users(id) ON DELETE CASCADE,
            expires_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_history(user_id, created_at DESC);
        """)

# ── helpers ───────────────────────────────────────────────────────────────────
def _make_access(user_id: int) -> str:
    return jwt.encode(
        {"sub": str(user_id), "exp": int(time.time()) + ACCESS_TTL},
        JWT_SECRET, algorithm="HS256"
    )

def _make_refresh() -> tuple[str, str]:
    """Returns (raw_token, hash)"""
    raw = secrets.token_urlsafe(48)
    return raw, hashlib.sha256(raw.encode()).hexdigest()

async def _get_user(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    # allow ansible smoke-test token
    if auth == f"Bearer {BEARER_TOKEN}":
        return {"id": 0, "email": "system", "display_name": "system"}
    if not auth.startswith("Bearer "):
        raise HTTPException(401, "Unauthorized")
    try:
        payload = jwt.decode(auth[7:], JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid token")
    user_id = int(payload["sub"])
    # rate limit
    key = f"rl:{user_id}"
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, 60)
    if count > RATE_LIMIT:
        raise HTTPException(429, "Rate limit exceeded")
    row = await pool.fetchrow("SELECT id,email,display_name,newsletter FROM users WHERE id=$1", user_id)
    if not row:
        raise HTTPException(401, "User not found")
    return dict(row)

# ── auth endpoints ────────────────────────────────────────────────────────────
@app.post("/auth/register")
async def register(request: Request):
    body = await request.json()
    email = body.get("email", "").lower().strip()
    password = body.get("password", "")
    if not email or "@" not in email or len(password) < 8:
        raise HTTPException(400, "Invalid email or password too short")
    pw_hash = _hash_pw(password)
    try:
        row = await pool.fetchrow(
            "INSERT INTO users(email,pw_hash) VALUES($1,$2) RETURNING id", email, pw_hash
        )
    except asyncpg.UniqueViolationError:
        raise HTTPException(409, "Email already registered")
    user_id = row["id"]
    access = _make_access(user_id)
    raw_rt, rt_hash = _make_refresh()
    await pool.execute(
        "INSERT INTO refresh_tokens(token_hash,user_id,expires_at) VALUES($1,$2,NOW()+$3)",
        rt_hash, user_id, timedelta(seconds=REFRESH_TTL)
    )
    return {"access_token": access, "refresh_token": raw_rt}

@app.post("/auth/login")
async def login(request: Request):
    body = await request.json()
    email = body.get("email", "").lower().strip()
    password = body.get("password", "")
    row = await pool.fetchrow("SELECT id,pw_hash FROM users WHERE email=$1", email)
    if not row or not _verify_pw(password, row["pw_hash"]):
        raise HTTPException(401, "Invalid credentials")
    user_id = row["id"]
    access = _make_access(user_id)
    raw_rt, rt_hash = _make_refresh()
    await pool.execute(
        "INSERT INTO refresh_tokens(token_hash,user_id,expires_at) VALUES($1,$2,NOW()+$3)",
        rt_hash, user_id, timedelta(seconds=REFRESH_TTL)
    )
    return {"access_token": access, "refresh_token": raw_rt}

@app.post("/auth/refresh")
async def refresh_token(request: Request):
    body = await request.json()
    raw = body.get("refresh_token", "")
    rt_hash = hashlib.sha256(raw.encode()).hexdigest()
    row = await pool.fetchrow(
        "DELETE FROM refresh_tokens WHERE token_hash=$1 AND expires_at>NOW() RETURNING user_id",
        rt_hash
    )
    if not row:
        raise HTTPException(401, "Invalid or expired refresh token")
    user_id = row["user_id"]
    access = _make_access(user_id)
    new_raw, new_hash = _make_refresh()
    await pool.execute(
        "INSERT INTO refresh_tokens(token_hash,user_id,expires_at) VALUES($1,$2,NOW()+$3)",
        new_hash, user_id, timedelta(seconds=REFRESH_TTL)
    )
    return {"access_token": access, "refresh_token": new_raw}

@app.post("/auth/logout")
async def logout(request: Request, user=Depends(_get_user)):
    await pool.execute("DELETE FROM refresh_tokens WHERE user_id=$1", user["id"])
    return {"ok": True}

@app.get("/auth/me")
async def me(user=Depends(_get_user)):
    return {k: user[k] for k in ("id", "email", "display_name", "newsletter")}

@app.put("/auth/me")
async def update_me(request: Request, user=Depends(_get_user)):
    body = await request.json()
    if "display_name" in body:
        await pool.execute("UPDATE users SET display_name=$1 WHERE id=$2", body["display_name"], user["id"])
    if "newsletter" in body:
        await pool.execute("UPDATE users SET newsletter=$1 WHERE id=$2", bool(body["newsletter"]), user["id"])
    return {"ok": True}

@app.post("/auth/change-password")
async def change_password(request: Request, user=Depends(_get_user)):
    body = await request.json()
    row = await pool.fetchrow("SELECT pw_hash FROM users WHERE id=$1", user["id"])
    if not _verify_pw(body.get("old_password", ""), row["pw_hash"]):
        raise HTTPException(400, "Wrong current password")
    new_pw = body.get("new_password", "")
    if len(new_pw) < 8:
        raise HTTPException(400, "Password too short")
    await pool.execute("UPDATE users SET pw_hash=$1 WHERE id=$2", _hash_pw(new_pw), user["id"])
    await pool.execute("DELETE FROM refresh_tokens WHERE user_id=$1", user["id"])
    return {"ok": True}

@app.post("/auth/forgot-password")
async def forgot_password(request: Request):
    body = await request.json()
    email = body.get("email", "").lower().strip()
    row = await pool.fetchrow("SELECT id FROM users WHERE email=$1", email)
    if row:
        raw, h = _make_refresh()
        await pool.execute(
            "INSERT INTO reset_tokens(token_hash,user_id,expires_at) VALUES($1,$2,NOW()+$3) ON CONFLICT DO NOTHING",
            h, row["id"], timedelta(hours=1)
        )
        # In production: send email with https://drug.rs/reset?token=<raw>
        # For now: log it (replace with real SMTP)
        print(f"[RESET] https://drug.rs/reset?token={raw}", flush=True)
    return {"ok": True}  # always 200 to avoid email enumeration

@app.post("/auth/reset-password")
async def reset_password(request: Request):
    body = await request.json()
    raw = body.get("token", "")
    new_pw = body.get("password", "")
    if len(new_pw) < 8:
        raise HTTPException(400, "Password too short")
    h = hashlib.sha256(raw.encode()).hexdigest()
    row = await pool.fetchrow(
        "DELETE FROM reset_tokens WHERE token_hash=$1 AND expires_at>NOW() RETURNING user_id", h
    )
    if not row:
        raise HTTPException(400, "Invalid or expired token")
    await pool.execute("UPDATE users SET pw_hash=$1 WHERE id=$2", _hash_pw(new_pw), row["user_id"])
    await pool.execute("DELETE FROM refresh_tokens WHERE user_id=$1", row["user_id"])
    return {"ok": True}

# ── chat history ──────────────────────────────────────────────────────────────
@app.get("/chat/history")
async def get_history(user=Depends(_get_user)):
    rows = await pool.fetch(
        "SELECT role,content,created_at FROM chat_history WHERE user_id=$1 ORDER BY created_at DESC LIMIT 50",
        user["id"]
    )
    return [{"role": r["role"], "content": r["content"], "ts": r["created_at"].isoformat()} for r in reversed(rows)]

@app.delete("/chat/history")
async def clear_history(user=Depends(_get_user)):
    await pool.execute("DELETE FROM chat_history WHERE user_id=$1", user["id"])
    return {"ok": True}

# ── chat (streaming proxy to Ollama) ─────────────────────────────────────────
STRIP_HEADERS = {"host", "origin", "referer", "authorization", "content-length"}

@app.post("/chat")
async def chat(request: Request, user=Depends(_get_user)):
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(413, "Payload too large")

    import json
    try:
        payload = json.loads(body)
    except Exception:
        raise HTTPException(400, "Invalid JSON")

    messages = payload.get("messages", [])

    # save user message to history
    if messages and user["id"] != 0:
        last = messages[-1]
        if last.get("role") == "user":
            await pool.execute(
                "INSERT INTO chat_history(user_id,role,content) VALUES($1,$2,$3)",
                user["id"], "user", last["content"]
            )

    headers = {k: v for k, v in request.headers.items() if k.lower() not in STRIP_HEADERS}

    async def stream_and_save():
        assistant_buf = []
        async with httpx.AsyncClient(timeout=120) as client:
            async with client.stream(
                "POST",
                f"{OLLAMA_BASE}/api/chat",
                headers=headers,
                content=body,
            ) as resp:
                async for chunk in resp.aiter_bytes():
                    assistant_buf.append(chunk)
                    yield chunk
        # save assistant reply
        if user["id"] != 0:
            full = b"".join(assistant_buf).decode(errors="ignore")
            content_parts = []
            for line in full.split("\n"):
                try:
                    d = json.loads(line)
                    c = d.get("message", {}).get("content", "")
                    if c:
                        content_parts.append(c)
                except Exception:
                    pass
            if content_parts:
                await pool.execute(
                    "INSERT INTO chat_history(user_id,role,content) VALUES($1,$2,$3)",
                    user["id"], "assistant", "".join(content_parts)
                )

    return StreamingResponse(stream_and_save(), media_type="application/x-ndjson")

# ── model tags (passthrough) ──────────────────────────────────────────────────
@app.get("/tags")
async def tags(user=Depends(_get_user)):
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(f"{OLLAMA_BASE}/api/tags")
    return JSONResponse(content=r.json(), status_code=r.status_code)
