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

import {
  classifyOverlapSeverity,
  collectTriagedIssues,
  computeResolutionDiff,
  groupIssuesByPart,
} from '../../web/checks/results.ts'

test('triage classifies severity, groups issues by offending part, and computes resolution diff', () => {
  const before = {
    status: 'done',
    total: 10,
    pairs: [
      { a: 'rack', b: 'boot_l', state: 'overlap', overlap: 1200, separation_mm: [0, 4, 0] },
      { a: 'tie_l', b: 'boot_l', state: 'overlap', overlap: 1300, separation_mm: [12, 0, 0] },
      { a: 'plate', b: 'bracket', state: 'overlap', overlap: 12, separation_mm: [0, 0, 0.2] },
    ],
    floating_parts: [{ key: 'bolt_9', reason: 'isolated', nearest_part: 'plate', nearest_distance_mm: 8.5 }],
    mate_closure: [],
  }
  const issues = collectTriagedIssues(before)
  assert.equal(issues.length, 4)
  assert.equal(classifyOverlapSeverity(before.pairs[0]), 'critical')
  assert.equal(classifyOverlapSeverity(before.pairs[2]), 'minor')

  // boot_l participates in 2 overlaps so it bubbles to the top of part groups
  const groups = groupIssuesByPart(issues)
  assert.equal(groups[0].key, 'boot_l')
  assert.equal(groups[0].count, 2)

  // After fixing boot_l and bolt_9, but introducing a new mate closure issue:
  const after = {
    status: 'done',
    total: 10,
    pairs: [{ a: 'plate', b: 'bracket', state: 'overlap', overlap: 12, separation_mm: [0, 0, 0.2] }],
    floating_parts: [],
    mate_closure: [{ a: 'plate', b: 'arm', kind: 'revolute', label: 'hinge', closed: false, brep_gap_mm: 3.0 }],
  }
  const diff = computeResolutionDiff(before, after)
  assert.equal(diff.resolved.length, 3)
  assert.equal(diff.remaining.length, 1)
  assert.equal(diff.introduced.length, 1)
  assert.equal(diff.introduced[0].kind, 'mate')
})
