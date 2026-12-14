import { describe, expect, test } from 'vitest'
import { histogram, money, ticks } from './brief'
import { progressCells } from '../components/PixelBar'

describe('money',()=>{
  test('uses display units without modifying underlying values',()=>{
    expect(money('INR',3100000)).toBe('₹31L')
    expect(money('INR',15000000)).toBe('₹1.5Cr')
    expect(money('USD',145000)).toBe('$145k')
    expect(money('GBP',145000)).toBe('£145k')
    expect(money('EUR',145000)).toBe('€145k')
    expect(money('CAD',145000)).toBe('CAD 145,000')
    expect(money('INR',null)).toBe('—')
    expect(money('USD',Number.NaN)).toBe('—')
  })
})
test('maps server histogram bounds and counts exactly, including empty bins',()=>{
  const bins=histogram({histogram:[
    {lower:20000,upper:30000,count:100},
    {lower:30000,upper:40000,count:0},
    {lower:40000,upper:50000,count:25},
  ]})
  expect(bins).toEqual([{from:20000,to:30000,count:100},{from:30000,to:40000,count:0},{from:40000,to:50000,count:25}])
  expect(ticks(bins)).toEqual([20000,30000,40000,50000])
  expect(histogram({histogram:null})).toEqual([])
  expect(ticks(histogram({histogram:null}))).toEqual([])
})
test('fills 36 actual progress cells only on completion',()=>{
  expect([0,.25,.5,.99,1].map(progressCells)).toEqual([0,9,18,35,36])
  expect(progressCells(-1)).toBe(0)
})
