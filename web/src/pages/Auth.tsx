import { useId, useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation } from 'react-router'
import { request } from '../api'
import { MIN_PASSWORD_LENGTH, returnPath, validate, type FieldErrors, type Mode } from '../auth'
import { ComingSoon } from '../components/ComingSoon'
import { ExampleStaff } from '../components/ExampleStaff'
import { Header } from '../components/Header'
import { exampleNotes } from '../example'
import { useSession, type User } from '../session'
import './Auth.css'

const EXAMPLE_NOTES = exampleNotes(2)

const PAGE_TEXT = {
  login: { title: 'Welcome back', lede: 'Your sheet music is where you left it.', submit: 'Log in', busy: 'Logging in...' },
  register: { title: 'Create your account', lede: 'Sign up to keep your arrangements in one place.', submit: 'Create account', busy: 'Creating account...' },
}

export function Auth({ mode }: { mode: Mode }) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  // Errors belong to the mode they were found in, so switching tabs clears them but keeps what was typed.
  const [validation, setValidation] = useState<{ mode: Mode; errors: FieldErrors }>({ mode, errors: {} })
  const errors = validation.mode === mode ? validation.errors : {}
  const [serverError, setServerError] = useState<{ mode: Mode; message: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const idPrefix = useId()
  const text = PAGE_TEXT[mode]
  // carries where a guest started, so switching between log in and sign up keeps it
  const { state: returnState } = useLocation()
  const { user, setUser } = useSession()

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const foundErrors = validate(mode, name, email, password)
    setValidation({ mode, errors: foundErrors })
    setServerError(null)
    const firstInvalid = (['name', 'email', 'password'] as const).find((field) => foundErrors[field])
    if (firstInvalid) return document.getElementById(`${idPrefix}-${firstInvalid}`)?.focus()
    setBusy(true)
    try {
      const body = mode === 'login' ? { email, password } : { name, email, password }
      setUser(await request<User>(`/auth/${mode}`, { json: body }))
    } catch (error) {
      setServerError({ mode, message: (error as Error).message })
    } finally {
      setBusy(false)
    }
  }

  function fieldProps(key: keyof FieldErrors) {
    return {
      id: `${idPrefix}-${key}`,
      'aria-invalid': !!errors[key],
      'aria-describedby': errors[key] ? `${idPrefix}-${key}-error` : key === 'password' && mode === 'register' ? `${idPrefix}-password-hint` : undefined,
    }
  }

  function fieldError(key: keyof FieldErrors) {
    return errors[key] && <p className="error" id={`${idPrefix}-${key}-error`}>{errors[key]}</p>
  }

  if (user) return <Navigate to={returnPath(returnState)} replace />
  // not known yet: the form would flash by for someone already logged in
  if (user === undefined) return <Header />

  return (
    <>
      <title>{`${text.submit} - Ensheetify`}</title>
      <Header />
      <main className="auth wrap">
        <div className="auth-copy">
          <h1>{text.title}</h1>
          <p className="lede">{text.lede}</p>
          <div className="auth-staff">
            <ExampleStaff notes={EXAMPLE_NOTES} startBar={0} endBar={1} width={440} />
          </div>
        </div>

        <form className="auth-form sheet" onSubmit={submit} noValidate>
          <nav className="auth-tabs" aria-label="Account">
            <Link to="/login" state={returnState} aria-current={mode === 'login' ? 'page' : undefined}>Log in</Link>
            <Link to="/register" state={returnState} aria-current={mode === 'register' ? 'page' : undefined}>Sign up</Link>
          </nav>

          {mode === 'register' && (
            <div className="field">
              <label className="field-label" htmlFor={`${idPrefix}-name`}>Name</label>
              <input {...fieldProps('name')} className="text-input" autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} />
              {fieldError('name')}
            </div>
          )}

          <div className="field">
            <label className="field-label" htmlFor={`${idPrefix}-email`}>Email</label>
            <input {...fieldProps('email')} className="text-input" type="email" autoComplete="email" inputMode="email" value={email} onChange={(event) => setEmail(event.target.value)} />
            {fieldError('email')}
          </div>

          <div className="field">
            <label className="field-label" htmlFor={`${idPrefix}-password`}>Password</label>
            <div className="password-row">
              <input
                {...fieldProps('password')}
                className="text-input"
                type={showPassword ? 'text' : 'password'}
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
              <button type="button" className="password-toggle" aria-pressed={showPassword} onClick={() => setShowPassword((shown) => !shown)}>
                {showPassword ? 'Hide' : 'Show'}
              </button>
            </div>
            {fieldError('password') ||
              (mode === 'register' && <p className="hint" id={`${idPrefix}-password-hint`}>At least {MIN_PASSWORD_LENGTH} characters.</p>)}
            {mode === 'login' && (
              <div className="forgot">
                <ComingSoon
                  label="Forgot password?"
                  className="link-button"
                  message={`Coming soon: this will email ${email.trim() || 'you'} a link to reset your password.`}
                />
              </div>
            )}
          </div>

          {serverError?.mode === mode && <p className="error" role="alert">{serverError.message}</p>}
          <button type="submit" className="primary" disabled={busy}>{busy ? text.busy : text.submit}</button>
        </form>
      </main>
    </>
  )
}
