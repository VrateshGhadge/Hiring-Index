import type { HistogramBin } from '../components/PixelHistogram'
import type { Brief } from '../api/schema'

const number = new Intl.NumberFormat('en', {maximumFractionDigits:1})
export const count = new Intl.NumberFormat('en')
export const percent = new Intl.NumberFormat('en', {style:'percent',maximumFractionDigits:1})
export function money(currency:string,value:number|null) {
  if (value===null || !Number.isFinite(value)) return '—'
  if (currency==='INR') {
    if (value>=10_000_000) return `₹${number.format(value/10_000_000)}Cr`
    if (value>=100_000) return `₹${number.format(value/100_000)}L`
    return `₹${number.format(value)}`
  }
  const symbol = {USD:'$',EUR:'€',GBP:'£'}[currency]
  if (!symbol) return `${currency} ${number.format(value)}`
  return value>=1000 ? `${symbol}${number.format(value/1000)}k` : `${symbol}${number.format(value)}`
}
export function histogram(pay:Pick<Brief['stats']['compensation'],'histogram'>):HistogramBin[] {
  return (pay.histogram??[]).map(({lower,upper,count})=>({from:lower,to:upper,count}))
}
export function ticks(bins:HistogramBin[]) {
  const last=bins.at(-1)
  if (!last) return []
  const stride=Math.ceil(bins.length/3)
  return bins.filter((_,i)=>i%stride===0 && bins.length-i>=stride/2).map(bin=>bin.from).concat(last.to)
}
