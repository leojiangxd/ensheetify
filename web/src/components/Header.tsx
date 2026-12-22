import { useState } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router'
import { useSession } from '../session'
import './Header.css'

const SECTION_LINKS = [
  { href: '#levels', label: 'Levels' },
  { href: '#how', label: 'How it works' },
  { href: '#outputs', label: 'What you get' },
]

export function Header() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const { user, logout } = useSession()
  const [error, setError] = useState('')
  const onAuthPage = pathname === '/login' || pathname === '/register'

  async function handleLogOut() {
    setError('')
    try {
      await logout()
      navigate('/')
    } catch (failure) {
      setError((failure as Error).message)
    }
  }

  return (
    <header className="site-header wrap">
      <Link to="/" className="wordmark">Ensheetify</Link>
      {pathname === '/' && (
        <nav className="section-links" aria-label="Sections">
          {SECTION_LINKS.map((link) => <a key={link.href} href={link.href}>{link.label}</a>)}
        </nav>
      )}
      <div className="header-end">
        {user && (
          <>
            {/* a song's own page sits inside My songs: the link is current there too, as the section rather than the page */}
            <NavLink to="/songs" className="header-link" aria-current={pathname === '/songs' ? 'page' : 'true'}>
              My songs
            </NavLink>
            <button type="button" className="quiet compact" onClick={handleLogOut}>Log out</button>
          </>
        )}
        {user === null && !onAuthPage && <Link to="/login" className="secondary compact">Log in</Link>}
      </div>
      {error && <p className="error header-error" role="alert">{error}</p>}
    </header>
  )
}
