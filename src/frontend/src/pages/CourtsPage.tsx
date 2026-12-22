import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import {
  Badge,
  CourtImage,
  Empty,
  ErrorNotice,
  Field,
  Loading,
  Modal,
} from '../components/ui'
import type { FormSubmit } from '../components/ui'
import { SportSelect } from '../components/SportSelect'
import { useResource } from '../lib/use-resource'
import { useNavigationState } from '../lib/use-navigation-state'
import type { Court, Slot } from '../lib/types'
import {
  FIRST_PLAYING_DAY,
  SCHEDULE_DATETIME_ERROR,
  interval,
  isScheduleDateTime,
  localDay,
  money,
  toInstant,
} from '../lib/format'

function filtersFrom(params: URLSearchParams) {
  return {
    q: params.get('q') || '',
    sport: params.get('sport') || '',
    area: params.get('area') || '',
    start: params.get('start') || '',
    end: params.get('end') || '',
  }
}

type Filters = ReturnType<typeof filtersFrom>
type TimeErrors = Partial<Record<'start' | 'end', string>>

function timeErrors({ start, end }: Filters): TimeErrors {
  const errors: TimeErrors = {}
  if (start && !isScheduleDateTime(start)) errors.start = SCHEDULE_DATETIME_ERROR
  if (end && !isScheduleDateTime(end)) errors.end = SCHEDULE_DATETIME_ERROR
  if (start && end && !errors.start && !errors.end &&
      Date.parse(toInstant(end)) <= Date.parse(toInstant(start))) {
    errors.end = 'Thời điểm kết thúc phải sau bắt đầu.'
  }
  return errors
}

function filterParams(filters: Filters, api = false) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    const cleaned = value.trim()
    if (cleaned) params.set(key, api && (key === 'start' || key === 'end') ? toInstant(cleaned) : cleaned)
  }
  return params
}

function SlotPreview({
  court,
  bounds,
  onClose,
}: {
  court: Court
  bounds: URLSearchParams
  onClose: () => void
}) {
  const [pageCursors, setPageCursors] = useState<string[]>([])
  const after = pageCursors.at(-1)
  const query = new URLSearchParams()
  for (const key of ['start', 'end'])
    if (bounds.get(key)) query.set(key, toInstant(bounds.get(key)!))
  const filteredByTime = query.size > 0
  query.set('limit', '24')
  if (after) query.set('after', after)
  const resource = useResource<{ slots: Slot[]; next_after: string | null }>(
    `/api/courts/${court.id}/preview?${query}`,
    false
  )
  const nextAfter = resource.data?.next_after
  return (
    <Modal title={`Slot · ${court.name}`} onClose={onClose}>
      <p className="muted">
        {filteredByTime
          ? 'Các slot trống trong khoảng đã lọc.'
          : 'Các slot trống sắp tới, theo thứ tự thời gian.'}{' '}
        Chỉ giữ sân khi xác nhận thành công.
      </p>
      {resource.loading ? (
        <Loading />
      ) : resource.error ? (
        <ErrorNotice message={resource.error} retry={resource.reload} />
      ) : resource.data?.slots.length ? (
        <div className="slot-preview-list">
          {resource.data.slots.map((slot) => (
            <Link
              className="slot-preview-row"
              key={slot.id}
              to={`/courts/${court.id}/slots?date=${localDay(new Date(slot.start_at))}&slot=${slot.id}`}
            >
              <span>
                {interval(slot.start_at, slot.end_at)}
                <Badge status="AVAILABLE" />
              </span>
              <strong>{money(slot.price_vnd)} →</strong>
            </Link>
          ))}
        </div>
      ) : (
        <Empty title="Không có slot trống phù hợp">
          Thử một ngày khác hoặc mở toàn bộ lịch sân.
        </Empty>
      )}
      {(pageCursors.length > 0 || nextAfter) && (
        <div className="actions">
          <button
            className="secondary"
            disabled={pageCursors.length === 0 || resource.loading}
            onClick={() => setPageCursors((pages) => pages.slice(0, -1))}
          >
            Trang trước
          </button>
          <button
            className="secondary"
            disabled={!nextAfter}
            onClick={() => {
              if (nextAfter) setPageCursors((pages) => [...pages, nextAfter])
            }}
          >
            Trang sau
          </button>
        </div>
      )}
      <Link className="button secondary full" to={`/courts/${court.id}/slots`}>
        Xem lịch sân đầy đủ
      </Link>
    </Modal>
  )
}

export function CourtsPage() {
  const [params, setParams] = useSearchParams()
  const applied = filtersFrom(params)
  const appliedErrors = timeErrors(applied)
  const [{ filters, errors, preview }, setDraft] = useNavigationState({
    filters: applied,
    errors: appliedErrors,
    preview: null as Court | null,
  })
  const valid = !appliedErrors.start && !appliedErrors.end
  const apiParams = filterParams(applied, true)
  const filtered = apiParams.size > 0
  const resource = useResource<Court[]>(
    valid ? (filtered ? `/api/courts?${apiParams}` : '/api/courts') : null,
    false
  )
  const sports = useResource<string[]>(
    filtered ? '/api/courts/sports' : null,
    false
  )
  // The frontend can finish deploying before the dedicated API route does.
  const legacyCatalogue = useResource<Court[]>(
    sports.errorStatus === 404 || sports.errorStatus === 422 ? '/api/courts' : null,
    false
  )
  const courtsForSports = legacyCatalogue.data ?? resource.data
  const sportOptions = [
    ...new Set(sports.data ?? courtsForSports?.map((court) => court.sport)),
  ].sort()
  function apply(event: FormSubmit) {
    event.preventDefault()
    const invalid = timeErrors(filters)
    if (invalid.start || invalid.end) {
      setDraft({ filters, errors: invalid, preview })
      const field = event.currentTarget.elements.namedItem(invalid.start ? 'start' : 'end')
      if (field instanceof HTMLElement) field.focus()
      return
    }
    setParams(filterParams(filters))
  }
  function change(field: keyof Filters, value: string) {
    setDraft({
      filters: { ...filters, [field]: value },
      errors: field === 'start' || field === 'end' ? {} : errors,
      preview,
    })
  }
  function clear(all: boolean) {
    setParams(all ? {} : filterParams({ ...filters, start: '', end: '' }))
  }
  function setPreview(court: Court | null) {
    setDraft({ filters, errors, preview: court })
  }
  return (
    <>
      <section className="search-hero" data-figma-node="43:136">
        <div>
          <span className="hero-kicker">RA SÂN CÙNG NHAU</span>
          <h1>
            <span className="desktop-heading">
              Tìm sân.
              <br />
              Hẹn trận mới.
            </span>
            <span className="mobile-heading">Tìm sân cho trận mới</span>
          </h1>
          <p className="hero-copy-desktop">
            Từ một khung giờ trống đến một trận đấu đáng nhớ.
            <br />
            Chọn sân phù hợp, xem giờ rõ ràng, đặt lịch dễ dàng.
          </p>
          <p className="hero-copy-mobile">
            Kết hợp tên sân, môn, địa chỉ hoặc khu vực và thời gian.
          </p>
          <Link className="button secondary" to="/deals">
            Xem ưu đãi giờ gần
          </Link>
        </div>
        <img src="/images/hero-court.svg" width="376" height="236" alt="" />
      </section>
      <form className="panel search-form" onSubmit={apply}>
        <div className="form-grid">
          <Field label="Tên sân" hint="Nhập tên sân trực tiếp.">
            <input
              name="q"
              value={filters.q}
              onChange={(e) => change('q', e.target.value)}
              placeholder="Nhập tên sân"
              maxLength={150}
            />
          </Field>
          <SportSelect
            value={filters.sport}
            onChange={(value) => change('sport', value)}
            sports={sportOptions}
          />
          <Field
            label="Địa chỉ hoặc khu vực"
            hint="Nhập địa chỉ hoặc khu vực; không cần GPS."
          >
            <input
              value={filters.area}
              onChange={(e) => change('area', e.target.value)}
              placeholder="Nhập địa chỉ hoặc khu vực"
              maxLength={300}
            />
          </Field>
          <div className="form-grid time-fields">
            <Field label="Bắt đầu · tùy chọn" hint="Ngày và giờ · UTC+7" error={errors.start}>
              <input
                name="start"
                type="datetime-local"
                min={`${FIRST_PLAYING_DAY}T00:00`}
                max="2100-01-01T00:00"
                step="any"
                value={isScheduleDateTime(filters.start) ? filters.start : ''}
                onChange={(e) => change('start', e.target.value)}
              />
            </Field>
            <Field
              label="Kết thúc · tùy chọn"
              hint="Có thể bỏ trống một hoặc cả hai mốc."
              error={errors.end}
            >
              <input
                name="end"
                type="datetime-local"
                min={`${FIRST_PLAYING_DAY}T00:00`}
                max="2100-01-01T00:00"
                step="any"
                value={isScheduleDateTime(filters.end) ? filters.end : ''}
                onChange={(e) => change('end', e.target.value)}
              />
            </Field>
          </div>
        </div>
        <div className="actions">
          <button type="submit">Tìm sân</button>
          <button
            type="button"
            className="secondary"
            onClick={() => clear(true)}
          >
            Xóa tất cả
          </button>
        </div>
        <button type="button" className="ghost" onClick={() => clear(false)}>
          Chỉ xóa thời gian
        </button>
        {filterParams(filters).toString() !== filterParams(applied).toString() && (
          <p className="muted">Chọn Tìm sân để áp dụng bộ lọc đang chỉnh.</p>
        )}
      </form>
      <div className="section-heading">
        <h2>Khám phá sân chơi</h2>
        {resource.data && (
          <span className="muted">{resource.data.length} sân phù hợp</span>
        )}
      </div>
      {resource.data?.some((court) => court.name.endsWith(' · Demo')) && (
        <p className="muted">
          Sân gắn nhãn Demo dùng ảnh, giá và lịch mẫu. Đặt thử trên CourtMate
          không giữ chỗ tại địa điểm thật.
        </p>
      )}
      {!valid ? (
        <Empty title="Kiểm tra khoảng thời gian">
          Chỉnh ngày giờ hoặc xóa thời gian để tìm sân.
        </Empty>
      ) : resource.loading ? (
        <>
          <Loading>Đang tải sân…</Loading>
          <p className="muted">Lần kết nối đầu tiên có thể mất khoảng một phút.</p>
        </>
      ) : resource.error ? (
        <ErrorNotice message={resource.error} retry={resource.reload} />
      ) : !resource.data?.length ? (
        <Empty title="Không có sân phù hợp">
          <p>Đổi hoặc xóa bộ lọc để tìm sân khác.</p>
          <button className="secondary" onClick={() => clear(true)}>
            Xóa tất cả
          </button>
        </Empty>
      ) : (
        <div className="court-grid">
          {resource.data.map((court) => (
            <article className="court-card" key={court.id}>
              <CourtImage
                urls={court.photo_urls}
                name={court.name}
                sport={court.sport}
              />
              <div className="court-card-content">
                <Badge status={court.sport} />
                <h3>{court.name}</h3>
                <p className="muted">
                  {court.area} · {court.address}
                </p>
                <strong className="price">
                  {money(court.base_price_vnd)} <small>/ giờ cơ bản</small>
                </strong>
                <Link
                  className="button ghost full"
                  to={`/courts/${court.id}`}
                  state={{ search: `/?${params}` }}
                >
                  Xem sân →
                </Link>
                <button
                  className="secondary full"
                  onClick={() => setPreview(court)}
                >
                  Xem slot ↗
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
      {preview && (
        <SlotPreview
          key={`${preview.id}:${params}`}
          court={preview}
          bounds={params}
          onClose={() => setPreview(null)}
        />
      )}
    </>
  )
}
