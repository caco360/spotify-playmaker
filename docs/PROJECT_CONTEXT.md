# TrackShelf (Spotify Profile Pages)

Last updated: 2026-04-05

## Goal

Build a full-stack web app where users sign in with Spotify, sync their liked songs, manually choose 10 featured tracks, publish a public profile page, and search for other users by app username/slug.

## V1 Scope

- Spotify sign-in and session handling
- Sync a user's liked songs into the app database
- Auto-create a public profile with a unique slug
- Allow the user to edit their slug
- Allow the user to manually choose up to 10 liked songs as featured tracks
- Public profile page at a stable URL
- Public search by app username/slug

Out of scope for V1:

- Audio feature clustering
- AI or ML recommendation systems
- Playlist generation
- Social feeds, comments, likes, or follows
- Messaging
- Advanced profile customization beyond slug and featured tracks

## Current Product Flow

1. User lands on the frontend app.
2. User clicks `Connect Spotify`.
3. Frontend sends the user to backend `GET /auth/login`.
4. Backend redirects to Spotify OAuth.
5. Spotify returns to backend `GET /auth/callback`.
6. Backend exchanges the code for tokens, persists the user, and redirects back to the frontend.
7. User syncs liked songs through `POST /sync/liked-songs`.
8. Backend stores track metadata and liked-song membership.
9. User edits their slug if needed.
10. User picks up to 10 featured tracks from synced liked songs.
11. Frontend saves those picks through `PUT /profile/me/featured-tracks`.
12. Public visitors can search for usernames and open profile pages.

## Stack

- Frontend: React + Vite SPA
- Backend: FastAPI
- Database: Supabase Postgres
- Auth identity: Spotify OAuth
- Deployment target:
  - Frontend: Vercel
  - Backend: Render
  - Database: Supabase hosted Postgres

## Key Principle

The frontend does not talk to Spotify directly for app data. It talks to the FastAPI backend, which manages Spotify OAuth, Spotify API access, token refresh, and database writes.

## Backend Responsibilities

- Spotify OAuth and session lifecycle
- Syncing liked songs from Spotify
- Persisting users, Spotify accounts, tracks, liked-song membership, and featured-track order
- Returning authenticated profile data for the current user
- Returning public profile data by slug
- Supporting public username search

## Frontend Responsibilities

- Auth-aware landing and profile editing UI
- Sync button and status messaging
- Featured-track selection UI
- Slug editing UI
- Public profile page rendering
- Search view and navigation between profiles

## API Surface

Auth
- `GET /auth/login`
- `GET /auth/callback`
- `GET /callback` (legacy local callback alias)
- `POST /auth/logout`
- `GET /me`

Sync
- `POST /sync/liked-songs`
- `POST /sync` (legacy alias pointing to liked-song sync)

Private profile
- `GET /profile/me`
- `PUT /profile/me`
- `GET /profile/me/liked-songs`
- `PUT /profile/me/featured-tracks`

Public profile
- `GET /profiles/search?q=...`
- `GET /profiles/{slug}`

## Core Data Model

- `users`
  - app user record
  - public slug
  - public visibility
  - avatar and Spotify profile URL
- `spotify_accounts`
  - tokens and scopes for a single Spotify-connected user
- `tracks`
  - Spotify track metadata used across the app
- `user_tracks`
  - membership table for liked songs synced into the app
- `featured_tracks`
  - ordered top 10 track selections for each user

## Routing Conventions

- Frontend home/dashboard: `/`
- Frontend public profile: `/u/{slug}`
- Frontend search page: `/discover`
- Backend public profile API: `/profiles/{slug}`

## Local Development

- Backend: `http://127.0.0.1:8000`
- Frontend: `http://127.0.0.1:5173`
- Frontend env: `VITE_API_BASE_URL=http://127.0.0.1:8000`
- Backend CORS should allow the frontend origin

## Environment Variables

Backend:
- `SPOTIFY_CLIENT_ID`
- `SPOTIFY_CLIENT_SECRET`
- `SPOTIFY_REDIRECT_URI`
- `FRONTEND_URL`
- `CORS_ORIGINS`
- `SESSION_SECRET`
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`

Frontend:
- `VITE_API_BASE_URL`

## Notes

- Profile search is app-local and uses stored slugs, not Spotify's user directory.
- Featured tracks must come from the user's synced liked songs.
- Public pages are enabled by default in V1.
- Audio-feature ingestion and playlist-generation logic are intentionally removed from the product direction.
