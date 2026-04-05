import { useEffect, useMemo, useState } from 'react'
import './App.css'

function App() {
  const apiBaseUrl = useMemo(
    () => (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, ''),
    [],
  )
  const [loading, setLoading] = useState(true)
  const [authenticated, setAuthenticated] = useState(false)
  const [spotifyUsername, setSpotifyUsername] = useState(null)
  const [syncLoading, setSyncLoading] = useState(false)
  const [syncSummary, setSyncSummary] = useState(null)
  const [syncError, setSyncError] = useState(null)

  useEffect(() => {
    const loadUser = async () => {
      try {
        const response = await fetch(`${apiBaseUrl}/me`, {
          credentials: 'include',
        })
        const data = await response.json()
        setAuthenticated(Boolean(data.authenticated))
        setSpotifyUsername(data.spotify_username || null)
      } catch {
        setAuthenticated(false)
        setSpotifyUsername(null)
      } finally {
        setLoading(false)
      }
    }

    loadUser()
  }, [apiBaseUrl])

  const handleConnect = () => {
    window.location.assign(`${apiBaseUrl}/auth/login`)
  }

  const handleLogout = async () => {
    await fetch(`${apiBaseUrl}/auth/logout`, {
      method: 'POST',
      credentials: 'include',
    })
    setAuthenticated(false)
    setSpotifyUsername(null)
    setSyncSummary(null)
    setSyncError(null)
  }

  const handleSync = async () => {
    setSyncLoading(true)
    setSyncError(null)
    try {
      const response = await fetch(`${apiBaseUrl}/sync`, {
        method: 'POST',
        credentials: 'include',
      })
      const data = await response.json()
      if (!response.ok) {
        throw new Error(data.detail || 'Sync failed.')
      }
      setSyncSummary(data)
    } catch (error) {
      setSyncSummary(null)
      setSyncError(error.message)
    } finally {
      setSyncLoading(false)
    }
  }

  return (
    <main className="screen">
      <div className="card">
        <h1>Spotify Playmaker</h1>
        {loading && <p>Checking session...</p>}
        {!loading && !authenticated && <p>Not connected yet.</p>}
        {!loading && authenticated && <p>Hi, {spotifyUsername}</p>}
        {!loading && authenticated && (
          <button onClick={handleSync} type="button" disabled={syncLoading}>
            {syncLoading ? 'Syncing...' : 'Sync Library'}
          </button>
        )}
        {!loading && !authenticated && (
          <button onClick={handleConnect} type="button">
            Connect Spotify
          </button>
        )}
        {!loading && authenticated && (
          <button onClick={handleLogout} type="button">
            Log out
          </button>
        )}
        {syncError && <p className="error">{syncError}</p>}
        {syncSummary && (
          <div className="sync-summary">
            <p>Synced {syncSummary.synced_count} liked songs.</p>
            {syncSummary.sample_tracks?.length > 0 && (
              <ul>
                {syncSummary.sample_tracks.map((track) => (
                  <li key={track.spotify_track_id || track.name}>
                    {track.name} by {track.artists}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </main>
  )
}

export default App
