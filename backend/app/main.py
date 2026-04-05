import os
import secrets
from urllib.parse import urlencode

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

load_dotenv()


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
    default="http://localhost:8000/auth/callback",
)
FRONTEND_URL = get_env("FRONTEND_URL", default="http://localhost:5173")
SESSION_SECRET = get_env("SESSION_SECRET", default="dev-only-change-me")
CORS_ORIGINS = get_env("CORS_ORIGINS", default="http://localhost:5173")

app = FastAPI(title="Spotify Playmaker API")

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

SPOTIFY_SCOPES = "user-read-email user-read-private playlist-modify-private playlist-modify-public user-library-read"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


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
        raise HTTPException(
            status_code=400,
            detail=f"Spotify OAuth error: {message}",
        )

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
    return RedirectResponse(FRONTEND_URL)


@app.get("/auth/callback")
def auth_callback(request: Request, code: str | None = None, state: str | None = None) -> RedirectResponse:
    return _handle_auth_callback(request, code, state)


@app.get("/callback")
def callback_legacy(request: Request, code: str | None = None, state: str | None = None) -> RedirectResponse:
    return _handle_auth_callback(request, code, state)


@app.get("/me")
def me(request: Request) -> dict[str, str | bool | None]:
    access_token = get_spotify_access_token(request)
    if not access_token:
        return {"authenticated": False, "spotify_username": None}

    profile_response = spotify_get(request, "https://api.spotify.com/v1/me")
    if profile_response.status_code != 200:
        request.session.pop("spotify_access_token", None)
        request.session.pop("spotify_refresh_token", None)
        return {"authenticated": False, "spotify_username": None}

    profile = profile_response.json()
    spotify_username = profile.get("display_name") or profile.get("id")
    return {"authenticated": True, "spotify_username": spotify_username}


@app.post("/sync")
def sync_liked_songs(request: Request) -> dict[str, object]:
    liked_songs_response = spotify_get(
        request,
        "https://api.spotify.com/v1/me/tracks?limit=50",
    )
    if liked_songs_response.status_code == 401:
        raise HTTPException(status_code=401, detail="Spotify session has expired.")
    if liked_songs_response.status_code != 200:
        raise HTTPException(status_code=liked_songs_response.status_code, detail="Failed to sync liked songs.")

    liked_songs_data = liked_songs_response.json()
    items = liked_songs_data.get("items", [])

    tracks: list[dict[str, object]] = []
    for item in items:
        track = item.get("track") or {}
        artists = track.get("artists") or []
        tracks.append(
            {
                "spotify_track_id": track.get("id"),
                "name": track.get("name"),
                "artists": ", ".join(artist.get("name", "") for artist in artists if artist.get("name")),
                "album": (track.get("album") or {}).get("name"),
                "duration_ms": track.get("duration_ms"),
            }
        )

    return {
        "synced_count": len(tracks),
        "total_available": liked_songs_data.get("total", len(tracks)),
        "sample_tracks": tracks[:10],
    }


@app.post("/auth/logout")
def auth_logout(request: Request) -> dict[str, bool]:
    request.session.pop("spotify_access_token", None)
    request.session.pop("spotify_refresh_token", None)
    request.session.pop("spotify_oauth_state", None)
    return {"ok": True}
