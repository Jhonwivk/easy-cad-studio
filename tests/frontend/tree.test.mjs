import { test } from 'node:test'
import assert from 'node:assert/strict'
import { indexTree, explosionScope, geometryPicks } from '../../web/assembly/tree.ts'
import { explodeOffsets } from '../../web/viewport/explode.ts'

const node = (key, ...children) => ({ key, label: 'Repeated', children })
const tree = node('root', node('left', node('a'), node('b')), node('right', node('c'), node('d')), node('e'))
const parts = ['a', 'b', 'c', 'd', 'e'].map((key, i) => ({
  key,
  label: 'Repeated',
  lo: [i * 10, 0, 0],
  hi: [i * 10 + 5, 5, 5],
}))
const { byKey } = indexTree({ roots: [tree], parts })
const scope = (key, hidden = []) => explosionScope(byKey, [{ key }], hidden)
const bodies = new Map(parts.map((part) => [part.key, { part, data: { faces: [] } }]))

test('exploding an outer node moves immediate child subtrees as units', () => {
  const { groups } = scope('root')
  assert.deepEqual(groups, [['a', 'b'], ['c', 'd'], ['e']])
  const moves = explodeOffsets(bodies, groups)
  assert.equal(moves.length, 3)
  assert.ok(moves.some((m) => m.keys.join() === 'a,b' && m.offset.length() > 0))
  assert.ok(moves.some((m) => m.keys.join() === 'c,d'))
})

test('identically named nested occurrences only move within their own branch', () => {
  for (const [key, expected] of [
    ['left', ['a', 'b']],
    ['right', ['c', 'd']],
  ]) {
    const selected = geometryPicks(byKey, [{ key }])
    assert.deepEqual(
      selected.map((p) => p.key),
      expected,
    )
    const moves = explodeOffsets(bodies, scope(key).groups)
    assert.deepEqual(
      moves.flatMap((m) => m.keys),
      expected,
    )
    assert.equal(moves.filter((m) => m.offset.length() > 0).length, 1)
  }
})

test('need one selected parent and at least two visible direct children', () => {
  assert.equal(scope('a'), null)
  assert.equal(explosionScope(byKey, [], []), null)
  assert.equal(explosionScope(byKey, [{ key: 'left' }, { key: 'right' }], []), null)
  assert.equal(scope('left', ['a']), null)
  assert.equal(scope('root', ['c', 'd', 'e']), null)
  assert.deepEqual(scope('root', ['a', 'c', 'd']).groups, [['b'], ['e']])
  assert.deepEqual(geometryPicks(byKey, [{ key: 'a', face: 0 }]), [{ key: 'a', face: 0 }])
})
