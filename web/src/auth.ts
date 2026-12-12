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
