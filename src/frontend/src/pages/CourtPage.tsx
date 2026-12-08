import { useEffect, useRef, useState } from 'react'
import {
  Link,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from 'react-router'
import {
  BackLink,
  Badge,
  Empty,
  ErrorNotice,
  Field,
  Loading,
  Modal,
  PageHeading,
  CourtImage,
} from '../components/ui'
import { ApiError, apiRequest } from '../lib/api'
import { BookingReceiptNotice } from '../components/BookingReceiptNotice'
import { CourtMap } from '../components/CourtMap'
import { clearPendingBooking, rememberBooking } from '../lib/booking-confirmation'
import { useResource } from '../lib/use-resource'
import { slotBlockedMessage } from '../lib/messages'
import { useSession } from '../lib/session-context'
import {
  FIRST_PLAYING_DAY,
  LAST_PLAYING_DAY,
  PLAYING_DAY_ERROR,
  interval,
  isPlayingDate,
  localDay,
  money,
  timeRange,
} from '../lib/format'
import type { Availability, Booking, Court, Review, Slot } from '../lib/types'

export function CourtPage() {
  const { courtId } = useParams()
  const location = useLocation()
  const court = useResource<Court>(`/api/courts/${courtId}`, false)
  const [mapOpen, setMapOpen] = useState(false)
  if (court.loading) return <Loading />
  if (court.error)
    return <ErrorNotice message={court.error} retry={court.reload} />
  if (!court.data) return null
  const c = court.data
  const search = (location.state as { search?: string } | null)?.search
  return (
    <>
      <BackLink to={search || '/'}>Danh sách sân</BackLink>
      <div className="court-detail">
        <section className="court-overview">
          <div className="detail-image">
            <CourtImage
              urls={c.photo_urls}
              name={c.name}
              sport={c.sport}
              detail
            />
          </div>
          <Badge status={c.sport} />
          <h1>{c.name}</h1>
          <p className="muted">
            {c.address} · {c.area}
          </p>
        </section>
        <aside className="panel booking-sidebar">
          <strong className="large-price">{money(c.base_price_vnd)}</strong>
          <p className="muted">Giá cơ bản / giờ</p>
          <Link className="button full" to={`/courts/${c.id}/slots`}>
            Xem giờ trống
          </Link>
          <button className="secondary full court-map-action" onClick={() => setMapOpen(true)}>
            Vị trí &amp; chỉ đường
          </button>
          <div className="notice info">
            <strong>Lịch cập nhật theo sân</strong>
            <p>
              Chọn giờ chỉ để xem trước. Sân được giữ khi xác nhận thành công.
            </p>
          </div>
        </aside>
        <section className="court-description">
          <p>{c.description}</p>
          <dl className="detail-list">
            <div>
              <dt>Liên hệ sân</dt>
              <dd>{c.contact || 'Chưa cung cấp'}</dd>
            </div>
            <div>
              <dt>Người chơi đồng thời</dt>
              <dd>{c.max_players} người</dd>
            </div>
          </dl>
          {c.photo_urls.length > 1 && (
            <div className="photo-gallery">
              {c.photo_urls.slice(1).map((url, index) => (
                <CourtImage
                  key={`${index}-${url}`}
                  urls={[url]}
                  name={`Ảnh ${c.name}`}
                  sport={c.sport}
                />
              ))}
            </div>
          )}
        </section>
      </div>
      {mapOpen && <CourtMap name={c.name} address={c.address} onClose={() => setMapOpen(false)} />}
    </>
  )
}

export function SlotsPage() {
  const { courtId = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const day = params.get('date') || localDay()
  const validDay = isPlayingDate(day)
  const court = useResource<Court>(`/api/courts/${courtId}`, false)
  return (
    <>
      <BackLink to={`/courts/${courtId}`}>Thông tin sân</BackLink>
      <PageHeading title={`Chọn slot${court.data ? ` · ${court.data.name}` : ''}`}>
        Các slot được Chủ sân công bố. Giờ Việt Nam · UTC+7.
      </PageHeading>
      <div className="form-grid">
        <Field label="Sân đang xem">
          <input readOnly value={court.data?.name || (court.loading ? 'Đang tải…' : '')} />
        </Field>
        <Field label="Ngày xem lịch" error={validDay ? undefined : PLAYING_DAY_ERROR}>
          <input
            type="date"
            required
            min={FIRST_PLAYING_DAY}
            max={LAST_PLAYING_DAY}
            value={validDay ? day : ''}
            onChange={(e) => {
              if (e.target.value) setParams({ date: e.target.value })
            }}
          />
        </Field>
      </div>
      {court.error && <ErrorNotice message={court.error} retry={court.reload} />}
      {validDay && !court.error && (
        <SlotSelection
          key={`${courtId}:${day}:${params}`}
          courtId={courtId}
          courtName={court.data?.name}
          day={day}
          params={params}
        />
      )}
    </>
  )
}

function SlotSelection({ courtId, courtName, day, params }: {
  courtId: string
  courtName?: string
  day: string
  params: URLSearchParams
}) {
  const reviewButton = useRef<HTMLButtonElement>(null)
  const activeRequest = useRef<AbortController | null>(null)
  useEffect(() => () => activeRequest.current?.abort(), [])
  const availability = useResource<Availability>(
    `/api/courts/${courtId}/availability?date=${day}`,
    false
  )
  const [selected, setSelected] = useState<string[]>(
    params.get('slot') ? [params.get('slot')!] : []
  )
  const [error, setError] = useState('')
  const [review, setReview] = useState<Review | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirmationUncertain, setConfirmationUncertain] = useState(false)
  const [quoteChange, setQuoteChange] = useState<'price' | 'review' | null>(null)
  const session = useSession()
  const navigate = useNavigate()
  const chosen = (availability.data?.slots || [])
    .filter((slot) => slot.status === 'AVAILABLE' && selected.includes(slot.id))
    .sort((a, b) => a.start_at.localeCompare(b.start_at))
  function toggle(slot: Slot) {
    setError('')
    const next = selected.includes(slot.id)
      ? selected.filter((id) => id !== slot.id)
      : [...selected, slot.id]
    const rows = (availability.data?.slots || [])
      .filter((row) => next.includes(row.id))
      .sort((a, b) => a.start_at.localeCompare(b.start_at))
    if (
      rows.length &&
      (rows.some(
        (row, index) =>
          index > 0 &&
          new Date(rows[index - 1].end_at).getTime() !==
            new Date(row.start_at).getTime()
      ) ||
        new Date(rows.at(-1)!.end_at).getTime() -
          new Date(rows[0].start_at).getTime() >
          240 * 60000)
    ) {
      setError(
        'Chọn các slot liền nhau trong cùng ngày, tổng từ 60 đến 240 phút. Xóa lựa chọn để bắt đầu lại.'
      )
      return
    }
    setSelected(next)
  }
  async function refreshSelection(signal: AbortSignal) {
    try {
      const fresh = await apiRequest<Availability>(
        `/api/courts/${courtId}/availability?date=${day}`,
        { authenticated: false, signal }
      )
      setSelected((ids) =>
        ids.filter((id) =>
          fresh.slots.some(
            (slot) => slot.id === id && slot.status === 'AVAILABLE'
          )
        )
      )
    } catch {
      /* Keep the user's choice if current availability cannot be verified. */
    }
    availability.reload()
  }
  async function getReview() {
    if (busy) return
    const controller = new AbortController()
    activeRequest.current = controller
    setBusy(true)
    setError('')
    setQuoteChange(null)
    setConfirmationUncertain(false)
    try {
      setReview(
        await apiRequest<Review>('/api/bookings/review', {
          method: 'POST',
          signal: controller.signal,
          body: { slot_ids: chosen.map((slot) => slot.id) },
        })
      )
    } catch (e) {
      if (controller.signal.aborted) return
      setError(e instanceof Error ? e.message : 'Không thể xem lại booking.')
      if (
        e instanceof ApiError &&
        ['SLOT_UNAVAILABLE', 'BOOKING_CONFLICT'].includes(e.code || '')
      )
        await refreshSelection(controller.signal)
    } finally {
      setBusy(false)
    }
  }
  async function confirm() {
    if (!review || busy) return
    const playerId = session.identity?.id
    const receiptId = review.confirmation_id
    if (playerId && receiptId) rememberBooking(playerId, receiptId)
    const controller = new AbortController()
    activeRequest.current = controller
    setBusy(true)
    setError('')
    function openReceipt(booking: Booking) {
      if (controller.signal.aborted) return
      if (playerId && receiptId) clearPendingBooking(playerId, receiptId)
      navigate(`/bookings/${booking.id}`, {
        state: { created: booking.status === 'CONFIRMED' },
        replace: true,
      })
    }
    try {
      const booking = await apiRequest<Booking>('/api/bookings', {
        method: 'POST',
        signal: controller.signal,
        body: { slot_ids: review.slot_ids, quote: review.quote },
      })
      openReceipt(booking)
    } catch (e) {
      if (controller.signal.aborted) return
      setError(e instanceof Error ? e.message : 'Không thể xác nhận booking.')
      if (!(e instanceof ApiError) || e.kind !== 'http' || e.status >= 500) {
        setConfirmationUncertain(true)
        if (receiptId) {
          try {
            const booking = await apiRequest<Booking>(`/api/bookings/${receiptId}`, {
              signal: controller.signal,
              timeoutMs: 5000,
            })
            openReceipt(booking)
          } catch {
            // An unavailable receipt can still be checked from the booking list.
          }
        }
        return
      }
      if (playerId && receiptId) clearPendingBooking(playerId, receiptId)
      setConfirmationUncertain(false)
      if (e instanceof ApiError && e.code === 'QUOTE_CHANGED' && e.review) {
        const refreshed = e.review
        const priceChanged = refreshed.slots.some(
          (slot, index) => slot.price_vnd !== review.slots[index]?.price_vnd
        )
        setError('')
        setReview(refreshed)
        setSelected(refreshed.slot_ids)
        setQuoteChange(priceChanged ? 'price' : 'review')
        availability.reload()
      } else if (
        e instanceof ApiError &&
        ['SLOT_UNAVAILABLE', 'BOOKING_CONFLICT'].includes(e.code || '')
      ) {
        setReview(null)
        await refreshSelection(controller.signal)
      }
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      {!review && <BookingReceiptNotice />}
      <div className="notice success">
        <h2>Chọn một hoặc nhiều slot liên tiếp</h2>
        <p>
          Chọn tối đa 240 phút trong cùng ngày. Slot đã đặt hoặc bảo trì không
          thể chọn.
        </p>
      </div>
      {error && !review && <ErrorNotice message={error} />}
      {availability.loading ? (
        <Loading />
      ) : availability.error ? (
        <ErrorNotice message={availability.error} retry={availability.reload} />
      ) : !availability.data?.slots.length ? (
        <Empty title="Chưa có slot được công bố">
          Chọn ngày khác để xem lịch sân.
        </Empty>
      ) : (
        <div className="slot-list">
          {availability.data.slots.map((slot) => (
            <button
              key={slot.id}
              className={`slot-row ${chosen.includes(slot) ? 'selected' : ''}`}
              aria-pressed={chosen.includes(slot)}
              disabled={slot.status !== 'AVAILABLE' || busy}
              onClick={() => toggle(slot)}
            >
              <span>
                <strong>
                  {timeRange(slot.start_at, slot.end_at)}
                </strong>
                <Badge status={slot.status} />
                {slot.status === 'BLOCKED' && (
                  <small>{slotBlockedMessage(slot)}</small>
                )}
              </span>
              <span>
                {slot.regular_price_vnd &&
                  slot.regular_price_vnd !== slot.price_vnd && (
                    <del>{money(slot.regular_price_vnd)}</del>
                  )}
                <strong>{money(slot.price_vnd)}</strong>
                {chosen.includes(slot) && <span>✓ Đã chọn</span>}
              </span>
            </button>
          ))}
        </div>
      )}
      {!!availability.data?.maintenance.length && (
        <section className="notice warning">
          <h2>Bảo trì</h2>
          {availability.data.maintenance.map((block) => (
            <p key={block.id}>
              {interval(block.start_at, block.end_at)} · Không thể đặt
            </p>
          ))}
        </section>
      )}
      <div className="selection-summary panel">
        <div>
          <h2>
            {chosen.length ? `${chosen.length} slot đã chọn` : 'Chưa chọn slot'}
          </h2>
          <p className="muted">
            {chosen.length
              ? `${interval(chosen[0].start_at, chosen.at(-1)!.end_at)} · ${money(chosen.reduce((sum, row) => sum + row.price_vnd, 0))}`
              : 'Chọn slot trống để xem giá và đặt sân.'}
          </p>
        </div>
        <div className="actions">
          <button
            className="ghost"
            disabled={!chosen.length || busy}
            onClick={() => {
              setSelected([])
              setError('')
            }}
          >
            Xóa lựa chọn
          </button>
          {session.status !== 'ready' ? (
            <Link
              className="button"
              to="/login"
              state={{ from: `/courts/${courtId}/slots?${params}` }}
            >
              Đăng nhập để đặt sân
            </Link>
          ) : session.identity?.role === 'owner' ? (
            <p className="muted">Đặt sân dành cho tài khoản Người chơi.</p>
          ) : (
            <button
              ref={reviewButton}
              disabled={!chosen.length || busy}
              onClick={() => void getReview()}
            >
              {busy ? 'Đang kiểm tra…' : 'Xem lại đặt sân'}
            </button>
          )}
        </div>
      </div>
      {review && (
        <Modal
          title="Xem lại các slot đã chọn"
          returnFocusTo={reviewButton}
          onClose={() => {
            if (!busy) setReview(null)
          }}
        >
          {quoteChange && (
            <div className="notice warning" role="status">
              <h3>
                {quoteChange === 'price'
                  ? 'Giá đã thay đổi · Chưa có booking được tạo'
                  : 'Cần xác nhận lại · Chưa có booking được tạo'}
              </h3>
              <p>
                Xem lại từng slot và tổng tiền. Chỉ đặt khi bạn xác nhận lại.
              </p>
            </div>
          )}
          {error && (
            <>
              <ErrorNotice message={error} />
              <Link className="text-link" to="/bookings">
                Kiểm tra lịch đặt của tôi
              </Link>
            </>
          )}
          <p>{courtName}</p>
          <strong>
            {interval(review.start_at, review.end_at)} ·{' '}
            {review.duration_minutes} phút
          </strong>
          <div className="review-slots">
            {review.slots.map((slot) => (
              <div key={slot.id}>
                <span>
                  {timeRange(slot.start_at, slot.end_at)}
                </span>
                <strong>{money(slot.price_vnd)}</strong>
              </div>
            ))}
          </div>
          <div className="total">
            <span>Tổng một booking</span>
            <strong>{money(review.total_price_vnd)}</strong>
          </div>
          {confirmationUncertain ? (
            <p className="muted" role="status">
              Chưa xác minh được lượt đặt.
            </p>
          ) : (
            <p className="muted">
              Chưa giữ sân. Giá và toàn bộ slot được kiểm tra lại khi xác nhận.
            </p>
          )}
          <div className="actions">
            <button
              className="ghost"
              disabled={busy}
              onClick={() => setReview(null)}
            >
              Đổi lựa chọn
            </button>
            <button disabled={busy} onClick={() => void confirm()}>
              {busy
                ? 'Đang xác nhận…'
                : confirmationUncertain
                  ? 'Thử xác nhận lại'
                  : quoteChange === 'price'
                    ? 'Xác nhận lại giá mới'
                    : 'Xác nhận đặt sân'}
            </button>
          </div>
        </Modal>
      )}
    </>
  )
}
