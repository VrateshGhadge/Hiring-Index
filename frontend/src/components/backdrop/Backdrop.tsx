import { useId, type CSSProperties } from 'react'
import { AsciiIsland } from './AsciiIsland'
import type { IslandName } from './islandGrids'
import { palette } from './palette'
import './backdrop.css'

type IslandPlacement = {
  name: IslandName
  position: Pick<CSSProperties, 'left' | 'right' | 'top' | 'bottom'>
  opacity: number
  fullOnly?: boolean
}

const islands: readonly IslandPlacement[] = [
  { name: 'goldWest', position: { left: '3.2%', top: '17%' }, opacity: 0.95 },
  { name: 'goldEdge', position: { left: '-1.2%', top: '57%' }, opacity: 0.9 },
  { name: 'coralBloom', position: { left: '19%', top: '15%' }, opacity: 0.95, fullOnly: true },
  { name: 'coralBud', position: { right: '3.5%', top: '49%' }, opacity: 0.95 },
  { name: 'slateCanopy', position: { right: '-1%', top: '-0.5%' }, opacity: 0.9 },
  { name: 'whiteCloud', position: { left: '12.5%', top: '6%' }, opacity: 0.9, fullOnly: true },
  { name: 'mountain', position: { left: '60%', bottom: '-1.5%' }, opacity: 0.95 },
  { name: 'sandbar', position: { left: '44%', bottom: '3.5%' }, opacity: 0.9, fullOnly: true },
  { name: 'westMist', position: { left: '4%', bottom: '6%' }, opacity: 0.8 },
  { name: 'eastMist', position: { right: '3.5%', bottom: '7%' }, opacity: 0.8 },
]

export type BackdropProps = { density?: 'full' | 'calm' }

export function Backdrop({ density = 'full' }: BackdropProps) {
  const tilePrefix = useId()
  const calm = density === 'calm'

  return (
    <div className="scout-backdrop" aria-hidden="true">
      <svg width="0" height="0" className="absolute" focusable="false">
        <defs>
          {Object.entries(palette).map(([key, [background, ink, glyph]]) => (
            <g key={key} id={`${tilePrefix}-${key}`}>
              <rect width="12" height="12" rx="2" fill={background} />
              <text
                x="6" y="8.7" textAnchor="middle" fill={ink}
                fontSize="8" fontWeight="500" fontFamily="var(--font-mono)"
              >
                {glyph}
              </text>
            </g>
          ))}
        </defs>
      </svg>
      {islands.filter(island => !(calm && island.fullOnly)).map((island, index) => (
        <AsciiIsland key={island.name} name={island.name} tilePrefix={tilePrefix} style={{
          ...island.position,
          opacity: island.opacity * (calm ? 0.6 : 1),
          animationDuration: `${20 + index * 3}s`,
          animationDelay: `${-index * 2.7}s`,
        }} />
      ))}
      <div className="backdrop-vignette" />
    </div>
  )
}
