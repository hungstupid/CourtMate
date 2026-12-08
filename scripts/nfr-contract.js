export function isExpectedConflict(operation, status, payload) {
  if (status !== 409 || (operation !== 'review' && operation !== 'confirm'))
    return false
  const detail = payload?.detail
  return detail?.code === 'BOOKING_CONFLICT' ||
    (detail?.code === 'SLOT_UNAVAILABLE' && detail.reason === 'BOOKED')
}
