import { expect, test } from 'vitest'
import { returnPath, validate } from './auth'

test('login needs email and password, not a name', () => {
  expect(validate('login', '', '', '')).toEqual({ email: 'Enter your email address.', password: 'Enter your password.' })
  expect(validate('login', '', 'a@b.co', 'x')).toEqual({})
})

test('register checks name, email format and password length', () => {
  expect(validate('register', ' ', 'not-an-email', 'short')).toEqual({
    name: 'Enter your name.',
    email: 'Enter an email address like name@example.com.',
    password: 'Use at least 8 characters.',
  })
  expect(validate('register', 'Ada', ' ada@example.com ', '12345678')).toEqual({})
})

test('after logging in, a guest goes back to the page they came from', () => {
  expect(returnPath({ returnTo: '/' })).toBe('/')
  expect(returnPath({ returnTo: '/songs/abc' })).toBe('/songs/abc')
})

test('without a return path of our own, logging in leads to My songs', () => {
  expect(returnPath(null)).toBe('/songs')
  expect(returnPath(undefined)).toBe('/songs')
  expect(returnPath({ returnTo: 42 })).toBe('/songs')
  expect(returnPath({ returnTo: 'https://example.com/' })).toBe('/songs')
  expect(returnPath({ returnTo: '//example.com/' })).toBe('/songs')
  expect(returnPath({ returnTo: '/\\example.com/' })).toBe('/songs')
})
