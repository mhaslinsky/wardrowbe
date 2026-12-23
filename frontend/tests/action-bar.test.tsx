import { createEvent, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { ActionBar } from '@/components/look/action-bar'

// The buttons stay enabled, so only the bar's own rules can hold a tap back.
function bar() {
  const first = vi.fn()
  const second = vi.fn()
  render(<ActionBar flicked first={{ label: 'first', onClick: first }} second={{ label: 'second', onClick: second }} />)
  return { first, second, one: screen.getByRole('button', { name: 'first' }), two: screen.getByRole('button', { name: 'second' }) }
}
const finger = { pointerType: 'touch', pointerId: 1, isPrimary: true, button: 0, clientX: 0, clientY: 0 }
const tap = (button: HTMLElement, pointer = finger) => {
  fireEvent.pointerDown(button, pointer)
  fireEvent.pointerUp(button, pointer)
}

describe('a bar under a flicked picture', () => {
  it.each([['touch'], ['pen']])('acts once when a %s lifts', (pointerType) => {
    const { first, one } = bar()
    tap(one, { ...finger, pointerType })
    fireEvent.click(one, { detail: 1 })
    expect(first).toHaveBeenCalledTimes(1)
  })
  it('keeps the click that follows off the neighbor', () => {
    const { second, one, two } = bar()
    tap(one)
    fireEvent.click(two, { detail: 1 })
    expect(second).not.toHaveBeenCalled()
  })
  it('lets a later click through', () => {
    const { second, one, two } = bar()
    tap(one)
    const click = createEvent.click(two, { detail: 1 })
    Object.defineProperty(click, 'timeStamp', { value: Date.now() + 10_000 })
    fireEvent(two, click)
    expect(second).toHaveBeenCalledTimes(1)
  })
  it('always acts on a keyboard or screen reader click', () => {
    const { second, one, two } = bar()
    tap(one)
    fireEvent.click(two, { detail: 0 })
    expect(second).toHaveBeenCalledTimes(1)
  })
  it.each([['another button', { ...finger, button: 2 }], ['a mouse', { ...finger, pointerType: 'mouse' }]])('does not act on lift for %s', (_name, pointer) => {
    const { first, one } = bar()
    tap(one, pointer)
    expect(first).not.toHaveBeenCalled()
  })
  it('does not act on a lift that was pressed elsewhere', () => {
    const { second, one, two } = bar()
    fireEvent.pointerDown(one, finger)
    fireEvent.pointerUp(two, finger)
    expect(second).not.toHaveBeenCalled()
  })
})
