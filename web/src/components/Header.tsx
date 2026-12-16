import { useState } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router'
import { useSession } from '../session'
import './Header.css'

const SECTION_LINKS = [
  { href: '#levels', label: 'Levels' },
  { href: '#how', label: 'How it works' },
  { href: '#outputs', label: 'What you get' },
]

/** The landing page's sections, linked from its header and footer; each place gives its landmark its own label. */
export function SectionLinks({ label }: { label: string }) {
  return (
    <nav className="section-links" aria-label={label}>
      {SECTION_LINKS.map((link) => <a key={link.href} href={link.href}>{link.label}</a>)}
    </nav>
  )
}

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
      <Link to="/" className="wordmark">ensheetify</Link>
      {pathname === '/' && <SectionLinks label="Sections" />}
      <div className="header-end">
        {user && (
          <>
            <NavLink to="/songs" end className="header-link">My songs</NavLink>
            <button type="button" className="quiet compact" onClick={handleLogOut}>Log out</button>
          </>
        )}
        {user === null && !onAuthPage && <Link to="/login" className="secondary compact">Log in</Link>}
      </div>
      {error && <p className="error header-error" role="alert">{error}</p>}
    </header>
  )
}
