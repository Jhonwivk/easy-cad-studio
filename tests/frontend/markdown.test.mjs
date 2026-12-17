import { test } from 'node:test'
import assert from 'node:assert/strict'
import { isFilenameAutolink } from '../../web/design/markdownUtils.ts'

test('treats GFM bare-domain autolinks for local source/CAD filenames as filenames, not web links', () => {
  assert.equal(isFilenameAutolink('http://model.py', 'model.py'), true)
  assert.equal(isFilenameAutolink('https://README.md', 'README.md'), true)
  assert.equal(isFilenameAutolink('http://input.step', 'input.step'), true)
  assert.equal(isFilenameAutolink('http://report.json', 'report.json'), true)
  assert.equal(isFilenameAutolink('http://build.sh', 'build.sh'), true)
  assert.equal(isFilenameAutolink('http://AssistantMarkdown.tsx', 'AssistantMarkdown.tsx'), true)
})

test('preserves explicit markdown links and real URLs', () => {
  assert.equal(isFilenameAutolink('https://github.com/org/repo/blob/main/model.py', 'model.py'), false)
  assert.equal(isFilenameAutolink('https://model.py', 'https://model.py'), false)
  assert.equal(isFilenameAutolink('https://example.com', 'example.com'), false)
  assert.equal(isFilenameAutolink('http://build123d.readthedocs.io', 'build123d.readthedocs.io'), false)
  assert.equal(isFilenameAutolink('http://cursor.ai', 'cursor.ai'), false)
  assert.equal(isFilenameAutolink(undefined, 'model.py'), false)
})
