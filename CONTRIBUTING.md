# Contributing to EasyCAD Studio

感谢你对 EasyCAD Studio 的关注与贡献！提交代码或文档前，请先阅读根目录的 [AGENTS.md](AGENTS.md) 与 [项目结构说明](docs/PROJECT_STRUCTURE.md)。

## 核心开发原则
1. **保持 AI 自由编程建模**：通用内核不得按产品、行业、样件或零件名称硬编码推理规则。
2. **证据与候选隔离**：几何测量、干涉、DMU 诊断一律基于实际 OCCT/CasADi/Coal/Exudyn 回读与计算证据，未验证假设须明确标出；修改不得静默覆盖已采用版本。
3. **受控触发**：耗时计算（如全行程 DMU 扫掠与动力学）仅在用户主动触发或确认后运行。

## 本地开发环境
```bash
uv sync --frozen
pnpm install --frozen-lockfile
pnpm dev
```

## 提交前必跑检查
在发起 Pull Request 前，请确保以下 4 项全部通过：
```bash
uv run ruff check studio tests
uv run pytest -q tests
node --test tests/frontend/*.test.mjs
pnpm build
```

## Commit 规范
建议使用 Conventional Commits 格式，例如：
- `feat(dmu): ...`
- `fix(viewport): ...`
- `docs(readme): ...`
- `test(assembly): ...`
