import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import App from './App'

describe('Forge workspace', () => {
  it('shows the real sign-in entry point when no session exists', () => {
    localStorage.clear()
    render(<App />)
    expect(screen.getByRole('heading', { name: /engineering workspace/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /sign in/i })).toBeInTheDocument()
  })
})
