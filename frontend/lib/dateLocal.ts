/** YYYY-MM-DD in the local calendar. Avoids UTC off-by-one from toISOString(). */
export function formatLocalDate(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

const ISO_DATE_ONLY = /^(\d{4}-\d{2}-\d{2})/;

export function isIsoDateOnly(value: string | null | undefined): value is string {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);
}

/** Calendar date from an API date (`YYYY-MM-DD`) or datetime string. */
export function toDateOnly(value: string): string {
  if (!value) return '';
  const match = ISO_DATE_ONLY.exec(value);
  if (match) return match[1];
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return '';
  return formatLocalDate(parsed);
}

export function dateOnlyToStartIso(dateOnly: string): string {
  return `${dateOnly}T00:00:00.000Z`;
}

export function dateOnlyToEndIso(dateOnly: string): string {
  return `${dateOnly}T23:59:59.999Z`;
}
