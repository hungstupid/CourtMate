import { useEffect, useId, useRef, useState } from 'react'
import { Field, Modal } from './ui'

function MapPreview({ name, address }: { name: string; address: string }) {
  const [attempt, setAttempt] = useState(0)
  const [status, setStatus] = useState<'loading' | 'settled' | 'unavailable'>(
    'loading'
  )
  const helpId = useId()
  useEffect(() => {
    if (status !== 'loading') return
    const timer = setTimeout(() => setStatus('unavailable'), 10000)
    return () => clearTimeout(timer)
  }, [status, attempt])

  return (
    <>
      <iframe
        key={attempt}
        className="court-map"
        title={`Bản đồ ${name}`}
        aria-describedby={helpId}
        tabIndex={-1}
        src={`https://maps.google.com/maps?q=${encodeURIComponent(address)}&output=embed`}
        referrerPolicy="no-referrer"
        // Cross-origin load can also fire for a blocked/error document. Never
        // interpret it as verified map content; keep recovery controls visible.
        onLoad={() => setStatus('settled')}
        onError={() => setStatus('unavailable')}
      />
      <p role="status" className="muted">
        {status === 'loading'
          ? 'Đang tải bản đồ…'
          : status === 'unavailable'
            ? 'Bản đồ tải chậm hoặc không khả dụng. Bạn vẫn có thể xem địa chỉ và nhập điểm đi.'
            : 'Bản đồ do Google Maps cung cấp.'}
      </p>
      <p id={helpId} className="muted">
        Nếu bản đồ trống, hãy thử tải lại hoặc mở Google Maps ở tab mới.
      </p>
      <button
        className="ghost"
        onClick={() => {
          setStatus('loading')
          setAttempt((value) => value + 1)
        }}
      >
        Thử tải lại bản đồ
      </button>
    </>
  )
}

export function CourtMap({
  name,
  address,
  onClose,
}: {
  name: string
  address: string
  onClose: () => void
}) {
  const [origin, setOrigin] = useState('')
  const [locating, setLocating] = useState(false)
  const [locationError, setLocationError] = useState('')
  const locationAttempt = useRef(0)
  const search = new URLSearchParams({ api: '1', query: `${name}, ${address}` })
  const directions = new URLSearchParams({
    api: '1',
    origin: origin.trim(),
    destination: address,
  })
  const route = `https://www.google.com/maps/dir/?${directions}`
  const addressInvalid = route.length > 2048

  function useCurrentLocation() {
    if (!navigator.geolocation) {
      setLocationError('Thiết bị không hỗ trợ định vị. Bạn vẫn có thể nhập điểm đi.')
      return
    }
    const attempt = ++locationAttempt.current
    setLocationError('')
    setLocating(true)
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        if (locationAttempt.current !== attempt) return
        setOrigin(`${coords.latitude},${coords.longitude}`)
        setLocating(false)
      },
      ({ code }) => {
        if (locationAttempt.current !== attempt) return
        setLocating(false)
        setLocationError(
          code === 1
            ? 'Quyền vị trí bị từ chối. Hãy nhập điểm đi để xem chỉ đường.'
            : code === 3
              ? 'Không lấy được vị trí kịp thời. Hãy nhập điểm đi hoặc thử lại.'
              : 'Không xác định được vị trí. Hãy nhập điểm đi hoặc thử lại.'
        )
      },
      { timeout: 8000, maximumAge: 0 }
    )
  }

  return (
    <Modal title="Vị trí & chỉ đường" onClose={onClose}>
      <div className="map-details">
        <div>
          <strong>{name}</strong>
          <p className="muted">{address}</p>
        </div>
        <a
          className="button secondary"
          href={`https://www.google.com/maps/search/?${search}`}
          target="_blank"
          rel="noreferrer"
        >
          Xem vị trí trên Google Maps
        </a>
        <Field
          label="Điểm xuất phát"
          hint="Nhập địa chỉ hoặc dùng vị trí hiện tại để mở chỉ đường."
          error={addressInvalid ? 'Điểm xuất phát hoặc địa chỉ sân quá dài cho Google Maps.' : undefined}
        >
          <input
            value={origin}
            maxLength={300}
            onChange={(event) => {
              locationAttempt.current++
              setLocating(false)
              setLocationError('')
              setOrigin(event.target.value)
            }}
          />
        </Field>
        {locationError && <p className="muted" role="status">{locationError}</p>}
        <div className="actions">
          <button type="button" className="secondary" disabled={locating} onClick={useCurrentLocation}>
            {locating ? 'Đang lấy vị trí…' : 'Dùng vị trí hiện tại'}
          </button>
          {origin.trim() && !addressInvalid ? (
            <a className="button" href={route} target="_blank" rel="noreferrer">
              Mở chỉ đường
            </a>
          ) : (
            <button type="button" disabled>Mở chỉ đường</button>
          )}
        </div>
        <MapPreview name={name} address={address} />
      </div>
    </Modal>
  )
}
