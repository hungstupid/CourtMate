import { useId, useState } from 'react'
import { Link } from 'react-router'
import { clearPendingBooking, pendingBooking } from '../lib/booking-confirmation'
import { useResource } from '../lib/use-resource'
import { useSession } from '../lib/session-context'
import type { Booking } from '../lib/types'
import { Badge } from './ui'

export function BookingReceiptNotice() {
  const { identity } = useSession()
  return identity?.role === 'player' ? (
    <PlayerReceipt key={identity.id} playerId={identity.id} />
  ) : null
}

function PlayerReceipt({ playerId }: { playerId: string }) {
  const headingId = useId()
  const [id, setId] = useState(() => pendingBooking(playerId))
  const receipt = useResource<Booking>(id ? `/api/bookings/${id}` : null)
  if (!id) return null
  return (
    <section className="notice info" aria-labelledby={headingId}>
      <h2 id={headingId}>Lượt xác nhận trước</h2>
      <div role="status">
        {receipt.loading ? (
          <p>Đang kiểm tra trạng thái lượt đặt…</p>
        ) : receipt.data ? (
          <p>{receipt.data.court_name} · <Badge status={receipt.data.status} /></p>
        ) : (
          <p>Chưa xác minh được trạng thái. Hãy kiểm tra lại trước khi đặt thêm.</p>
        )}
      </div>
      <div className="actions">
        {receipt.data ? (
          <Link
            className="button secondary"
            to={`/bookings/${receipt.data.id}`}
            onClick={() => clearPendingBooking(playerId, id)}
          >
            Xem lượt đặt
          </Link>
        ) : (
          <button className="secondary" disabled={receipt.loading} onClick={receipt.reload}>
            Kiểm tra lại
          </button>
        )}
        <button
          className="ghost"
          onClick={() => {
            clearPendingBooking(playerId, id)
            setId(null)
          }}
        >
          Bỏ thông báo
        </button>
      </div>
    </section>
  )
}
