export const TIME_ZONE = 'Asia/Ho_Chi_Minh'
export const FIRST_PLAYING_DAY = '2000-01-01'
export const LAST_PLAYING_DAY = '2099-12-31'
export const PLAYING_DAY_ERROR = 'Chọn ngày từ 01/01/2000 đến 31/12/2099.'
export const SCHEDULE_DATETIME_ERROR =
  'Nhập ngày giờ hợp lệ từ 01/01/2000 đến 00:00 ngày 01/01/2100 (giờ Việt Nam).'

export function isPlayingDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) ||
      value < FIRST_PLAYING_DAY || value > LAST_PLAYING_DAY)
    return false
  const date = new Date(`${value}T00:00:00Z`)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
}

export function isScheduleDateTime(value: string) {
  const match = /^(\d{4}-\d{2}-\d{2})T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,3})?)?$/.exec(value)
  if (!match) return false
  return isPlayingDate(match[1]) ||
    /^2100-01-01T00:00(?::00(?:\.0{1,3})?)?$/.test(value)
}

export const money = (value: number) =>
  new Intl.NumberFormat('vi-VN', {
    style: 'currency',
    currency: 'VND',
    maximumFractionDigits: 0,
  }).format(value)
export const dateLabel = (value: string) =>
  new Intl.DateTimeFormat('vi-VN', {
    timeZone: TIME_ZONE,
    day: 'numeric',
    month: '2-digit',
    year: 'numeric',
  }).format(new Date(value))
export const timeLabel = (value: string) =>
  new Intl.DateTimeFormat('en-GB', {
    timeZone: TIME_ZONE,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(new Date(value))
export const interval = (start: string, end: string) =>
  `${dateLabel(start)} · ${timeRange(start, end)}`
export function timeRange(start: string, end: string) {
  const startDay = localDay(new Date(start))
  const endDay = localDay(new Date(end))
  const endLabel =
    startDay === endDay
      ? timeLabel(end)
      : localDay(new Date(new Date(end).getTime() - 1)) === startDay
        ? '24:00'
        : `${dateLabel(end)} · ${timeLabel(end)}`
  return `${timeLabel(start)}–${endLabel}`
}
export function localDay(value = new Date()) {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: TIME_ZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(value)
}
export const toInstant = (value: string) =>
  value ? `${value.length === 16 ? `${value}:00` : value}+07:00` : ''
export function localInput(value: string) {
  const shifted = new Date(new Date(value).getTime() + 7 * 3600000)
  return shifted.toISOString().slice(0, 16)
}
export const minuteTime = (minutes: number) =>
  `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`
export function formValue(data: FormData, key: string) {
  return String(data.get(key) || '').trim()
}
