"""Build the native database using upstream declarative SQL."""
from functools import lru_cache
from pathlib import Path
import re
import os

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMAS = Path(__file__).resolve().parents[1] / "supabase" / "schemas"

CONNECTION = {"row_factory": dict_row, "connect_timeout": 10, "prepare_threshold": None}

@lru_cache(maxsize=1)
def pool():
    url = os.environ.get("DATABASE_POOLED_URL", os.environ["DATABASE_URL"])
    # Small, for managed database quotas. The check replaces connections closed by the server.
    return ConnectionPool(url, kwargs=CONNECTION, min_size=1, max_size=4, timeout=15,
                          max_idle=300, check=ConnectionPool.check_connection, open=True)

def connect(*, migration=False):
    """Context manager for one transaction: commits on success, rolls back on error."""
    if migration:
        return psycopg.connect(os.environ["DATABASE_URL"], **CONNECTION)
    return pool().connection()

def migrate():
    with connect(migration=True) as db:
        db.execute("SELECT pg_advisory_xact_lock(323842219)")
        db.execute("CREATE TABLE IF NOT EXISTS public.crm_migrations (version integer PRIMARY KEY)")
        if db.execute("SELECT 1 FROM public.crm_migrations WHERE version=1").fetchone():
            return
        tables = (SCHEMAS / "01_tables.sql").read_text()
        tables = re.sub(r'^create extension.*?;\s*', '', tables, flags=re.M)
        tables = tables.replace("extensions.citext", "text")
        tables = re.sub(r'^create schema if not exists "private";\s*', "", tables, flags=re.M)
        tables = re.sub(r'alter table public.sales\s+add constraint sales_user_id_fkey[^;]+;', '', tables)
        tables = re.sub(r'create table public.user_invitations \([^;]+;', '', tables)
        db.execute(tables)
        db.execute("""
            CREATE TABLE public.crm_invitations (
                email text PRIMARY KEY, invitation_id uuid NOT NULL,
                administrator boolean NOT NULL DEFAULT false,
                first_name text NOT NULL, last_name text NOT NULL,
                disabled boolean NOT NULL DEFAULT false
            );
            CREATE FUNCTION public.crm_caller_id() RETURNS uuid
                LANGUAGE sql STABLE AS $$
                SELECT (nullif(current_setting('request.jwt.claims', true), '')::jsonb->>'sub')::uuid
                $$;
        """)
        functions = (SCHEMAS / "02_functions.sql").read_text()
        keep = {"handle_contact_note_created_or_updated", "handle_tag_deleted", "merge_contacts",
                "lowercase_email_jsonb", "set_sales_id_default"}
        for block in re.split(r'(?=CREATE OR REPLACE FUNCTION )', functions):
            match = re.match(r'CREATE OR REPLACE FUNCTION "public"\."([^"]+)"', block)
            if match and match[1] in keep:
                db.execute(block.replace("auth.uid()", "public.crm_caller_id()"))
        db.execute((SCHEMAS / "03_views.sql").read_text())
        triggers = (SCHEMAS / "04_triggers.sql").read_text()
        for block in re.findall(r'create or replace trigger[^;]+;', triggers):
            if any(f"public.{name}()" in block for name in keep):
                db.execute(block)
        search = (SCHEMAS / "08_search.sql").read_text()
        search = search.replace('create extension if not exists "unaccent" with schema "extensions";', '')
        search = search.replace("extensions.unaccent('extensions.unaccent'::regdictionary, value)",
            "translate(value, 'ÀÁÂÃÄÅàáâãäåÈÉÊËèéêëÌÍÎÏìíîïÒÓÔÕÖòóôõöÙÚÛÜùúûüÇçÑñ', 'AAAAAAaaaaaaEEEEeeeeIIIIiiiiOOOOOoooooUUUUuuuuCcNn')")
        search = re.sub(r"^(revoke|grant) execute[^;]+;\s*", "", search, flags=re.M)
        db.execute(search)
        db.execute("INSERT INTO public.configuration (id, config) VALUES (1, '{}')")
        db.execute("INSERT INTO public.crm_migrations VALUES (1)")
