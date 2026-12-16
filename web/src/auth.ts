export type Mode = 'login' | 'register'
export type FieldErrors = Partial<Record<'name' | 'email' | 'password', string>>

// Same rules as api/auth.py, so most mistakes are caught before a round trip.
export const MIN_PASSWORD_LENGTH = 8
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function validate(mode: Mode, name: string, email: string, password: string): FieldErrors {
  const errors: FieldErrors = {}
  if (mode === 'register' && !name.trim()) errors.name = 'Enter your name.'
  if (!email.trim()) errors.email = 'Enter your email address.'
  else if (!EMAIL_PATTERN.test(email.trim())) errors.email = 'Enter an email address like name@example.com.'
  if (!password) errors.password = mode === 'login' ? 'Enter your password.' : 'Choose a password.'
  else if (mode === 'register' && password.length < MIN_PASSWORD_LENGTH) errors.password = `Use at least ${MIN_PASSWORD_LENGTH} characters.`
  return errors
}

/** Router state the log in and sign up pages read to send the player back to where they started. */
export type AuthState = { returnTo: string }

/** Where to go after logging in: the page that sent the player here, when it is one of ours, else My songs. */
export function returnPath(state: unknown) {
  const returnTo = (state as Partial<AuthState> | null)?.returnTo
  // "//host" and "/\host" are protocol-relative to a browser and would leave the site
  return typeof returnTo === 'string' && /^\/(?![/\\])/.test(returnTo) ? returnTo : '/songs'
}
