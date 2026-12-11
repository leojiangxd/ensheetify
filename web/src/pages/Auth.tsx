import { useId, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { request } from '../api'
import { MIN_PASSWORD_LENGTH, validate, type FieldErrors, type Mode } from '../auth'
import { Header } from '../components/Header'
import { useSession, type User } from '../session'

const PAGE_TEXT = {
  login: { title: 'Welcome back', lede: 'Log in to pick up where you left off.', submit: 'Log in', busy: 'Logging in...' },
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
  const navigate = useNavigate()
  const { setUser } = useSession()

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const foundErrors = validate(mode, name, email, password)
    setValidation({ mode, errors: foundErrors })
    setServerError(null)
    const firstInvalid = (['name', 'email', 'password'] as const).find((field) => foundErrors[field])
    if (firstInvalid) return document.getElementById(`${idPrefix}-${firstInvalid}`)?.focus()
    setBusy(true)
    try {
      const body = mode === 'login' ? { email, password } : { name, email, password }
      setUser(await request<User>(`/auth/${mode}`, { json: body }))
      navigate('/songs')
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

  return (
    <>
      <title>{`${text.submit} - ensheetify`}</title>
      <Header />
      <main className="auth wrap">
        <div className="auth-copy">
          <h1>{text.title}</h1>
          <p className="lede">{text.lede}</p>
        </div>

        <form className="submit auth-form" onSubmit={submit} noValidate>
          <nav className="tabs" aria-label="Account">
            <Link to="/login" aria-current={mode === 'login' ? 'page' : undefined}>Log in</Link>
            <Link to="/register" aria-current={mode === 'register' ? 'page' : undefined}>Sign up</Link>
          </nav>

          {mode === 'register' && (
            <>
              <label className="field-label" htmlFor={`${idPrefix}-name`}>Name</label>
              <input {...fieldProps('name')} className="text-input" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
              {fieldError('name')}
            </>
          )}

          <label className="field-label" htmlFor={`${idPrefix}-email`}>Email</label>
          <input {...fieldProps('email')} className="text-input" type="email" autoComplete="email" inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          {fieldError('email')}

          <div className="label-row">
            <label className="field-label" htmlFor={`${idPrefix}-password`}>Password</label>
            {mode === 'login' && (
              <button
                type="button"
                className="link-button small"
                onClick={() => alert(`Coming soon: this will email ${email.trim() || 'you'} a link to reset your password.`)}
              >
                Forgot password?
              </button>
            )}
          </div>
          <div className="password-row">
            <input
              {...fieldProps('password')}
              className="text-input"
              type={showPassword ? 'text' : 'password'}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <button type="button" className="link-button small" aria-pressed={showPassword} onClick={() => setShowPassword((shown) => !shown)}>
              {showPassword ? 'Hide' : 'Show'}
            </button>
          </div>
          {fieldError('password') ||
            (mode === 'register' && <p className="hint" id={`${idPrefix}-password-hint`}>At least {MIN_PASSWORD_LENGTH} characters.</p>)}

          {serverError?.mode === mode && <p className="error" role="alert">{serverError.message}</p>}
          <button type="submit" className="primary" disabled={busy}>{busy ? text.busy : text.submit}</button>
        </form>
      </main>
    </>
  )
}
