import assert from 'node:assert/strict'
import test from 'node:test'

import { pairReading, summary } from '../../web/checks/results.ts'

test('pairReading formats separation vector and expected_overlap cleanly', () => {
  const overlapText = pairReading({
    a: 'base',
    b: 'block',
    state: 'overlap',
    overlap: 120.5,
    separation_mm: [0, 0, 3.25],
  })
  assert.match(overlapText, /重叠 120\.5 mm³/)
  assert.match(overlapText, /退让 Z\+3\.25 mm/)

  const flexText = pairReading({
    a: 'base',
    b: 'boot',
    state: 'expected_overlap',
    overlap: 18.0,
    reason: 'flexible',
  })
  assert.match(flexText, /预期柔性\/过盈 18 mm³/)
})

test('summary prioritizes hard overlaps, then floating parts, then unclosed mates', () => {
  assert.equal(
    summary({
      status: 'done',
      total: 6,
      pairs: [],
      floating_parts: [{ key: 'bolt', reason: 'isolated', nearest_part: 'base', nearest_distance_mm: 12.4 }],
      mate_closure: [],
    }),
    '1 件悬空',
  )

  assert.equal(
    summary({
      status: 'done',
      total: 6,
      pairs: [],
      floating_parts: [],
      mate_closure: [
        { a: 'base', b: 'arm', kind: 'revolute', label: 'hinge', closed: false, brep_gap_mm: 5.0 },
      ],
    }),
    '1 项配合未闭合',
  )
})
