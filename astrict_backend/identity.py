"""Astrict identity is verified by its private gateway. All CRM roles live in sales."""
import os
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException

from .db import connect

def workload(method, path, assertion=None, **kwargs):
    headers = {"Authorization": "Bearer " + os.environ["ASTRICT_WORKLOAD_TOKEN"]}
    if assertion:
        headers["X-Astrict-Acting-User"] = assertion
    headers.update(kwargs.pop("headers", {}))
    try:
        result = httpx.request(method, os.environ["ASTRICT_API_URL"].rstrip("/") + path,
                               headers=headers, timeout=15, **kwargs)
    except httpx.RequestError as exc:
        raise HTTPException(503, "Astrict membership service unavailable") from exc
    if not result.is_success:
        raise HTTPException(result.status_code if result.status_code < 500 else 503,
                            "Astrict did not authorize or complete the membership request")
    return result.json() if result.content else None

def current_sale(headers):
    if headers.get("x-astrict-auth-type") not in {"session", "mcp_oauth"}:
        raise HTTPException(401, "Astrict sign-in required")
    try:
        user_id = UUID(headers.get("x-astrict-user-id", ""))
    except ValueError as exc:
        raise HTTPException(401, "Invalid Astrict identity") from exc
    with connect() as db:
        sale = db.execute("SELECT * FROM sales WHERE user_id=%s", (user_id,)).fetchone()
        if sale:
            if sale["disabled"]:
                raise HTTPException(403, "CRM access disabled")
            return sale
        member = workload("GET", f"/members/{user_id}")
        email = (member.get("email") or "").strip().lower()
        if not email:
            raise HTTPException(403, "Astrict account requires an email")
        db.execute("SELECT pg_advisory_xact_lock(323842220)")
        sale = db.execute("SELECT * FROM sales WHERE user_id=%s", (user_id,)).fetchone()
        if sale:
            if sale["disabled"]:
                raise HTTPException(403, "CRM access disabled")
            return sale
        invitation = db.execute("SELECT * FROM crm_internal.invitations WHERE email=%s", (email,)).fetchone()
        if invitation and invitation["disabled"]:
            raise HTTPException(403, "CRM access disabled")
        name = (member.get("name") or email).split(" ", 1)
        admin = email == os.environ.get("CRM_ADMIN_EMAIL", "").strip().lower()
        if invitation:
            admin = invitation["administrator"]
            name = [invitation["first_name"], invitation["last_name"]]
        sale = db.execute("""
            INSERT INTO sales (user_id, email, first_name, last_name, administrator)
            VALUES (%s,%s,%s,%s,%s) RETURNING *
        """, (user_id, email, name[0], name[1] if len(name)>1 else "", admin)).fetchone()
        if invitation:
            db.execute("DELETE FROM crm_internal.invitations WHERE email=%s", (email,))
        return sale

def require_admin(sale):
    if not sale["administrator"]:
        raise HTTPException(403, "CRM administrator required")

def invite(headers, sale, body):
    require_admin(sale)
    email = str(body.get("email", "")).strip().lower()
    if "@" not in email or len(email)>254:
        raise HTTPException(422, "A valid email is required")
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(323842220)")
        existing = db.execute("SELECT * FROM sales WHERE lower(email)=%s", (email,)).fetchone()
        if existing:
            raise HTTPException(409, "User already exists in CRM. Edit their CRM access instead.")
        existing_invite = db.execute("SELECT * FROM crm_internal.invitations WHERE email=%s", (email,)).fetchone()
        if existing_invite and not existing_invite["disabled"]:
            return {"email": email, "invitation_id": str(existing_invite["invitation_id"]), "pending": True}
        result = workload("POST", "/members", headers.get("x-astrict-user-assertion"),
                          headers={"Idempotency-Key": headers.get("idempotency-key") or str(uuid4())},
                          json={"email": email})
        name = (str(body.get("first_name") or "Pending"), str(body.get("last_name") or "Pending"))
        administrator = body.get("administrator") is True
        if result.get("user_id"):
            return db.execute("""
                INSERT INTO sales (user_id,email,first_name,last_name,administrator)
                VALUES (%s,%s,%s,%s,%s) RETURNING *
            """, (result["user_id"], email, *name, administrator)).fetchone()
        if not result.get("invitation_id"):
            raise HTTPException(502, "Astrict returned no invitation")
        db.execute("""
            INSERT INTO crm_internal.invitations (email, invitation_id, administrator, first_name, last_name)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT (email) DO UPDATE SET
            invitation_id=excluded.invitation_id, administrator=excluded.administrator,
            first_name=excluded.first_name,last_name=excluded.last_name,disabled=false
        """, (email, result["invitation_id"], administrator, *name))
        return {"email": email, "invitation_id": result["invitation_id"], "pending": True}

def update_sale(sale, body):
    with connect() as db:
        target = db.execute("SELECT * FROM sales WHERE id=%s FOR UPDATE", (body.get("sales_id"),)).fetchone()
        if not target:
            raise HTTPException(404, "User not found")
        if target["id"] != sale["id"]:
            require_admin(sale)
        permitted = ["first_name", "last_name", "avatar", "secondary_emails"]
        if sale["administrator"] and target["id"] != sale["id"]:
            permitted += ["administrator", "disabled"]
        from psycopg import sql
        from psycopg.types.json import Jsonb
        fields = {k: body[k] for k in permitted if k in body}
        if not fields:
            return target
        vals = [Jsonb(v) if k in {"avatar", "secondary_emails"} and v is not None else v for k,v in fields.items()]
        query = sql.SQL("UPDATE sales SET {} WHERE id=%s RETURNING *").format(
            sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in fields))
        return db.execute(query, (*vals, target["id"])).fetchone()
