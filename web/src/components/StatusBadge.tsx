import { STATUS, type Upload } from '../uploads'

export function StatusBadge({ status }: { status: Upload['status'] }) {
  const { label, tone } = STATUS[status]
  return <span className={`status status-${tone}`}>{label}</span>
}
