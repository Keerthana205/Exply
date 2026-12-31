from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.repo.supabase_client import SupabaseClient

router = APIRouter()


_supabase_cache: dict[tuple[str, str, str], SupabaseClient] = {}


def get_supabase_client(settings: Settings = Depends(get_settings)) -> SupabaseClient:
    key = (
        settings.supabase_url,
        settings.supabase_publishable_key,
        settings.supabase_secret_key,
    )
    client = _supabase_cache.get(key)
    if client is None:
        client = SupabaseClient(settings)
        _supabase_cache[key] = client
    return client


@router.get("/health")
async def health(
    settings: Settings = Depends(get_settings),
    supabase: SupabaseClient = Depends(get_supabase_client),
) -> JSONResponse:
    ai_configured = settings.ai_configured
    db_reachable = await supabase.check_reachable()
    status = "ok" if (ai_configured and db_reachable) else "degraded"
    http_status = 200 if status == "ok" else 503
    return JSONResponse(
        status_code=http_status,
        content={
            "status": status,
            "ai_configured": ai_configured,
            "db_reachable": db_reachable,
        },
    )
