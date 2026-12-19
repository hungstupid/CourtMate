import { Link } from 'react-router'
import { Badge, Empty, ErrorNotice, Loading, PageHeading } from '../components/ui'
import { interval, localDay, money } from '../lib/format'
import { useResource } from '../lib/use-resource'
import type { Court, Slot } from '../lib/types'

export function DealsPage() {
  const resource = useResource<{ court: Court; slot: Slot }[]>(
    '/api/deals',
    false
  )
  return (
    <>
      <PageHeading
        title="Ưu đãi giờ gần"
        action={
          <button className="ghost" onClick={resource.reload}>
            Làm mới
          </button>
        }
      >
        Giá ưu đãi hiện có cho từng slot. Xem lại giá trước khi xác nhận
        booking.
      </PageHeading>
      {resource.loading ? (
        <Loading />
      ) : resource.error ? (
        <ErrorNotice message={resource.error} retry={resource.reload} />
      ) : !resource.data?.length ? (
        <Empty title="Chưa có ưu đãi khả dụng">
          <Link className="button secondary" to="/">
            Tìm tất cả sân
          </Link>
        </Empty>
      ) : (
        <div className="record-list">
          {resource.data.map(({ court, slot }) => (
            <article className="panel" key={slot.id}>
              <Badge status="ACTIVE" />
              <h2>{court.name}</h2>
              <p className="muted">
                {court.address} · {court.area}
              </p>
              <p>{interval(slot.start_at, slot.end_at)}</p>
              <p>
                <del>{money(slot.regular_price_vnd ?? slot.price_vnd)}</del>{' '}
                <strong className="price">{money(slot.price_vnd)}</strong>
              </p>
              <Link
                className="button"
                to={`/courts/${court.id}/slots?date=${localDay(new Date(slot.start_at))}&slot=${slot.id}`}
              >
                Xem slot ưu đãi
              </Link>
            </article>
          ))}
        </div>
      )}
    </>
  )
}
