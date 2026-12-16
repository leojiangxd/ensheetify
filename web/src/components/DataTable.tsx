import type { ReactNode } from 'react'

export function DataTable({ columns, children }: { columns: ReactNode[]; children: ReactNode }) {
  return (
    <table className="data-table">
      <thead>
        <tr>
          {columns.map((column, index) => <th key={index} scope="col">{column}</th>)}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  )
}
