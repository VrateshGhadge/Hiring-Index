type SalaryRange = readonly [number, number]

export function salaryTrack(recommended?: SalaryRange, middle?: SalaryRange, observed?: SalaryRange) {
  if (!recommended && !middle) return null
  const values = [...(recommended ?? []), ...(middle ?? []), ...(observed ?? [])]
  const low = Math.min(...values)
  const high = Math.max(...values)
  const position = (value: number) => high === low ? 50 : (value - low) / (high - low) * 100
  const segment = (range?: SalaryRange) => {
    if (!range) return undefined
    const start = position(range[0])
    return { start, width: position(range[1]) - start }
  }
  return { recommended: segment(recommended), middle: segment(middle) }
}
