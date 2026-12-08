const key = (playerId: string) => `courtmate:pending-booking:${playerId}`

export function pendingBooking(playerId: string) {
  try {
    return sessionStorage.getItem(key(playerId))
  } catch {
    return null
  }
}

export function rememberBooking(playerId: string, bookingId: string) {
  // Retain only the reference needed for an authenticated readback after navigation.
  try {
    sessionStorage.setItem(key(playerId), bookingId)
  } catch {
    // The confirmation dialog can still check the receipt in this tab.
  }
}

export function clearPendingBooking(playerId: string, bookingId: string) {
  try {
    if (pendingBooking(playerId) === bookingId) sessionStorage.removeItem(key(playerId))
  } catch {
    // A blocked storage provider is optional for the booking workflow.
  }
}
