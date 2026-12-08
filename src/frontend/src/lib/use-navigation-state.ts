import { useState } from 'react'
import { useLocation } from 'react-router'

// Start a new draft on Router navigation, including same-route links and POP.
// Keeping the inputs mounted preserves focus on submit.
export function useNavigationState<T>(initial: T) {
  const { key } = useLocation()
  const [state, setState] = useState({ key, value: initial })
  if (state.key !== key) setState({ key, value: initial })
  return [
    state.key === key ? state.value : initial,
    (value: T) => setState({ key, value }),
  ] as const
}
