# Cleanup Checklist

## Keep

- Spotify OAuth flow in `backend/app/main.py`
- Session handling and token refresh flow
- Supabase client setup in `backend/app/core/supabase.py`
- React + Vite frontend scaffold
- FastAPI backend scaffold

## Rewritten In This Pivot

- Old `/sync` behavior is now liked-song profile sync only
- Old product copy has been replaced with TrackShelf profile-page language
- Frontend home page is now profile-first instead of a single sync utility card
- Audio-feature ingestion has been removed from the active backend flow
- Public profile and username search APIs have been added

## Remove Or Refine In Follow-Up Threads

- Any leftover repo naming that still says `Spotify Playmaker`
- Any old database objects for playlist generation or audio features that still exist in Supabase
- Any unused backend model/service modules left from the original architecture direction
- Any deployment config still assuming playlist-generation flows
- Frontend README content that still reflects the Vite starter template

## Current Reusable Product Core

- Spotify auth
- User persistence
- Liked-song sync
- Public profile read model
- Username search

## Current V1 Boundaries

- No AI/ML
- No clustering
- No playlist creation
- No comments, follows, or feed
- No profile customization beyond slug and featured tracks
