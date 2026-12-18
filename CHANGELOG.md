# Changelog

All notable changes to EasyCAD Studio will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-18

### Added
- **Multi-Step Thinking Stream & Modeling Memory (R1)**:
  - Preserved chronological multi-entry `thinking_entries` across `agy`, `codex`, and `gemini` engines and multi-attempt steer turns without overwriting.
  - Added explicit confirmation-gated modeling memory store (`studio/design/memory.py`), `easycad memory list|search|propose` CLI, inline proposal confirmation cards, and searchable memory drawer (`MemoryPanel.tsx`).
- **Workbench Simplification, 3D Section Plane & Project Rename (R2)**:
  - Visualized active X/Y/Z section cutting planes with translucent mesh & border frame in `web/viewport/section.ts` (isolated from geometry picking).
  - Added inline project rename in both top Header and Files menu backed by `POST /api/rename` with `custom_name` persistence protection.
- **Assembly Joint Icons & Model Tree Part Thumbnails (R3)**:
  - Added 6 distinct vector joint icons (`rigid`, `revolute`, `slider`, `cylindrical`, `ball`, `planar`) in `web/assembly/JointIcon.tsx` rendered across `AssemblyPanel` and `ModelTree`.
  - Added isometric shaded SVG part thumbnails (`web/assembly/thumbnail.ts`) rendered before every part label in `ModelTree`.
- **Engineering Material Library, PBR Rendering & Render Export (R4)**:
  - Added 14 canonical engineering material presets across backend (`studio/geometry/materials.py`) and frontend (`web/viewport/materials.ts`) with `show(..., material=...)` auto-assignment.
  - Added per-part `AppearancePanel` editor persisted non-destructively via `POST /api/geometry/appearance` (`appearance.json`).
  - Upgraded 3D viewport to `MeshPhysicalMaterial`, 3-point studio lighting, `RoomEnvironment`, live render settings popover, and PNG render image export.
- **Modeling Evolution Playback & Video Export (R5)**:
  - Recorded chronological `project["evolution"]` milestones across STEP import, builds, and candidates.
  - Added `EvolutionPlayer.tsx` multi-speed step player and `POST /api/projects/export_video` MP4/WebM encoder (`studio/projects/video.py` via Pillow + `ffmpeg`).
- **Industrial Controlled Auto-DMU**:
  - Added CasADi symbolic kinematics solver (`studio/assembly/solver.py`) supporting open/closed chains (`< 1e-6 mm` / `< 1e-7 rad` residual), mechanical couplings (`gear`, `rack_pinion`, `screw`), and analytical Jacobian SVD DOF/over-constraint/dead-center diagnosis.
  - Added pure B-Rep geometric contact graph auto-mating (`studio/assembly/contact_graph.py`) for external STEP assemblies without part-name inference.
  - Added zero-false-negative swept DMU (`studio/checks/swept_dmu.py`) using Coal concave `BVHModelOBBRSS` + Lipschitz adaptive marching + OCCT B-Rep truth + bisection hard-stop (`<= ±0.01°`) + intersection & swept envelope mesh export.
  - Added DFA collision-free disassembly checker (`studio/assembly/disassembly.py`) and Exudyn multi-body dynamics engine (`studio/assembly/dynamics.py`) driven by OCCT `GProp_GProps` inertia tensors.
  - Added strictly controlled `POST /api/dmu/{infer,confirm_relations,run}` & `GET /api/dmu/{report,mesh}` APIs, `easycad dmu` CLI, floating `MotionScrubber` heatmap timeline with magnetic hard-stop snap, 3D DMU overlays, embedded `dmu-prompt` confirmation cards, and clickable `@pose[...]` capsules.

### Changed
- Removed `ActionTimelineHUD` and narrowed frontend viewport display styles to `edges` and `wire`.
- Updated `pyproject.toml` and `package.json` to version `1.0.0`.
