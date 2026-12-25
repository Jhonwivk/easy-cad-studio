/** Top precision command ribbon for the DMU Professional Workspace V2. */
import {
  Activity,
  Box,
  Copy,
  FileText,
  GitCompareArrows,
  LoaderCircle,
  Play,
  Plus,
  RefreshCw,
  ShieldCheck,
  Square,
  Wrench,
  X,
} from 'lucide-react'
import {
  ENGINEERING_LABELS,
  EXECUTION_LABELS,
  VALIDITY_LABELS,
  type AnalysisMode,
  type PrecisionTier,
} from './types'
import type { DmuWorkspaceControl } from './useDmuWorkspace'

export function DmuCommandBar({
  project,
  dmu,
  onExitDmu,
}: {
  project: string
  dmu: DmuWorkspaceControl
  onExitDmu: () => void
}) {
  const {
    studies,
    selectedStudy,
    setSelectedStudyId,
    runs,
    selectedRunId,
    runDetail,
    mechanism,
    activeFrameIndex,
    frameCount,
    executing,
    loading,
  } = dmu

  const execStatus = executing ? 'running' : runDetail?.execution_status || 'not_run'
  const valStatus = executing ? 'running' : runDetail?.validity_status || 'not_run'
  const engStatus = runDetail?.engineering_status || 'unverified'
  const isPartiallyStale = valStatus === 'partially_stale'
  const htmlUrl =
    runDetail?.id && runDetail.report_files?.html
      ? `/api/dmu/runs/artifact/${encodeURIComponent(project)}/${encodeURIComponent(runDetail.id)}/${encodeURIComponent(runDetail.report_files.html)}`
      : null

  return (
    <section className="dmu-cmdbar chrome-bar" data-dmu-cmdbar="" aria-label="DMU 专业命令栏">
      {/* Study selector & CRUD */}
      <div className="dmu-cmd-group">
        <span className="dmu-cmd-tag">算例</span>
        <select
          className="dmu-select"
          aria-label="选择 DMU 算例"
          value={selectedStudy?.id || ''}
          onChange={(e) => {
            setSelectedStudyId(e.target.value)
            dmu.setInspectorTarget({ kind: 'study' })
          }}
        >
          {studies.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name} (r{s.study_revision})
            </option>
          ))}
        </select>
        <button
          type="button"
          className="dmu-btn outlined"
          title="新建算例"
          onClick={() => void dmu.createStudy(`算例 ${studies.length + 1}`)}
        >
          <Plus style={{ width: 13, height: 13 }} />
        </button>
        {selectedStudy && (
          <button
            type="button"
            className="dmu-btn outlined"
            title="复制当前算例"
            onClick={() => void dmu.duplicateStudy(selectedStudy.id)}
          >
            <Copy style={{ width: 12, height: 12 }} />
          </button>
        )}
      </div>

      {/* Precision & Analysis Mode */}
      {selectedStudy && (
        <div className="dmu-cmd-group">
          <select
            className="dmu-select"
            aria-label="仿真精度档位"
            style={{ maxWidth: 106 }}
            value={selectedStudy.precision}
            onChange={(e) =>
              void dmu.updateStudy(selectedStudy.id, { precision: e.target.value as PrecisionTier })
            }
          >
            <option value="fast">快速 (Fast)</option>
            <option value="standard">标准 (Std)</option>
            <option value="exact">精确 (Exact)</option>
          </select>
          <select
            className="dmu-select"
            aria-label="分析模式"
            style={{ maxWidth: 82 }}
            value={selectedStudy.analysis_mode}
            onChange={(e) =>
              void dmu.updateStudy(selectedStudy.id, { analysis_mode: e.target.value as AnalysisMode })
            }
          >
            <option value="hard_stop">物理撞停</option>
            <option value="full_path">全程穿刺</option>
            <option value="extrema_search">极值搜索</option>
          </select>
        </div>
      )}

      {/* Primary Execute / Cancel button */}
      <div className="dmu-cmd-group">
        {executing ? (
          <button
            type="button"
            className="dmu-btn stop"
            data-dmu-stop-run=""
            onClick={() => void dmu.cancelExecution()}
          >
            <Square style={{ width: 12, height: 12 }} />
            停止计算
          </button>
        ) : (
          <button
            type="button"
            className="dmu-btn run"
            data-dmu-execute-study=""
            disabled={!selectedStudy || loading}
            onClick={() => void dmu.executeStudy(true)}
          >
            {loading ? (
              <LoaderCircle className="spin" style={{ width: 13, height: 13 }} />
            ) : (
              <Play style={{ width: 12, height: 12 }} />
            )}
            {isPartiallyStale ? '秒级重评' : '运行算例'}
          </button>
        )}
      </div>

      {/* Immutable Run selector + 3 orthogonal status pills */}
      <div className="dmu-cmd-group">
        <span className="dmu-cmd-tag">记录</span>
        <select
          className="dmu-select"
          aria-label="选择不可变计算记录"
          value={selectedRunId}
          disabled={!runs.length}
          onChange={(e) => void dmu.selectRun(e.target.value)}
        >
          {!runs.length && <option value="">尚无计算记录</option>}
          {runs.map((r) => (
            <option key={r.id} value={r.id}>
              {r.seq_label} · {r.study_name}
            </option>
          ))}
        </select>
        <span className={'dmu-pill ' + execStatus} data-dmu-exec-pill="">
          {EXECUTION_LABELS[execStatus]}
        </span>
        <span className={'dmu-pill ' + valStatus} data-dmu-validity-pill="">
          {VALIDITY_LABELS[valStatus]}
        </span>
        <span className={'dmu-pill ' + engStatus} data-dmu-eng-pill="">
          {ENGINEERING_LABELS[engStatus]}
        </span>
      </div>

      {/* Quick engineering tool launchers */}
      <div className="dmu-cmd-group">
        <button
          type="button"
          className="dmu-btn outlined"
          title="生成 L1/L2/L3 运动包络体与禁区"
          onClick={() => {
            dmu.setInspectorTarget({ kind: 'envelope' })
            dmu.setRightTab('properties')
          }}
        >
          <Box style={{ width: 12, height: 12 }} />
          包络
        </button>
        <button
          type="button"
          className="dmu-btn outlined"
          title="扳手/套筒拆装空间可达性核验"
          onClick={() => {
            dmu.setInspectorTarget({ kind: 'tool' })
            dmu.setRightTab('properties')
          }}
        >
          <Wrench style={{ width: 12, height: 12 }} />
          可达
        </button>
        <button
          type="button"
          className="dmu-btn outlined"
          title="设计锁定与防作弊护栏"
          onClick={() => {
            dmu.setInspectorTarget({ kind: 'locks' })
            dmu.setRightTab('properties')
          }}
        >
          <ShieldCheck style={{ width: 12, height: 12 }} />
          护栏
        </button>
        {runs.length >= 2 && (
          <button
            type="button"
            className="dmu-btn outlined"
            title="对比最近两次计算记录并审计设计锁定"
            onClick={() => {
              const targetId = selectedRunId || runs[0].id
              const base = runs.find((r) => r.id !== targetId) || runs[1]
              if (base) void dmu.compareRuns(base.id, targetId)
            }}
          >
            <GitCompareArrows style={{ width: 12, height: 12 }} />
            对比
          </button>
        )}
        {htmlUrl && (
          <a
            className="dmu-btn outlined"
            href={htmlUrl}
            target="_blank"
            rel="noreferrer"
            title="打开独立工程验收 HTML 报告"
            style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
          >
            <FileText style={{ width: 12, height: 12 }} />
            报告
          </a>
        )}
        <button
          type="button"
          className="dmu-btn outlined"
          title="刷新 DMU 工作区"
          onClick={() => void dmu.refresh(selectedRunId || undefined)}
        >
          <RefreshCw style={{ width: 12, height: 12 }} />
        </button>
      </div>

      {/* Right Context Telemetry Strip */}
      <div className="dmu-context-strip">
        <Activity style={{ width: 12, height: 12, color: 'var(--accent)' }} />
        <span>
          DOF {mechanism?.diagnosis?.dof ?? '—'}
          {frameCount > 0 && ` · F${activeFrameIndex + 1}/${frameCount}`}
        </span>
        <button
          type="button"
          className="dmu-btn outlined"
          title="退出 DMU 返回设计模式"
          aria-label="返回设计"
          style={{ padding: '0 6px' }}
          onClick={onExitDmu}
        >
          <X style={{ width: 12, height: 12 }} />
        </button>
      </div>
    </section>
  )
}
