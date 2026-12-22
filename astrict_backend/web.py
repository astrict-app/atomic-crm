"""Private, same-origin CRM gateway for the upstream Supabase REST client."""
from contextlib import asynccontextmanager, closing
from pathlib import Path
import asyncio
import os
import re
import secrets
import subprocess
import time
from urllib.parse import urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
import httpx
import jwt
from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.middleware.gzip import GZipMiddleware
import uvicorn

from .db import connect, migrate, pool
from .identity import current_sale, invite, update_sale, require_admin, workload

DIST = Path(__file__).resolve().parents[1] / "dist"
RESOURCES = {"companies", "contacts", "deals", "tasks", "contact_notes", "deal_notes", "tags",
             "sales", "configuration", "companies_summary", "contacts_summary", "activity_log",
             "init_state", "favicons_excluded_domains"}
WRITABLE = {"companies", "contacts", "deals", "tasks", "contact_notes", "deal_notes", "tags",
            "configuration", "favicons_excluded_domains"}
SECRET = secrets.token_hex(32)
DB_ROLE = None
COLUMNS = {}
REST = httpx.AsyncClient(base_url="http://127.0.0.1:3001", timeout=45)

@asynccontextmanager
async def lifespan(app):
    global DB_ROLE
    migrate()
    with connect() as db:
        DB_ROLE = db.execute("SELECT current_user AS role").fetchone()["role"]
        for row in db.execute("""SELECT table_name,column_name FROM information_schema.columns
          WHERE table_schema='public' AND is_generated='NEVER'"""):
            COLUMNS.setdefault(row["table_name"], set()).add(row["column_name"])
    env = dict(os.environ, PGRST_DB_URI=os.environ.get("DATABASE_POOLED_URL", os.environ["DATABASE_URL"]), PGRST_DB_SCHEMAS="public",
               PGRST_DB_ANON_ROLE=DB_ROLE, PGRST_JWT_SECRET=SECRET,
               PGRST_SERVER_HOST="127.0.0.1", PGRST_SERVER_PORT="3001",
               PGRST_OPENAPI_MODE="disabled", PGRST_DB_POOL="2",
               PGRST_DB_PREPARED_STATEMENTS="false", PGRST_DB_CHANNEL_ENABLED="false", PGRST_DB_POOL_MAX_IDLETIME="10")
    process = subprocess.Popen(["postgrest"], env=env)
    try:
        for _ in range(60):
            try:
                response = await REST.get("/init_state", timeout=1)
                if response.is_success:
                    break
            except httpx.RequestError:
                pass
            if process.poll() is not None:
                raise RuntimeError("PostgREST exited")
            await asyncio.sleep(.5)
        else:
            raise RuntimeError("PostgREST never became ready")
        yield
    finally:
        await REST.aclose()
        pool().close()
        process.terminate()
        process.wait(timeout=10)

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

class Compress(GZipMiddleware):
    async def __call__(self, scope, receive, send):
        # Attachments are mostly compressed formats already
        if scope["type"] == "http" and scope["path"].startswith("/storage/"):
            return await self.app(scope, receive, send)
        await super().__call__(scope, receive, send)

app.add_middleware(Compress, minimum_size=1024, compresslevel=6)

@app.middleware("http")
async def protect(request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        # Browser writes must be same-origin. MCP operates in its own OAuth service.
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"message": "Cross-origin write denied"}, status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"message": "Cross-site write denied"}, status_code=403)
    result = await call_next(request)
    result.headers["X-Content-Type-Options"] = "nosniff"
    result.headers.setdefault("Cache-Control", "private, no-store")
    return result

@app.exception_handler(HTTPException)
async def error(_request, exc):
    return JSONResponse({"message": str(exc.detail), "detail": exc.detail}, status_code=exc.status_code)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/api/me")
def me(request: Request):
    return current_sale(request.headers)

@app.get("/config.js")
def config_script(request: Request):
    import json
    host = request.headers["host"].split(":")[0]
    mcp = os.environ.get("CRM_MCP_URL", "")
    if ".test.astrict.app" in host:
        mcp = mcp.replace(".astrict.app", ".test.astrict.app")
    return Response("window._atomicCrmConfig = " + json.dumps({
        "supabasePublishableKey": "astrict-gateway",
        "mcpUrl": mcp, "attachmentsBucket": "attachments"
    }) + "; window._atomicCrmConfig.supabaseUrl = window.location.origin;",
    media_type="application/javascript")

async def rest_call(request, route, sale, body=None, method=None):
    token = jwt.encode({"role": DB_ROLE, "sub": str(sale["user_id"]), "exp": int(time.time())+60}, SECRET, algorithm="HS256")
    headers = {"Authorization": f"Bearer {token}"}
    for key in ["accept", "content-type", "prefer", "range", "range-unit"]:
        if key in request.headers:
            headers[key] = request.headers[key]
    return await REST.request(method or request.method, "/" + route,
                              params=request.query_params.multi_items(), headers=headers,
                              content=body)

@app.api_route("/rest/v1/{route:path}", methods=["GET", "HEAD", "POST", "PATCH", "DELETE", "PUT"])
async def rest(request: Request, route: str):
    sale = await asyncio.to_thread(current_sale, request.headers)
    read = request.method in {"GET", "HEAD"}
    if route == "rpc/global_search" and request.method == "POST":
        body = await request.body()
    elif route in RESOURCES:
        if not read:
            if route not in WRITABLE:
                raise HTTPException(403, "Resource is read-only")
            if route == "configuration":
                require_admin(sale)
        body = None
        if request.method in {"POST", "PATCH", "PUT"}:
            values = await request.json()
            def clean(row):
                return {k:v for k,v in row.items() if k in COLUMNS[route] and k != "id"}
            import json
            body = json.dumps([clean(v) for v in values] if isinstance(values,list) else clean(values)).encode()
    else:
        raise HTTPException(404, "Unknown CRM resource")
    result = await rest_call(request, route, sale, body)
    forwarded = {k:v for k,v in result.headers.items() if k in {"content-type", "content-range", "range-unit", "preference-applied"}}
    return Response(result.content, status_code=result.status_code, headers=forwarded)

@app.api_route("/functions/v1/users", methods=["POST", "PATCH"])
async def users(request: Request):
    sale = await asyncio.to_thread(current_sale, request.headers)
    body = await request.json()
    if request.method == "POST":
        data = await asyncio.to_thread(invite, request.headers, sale, body)
    else:
        data = await asyncio.to_thread(update_sale, sale, body)
    return {"data": jsonable_encoder(data)}

@app.get("/api/invitations")
def list_invites(request: Request):
    require_admin(current_sale(request.headers))
    with connect() as db:
        return db.execute("SELECT * FROM public.crm_invitations WHERE disabled=false ORDER BY email").fetchall()

@app.delete("/api/invitations/{invitation_id}")
def cancel_invite(invitation_id: str, request: Request):
    require_admin(current_sale(request.headers))
    with connect() as db:
        item = db.execute("SELECT * FROM public.crm_invitations WHERE invitation_id=%s FOR UPDATE", (invitation_id,)).fetchone()
        if not item:
            raise HTTPException(404, "Invitation not found")
        workload("DELETE", f"/invitations/{invitation_id}", request.headers.get("x-astrict-user-assertion"))
        db.execute("UPDATE public.crm_invitations SET disabled=true WHERE invitation_id=%s", (invitation_id,))
    return {"status": "cancelled"}

@app.post("/functions/v1/merge_contacts")
async def merge(request: Request):
    sale = await asyncio.to_thread(current_sale, request.headers)
    args = await request.json()
    def run_merge():
        with connect() as db:
            return db.execute("SELECT merge_contacts(%s,%s) AS id", (args["loserId"],args["winnerId"])).fetchone()
    return await asyncio.to_thread(run_merge)

def storage():
    return boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"],
                        region_name=os.environ["S3_REGION"],
                        config=Config(s3={"addressing_style":"path"}))

def storage_key(key):
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,250}", key) or key in {".", ".."}:
        raise HTTPException(400, "Invalid attachment key")
    return "attachments/" + key

@app.post("/storage/v1/object/attachments/{key}")
async def upload(key: str, request: Request):
    await asyncio.to_thread(current_sale, request.headers)
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 25*1024*1024:
            raise HTTPException(413, "Maximum attachment size is 25 MB")
    await asyncio.to_thread(storage().put_object, Bucket=os.environ["S3_BUCKET"],
                            Key=storage_key(key), Body=bytes(data),
                            ContentType=request.headers.get("content-type","application/octet-stream"))
    return {"Key": f"attachments/{key}", "Id":key}

@app.post("/storage/v1/object/sign/attachments/{key}")
def sign(key: str, request: Request):
    current_sale(request.headers)
    try:
        storage().head_object(Bucket=os.environ["S3_BUCKET"], Key=storage_key(key))
    except ClientError as exc:
        raise HTTPException(404, "Attachment not found") from exc
    return {"signedURL": f"/object/public/attachments/{key}"}

@app.get("/storage/v1/object/public/attachments/{key}")
def download(key: str, request: Request):
    current_sale(request.headers)
    try:
        obj = storage().get_object(Bucket=os.environ["S3_BUCKET"], Key=storage_key(key))
    except ClientError as exc:
        raise HTTPException(404, "Attachment not found") from exc
    mime = obj.get("ContentType","application/octet-stream")
    safe_image = mime in {"image/png","image/jpeg","image/gif","image/webp","image/avif","image/bmp"}
    def stream():
        with closing(obj["Body"]) as body:
            yield from body.iter_chunks()
    return StreamingResponse(stream(), media_type=mime if safe_image else "application/octet-stream",
        headers={"Content-Disposition": "inline" if safe_image else f'attachment; filename="{key}"',
                 "Content-Security-Policy": "default-src 'none'; sandbox"})

@app.get("/{path:path}")
def frontend(path: str):
    if path.startswith(("api/", "rest/", "functions/", "storage/", "auth/")):
        raise HTTPException(404, "Not found")
    file = (DIST / path).resolve()
    if file.is_relative_to(DIST) and file.is_file():
        return FileResponse(file, headers={"Cache-Control": cache_policy(path)})
    if path.startswith("assets/"):
        # A chunk of a previous release: the app reloads itself when this fails
        raise HTTPException(404, "Not found")
    return FileResponse(DIST / "index.html")

def cache_policy(path):
    if path.startswith("assets/"):
        return "private, max-age=31536000, immutable"  # the file name contains a content hash
    if path.endswith((".html", ".js", ".map")):
        return "private, no-store"  # entry points must follow each release
    return "private, max-age=3600"

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT","8000")))
