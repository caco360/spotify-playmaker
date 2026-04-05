import logging
import os
import re
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from app.core.supabase import get_supabase_client

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logger = logging.getLogger(__name__)

USER_COLUMNS = "id,spotify_user_id,display_name,email,avatar_url,spotify_url,slug,is_public"
TRACK_COLUMNS = (
    "spotify_track_id,spotify_uri,spotify_url,name,artists,album,album_image_url,"
    "duration_ms,popularity,preview_url"
)
SLUG_MAX_LENGTH = 32
SLUG_MIN_LENGTH = 3


class ProfileUpdatePayload(BaseModel):
    slug: str


class FeaturedTracksPayload(BaseModel):
    track_ids: list[str]


def get_env(*names: str, default: str | None = None) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return default


SPOTIFY_CLIENT_ID = get_env("SPOTIFY_CLIENT_ID", "CLIENT_ID")
SPOTIFY_CLIENT_SECRET = get_env("SPOTIFY_CLIENT_SECRET", "CLIENT_SECRET")
SPOTIFY_REDIRECT_URI = get_env(
    "SPOTIFY_REDIRECT_URI",
    "URI",
    default="http://127.0.0.1:8000/auth/callback",
)
FRONTEND_URL = get_env("FRONTEND_URL", default="http://127.0.0.1:5173")
SESSION_SECRET = get_env("SESSION_SECRET", default="dev-only-change-me")
CORS_ORIGINS = get_env("CORS_ORIGINS", default="http://127.0.0.1:5173")
SPOTIFY_SCOPES = "user-read-email user-read-private user-library-read"

app = FastAPI(title="TrackShelf API")

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",
    https_only=False,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in CORS_ORIGINS.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup_event() -> None:
    get_supabase_client()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def execute_supabase_query(query: Any, action: str):
    try:
        return query.execute()
    except Exception as exc:  # pragma: no cover - surfaced to client and terminal
        logger.exception("Supabase %s failed", action)
        raise HTTPException(status_code=500, detail=f"Supabase {action} failed: {exc}") from exc


def fetch_rows(query: Any, action: str) -> list[dict[str, Any]]:
    response = execute_supabase_query(query, action)
    return getattr(response, "data", None) or []


def fetch_single_row(
    client: Any,
    table: str,
    column: str,
    value: Any,
    columns: str = "*",
) -> dict[str, Any] | None:
    rows = fetch_rows(
        client.table(table).select(columns).eq(column, value).limit(1),
        f"read {table}",
    )
    return rows[0] if rows else None


def get_supabase_or_500():
    client = get_supabase_client()
    if client is None:
        raise HTTPException(
            status_code=500,
            detail="Supabase is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.",
        )
    return client


def clear_auth_session(request: Request) -> None:
    for key in (
        "spotify_access_token",
        "spotify_refresh_token",
        "spotify_oauth_state",
        "spotify_user_id",
        "app_user_id",
        "profile_slug",
    ):
        request.session.pop(key, None)


def remember_user_session(request: Request, user_row: dict[str, Any], profile: dict[str, Any]) -> None:
    request.session["spotify_user_id"] = profile.get("id")
    request.session["app_user_id"] = user_row.get("id")
    request.session["profile_slug"] = user_row.get("slug")


def batched(values: list[str], size: int) -> list[list[str]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


def upsert_supabase_rows(client: Any, table: str, rows: list[dict[str, Any]], on_conflict: str) -> None:
    if not rows:
        return
    execute_supabase_query(
        client.table(table).upsert(rows, on_conflict=on_conflict),
        f"upsert {table}",
    )


def delete_rows(query: Any, action: str) -> None:
    execute_supabase_query(query, action)


def extract_image_url(images: Any) -> str | None:
    if not isinstance(images, list):
        return None
    for image in images:
        if isinstance(image, dict) and image.get("url"):
            return str(image["url"])
    return None


def slugify_text(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    return text


def fit_slug_length(slug: str) -> str:
    return slug[:SLUG_MAX_LENGTH].rstrip("-")


def normalize_slug(value: Any) -> str:
    slug = slugify_text(value)
    if len(slug) < SLUG_MIN_LENGTH:
        raise HTTPException(status_code=400, detail="Slug must be at least 3 characters long.")
    if len(slug) > SLUG_MAX_LENGTH:
        raise HTTPException(status_code=400, detail="Slug must be 32 characters or fewer.")
    return slug


def slug_belongs_to_other(client: Any, slug: str, exclude_user_id: Any | None = None) -> bool:
    user_row = fetch_single_row(client, "users", "slug", slug, columns="id,slug")
    if not user_row:
        return False
    if exclude_user_id is not None and str(user_row.get("id")) == str(exclude_user_id):
        return False
    return True


def ensure_unique_slug(client: Any, base_value: Any, exclude_user_id: Any | None = None) -> str:
    base_slug = fit_slug_length(slugify_text(base_value) or "listener")
    if len(base_slug) < SLUG_MIN_LENGTH:
        base_slug = "listener"

    candidate = base_slug
    counter = 2
    while slug_belongs_to_other(client, candidate, exclude_user_id=exclude_user_id):
        suffix = f"-{counter}"
        prefix = base_slug[: SLUG_MAX_LENGTH - len(suffix)].rstrip("-") or "user"
        candidate = f"{prefix}{suffix}"
        counter += 1
    return candidate


def format_track_row(track_row: dict[str, Any], *, added_at: Any = None, position: Any = None) -> dict[str, Any]:
    return {
        "spotify_track_id": track_row.get("spotify_track_id"),
        "spotify_uri": track_row.get("spotify_uri"),
        "spotify_url": track_row.get("spotify_url"),
        "name": track_row.get("name"),
        "artists": track_row.get("artists"),
        "album": track_row.get("album"),
        "album_image_url": track_row.get("album_image_url"),
        "duration_ms": track_row.get("duration_ms"),
        "popularity": track_row.get("popularity"),
        "preview_url": track_row.get("preview_url"),
        "added_at": added_at,
        "position": position,
    }


def fetch_track_map(client: Any, spotify_track_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not spotify_track_ids:
        return {}

    track_map: dict[str, dict[str, Any]] = {}
    for track_batch in batched(spotify_track_ids, 200):
        rows = fetch_rows(
            client.table("tracks").select(TRACK_COLUMNS).in_("spotify_track_id", track_batch),
            "read tracks",
        )
        for row in rows:
            track_id = row.get("spotify_track_id")
            if track_id:
                track_map[str(track_id)] = row
    return track_map


def list_featured_tracks(client: Any, user_id: Any) -> list[dict[str, Any]]:
    featured_rows = fetch_rows(
        client.table("featured_tracks")
        .select("position,spotify_track_id")
        .eq("user_id", user_id)
        .order("position"),
        "read featured tracks",
    )
    track_ids = [str(row["spotify_track_id"]) for row in featured_rows if row.get("spotify_track_id")]
    track_map = fetch_track_map(client, track_ids)

    featured_tracks: list[dict[str, Any]] = []
    for row in featured_rows:
        track_id = str(row.get("spotify_track_id") or "")
        track_row = track_map.get(track_id)
        if not track_row:
            continue
        featured_tracks.append(format_track_row(track_row, position=row.get("position")))
    return featured_tracks


def list_liked_tracks(client: Any, user_id: Any) -> list[dict[str, Any]]:
    library_rows = fetch_rows(
        client.table("user_tracks")
        .select("spotify_track_id,added_at")
        .eq("user_id", user_id)
        .eq("source", "liked")
        .order("added_at", desc=True),
        "read user liked tracks",
    )
    track_ids = [str(row["spotify_track_id"]) for row in library_rows if row.get("spotify_track_id")]
    track_map = fetch_track_map(client, track_ids)

    liked_tracks: list[dict[str, Any]] = []
    for row in library_rows:
        track_id = str(row.get("spotify_track_id") or "")
        track_row = track_map.get(track_id)
        if not track_row:
            continue
        liked_tracks.append(format_track_row(track_row, added_at=row.get("added_at")))
    return liked_tracks


def build_profile_payload(user_row: dict[str, Any], featured_tracks: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": user_row.get("id"),
        "display_name": user_row.get("display_name"),
        "slug": user_row.get("slug"),
        "avatar_url": user_row.get("avatar_url"),
        "spotify_url": user_row.get("spotify_url"),
        "is_public": bool(user_row.get("is_public", True)),
        "featured_tracks": featured_tracks,
        "top_tracks": featured_tracks,
    }


def build_profile_summary(user_row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user_row.get("id"),
        "display_name": user_row.get("display_name"),
        "slug": user_row.get("slug"),
        "avatar_url": user_row.get("avatar_url"),
    }


def replace_featured_tracks(client: Any, user_id: Any, spotify_track_ids: list[str]) -> None:
    delete_rows(
        client.table("featured_tracks").delete().eq("user_id", user_id),
        "clear featured tracks",
    )
    featured_rows = [
        {
            "user_id": user_id,
            "spotify_track_id": spotify_track_id,
            "position": index + 1,
        }
        for index, spotify_track_id in enumerate(spotify_track_ids)
    ]
    upsert_supabase_rows(client, "featured_tracks", featured_rows, on_conflict="user_id,position")


def replace_liked_tracks(client: Any, user_id: Any, liked_tracks: list[dict[str, Any]]) -> None:
    delete_rows(
        client.table("user_tracks").delete().eq("user_id", user_id).eq("source", "liked"),
        "clear user liked tracks",
    )
    user_track_rows = [
        {
            "user_id": user_id,
            "spotify_track_id": track["spotify_track_id"],
            "source": "liked",
            "added_at": track.get("added_at"),
        }
        for track in liked_tracks
        if track.get("spotify_track_id")
    ]
    upsert_supabase_rows(
        client,
        "user_tracks",
        user_track_rows,
        on_conflict="user_id,spotify_track_id,source",
    )


def refresh_spotify_access_token(request: Request) -> str | None:
    refresh_token = request.session.get("spotify_refresh_token")
    if not refresh_token:
        return None

    token_response = requests.post(
        "https://accounts.spotify.com/api/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": SPOTIFY_CLIENT_ID,
            "client_secret": SPOTIFY_CLIENT_SECRET,
        },
        timeout=20,
    )
    if token_response.status_code != 200:
        return None

    token_data = token_response.json()
    access_token = token_data.get("access_token")
    if access_token:
        request.session["spotify_access_token"] = access_token

    new_refresh_token = token_data.get("refresh_token")
    if new_refresh_token:
        request.session["spotify_refresh_token"] = new_refresh_token

    return access_token


def get_spotify_access_token(request: Request) -> str | None:
    access_token = request.session.get("spotify_access_token")
    if access_token:
        return access_token
    return refresh_spotify_access_token(request)


def spotify_get(request: Request, url: str) -> requests.Response:
    access_token = get_spotify_access_token(request)
    if not access_token:
        raise HTTPException(status_code=401, detail="Spotify account is not connected.")

    response = requests.get(
        url,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20,
    )
    if response.status_code != 401:
        return response

    refreshed_access_token = refresh_spotify_access_token(request)
    if not refreshed_access_token:
        return response

    return requests.get(
        url,
        headers={"Authorization": f"Bearer {refreshed_access_token}"},
        timeout=20,
    )


def get_spotify_profile(request: Request) -> dict[str, Any]:
    profile_response = spotify_get(request, "https://api.spotify.com/v1/me")
    if profile_response.status_code != 200:
        raise HTTPException(status_code=profile_response.status_code, detail="Failed to load Spotify profile.")

    profile = profile_response.json()
    if not isinstance(profile, dict):
        raise HTTPException(status_code=500, detail="Spotify profile response was invalid.")
    return profile


def persist_spotify_user(request: Request, profile: dict[str, Any]) -> dict[str, Any]:
    supabase = get_supabase_or_500()
    spotify_user_id = profile.get("id")
    if not spotify_user_id:
        raise HTTPException(status_code=500, detail="Spotify profile is missing the user id.")

    existing_user = fetch_single_row(
        supabase,
        "users",
        "spotify_user_id",
        spotify_user_id,
        columns=USER_COLUMNS,
    )
    existing_user_id = existing_user.get("id") if existing_user else None
    slug = (
        str(existing_user.get("slug"))
        if existing_user and existing_user.get("slug")
        else ensure_unique_slug(supabase, profile.get("display_name") or spotify_user_id, existing_user_id)
    )

    upsert_supabase_rows(
        supabase,
        "users",
        [
            {
                "spotify_user_id": spotify_user_id,
                "display_name": profile.get("display_name") or spotify_user_id,
                "email": profile.get("email"),
                "avatar_url": extract_image_url(profile.get("images")),
                "spotify_url": ((profile.get("external_urls") or {}).get("spotify") if isinstance(profile.get("external_urls"), dict) else None),
                "slug": slug,
                "is_public": True,
            }
        ],
        on_conflict="spotify_user_id",
    )

    user_row = fetch_single_row(
        supabase,
        "users",
        "spotify_user_id",
        spotify_user_id,
        columns=USER_COLUMNS,
    )
    if not user_row or not user_row.get("id"):
        raise HTTPException(status_code=500, detail="Failed to create or load user in Supabase.")

    upsert_supabase_rows(
        supabase,
        "spotify_accounts",
        [
            {
                "user_id": user_row.get("id"),
                "access_token": request.session.get("spotify_access_token"),
                "refresh_token": request.session.get("spotify_refresh_token"),
                "scopes": SPOTIFY_SCOPES,
            }
        ],
        on_conflict="user_id",
    )

    remember_user_session(request, user_row, profile)
    return user_row


def get_current_user(request: Request) -> tuple[dict[str, Any], dict[str, Any]]:
    if not get_spotify_access_token(request):
        raise HTTPException(status_code=401, detail="Spotify account is not connected.")

    try:
        profile = get_spotify_profile(request)
    except HTTPException as exc:
        if exc.status_code == 401:
            clear_auth_session(request)
        raise

    user_row = persist_spotify_user(request, profile)
    return user_row, profile


def fetch_all_liked_tracks(request: Request) -> list[dict[str, Any]]:
    liked_tracks: list[dict[str, Any]] = []
    limit = 50
    offset = 0

    while True:
        response = spotify_get(
            request,
            f"https://api.spotify.com/v1/me/tracks?limit={limit}&offset={offset}",
        )
        if response.status_code == 401:
            raise HTTPException(status_code=401, detail="Spotify session has expired.")
        if response.status_code != 200:
            raise HTTPException(status_code=response.status_code, detail="Failed to sync liked songs.")

        payload = response.json()
        items = payload.get("items", []) if isinstance(payload, dict) else []
        if not items:
            break

        for item in items:
            track = item.get("track") or {}
            album = track.get("album") or {}
            artists = track.get("artists") or []
            artist_names = ", ".join(
                artist.get("name", "")
                for artist in artists
                if isinstance(artist, dict) and artist.get("name")
            )

            liked_tracks.append(
                {
                    "spotify_track_id": track.get("id"),
                    "spotify_uri": track.get("uri"),
                    "spotify_url": ((track.get("external_urls") or {}).get("spotify") if isinstance(track.get("external_urls"), dict) else None),
                    "name": track.get("name"),
                    "artists": artist_names,
                    "album": album.get("name") if isinstance(album, dict) else None,
                    "album_image_url": extract_image_url(album.get("images") if isinstance(album, dict) else None),
                    "duration_ms": track.get("duration_ms"),
                    "popularity": track.get("popularity"),
                    "preview_url": track.get("preview_url"),
                    "added_at": item.get("added_at"),
                }
            )

        total = payload.get("total", len(liked_tracks))
        offset += limit
        if offset >= total:
            break

    return [track for track in liked_tracks if track.get("spotify_track_id") and track.get("name")]


@app.get("/debug/supabase")
def debug_supabase() -> dict[str, Any]:
    client = get_supabase_or_500()
    try:
        sample = fetch_rows(client.table("users").select("id").limit(1), "debug users")
        return {
            "configured": True,
            "reachable": True,
            "sample": sample,
        }
    except HTTPException as exc:  # pragma: no cover - debug endpoint
        return {
            "configured": True,
            "reachable": False,
            "error": exc.detail,
        }


@app.get("/auth/login")
def auth_login(request: Request) -> RedirectResponse:
    if not SPOTIFY_CLIENT_ID or not SPOTIFY_CLIENT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Spotify credentials are not configured.",
        )

    state = secrets.token_urlsafe(24)
    request.session["spotify_oauth_state"] = state
    params = urlencode(
        {
            "client_id": SPOTIFY_CLIENT_ID,
            "response_type": "code",
            "redirect_uri": SPOTIFY_REDIRECT_URI,
            "scope": SPOTIFY_SCOPES,
            "state": state,
            "show_dialog": "false",
        }
    )
    return RedirectResponse(f"https://accounts.spotify.com/authorize?{params}")


def _handle_auth_callback(request: Request, code: str | None = None, state: str | None = None) -> RedirectResponse:
    oauth_error = request.query_params.get("error")
    oauth_error_description = request.query_params.get("error_description")
    if oauth_error:
        message = oauth_error_description or oauth_error
        raise HTTPException(status_code=400, detail=f"Spotify OAuth error: {message}")

    stored_state = request.session.get("spotify_oauth_state")
    if not code or not state or not stored_state or state != stored_state:
        raise HTTPException(status_code=400, detail="Invalid OAuth state or code.")

    token_response = requests.post(
        "https://accounts.spotify.com/api/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": SPOTIFY_REDIRECT_URI,
            "client_id": SPOTIFY_CLIENT_ID,
            "client_secret": SPOTIFY_CLIENT_SECRET,
        },
        timeout=20,
    )
    if token_response.status_code != 200:
        raise HTTPException(status_code=400, detail="Token exchange failed.")

    token_data = token_response.json()
    request.session["spotify_access_token"] = token_data.get("access_token")
    request.session["spotify_refresh_token"] = token_data.get("refresh_token")
    request.session.pop("spotify_oauth_state", None)

    profile = get_spotify_profile(request)
    persist_spotify_user(request, profile)
    return RedirectResponse(FRONTEND_URL)


@app.get("/auth/callback")
def auth_callback(request: Request, code: str | None = None, state: str | None = None) -> RedirectResponse:
    return _handle_auth_callback(request, code, state)


@app.get("/callback")
def callback_legacy(request: Request, code: str | None = None, state: str | None = None) -> RedirectResponse:
    return _handle_auth_callback(request, code, state)


@app.get("/me")
def me(request: Request) -> dict[str, Any]:
    access_token = get_spotify_access_token(request)
    if not access_token:
        return {"authenticated": False, "spotify_username": None, "user": None}

    try:
        user_row, profile = get_current_user(request)
    except HTTPException:
        clear_auth_session(request)
        return {"authenticated": False, "spotify_username": None, "user": None}

    spotify_username = profile.get("display_name") or profile.get("id")
    return {
        "authenticated": True,
        "spotify_username": spotify_username,
        "user": build_profile_summary(user_row),
    }


@app.post("/sync")
@app.post("/sync/liked-songs")
def sync_liked_songs(request: Request) -> dict[str, Any]:
    supabase = get_supabase_or_500()
    user_row, profile = get_current_user(request)
    liked_tracks = fetch_all_liked_tracks(request)
    user_id = user_row.get("id")

    track_rows = [
        {
            "spotify_track_id": track["spotify_track_id"],
            "spotify_uri": track.get("spotify_uri"),
            "spotify_url": track.get("spotify_url"),
            "name": track.get("name"),
            "artists": track.get("artists"),
            "album": track.get("album"),
            "album_image_url": track.get("album_image_url"),
            "duration_ms": track.get("duration_ms"),
            "popularity": track.get("popularity"),
            "preview_url": track.get("preview_url"),
        }
        for track in liked_tracks
    ]
    upsert_supabase_rows(supabase, "tracks", track_rows, on_conflict="spotify_track_id")
    replace_liked_tracks(supabase, user_id, liked_tracks)

    existing_featured = list_featured_tracks(supabase, user_id)
    liked_track_ids = {track["spotify_track_id"] for track in liked_tracks}
    retained_featured_ids = [
        track["spotify_track_id"]
        for track in existing_featured
        if track.get("spotify_track_id") in liked_track_ids
    ]
    if len(retained_featured_ids) != len(existing_featured):
        replace_featured_tracks(supabase, user_id, retained_featured_ids)

    return {
        "synced_count": len(track_rows),
        "user_tracks_synced": len(liked_tracks),
        "featured_tracks_retained": len(retained_featured_ids),
        "total_available": len(liked_tracks),
        "spotify_username": profile.get("display_name") or profile.get("id"),
        "sample_tracks": liked_tracks[:10],
    }


@app.get("/profile/me")
def get_my_profile(request: Request) -> dict[str, Any]:
    supabase = get_supabase_or_500()
    user_row, _ = get_current_user(request)
    featured_tracks = list_featured_tracks(supabase, user_row.get("id"))
    return {"profile": build_profile_payload(user_row, featured_tracks)}


@app.put("/profile/me")
def update_my_profile(request: Request, payload: ProfileUpdatePayload) -> dict[str, Any]:
    supabase = get_supabase_or_500()
    user_row, _ = get_current_user(request)
    normalized_slug = normalize_slug(payload.slug)

    if slug_belongs_to_other(supabase, normalized_slug, exclude_user_id=user_row.get("id")):
        raise HTTPException(status_code=409, detail="That username is already taken.")

    execute_supabase_query(
        supabase.table("users").update({"slug": normalized_slug}).eq("id", user_row.get("id")),
        "update user slug",
    )
    updated_user_row = fetch_single_row(supabase, "users", "id", user_row.get("id"), columns=USER_COLUMNS)
    if not updated_user_row:
        raise HTTPException(status_code=500, detail="Failed to load updated profile.")

    request.session["profile_slug"] = updated_user_row.get("slug")
    featured_tracks = list_featured_tracks(supabase, updated_user_row.get("id"))
    return {"profile": build_profile_payload(updated_user_row, featured_tracks)}


@app.get("/profile/me/liked-songs")
def get_my_liked_songs(request: Request) -> dict[str, Any]:
    supabase = get_supabase_or_500()
    user_row, _ = get_current_user(request)
    liked_tracks = list_liked_tracks(supabase, user_row.get("id"))
    return {"items": liked_tracks, "total": len(liked_tracks)}


@app.put("/profile/me/featured-tracks")
def update_my_featured_tracks(request: Request, payload: FeaturedTracksPayload) -> dict[str, Any]:
    supabase = get_supabase_or_500()
    user_row, _ = get_current_user(request)

    cleaned_track_ids: list[str] = []
    seen_track_ids: set[str] = set()
    for raw_track_id in payload.track_ids:
        track_id = str(raw_track_id).strip()
        if not track_id:
            continue
        if track_id in seen_track_ids:
            raise HTTPException(status_code=400, detail="Featured tracks must be unique.")
        seen_track_ids.add(track_id)
        cleaned_track_ids.append(track_id)

    if len(cleaned_track_ids) > 10:
        raise HTTPException(status_code=400, detail="You can feature up to 10 tracks.")

    if cleaned_track_ids:
        liked_rows = fetch_rows(
            supabase.table("user_tracks")
            .select("spotify_track_id")
            .eq("user_id", user_row.get("id"))
            .eq("source", "liked")
            .in_("spotify_track_id", cleaned_track_ids),
            "validate featured tracks",
        )
        liked_track_ids = {str(row.get("spotify_track_id")) for row in liked_rows if row.get("spotify_track_id")}
        missing_track_ids = [track_id for track_id in cleaned_track_ids if track_id not in liked_track_ids]
        if missing_track_ids:
            raise HTTPException(
                status_code=400,
                detail="Featured tracks must come from the user's liked songs.",
            )

    replace_featured_tracks(supabase, user_row.get("id"), cleaned_track_ids)
    updated_user_row = fetch_single_row(supabase, "users", "id", user_row.get("id"), columns=USER_COLUMNS)
    if not updated_user_row:
        raise HTTPException(status_code=500, detail="Failed to load updated profile.")

    featured_tracks = list_featured_tracks(supabase, updated_user_row.get("id"))
    return {"profile": build_profile_payload(updated_user_row, featured_tracks)}


@app.get("/profiles/search")
def search_profiles(q: str = "") -> dict[str, Any]:
    supabase = get_supabase_or_500()
    query = supabase.table("users").select("id,display_name,slug,avatar_url").eq("is_public", True).order("slug").limit(20)

    normalized_query = slugify_text(q)
    if normalized_query:
        query = query.ilike("slug", f"%{normalized_query}%")

    rows = fetch_rows(query, "search profiles")
    return {
        "query": q,
        "profiles": [build_profile_summary(row) for row in rows],
    }


@app.get("/profiles/{slug}")
def get_public_profile(slug: str) -> dict[str, Any]:
    supabase = get_supabase_or_500()
    normalized_slug = fit_slug_length(slugify_text(slug))
    if not normalized_slug:
        raise HTTPException(status_code=404, detail="Profile not found.")

    user_row = fetch_single_row(supabase, "users", "slug", normalized_slug, columns=USER_COLUMNS)
    if not user_row or not user_row.get("is_public", True):
        raise HTTPException(status_code=404, detail="Profile not found.")

    featured_tracks = list_featured_tracks(supabase, user_row.get("id"))
    return {"profile": build_profile_payload(user_row, featured_tracks)}


@app.post("/auth/logout")
def auth_logout(request: Request) -> dict[str, bool]:
    clear_auth_session(request)
    return {"ok": True}
