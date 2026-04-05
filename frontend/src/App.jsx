import { startTransition, useDeferredValue, useEffect, useState } from 'react'
import './App.css'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')
const EMPTY_SESSION = { authenticated: false, spotify_username: null, user: null }

function parseRoute(pathname) {
  const normalizedPath = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname

  if (normalizedPath === '/discover') {
    return { name: 'discover' }
  }

  if (normalizedPath.startsWith('/u/')) {
    return { name: 'public-profile', slug: decodeURIComponent(normalizedPath.slice(3)) }
  }

  return { name: 'home' }
}

async function fetchJson(path, options = {}) {
  const config = {
    credentials: 'include',
    ...options,
  }

  if (config.body && !config.headers) {
    config.headers = { 'Content-Type': 'application/json' }
  }

  const response = await fetch(`${API_BASE_URL}${path}`, config)
  const isJson = response.headers.get('content-type')?.includes('application/json')
  const data = isJson ? await response.json() : null

  if (!response.ok) {
    throw new Error(data?.detail || 'Something went wrong.')
  }

  return data
}

function fetchSession() {
  return fetchJson('/me')
}

function fetchDashboardData() {
  return Promise.all([fetchJson('/profile/me'), fetchJson('/profile/me/liked-songs')]).then(
    ([profileResponse, likedSongsResponse]) => ({
      profile: profileResponse.profile,
      likedTracks: likedSongsResponse.items || [],
    }),
  )
}

function syncLikedSongs() {
  return fetchJson('/sync/liked-songs', {
    method: 'POST',
  })
}

function updateSlug(slug) {
  return fetchJson('/profile/me', {
    method: 'PUT',
    body: JSON.stringify({ slug }),
    headers: { 'Content-Type': 'application/json' },
  })
}

function updateFeaturedTracks(trackIds) {
  return fetchJson('/profile/me/featured-tracks', {
    method: 'PUT',
    body: JSON.stringify({ track_ids: trackIds }),
    headers: { 'Content-Type': 'application/json' },
  })
}

function searchProfiles(query) {
  return fetchJson(`/profiles/search?q=${encodeURIComponent(query)}`)
}

function fetchPublicProfile(slug) {
  return fetchJson(`/profiles/${encodeURIComponent(slug)}`)
}

function logout() {
  return fetchJson('/auth/logout', {
    method: 'POST',
  })
}

function buildPublicPath(slug) {
  return slug ? `/u/${encodeURIComponent(slug)}` : '/'
}

function formatTrackMeta(track) {
  return [track.artists, track.album].filter(Boolean).join(' • ')
}

function formatDuration(durationMs) {
  if (!durationMs) {
    return null
  }

  const totalSeconds = Math.floor(durationMs / 1000)
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = String(totalSeconds % 60).padStart(2, '0')
  return `${minutes}:${seconds}`
}

function Avatar({ profile, size = 'regular' }) {
  const className = size === 'large' ? 'avatar avatar-large' : 'avatar'
  const initial = (profile?.display_name || profile?.slug || '?').charAt(0).toUpperCase()

  if (profile?.avatar_url) {
    return <img className={className} src={profile.avatar_url} alt={profile.display_name || profile.slug} />
  }

  return <div className={`${className} avatar-fallback`}>{initial}</div>
}

function TrackCard({ track, actionLabel, onAction, selected = false, position = null }) {
  return (
    <article className={`track-card${selected ? ' track-card-selected' : ''}`}>
      <div className="track-art-shell">
        {track.album_image_url ? (
          <img className="track-art" src={track.album_image_url} alt={track.album || track.name} />
        ) : (
          <div className="track-art track-art-fallback">♪</div>
        )}
        {position ? <span className="track-rank">{position}</span> : null}
      </div>
      <div className="track-copy">
        <h3>{track.name}</h3>
        <p>{formatTrackMeta(track) || 'Spotify track'}</p>
        <div className="track-meta-row">
          {track.popularity ? <span>Popularity {track.popularity}</span> : null}
          {formatDuration(track.duration_ms) ? <span>{formatDuration(track.duration_ms)}</span> : null}
        </div>
      </div>
      <div className="track-actions">
        {track.spotify_url ? (
          <a className="ghost-link" href={track.spotify_url} target="_blank" rel="noreferrer">
            Open in Spotify
          </a>
        ) : null}
        {actionLabel ? (
          <button type="button" className="track-action-button" onClick={onAction}>
            {actionLabel}
          </button>
        ) : null}
      </div>
    </article>
  )
}

function App() {
  const [route, setRoute] = useState(() => parseRoute(window.location.pathname))
  const [sessionLoading, setSessionLoading] = useState(true)
  const [session, setSession] = useState(EMPTY_SESSION)
  const [myProfile, setMyProfile] = useState(null)
  const [likedTracks, setLikedTracks] = useState([])
  const [slugDraft, setSlugDraft] = useState('')
  const [featuredTrackIds, setFeaturedTrackIds] = useState([])
  const [syncLoading, setSyncLoading] = useState(false)
  const [profileLoading, setProfileLoading] = useState(false)
  const [slugSaving, setSlugSaving] = useState(false)
  const [featuredSaving, setFeaturedSaving] = useState(false)
  const [libraryFilter, setLibraryFilter] = useState('')
  const [appError, setAppError] = useState('')
  const [notice, setNotice] = useState('')
  const [syncSummary, setSyncSummary] = useState(null)
  const [publicProfile, setPublicProfile] = useState(null)
  const [publicProfileLoading, setPublicProfileLoading] = useState(false)
  const [publicProfileError, setPublicProfileError] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const [searchResults, setSearchResults] = useState([])
  const [searchLoading, setSearchLoading] = useState(false)
  const [searchMessage, setSearchMessage] = useState('Search by username to find other listeners.')
  const deferredLibraryFilter = useDeferredValue(libraryFilter)

  useEffect(() => {
    const handlePopState = () => {
      setRoute(parseRoute(window.location.pathname))
    }

    window.addEventListener('popstate', handlePopState)
    return () => window.removeEventListener('popstate', handlePopState)
  }, [])

  useEffect(() => {
    let ignore = false

    const loadApp = async () => {
      setSessionLoading(true)
      setAppError('')

      try {
        const sessionResponse = await fetchSession()
        if (ignore) {
          return
        }

        setSession(sessionResponse)

        if (!sessionResponse.authenticated) {
          setMyProfile(null)
          setLikedTracks([])
          setSlugDraft('')
          setFeaturedTrackIds([])
          return
        }

        const dashboardData = await fetchDashboardData()
        if (ignore) {
          return
        }

        setMyProfile(dashboardData.profile)
        setLikedTracks(dashboardData.likedTracks)
        setSlugDraft(dashboardData.profile?.slug || '')
        setFeaturedTrackIds(
          (dashboardData.profile?.featured_tracks || []).map((track) => track.spotify_track_id),
        )
      } catch (error) {
        if (!ignore) {
          setAppError(error.message)
        }
      } finally {
        if (!ignore) {
          setSessionLoading(false)
        }
      }
    }

    void loadApp()

    return () => {
      ignore = true
    }
  }, [])

  useEffect(() => {
    if (route.name !== 'public-profile' || !route.slug) {
      setPublicProfile(null)
      setPublicProfileError('')
      return
    }

    let ignore = false

    const loadPublicProfile = async () => {
      setPublicProfileLoading(true)
      setPublicProfileError('')

      try {
        const response = await fetchPublicProfile(route.slug)
        if (!ignore) {
          setPublicProfile(response.profile)
        }
      } catch (error) {
        if (!ignore) {
          setPublicProfile(null)
          setPublicProfileError(error.message)
        }
      } finally {
        if (!ignore) {
          setPublicProfileLoading(false)
        }
      }
    }

    void loadPublicProfile()

    return () => {
      ignore = true
    }
  }, [route.name, route.slug])

  const navigate = (path) => {
    if (path === window.location.pathname) {
      return
    }

    window.history.pushState({}, '', path)
    startTransition(() => {
      setRoute(parseRoute(path))
    })
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const refreshDashboard = async ({ keepNotice = false } = {}) => {
    setProfileLoading(true)
    if (!keepNotice) {
      setNotice('')
    }

    try {
      const dashboardData = await fetchDashboardData()
      setMyProfile(dashboardData.profile)
      setLikedTracks(dashboardData.likedTracks)
      setSlugDraft(dashboardData.profile?.slug || '')
      setFeaturedTrackIds((dashboardData.profile?.featured_tracks || []).map((track) => track.spotify_track_id))
    } catch (error) {
      setAppError(error.message)
    } finally {
      setProfileLoading(false)
    }
  }

  const handleConnect = () => {
    window.location.assign(`${API_BASE_URL}/auth/login`)
  }

  const handleLogout = async () => {
    try {
      await logout()
      setSession(EMPTY_SESSION)
      setMyProfile(null)
      setLikedTracks([])
      setSlugDraft('')
      setFeaturedTrackIds([])
      setSyncSummary(null)
      setNotice('')
      setAppError('')
      navigate('/')
    } catch (error) {
      setAppError(error.message)
    }
  }

  const handleSync = async () => {
    setSyncLoading(true)
    setAppError('')
    setNotice('')

    try {
      const summary = await syncLikedSongs()
      setSyncSummary(summary)
      setNotice(`Synced ${summary.synced_count} liked songs from Spotify.`)
      await refreshDashboard({ keepNotice: true })
    } catch (error) {
      setAppError(error.message)
    } finally {
      setSyncLoading(false)
    }
  }

  const handleSaveSlug = async () => {
    setSlugSaving(true)
    setAppError('')
    setNotice('')

    try {
      const response = await updateSlug(slugDraft)
      setMyProfile(response.profile)
      setSlugDraft(response.profile.slug || '')
      setSession((currentSession) => ({
        ...currentSession,
        user: {
          ...(currentSession.user || {}),
          slug: response.profile.slug,
          display_name: response.profile.display_name,
          avatar_url: response.profile.avatar_url,
        },
      }))
      setNotice(`Public username saved as @${response.profile.slug}.`)
    } catch (error) {
      setAppError(error.message)
    } finally {
      setSlugSaving(false)
    }
  }

  const handleSaveFeaturedTracks = async () => {
    setFeaturedSaving(true)
    setAppError('')
    setNotice('')

    try {
      const response = await updateFeaturedTracks(featuredTrackIds)
      setMyProfile(response.profile)
      setFeaturedTrackIds((response.profile.featured_tracks || []).map((track) => track.spotify_track_id))
      setNotice('Featured tracks updated.')
    } catch (error) {
      setAppError(error.message)
    } finally {
      setFeaturedSaving(false)
    }
  }

  const handleToggleFeaturedTrack = (trackId) => {
    setAppError('')
    setNotice('')
    setFeaturedTrackIds((currentIds) => {
      if (currentIds.includes(trackId)) {
        return currentIds.filter((currentId) => currentId !== trackId)
      }

      if (currentIds.length >= 10) {
        setAppError('You can feature up to 10 tracks.')
        return currentIds
      }

      return [...currentIds, trackId]
    })
  }

  const handleSearchSubmit = async (event) => {
    event.preventDefault()
    setSearchLoading(true)
    setAppError('')

    try {
      const response = await searchProfiles(searchInput.trim())
      setSearchResults(response.profiles || [])
      setSearchMessage(
        response.profiles?.length
          ? `Found ${response.profiles.length} profile${response.profiles.length === 1 ? '' : 's'}.`
          : 'No profiles matched that search.',
      )
    } catch (error) {
      setAppError(error.message)
      setSearchResults([])
      setSearchMessage('Search is unavailable right now.')
    } finally {
      setSearchLoading(false)
    }
  }

  const likedTrackLookup = {}
  for (const track of likedTracks) {
    likedTrackLookup[track.spotify_track_id] = track
  }

  for (const track of myProfile?.featured_tracks || []) {
    if (!likedTrackLookup[track.spotify_track_id]) {
      likedTrackLookup[track.spotify_track_id] = track
    }
  }

  const selectedTracks = featuredTrackIds
    .map((trackId, index) => {
      const track = likedTrackLookup[trackId]
      return track ? { ...track, position: index + 1 } : null
    })
    .filter(Boolean)

  const baseFeaturedTrackIds = (myProfile?.featured_tracks || []).map((track) => track.spotify_track_id)
  const featuredDirty = JSON.stringify(featuredTrackIds) !== JSON.stringify(baseFeaturedTrackIds)
  const slugDirty = Boolean(myProfile) && slugDraft.trim() !== (myProfile.slug || '')

  const filteredLikedTracks = likedTracks.filter((track) => {
    const query = deferredLibraryFilter.trim().toLowerCase()
    if (!query) {
      return true
    }

    return [track.name, track.artists, track.album]
      .filter(Boolean)
      .some((value) => value.toLowerCase().includes(query))
  })

  const renderHome = () => {
    if (sessionLoading) {
      return (
        <section className="panel hero-panel">
          <p className="eyebrow">Loading your session</p>
          <h1>Preparing your music profile.</h1>
          <p className="support-copy">We are checking Spotify and your saved profile settings.</p>
        </section>
      )
    }

    if (!session.authenticated) {
      return (
        <div className="page-grid">
          <section className="panel hero-panel hero-panel-wide">
            <p className="eyebrow">TrackShelf</p>
            <h1>Public Spotify pages built around the ten songs you want people to remember.</h1>
            <p className="support-copy">
              Sign in with Spotify, sync your liked songs, pick your featured ten, and share a clean public page.
            </p>
            <div className="hero-actions">
              <button type="button" className="primary-button" onClick={handleConnect}>
                Connect Spotify
              </button>
              <button type="button" className="secondary-button" onClick={() => navigate('/discover')}>
                Explore Profiles
              </button>
            </div>
          </section>

          <section className="panel">
            <p className="section-kicker">What V1 does</p>
            <div className="stacked-list">
              <div className="feature-row">
                <strong>1.</strong>
                <span>Generate a public username from your Spotify account.</span>
              </div>
              <div className="feature-row">
                <strong>2.</strong>
                <span>Sync your liked songs and pick any 10 to feature.</span>
              </div>
              <div className="feature-row">
                <strong>3.</strong>
                <span>Search for other users and browse their featured tracks.</span>
              </div>
            </div>
          </section>
        </div>
      )
    }

    return (
      <div className="page-grid">
        <section className="panel hero-panel hero-panel-wide">
          <div className="hero-topline">
            <div>
              <p className="eyebrow">My Profile</p>
              <h1>{myProfile?.display_name || session.spotify_username || 'Spotify listener'}</h1>
            </div>
            <Avatar profile={myProfile || session.user} size="large" />
          </div>
          <p className="support-copy">
            Shape your public page around the ten tracks you want on display. Search stays app-local and public pages are open to anyone with the link.
          </p>
          <div className="hero-actions">
            <button type="button" className="secondary-button" onClick={() => navigate('/discover')}>
              Search Users
            </button>
            {myProfile?.slug ? (
              <button
                type="button"
                className="primary-button"
                onClick={() => navigate(buildPublicPath(myProfile.slug))}
              >
                View Public Page
              </button>
            ) : null}
          </div>
        </section>

        <section className="panel compact-panel">
          <p className="section-kicker">Spotify Library</p>
          <h2>Sync liked songs</h2>
          <p className="support-copy">
            Pull your current liked songs into the app so you can choose what appears on your page.
          </p>
          <button type="button" className="primary-button" onClick={handleSync} disabled={syncLoading}>
            {syncLoading ? 'Syncing liked songs...' : 'Sync liked songs'}
          </button>
          {syncSummary ? (
            <p className="inline-note">
              {syncSummary.synced_count} songs synced. {syncSummary.featured_tracks_retained} featured tracks still valid.
            </p>
          ) : null}
        </section>

        <section className="panel compact-panel">
          <p className="section-kicker">Public Identity</p>
          <h2>Claim your username</h2>
          <label className="field-label" htmlFor="slug">
            Username / slug
          </label>
          <div className="field-row">
            <span className="field-prefix">@</span>
            <input
              id="slug"
              className="text-input"
              value={slugDraft}
              onChange={(event) => setSlugDraft(event.target.value)}
              placeholder="pick-a-name"
            />
          </div>
          <div className="inline-actions">
            <button
              type="button"
              className="primary-button"
              onClick={handleSaveSlug}
              disabled={!slugDirty || slugSaving}
            >
              {slugSaving ? 'Saving...' : 'Save username'}
            </button>
            {myProfile?.slug ? (
              <button
                type="button"
                className="secondary-button"
                onClick={() => navigate(buildPublicPath(myProfile.slug))}
              >
                Preview page
              </button>
            ) : null}
          </div>
        </section>

        <section className="panel panel-full">
          <div className="section-heading">
            <div>
              <p className="section-kicker">Featured Tracks</p>
              <h2>Pick your top 10</h2>
            </div>
            <div className="section-actions">
              <span className="pill">{featuredTrackIds.length} / 10 selected</span>
              <button
                type="button"
                className="primary-button"
                onClick={handleSaveFeaturedTracks}
                disabled={featuredSaving || !featuredDirty}
              >
                {featuredSaving ? 'Saving...' : 'Save featured tracks'}
              </button>
            </div>
          </div>

          {profileLoading ? <p className="inline-note">Refreshing your profile...</p> : null}

          <div className="feature-layout">
            <div className="feature-column">
              <h3 className="column-title">Current top tracks</h3>
              {selectedTracks.length ? (
                <div className="track-stack">
                  {selectedTracks.map((track) => (
                    <TrackCard
                      key={track.spotify_track_id}
                      track={track}
                      position={track.position}
                      selected
                      actionLabel="Remove"
                      onAction={() => handleToggleFeaturedTrack(track.spotify_track_id)}
                    />
                  ))}
                </div>
              ) : (
                <div className="empty-card">
                  <p>No featured tracks yet.</p>
                  <span>Pick up to 10 songs from your synced likes.</span>
                </div>
              )}
            </div>

            <div className="feature-column">
              <div className="library-toolbar">
                <h3 className="column-title">Liked songs library</h3>
                <input
                  className="text-input"
                  value={libraryFilter}
                  onChange={(event) => setLibraryFilter(event.target.value)}
                  placeholder="Filter liked songs"
                />
              </div>

              {!likedTracks.length ? (
                <div className="empty-card">
                  <p>No liked songs loaded yet.</p>
                  <span>Run your first sync to populate this library.</span>
                </div>
              ) : (
                <div className="track-stack">
                  {filteredLikedTracks.map((track) => {
                    const isSelected = featuredTrackIds.includes(track.spotify_track_id)
                    return (
                      <TrackCard
                        key={track.spotify_track_id}
                        track={track}
                        selected={isSelected}
                        actionLabel={isSelected ? 'Remove' : 'Add'}
                        onAction={() => handleToggleFeaturedTrack(track.spotify_track_id)}
                      />
                    )
                  })}
                </div>
              )}
            </div>
          </div>
        </section>
      </div>
    )
  }

  const renderSearch = () => (
    <div className="page-grid">
      <section className="panel hero-panel hero-panel-wide">
        <p className="eyebrow">Explore Profiles</p>
        <h1>Search by public username and jump straight into someone’s featured ten.</h1>
        <p className="support-copy">
          Search uses app usernames, not Spotify’s global user directory. Profiles are public in this first version.
        </p>
        <form className="search-form" onSubmit={handleSearchSubmit}>
          <input
            className="text-input search-input"
            value={searchInput}
            onChange={(event) => setSearchInput(event.target.value)}
            placeholder="Search usernames like @maya-loops"
          />
          <button type="submit" className="primary-button" disabled={searchLoading}>
            {searchLoading ? 'Searching...' : 'Search'}
          </button>
        </form>
        <p className="inline-note">{searchMessage}</p>
      </section>

      <section className="panel panel-full">
        <div className="section-heading">
          <div>
            <p className="section-kicker">Results</p>
            <h2>Public listener pages</h2>
          </div>
        </div>

        {!searchResults.length ? (
          <div className="empty-card">
            <p>No profiles to show yet.</p>
            <span>Run a search to see matching usernames.</span>
          </div>
        ) : (
          <div className="search-grid">
            {searchResults.map((profile) => (
              <article key={profile.slug} className="search-card">
                <div className="search-card-top">
                  <Avatar profile={profile} />
                  <div>
                    <h3>{profile.display_name || profile.slug}</h3>
                    <p>@{profile.slug}</p>
                  </div>
                </div>
                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => navigate(buildPublicPath(profile.slug))}
                >
                  View profile
                </button>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  )

  const renderPublicProfile = () => (
    <div className="page-grid">
      <section className="panel hero-panel hero-panel-wide">
        {publicProfileLoading ? (
          <>
            <p className="eyebrow">Loading profile</p>
            <h1>Pulling up this listener page.</h1>
          </>
        ) : publicProfileError ? (
          <>
            <p className="eyebrow">Profile unavailable</p>
            <h1>We could not load that public page.</h1>
            <p className="support-copy">{publicProfileError}</p>
          </>
        ) : publicProfile ? (
          <>
            <div className="hero-topline">
              <div>
                <p className="eyebrow">Public Profile</p>
                <h1>{publicProfile.display_name || publicProfile.slug}</h1>
                <p className="support-copy">@{publicProfile.slug}</p>
              </div>
              <Avatar profile={publicProfile} size="large" />
            </div>
            <div className="hero-actions">
              <button type="button" className="secondary-button" onClick={() => navigate('/discover')}>
                Back to search
              </button>
              {publicProfile.spotify_url ? (
                <a className="primary-link" href={publicProfile.spotify_url} target="_blank" rel="noreferrer">
                  Open Spotify profile
                </a>
              ) : null}
            </div>
          </>
        ) : null}
      </section>

      <section className="panel panel-full">
        <div className="section-heading">
          <div>
            <p className="section-kicker">Top Tracks</p>
            <h2>Featured songs on this page</h2>
          </div>
        </div>

        {publicProfile?.featured_tracks?.length ? (
          <div className="track-stack">
            {publicProfile.featured_tracks.map((track, index) => (
              <TrackCard key={track.spotify_track_id} track={track} position={index + 1} />
            ))}
          </div>
        ) : (
          <div className="empty-card">
            <p>This profile has no featured tracks yet.</p>
            <span>Try another public page or check back after they update their list.</span>
          </div>
        )}
      </section>
    </div>
  )

  return (
    <div className="app-shell">
      <div className="background-orb orb-one" />
      <div className="background-orb orb-two" />
      <div className="background-grid" />

      <header className="topbar">
        <button type="button" className="brandmark" onClick={() => navigate('/')}>
          <span className="brandmark-chip">TS</span>
          <span className="brandmark-copy">
            <strong>TrackShelf</strong>
            <small>Spotify profile pages</small>
          </span>
        </button>

        <nav className="topbar-actions">
          <button type="button" className="nav-button" onClick={() => navigate('/discover')}>
            Search users
          </button>
          {session.authenticated ? (
            <>
              <button type="button" className="nav-button" onClick={() => navigate('/')}>
                My page
              </button>
              <button type="button" className="nav-button nav-button-strong" onClick={handleLogout}>
                Log out
              </button>
            </>
          ) : (
            <button type="button" className="nav-button nav-button-strong" onClick={handleConnect}>
              Connect Spotify
            </button>
          )}
        </nav>
      </header>

      <main className="content-shell">
        {notice ? <div className="notice-banner">{notice}</div> : null}
        {appError ? <div className="error-banner">{appError}</div> : null}

        {route.name === 'public-profile'
          ? renderPublicProfile()
          : route.name === 'discover'
            ? renderSearch()
            : renderHome()}
      </main>
    </div>
  )
}

export default App
