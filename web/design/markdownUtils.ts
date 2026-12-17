/** Pure helpers for AssistantMarkdown token classification and GFM autolink filtering. */

const SOURCE_FILE_RE =
  /^[A-Za-z0-9_-]+\.(?:py|ts|tsx|js|jsx|mjs|cjs|json|step|stp|brep|iges|igs|stl|obj|dxf|md|sh|yaml|yml|toml|css|html|csv|txt|png|svg|pdf|rs)$/i

/**
 * Detect GFM bare-domain autolinks synthesized from local source/CAD filenames
 * (e.g. `model.py` -> `http://model.py`, `README.md` -> `http://README.md`).
 * Explicit links like `[model.py](https://example.com/model.py)` or real URLs return false.
 */
export function isFilenameAutolink(href: string | undefined, label: string): boolean {
  if (!href) return false
  const text = label.trim()
  if (!text || !SOURCE_FILE_RE.test(text)) return false
  const lowerHref = href.trim().toLowerCase()
  const lowerText = text.toLowerCase()
  return lowerHref === `http://${lowerText}` || lowerHref === `https://${lowerText}`
}
