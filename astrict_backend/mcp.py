"""CRM tools using Astrict managed OAuth and the same app-level user permissions."""
import os
from typing import Any, Literal

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers
from fastapi.encoders import jsonable_encoder
from psycopg import sql
from psycopg.types.json import Jsonb
from starlette.responses import JSONResponse
import uvicorn

from .db import connect, migrate
from .identity import current_sale

Resource = Literal["contacts", "companies", "deals", "tasks", "contact_notes", "deal_notes", "tags"]
mcp = FastMCP("Atomic CRM", stateless_http=True)

@mcp.custom_route("/health", methods=["GET"])
async def health(_request):
    return JSONResponse({"status": "ok"})

def caller():
    return current_sale(get_http_headers())

def columns(db, resource):
    return {r["column_name"]: r["data_type"] for r in db.execute("""
        SELECT column_name, data_type FROM information_schema.columns
        WHERE table_schema='public' AND table_name=%s AND is_generated='NEVER'
        AND column_name <> 'id'
    """, (resource,))}

@mcp.tool
def list_records(resource: Resource, query: str = "", limit: int = 50, offset: int = 0) -> list:
    """Search or list CRM records. Contacts are leads. Search matches record text."""
    caller()
    with connect() as db:
        records = db.execute(sql.SQL("SELECT * FROM {} AS r WHERE (%s='' OR r::text ILIKE %s) ORDER BY id DESC LIMIT %s OFFSET %s")
            .format(sql.Identifier(resource)), (query, f"%{query}%", min(max(limit,1),200), max(offset,0))).fetchall()
        return jsonable_encoder(records)

@mcp.tool
def get_record(resource: Resource, record_id: int) -> dict:
    """Get an individual CRM record by ID."""
    caller()
    with connect() as db:
        record = db.execute(sql.SQL("SELECT * FROM {} WHERE id=%s").format(sql.Identifier(resource)), (record_id,)).fetchone()
        if record is None:
            raise ValueError("Record not found")
        return jsonable_encoder(record)

def write_record(resource, fields, record_id=None):
    sale = caller()
    with connect() as db:
        allowed = columns(db, resource)
        unknown = set(fields) - set(allowed)
        if unknown:
            raise ValueError(f"Unknown or read-only fields: {', '.join(sorted(unknown))}")
        values = dict(fields)
        if record_id is None and "sales_id" in allowed:
            values.setdefault("sales_id", sale["id"])
        if not values:
            raise ValueError("Provide at least one field")
        adapted = [Jsonb(v) if allowed[k] in {"json", "jsonb"} and v is not None
                   else [Jsonb(item) for item in v] if k=="attachments" and v is not None
                   else v for k,v in values.items()]
        if record_id is None:
            query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
                sql.Identifier(resource), sql.SQL(",").join(map(sql.Identifier,values)),
                sql.SQL(",").join(sql.Placeholder() for _ in values))
        else:
            query = sql.SQL("UPDATE {} SET {} WHERE id=%s RETURNING *").format(
                sql.Identifier(resource), sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in values))
            adapted.append(record_id)
        row = db.execute(query, adapted).fetchone()
        if row is None:
            raise ValueError("Record not found")
        return jsonable_encoder(row)

@mcp.tool
def create_record(resource: Resource, fields: dict[str, Any]) -> dict:
    """Create a CRM record. For contacts use first_name, last_name, email_jsonb, company_id. For deals use name and stage. Tasks require contact_id."""
    return write_record(resource, fields)

@mcp.tool
def update_record(resource: Resource, record_id: int, fields: dict[str, Any]) -> dict:
    """Update CRM fields, for example change a deal stage or complete a task by setting done_date."""
    return write_record(resource, fields, record_id)

@mcp.tool
def pipeline() -> list:
    """Summarize open deals by pipeline stage with deal counts and total amount."""
    caller()
    with connect() as db:
        return jsonable_encoder(db.execute("SELECT stage,count(*) AS deal_count,coalesce(sum(amount),0) AS total_amount FROM deals WHERE archived_at IS NULL GROUP BY stage ORDER BY stage").fetchall())

@mcp.tool
def activity(limit: int = 50) -> list:
    """Read recent CRM activity."""
    caller()
    with connect() as db:
        return jsonable_encoder(db.execute("SELECT * FROM activity_log ORDER BY date DESC NULLS LAST LIMIT %s", (min(max(limit,1),200),)).fetchall())

app = mcp.http_app(path="/mcp")

if __name__ == "__main__":
    migrate()
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT","8000")))
