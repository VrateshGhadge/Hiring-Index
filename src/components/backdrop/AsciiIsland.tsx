import type { CSSProperties } from 'react'
import { islandGrids, type IslandName } from './islandGrids'

const pitch = 13

type IslandProps = {
  name: IslandName
  tilePrefix: string
  style: CSSProperties
}

export function AsciiIsland({ name, tilePrefix, style }: IslandProps) {
  const rows = islandGrids[name]
  const columns = Math.max(...rows.map(row => row.length))

  return (
    <svg
      className="ascii-island"
      width={`${columns}em`}
      height={`${rows.length}em`}
      viewBox={`0 0 ${columns * pitch} ${rows.length * pitch}`}
      style={style}
      focusable="false"
    >
      {rows.map((row, y) => (
        <g key={y} transform={`translate(0 ${y * pitch})`}>
          {Array.from(row, (tile, x) => tile !== ' ' && (
            <use key={x} href={`#${tilePrefix}-${tile}`} x={x * pitch} />
          ))}
        </g>
      ))}
    </svg>
  )
}
