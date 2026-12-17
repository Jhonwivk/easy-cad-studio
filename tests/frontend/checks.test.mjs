import { test } from 'node:test'
import assert from 'node:assert/strict'
import { pairReading, summary } from '../../web/checks/results.ts'

test('missing or partial evidence never reports clearance', () => {
  assert.equal(summary(null), '未检查')
  assert.equal(summary({ status: 'partial', total: 8 }), '部分未核实')
  assert.equal(pairReading({ state: 'missing' }), '实例已变更，需复核')
  assert.equal(pairReading({ state: 'unknown' }), '尚未核实')
})

test('distinguish volume, clearance and contact after a local edit', () => {
  assert.equal(pairReading({ state: 'overlap', overlap: 800 }), '重叠 800 mm³')
  assert.equal(pairReading({ state: 'clear', distance: 3 }), '间隙 3 mm')
  assert.equal(pairReading({ state: 'touch', distance: 0 }), '接触 · 0 mm')
})
