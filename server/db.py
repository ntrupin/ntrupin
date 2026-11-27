from functools import lru_cache
import os
import ssl

from flask import g, has_request_context, session

SESSION_ACCESS_TOKEN_KEY = "sb_access_token"


@lru_cache(maxsize=1)
def _tls_context():
    # Loading the CA bundle is comparatively expensive. Only this immutable TLS
    # configuration is shared; HTTP headers, cookies and auth remain per request.
    import certifi
    return ssl.create_default_context(cafile=certifi.where())


def _create_client(key: str, slot: str):
    import httpx
    import supabase
    from supabase.lib.client_options import ClientOptions

    transport = httpx.Client(verify=_tls_context(), http2=True, timeout=20)
    setattr(g, slot, transport)
    return supabase.create_client(
        _supabase_url(), key,
        options=ClientOptions(
            httpx_client=transport,
            auto_refresh_token=False,
            persist_session=False,
        ),
    )


def close_clients(_error=None):
    for slot in ("db_http", "service_db_http"):
        transport = g.pop(slot, None)
        if transport is not None:
            transport.close()


def _supabase_url() -> str:
    url = os.getenv("SUPABASE_URL")
    if not url:
        raise ValueError("Expected SUPABASE_URL")
    return url


def _supabase_anon_key() -> str:
    key = os.getenv("SUPABASE_ANON_KEY")
    if not key:
        raise ValueError("Expected SUPABASE_ANON_KEY")
    return key


def _supabase_service_key() -> str:
    key = os.getenv("SUPABASE_SERVICE_KEY")
    if not key:
        raise ValueError("Expected SUPABASE_SERVICE_KEY")
    return key


def get():
    if "db" not in g:
        g.db = _create_client(_supabase_anon_key(), "db_http")
        if has_request_context():
            access_token = session.get(SESSION_ACCESS_TOKEN_KEY)
            if access_token:
                g.db.postgrest.auth(access_token)
    return g.db


def get_service():
    if "service_db" not in g:
        g.service_db = _create_client(_supabase_service_key(), "service_db_http")
    return g.service_db


def create_auth_user(email: str, password: str):
    database = get_service()
    return database.auth.admin.create_user(
        {
            "email": email,
            "password": password,
            "email_confirm": True,
        }
    ).user
