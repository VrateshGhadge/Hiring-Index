import { expect, test } from 'vitest'
import { salaryTrack } from './salaryTrack'

test('places both overlapping ranges proportionally on the observed scale', () => {
  expect(salaryTrack([80_000, 104_000], [60_000, 90_000], [50_000, 150_000])).toEqual({
    recommended: {start:30,width:24},
    middle: {start:10,width:30},
  })
})

test('centres equal values as markers instead of filling the track', () => {
  expect(salaryTrack([90_000, 90_000], [90_000, 90_000])).toEqual({
    recommended: {start:50,width:0},
    middle: {start:50,width:0},
  })
})

test('expands for recommendations outside observed pay and omits missing segments', () => {
  expect(salaryTrack([110,120],undefined,[80,100])).toEqual({
    recommended: {start:75,width:25}, middle:undefined,
  })
  expect(salaryTrack(undefined,[20,40],[0,100])).toEqual({
    recommended:undefined,middle:{start:20,width:20},
  })
  expect(salaryTrack(undefined,undefined,[0,100])).toBeNull()
})
