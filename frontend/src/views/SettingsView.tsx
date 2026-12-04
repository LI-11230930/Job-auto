import { useCallback, useEffect, useState } from 'react'
import { Save, Cpu, UserCheck, SlidersHorizontal, ShieldCheck, BellRing, Palette, CheckCircle2, Mail, Plus, Trash2, Sparkles, Cloud, UploadCloud, DownloadCloud } from 'lucide-react'
import { api, type AppSettingsPayload } from '../lib/api'
import { cn } from '../lib/utils'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import {
  PALETTE_OPTIONS,
  SPLASH_CUSTOM_PRESETS,
  deriveSyncSplashTheme,
  loadSplashThemeConfig,
  saveAndSyncSplashTheme,
  type SplashThemeConfig,
  type StudioPalette,
  type StudioTheme,
} from '../lib/palettes'

interface SettingsViewProps {
  onToast: (text: string, tone?: 'ok' | 'error' | 'info') => void
  theme: StudioTheme
  onThemeChange: (next: StudioTheme) => void
  palette?: StudioPalette
  onPaletteChange?: (next: StudioPalette) => void
  onOpenOnboarding?: () => void
  onResetClosePref?: () => void
}

type SettingsSection = 'llm' | 'profile' | 'filter' | 'company' | 'notify' | 'relay' | 'appearance'

interface FilterRuleItem {
  id: string
  name: string
  enabled: boolean
  field: string
  match_mode: string
  values: string[]
  action: string
  score: number
}

const RECOMMENDED_FILTER_RULES: FilterRuleItem[] = [
  {
    id: 'rec_target_role',
    name: '目标核心岗位加分',
    enabled: true,
    field: 'title',
    match_mode: 'multi_any',
    values: ['数据分析', '产品经理', '研发', '管培', '审计'],
    action: 'add',
    score: 25,
  },
  {
    id: 'rec_top_employer',
    name: '优质雇主 / 集团机构加分',
    enabled: true,
    field: 'company',
    match_mode: 'multi_any',
    values: ['集团', '银行', '研究院', '事务所', '控股'],
    action: 'add',
    score: 18,
  },
  {
    id: 'rec_preferred_city',
    name: '意向核心城市命中',
    enabled: true,
    field: 'cities',
    match_mode: 'multi_any',
    values: ['北京', '上海', '深圳', '杭州'],
    action: 'add',
    score: 15,
  },
  {
    id: 'rec_low_quality_penalty',
    name: '外包 / 电销 / 驻场降权',
    enabled: true,
    field: 'any_text',
    match_mode: 'multi_any',
    values: ['外包', '电销', '电话销售', '驻场', '催收'],
    action: 'subtract',
    score: 35,
  },
]

const FIELD_OPTIONS = [
  { value: 'any_text', label: '全文（标题+公司+JD）' },
  { value: 'title', label: '岗位标题' },
  { value: 'company', label: '企业名称' },
  { value: 'cities', label: '工作城市' },
  { value: 'jd_text', label: '岗位职责/要求' },
  { value: 'job_type', label: '校招/实习类型' },
]

const ACTION_OPTIONS = [
  { value: 'add', label: '加分 (+)' },
  { value: 'subtract', label: '扣分 (-)' },
  { value: 'exclude', label: '直接排除' },
  { value: 'require', label: '必须命中' },
]

export function SettingsView({
  onToast,
  theme,
  onThemeChange,
  palette = 'cobalt',
  onPaletteChange,
  onOpenOnboarding,
  onResetClosePref,
}: SettingsViewProps) {
  const [data, setData] = useState<AppSettingsPayload | null>(null)
  const [section, setSection] = useState<SettingsSection>('llm')
  const [saving, setSaving] = useState(false)
  const [dirty, setDirty] = useState(false)

  const [primaryProvider, setPrimaryProvider] = useState('gemini_interactions')
  const [baseUrl, setBaseUrl] = useState('')
  const [defaultModel, setDefaultModel] = useState('')
  const [apiKeyInput, setApiKeyInput] = useState('')
  const [testingLlm, setTestingLlm] = useState(false)

  const [major, setMajor] = useState('')
  const [gradYear, setGradYear] = useState(2027)
  const [primaryCities, setPrimaryCities] = useState('')
  const [secondaryCities, setSecondaryCities] = useState('')
  const [excludedKws, setExcludedKws] = useState('')

  const [cfEnabled, setCfEnabled] = useState(true)
  const [cfMode, setCfMode] = useState('override')
  const [cfBaseScore, setCfBaseScore] = useState(50)
  const [cfMinScore, setCfMinScore] = useState(60)
  const [splashCfg, setSplashCfg] = useState<SplashThemeConfig>(() => loadSplashThemeConfig(theme, palette))

  useEffect(() => {
    setSplashCfg((prev) => {
      if (prev.mode !== 'sync') return prev
      return deriveSyncSplashTheme(theme, palette)
    })
  }, [theme, palette])

  const updateSplashCfg = useCallback(
    (next: SplashThemeConfig, toastText?: string) => {
      setSplashCfg(next)
      saveAndSyncSplashTheme(next)
      if (toastText) onToast(toastText, 'ok')
    },
    [onToast],
  )
  const [cfRules, setCfRules] = useState<FilterRuleItem[]>([])

  const [ccEnabled, setCcEnabled] = useState(true)
  const [ccProvider, setCcProvider] = useState('free_local')
  const [ccApiKey, setCcApiKey] = useState('')

  const [notifyProvider, setNotifyProvider] = useState('app_only')
  const [emailTo, setEmailTo] = useState('')

  const [relayEnabled, setRelayEnabled] = useState(false)
  const [relayProvider, setRelayProvider] = useState('cloudflare_worker')
  const [relayEndpoint, setRelayEndpoint] = useState('')
  const [relayPairingId, setRelayPairingId] = useState('')
  const [relaySecretInput, setRelaySecretInput] = useState('')
  const [relayTtlDays, setRelayTtlDays] = useState(7)
  const [relayFallbackEmail, setRelayFallbackEmail] = useState(true)
  const [relayBusy, setRelayBusy] = useState<'push' | 'pull' | null>(null)

  const load = useCallback(async () => {
    try {
      const res = await api.fetchSettings()
      setData(res)
      setPrimaryProvider(res.llm?.primary_provider || 'gemini_interactions')
      setBaseUrl(res.llm?.base_url || '')
      setDefaultModel(res.llm?.default_model || '')
      setMajor(res.profile?.major || '')
      setGradYear(Number(res.profile?.graduation_year || 2027))
      setPrimaryCities((res.preferences?.primary_cities ?? []).join(', '))
      setSecondaryCities((res.preferences?.secondary_cities ?? []).join(', '))
      setExcludedKws((res.preferences?.excluded_keywords ?? []).join(', '))
      setCfEnabled(Boolean(res.preferences?.custom_filter?.enabled))
      setCfMode(res.preferences?.custom_filter?.mode || 'override')
      setCfBaseScore(Number(res.preferences?.custom_filter?.base_score ?? 50))
      setCfMinScore(Number(res.preferences?.custom_filter?.min_display_score ?? 60))
      const rawRules = res.preferences?.custom_filter?.rules ?? []
      setCfRules(
        rawRules.map((r, idx) => ({
          id: (r as { id?: string }).id || `rule_${idx + 1}`,
          name: r.name || `规则 ${idx + 1}`,
          enabled: r.enabled !== false,
          field: r.field || 'any_text',
          match_mode: r.match_mode || 'multi_any',
          values: Array.isArray(r.values) ? r.values : [],
          action: r.action || 'add',
          score: Number(r.score ?? 20),
        })),
      )
      setCcEnabled(Boolean(res.company_check?.enabled))
      setCcProvider(res.company_check?.provider || 'free_local')
      setNotifyProvider(res.notifications?.provider || 'app_only')
      setEmailTo(res.notifications?.email_to || '')
      setRelayEnabled(Boolean(res.cloud_relay?.enabled))
      setRelayProvider(res.cloud_relay?.provider || 'cloudflare_worker')
      setRelayEndpoint(res.cloud_relay?.endpoint_url || '')
      setRelayPairingId(res.cloud_relay?.pairing_id || '')
      setRelayTtlDays(Number(res.cloud_relay?.ttl_days ?? 7))
      setRelayFallbackEmail(res.cloud_relay?.auto_fallback_to_email !== false)
      setDirty(false)
    } catch (err) {
      onToast(err instanceof Error ? err.message : '读取设置失败', 'error')
    }
  }, [onToast])

  useEffect(() => {
    void load()
  }, [load])

  const handleSave = async (): Promise<boolean> => {
    setSaving(true)
    try {
      const payload: Record<string, unknown> = {
        llm: {
          primary_provider: primaryProvider,
          base_url: baseUrl.trim(),
          default_model: defaultModel.trim(),
          ...(apiKeyInput.trim() ? { api_key: apiKeyInput.trim() } : {}),
        },
        profile: {
          major,
          graduation_year: gradYear,
        },
        preferences: {
          primary_cities: primaryCities,
          secondary_cities: secondaryCities,
          excluded_keywords: excludedKws,
          custom_filter: {
            enabled: cfEnabled,
            mode: cfMode,
            base_score: cfBaseScore,
            min_display_score: cfMinScore,
            rules: cfRules.map((r, idx) => ({
              id: r.id || `rule_${idx + 1}`,
              name: r.name.trim() || `自定义规则 ${idx + 1}`,
              enabled: r.enabled,
              field: r.field,
              match_mode: r.match_mode || 'multi_any',
              values: r.values,
              action: r.action,
              score: Number(r.score) || 0,
            })),
          },
        },
        company_check: {
          enabled: ccEnabled,
          provider: ccProvider,
          ...(ccApiKey.trim() ? { api_key: ccApiKey.trim() } : {}),
        },
        notifications: {
          provider: notifyProvider,
          email_to: emailTo,
        },
        cloud_relay: {
          enabled: relayEnabled,
          provider: relayProvider,
          endpoint_url: relayEndpoint.trim(),
          pairing_id: relayPairingId.trim(),
          ttl_days: relayTtlDays,
          auto_fallback_to_email: relayFallbackEmail,
          ...(relaySecretInput.trim() ? { relay_secret: relaySecretInput.trim() } : {}),
        },
      }
      await api.saveSettings(payload)
      setApiKeyInput('')
      setCcApiKey('')
      setRelaySecretInput('')
      setDirty(false)
      onToast(
        defaultModel.trim()
          ? `配置已保存（当前模型：${defaultModel.trim()}）`
          : '配置已安全保存至本地 YAML 与 .env',
        'ok',
      )
      await load()
      return true
    } catch (err) {
      onToast(err instanceof Error ? err.message : '保存失败', 'error')
      return false
    } finally {
      setSaving(false)
    }
  }

  const tabs: { id: SettingsSection; label: string; icon: typeof Cpu }[] = [
    { id: 'llm', label: 'AI 引擎', icon: Cpu },
    { id: 'profile', label: '求职画像', icon: UserCheck },
    { id: 'filter', label: '筛选规则', icon: SlidersHorizontal },
    { id: 'company', label: '企业背调', icon: ShieldCheck },
    { id: 'notify', label: '通知提醒', icon: BellRing },
    { id: 'relay', label: '云端中继', icon: Cloud },
    { id: 'appearance', label: '外观主题', icon: Palette },
  ]

  const llmPresets = data?.llm_presets ?? []
  const ccPresets = data?.company_check_presets ?? []
  const providerModels = data?.llm?.provider_models ?? {}
  const activeSavedProvider = data?.llm?.primary_provider || ''
  const activeSavedModel = data?.llm?.default_model || ''
  const selectedPreset = llmPresets.find((p) => p.id === primaryProvider)
  const selectedKeySet = selectedPreset?.api_key_set ?? (primaryProvider === activeSavedProvider && data?.llm?.api_key_set)
  const selectedKeyMasked =
    selectedPreset?.api_key_masked ?? (primaryProvider === activeSavedProvider ? data?.llm?.api_key_masked : '')

  return (
    <div className="mx-auto flex h-full w-full max-w-[900px] flex-col items-center gap-4 overflow-hidden">
      {/* Top Centered Instrument Dial */}
      <nav
        aria-label="设置仪器舱分段"
        className="reveal-block flex flex-wrap items-center justify-center gap-1 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1.5 shrink-0"
      >
        {tabs.map((t) => {
          const Icon = t.icon
          const active = section === t.id
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setSection(t.id)}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[12.5px] font-medium cursor-pointer',
                active
                  ? 'bg-[var(--accent)] text-white'
                  : 'text-[var(--text-secondary)] hover:bg-[var(--bg-surface-2)] hover:text-[var(--text-primary)]',
              )}
            >
              <Icon className="h-3.5 w-3.5" />
              {t.label}
            </button>
          )
        })}
      </nav>

      {/* Center Modular Instrument Card */}
      <section
        className="reveal-block flex-1 min-h-0 w-full overflow-y-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 space-y-5"
        style={{ animationDelay: '70ms' }}
      >
        {/* 1. AI 引擎 */}
        {section === 'llm' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">AI 大模型路由与本地密钥</h2>
                <p className="text-[12px] text-[var(--text-secondary)]">
                  各厂商模型由你自定义填写，保存后生效并在对应厂商卡片下显示；密钥仅隔离保存在本机 .env
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={activeSavedModel ? 'signal' : 'neutral'}>
                  {activeSavedModel
                    ? `生效中 · ${data?.llm?.primary_provider_label || activeSavedProvider} · ${activeSavedModel}`
                    : '尚未配置生效模型'}
                </Badge>
                <Badge tone={selectedKeySet ? 'pass' : 'warn'}>
                  {selectedPreset?.requires_key === false
                    ? '本地服务（免 Key）'
                    : selectedKeySet
                      ? `密钥已就绪${selectedKeyMasked ? ` (${selectedKeyMasked})` : ''}`
                      : '未配置密钥'}
                </Badge>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {llmPresets.map((p) => {
                const selected = primaryProvider === p.id
                const isActiveSaved = activeSavedProvider === p.id && Boolean(activeSavedModel)
                const savedForCard = (p.configured_model ?? providerModels[p.id] ?? '').trim()
                const draftTrimmed = defaultModel.trim()
                const hasUnsavedDiff = selected && draftTrimmed !== savedForCard
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => {
                      setPrimaryProvider(p.id)
                      setBaseUrl(p.configured_base_url || p.base_url || '')
                      setDefaultModel(savedForCard)
                      setDirty(p.id !== activeSavedProvider || savedForCard !== activeSavedModel)
                    }}
                    className={cn(
                      'flex items-center justify-between gap-3 rounded-2xl border p-4 text-left cursor-pointer',
                      selected
                        ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]'
                        : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] hover:border-[var(--border-strong)]',
                    )}
                  >
                    <div className="min-w-0">
                      <div className="text-[13.5px] font-semibold text-[var(--text-primary)]">{p.label}</div>
                      <div className="mt-1 font-mono-num text-[11.5px] truncate">
                        {hasUnsavedDiff ? (
                          <span className="text-[var(--amber)]">
                            待保存：{draftTrimmed || '未填写'}
                            {savedForCard ? `（已保存：${savedForCard}）` : ''}
                          </span>
                        ) : savedForCard ? (
                          <span className={cn(isActiveSaved ? 'text-[var(--accent)] font-medium' : 'text-[var(--text-secondary)]')}>
                            {savedForCard}
                          </span>
                        ) : (
                          <span className="text-[var(--text-muted)]">未配置模型</span>
                        )}
                      </div>
                    </div>
                    <Badge tone={isActiveSaved ? 'pass' : selected ? 'signal' : 'neutral'}>
                      {isActiveSaved ? '生效中' : selected ? '当前选中' : savedForCard ? '已配 · 切换' : '切换'}
                    </Badge>
                  </button>
                )
              })}
            </div>

            {selectedPreset?.hint && (
              <p className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3.5 py-2 text-[12px] text-[var(--text-secondary)]">
                {selectedPreset.hint}
              </p>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">主力模型 ID（由你自定义）</label>
                <input
                  value={defaultModel}
                  onChange={(e) => { setDefaultModel(e.target.value); setDirty(true) }}
                  placeholder="输入要使用的模型名，保存后在上方厂商下显示"
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 font-mono-num text-[12.5px] text-[var(--text-primary)] focus:border-[var(--accent-border)] focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">
                  {selectedPreset?.requires_key === false
                    ? `可选 Key（${selectedPreset.api_key_env}，本地通常免填）`
                    : `更新 ${selectedPreset?.api_key_env || 'API Key'}（留空保持不变）`}
                </label>
                <input
                  type="password"
                  value={apiKeyInput}
                  onChange={(e) => { setApiKeyInput(e.target.value); setDirty(true) }}
                  placeholder={selectedKeySet ? '已配置，留空保持现有密钥' : 'sk-... 或 AIza...'}
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 font-mono-num text-[12.5px] text-[var(--text-primary)] focus:border-[var(--accent-border)] focus:outline-none"
                />
              </div>
              {selectedPreset?.mode !== 'gemini' && (
                <div className="sm:col-span-2">
                  <label className="text-[11.5px] text-[var(--text-muted)]">接口 Base URL（兼容 OpenAI /v1 端点）</label>
                  <input
                    value={baseUrl}
                    onChange={(e) => { setBaseUrl(e.target.value); setDirty(true) }}
                    placeholder="https://api.example.com/v1"
                    className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 font-mono-num text-[12.5px] text-[var(--text-primary)] focus:border-[var(--accent-border)] focus:outline-none"
                  />
                </div>
              )}
            </div>

            <Button
              variant="outline"
              size="sm"
              disabled={testingLlm || saving}
              onClick={async () => {
                if (!defaultModel.trim()) {
                  onToast('请先填写主力模型 ID 再测试连通性', 'error')
                  return
                }
                setTestingLlm(true)
                try {
                  if (dirty) {
                    const ok = await handleSave()
                    if (!ok) return
                  }
                  const res = await api.testLlm()
                  const ok = Boolean(res.ok || res.status === 'ok')
                  onToast(
                    ok
                      ? `连通成功 · ${res.provider || primaryProvider} · ${res.model || defaultModel.trim()}`
                      : res.error || res.message || '大模型连通测试失败',
                    ok ? 'ok' : 'error',
                  )
                } catch (err) {
                  onToast(err instanceof Error ? err.message : '连通测试失败', 'error')
                } finally {
                  setTestingLlm(false)
                }
              }}
            >
              {testingLlm ? '测试中...' : dirty ? '保存并测试连通性' : '测试大模型连通性'}
            </Button>
          </div>
        )}

        {/* 2. 求职画像 */}
        {section === 'profile' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">求职画像与投递城市偏好</h2>
                <p className="text-[12px] text-[var(--text-secondary)]">用于初筛打分、岗位城市匹配与简历关键词重排</p>
              </div>
              <Badge tone={data?.master?.loaded ? 'pass' : 'warn'}>
                {data?.master?.loaded ? `Master ${data.master.version_tag}` : '尚未导入 Master 简历'}
              </Badge>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">专业 / 核心方向</label>
                <input
                  value={major}
                  onChange={(e) => { setMajor(e.target.value); setDirty(true) }}
                  placeholder="例如：信息管理与信息系统"
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[12.5px] text-[var(--text-primary)] focus:border-[var(--accent-border)] focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">预计毕业年份</label>
                <input
                  type="number"
                  value={gradYear}
                  onChange={(e) => { setGradYear(Number(e.target.value)); setDirty(true) }}
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 font-mono-num text-[12.5px] text-[var(--text-primary)] focus:border-[var(--accent-border)] focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">首选目标城市（逗号分隔）</label>
                <input
                  value={primaryCities}
                  onChange={(e) => { setPrimaryCities(e.target.value); setDirty(true) }}
                  placeholder="北京, 上海, 深圳"
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[12.5px] text-[var(--text-primary)] focus:border-[var(--accent-border)] focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">备选城市（逗号分隔）</label>
                <input
                  value={secondaryCities}
                  onChange={(e) => { setSecondaryCities(e.target.value); setDirty(true) }}
                  placeholder="杭州, 成都, 广州"
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[12.5px] text-[var(--text-primary)] focus:border-[var(--accent-border)] focus:outline-none"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="text-[11.5px] text-[var(--text-muted)]">全局排除关键词（逗号分隔）</label>
                <input
                  value={excludedKws}
                  onChange={(e) => { setExcludedKws(e.target.value); setDirty(true) }}
                  placeholder="销售, 电销, 驻场"
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[12.5px] text-[var(--text-primary)] focus:border-[var(--accent-border)] focus:outline-none"
                />
              </div>
            </div>
          </div>
        )}

        {/* 3. 筛选规则 */}
        {section === 'filter' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">自定义筛选引擎</h2>
                <p className="text-[12px] text-[var(--text-secondary)]">实时作用于审阅台队列、全库信号光谱与云端中继筛选</p>
              </div>
              <label className="inline-flex items-center gap-2 text-[12.5px] font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={cfEnabled}
                  onChange={(e) => { setCfEnabled(e.target.checked); setDirty(true) }}
                  className="accent-[var(--accent)]"
                />
                启用全局筛选
              </label>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">评分融合模式</label>
                <select
                  value={cfMode}
                  onChange={(e) => { setCfMode(e.target.value); setDirty(true) }}
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[12.5px] text-[var(--text-primary)] focus:outline-none"
                >
                  <option value="override">仅按自定义规则得分排序</option>
                  <option value="blend">AI 评分与自定义规则加权融合</option>
                </select>
              </div>
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">规则起评基准分</label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={cfBaseScore}
                  onChange={(e) => { setCfBaseScore(Number(e.target.value)); setDirty(true) }}
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 font-mono-num text-[12.5px] text-[var(--text-primary)] focus:outline-none"
                />
              </div>
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">最低展示阈值分</label>
                <input
                  type="number"
                  min={0}
                  max={200}
                  value={cfMinScore}
                  onChange={(e) => { setCfMinScore(Number(e.target.value)); setDirty(true) }}
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 font-mono-num text-[12.5px] text-[var(--text-primary)] focus:outline-none"
                />
              </div>
            </div>

            {/* Curated Recommended Rules (4 optional starter templates — user decides whether to adopt) */}
            <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3.5 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-[12px] font-semibold text-[var(--text-primary)]">
                  <Sparkles className="h-3.5 w-3.5 text-[var(--accent)]" />
                  <span>推荐参考规则（共 {RECOMMENDED_FILTER_RULES.length} 条 · 由你按需决定是否采用）</span>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    const existingIds = new Set(cfRules.map((r) => r.id))
                    const toAdd = RECOMMENDED_FILTER_RULES.filter((rec) => !existingIds.has(rec.id))
                    if (toAdd.length === 0) {
                      onToast('推荐规则已全部在你的列表中', 'info')
                      return
                    }
                    setCfRules((prev) => [...prev, ...toAdd.map((r) => ({ ...r, values: [...r.values] }))])
                    setDirty(true)
                    onToast(`已导入 ${toAdd.length} 条推荐规则，可自由修改分值后保存`, 'ok')
                  }}
                  className="cursor-pointer rounded-full border border-[var(--accent-border)] bg-[var(--accent-soft)] px-2.5 py-1 text-[11px] font-medium text-[var(--accent)] hover:opacity-90"
                >
                  全部加入
                </button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {RECOMMENDED_FILTER_RULES.map((rec) => {
                  const adopted = cfRules.some((r) => r.id === rec.id)
                  const sign = rec.action === 'subtract' ? `-${rec.score}` : `+${rec.score}`
                  return (
                    <div
                      key={rec.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate text-[12px] font-medium text-[var(--text-primary)]">{rec.name}</span>
                          <span
                            className={cn(
                              'shrink-0 rounded-md px-1.5 py-0.5 font-mono text-[10px] font-semibold',
                              rec.action === 'subtract'
                                ? 'bg-[var(--rose-soft)] text-[var(--rose)]'
                                : 'bg-[var(--emerald-soft)] text-[var(--emerald)]',
                            )}
                          >
                            {sign} 分
                          </span>
                        </div>
                        <p className="mt-0.5 truncate text-[10.5px] text-[var(--text-muted)]">
                          关键词：{rec.values.join(' / ')}
                        </p>
                      </div>
                      <button
                        type="button"
                        disabled={adopted}
                        onClick={() => {
                          setCfRules((prev) => [...prev, { ...rec, values: [...rec.values] }])
                          setDirty(true)
                        }}
                        className="shrink-0 cursor-pointer rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-primary)] hover:border-[var(--accent-border)] disabled:opacity-45 disabled:cursor-default"
                      >
                        {adopted ? '已采用' : '采用'}
                      </button>
                    </div>
                  )
                })}
              </div>
            </div>

            {/* Active Editable Rules List */}
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-[12.5px] font-semibold text-[var(--text-primary)]">
                  我的自定义规则明细（{cfRules.length} 条）
                </span>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setCfRules((prev) => [
                      ...prev,
                      {
                        id: `custom_${Date.now()}`,
                        name: `自定义规则 ${prev.length + 1}`,
                        enabled: true,
                        field: 'any_text',
                        match_mode: 'multi_any',
                        values: [],
                        action: 'add',
                        score: 15,
                      },
                    ])
                    setDirty(true)
                  }}
                >
                  <Plus className="h-3.5 w-3.5" />
                  新增一条规则
                </Button>
              </div>

              {cfRules.length === 0 ? (
                <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface-1)] p-4 text-center text-[12px] text-[var(--text-secondary)]">
                  当前尚未配置任何规则，可点击上方推荐规则「采用」或点「新增一条规则」完全自定义。
                </div>
              ) : (
                <div className="space-y-2.5">
                  {cfRules.map((rule, idx) => (
                    <div
                      key={rule.id || idx}
                      className={cn(
                        'rounded-2xl border p-3.5 space-y-2.5 transition-opacity',
                        rule.enabled
                          ? 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)]'
                          : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] opacity-60',
                      )}
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          type="checkbox"
                          aria-label={`启用规则 ${rule.name}`}
                          checked={rule.enabled}
                          onChange={(e) => {
                            const next = [...cfRules]
                            next[idx] = { ...rule, enabled: e.target.checked }
                            setCfRules(next)
                            setDirty(true)
                          }}
                          className="accent-[var(--accent)] cursor-pointer"
                        />
                        <input
                          value={rule.name}
                          onChange={(e) => {
                            const next = [...cfRules]
                            next[idx] = { ...rule, name: e.target.value }
                            setCfRules(next)
                            setDirty(true)
                          }}
                          placeholder="规则名称"
                          className="h-8 flex-1 min-w-[140px] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 text-[12px] font-medium text-[var(--text-primary)] focus:border-[var(--accent-border)] focus:outline-none"
                        />
                        <select
                          value={rule.field}
                          onChange={(e) => {
                            const next = [...cfRules]
                            next[idx] = { ...rule, field: e.target.value }
                            setCfRules(next)
                            setDirty(true)
                          }}
                          className="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 text-[11.5px] text-[var(--text-primary)] focus:outline-none"
                        >
                          {FIELD_OPTIONS.map((f) => (
                            <option key={f.value} value={f.value}>{f.label}</option>
                          ))}
                        </select>
                        <select
                          value={rule.action}
                          onChange={(e) => {
                            const next = [...cfRules]
                            next[idx] = { ...rule, action: e.target.value }
                            setCfRules(next)
                            setDirty(true)
                          }}
                          className="h-8 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 text-[11.5px] text-[var(--text-primary)] focus:outline-none"
                        >
                          {ACTION_OPTIONS.map((a) => (
                            <option key={a.value} value={a.value}>{a.label}</option>
                          ))}
                        </select>
                        {(rule.action === 'add' || rule.action === 'subtract') && (
                          <div className="flex items-center gap-1">
                            <input
                              type="number"
                              min={0}
                              max={200}
                              value={rule.score}
                              onChange={(e) => {
                                const next = [...cfRules]
                                next[idx] = { ...rule, score: Number(e.target.value) }
                                setCfRules(next)
                                setDirty(true)
                              }}
                              className="h-8 w-16 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 font-mono-num text-[12px] text-[var(--text-primary)] focus:outline-none"
                            />
                            <span className="text-[11px] text-[var(--text-muted)]">分</span>
                          </div>
                        )}
                        <button
                          type="button"
                          title="删除此规则"
                          onClick={() => {
                            setCfRules((prev) => prev.filter((_, i) => i !== idx))
                            setDirty(true)
                          }}
                          className="flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg text-[var(--text-muted)] hover:bg-[var(--rose-soft)] hover:text-[var(--rose)]"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <div>
                        <input
                          value={rule.values.join(', ')}
                          onChange={(e) => {
                            const tokens = e.target.value
                              .split(/[,，、;；\n]+/)
                              .map((s) => s.trim())
                              .filter(Boolean)
                            const next = [...cfRules]
                            next[idx] = { ...rule, values: tokens }
                            setCfRules(next)
                            setDirty(true)
                          }}
                          placeholder="命中关键词（中英文逗号分隔，如：审计, 财务, CPA）"
                          className="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 text-[11.5px] text-[var(--text-secondary)] focus:border-[var(--accent-border)] focus:outline-none"
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-3 text-[11.5px] text-[var(--text-secondary)]">
              当前规则状态：{cfEnabled ? `已启用（${cfMode === 'override' ? '规则覆盖排序' : '混合加权'}，基准 ${cfBaseScore} 分，展示门槛 ${cfMinScore} 分，生效 ${cfRules.filter((r) => r.enabled).length} 条规则）` : '已关闭（展示全部有效在招岗位）'}
            </div>
          </div>
        )}

        {/* 4. 企业背调 */}
        {section === 'company' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">企业工商背调与风控拦截</h2>
                <p className="text-[12px] text-[var(--text-secondary)]">默认启用免费两层核验（央国企/巨潮A股 + 中小企风控与官网 Logo 探测）</p>
              </div>
              <label className="inline-flex items-center gap-2 text-[12.5px] font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={ccEnabled}
                  onChange={(e) => { setCcEnabled(e.target.checked); setDirty(true) }}
                  className="accent-[var(--accent)]"
                />
                启用背调
              </label>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {ccPresets.map((p) => {
                const selected = ccProvider === p.id
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => { setCcProvider(p.id); setDirty(true) }}
                    className={cn(
                      'rounded-2xl border p-3.5 text-left cursor-pointer',
                      selected
                        ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]'
                        : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] hover:border-[var(--border-strong)]',
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[13px] font-semibold text-[var(--text-primary)]">{p.label}</span>
                      {selected && <Badge tone="signal">当前</Badge>}
                    </div>
                    {p.hint && <p className="mt-1 text-[11px] leading-snug text-[var(--text-muted)]">{p.hint}</p>}
                  </button>
                )
              })}
            </div>

            {ccProvider !== 'free_local' && ccProvider !== 'none' && (
              <div>
                <label className="text-[11.5px] text-[var(--text-muted)]">第三方背调 MCP Token（留空保持不变）</label>
                <input
                  type="password"
                  value={ccApiKey}
                  onChange={(e) => { setCcApiKey(e.target.value); setDirty(true) }}
                  placeholder={data?.company_check?.api_key_masked || '输入 Bearer Token'}
                  className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 font-mono-num text-[12.5px] text-[var(--text-primary)] focus:outline-none"
                />
              </div>
            )}

            <Button
              variant="outline"
              size="sm"
              onClick={async () => {
                try {
                  const res = await api.testCompanyCheck()
                  onToast(res.message || res.error || '背调连通测试完成', res.status === 'ok' ? 'ok' : 'error')
                } catch (err) {
                  onToast(err instanceof Error ? err.message : '背调测试失败', 'error')
                }
              }}
            >
              测试背调引擎连通性
            </Button>
          </div>
        )}

        {/* 5. 通知提醒 */}
        {section === 'notify' && (
          <div className="space-y-4">
            <div>
              <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">消息推送与邮件降级策略</h2>
              <p className="text-[12px] text-[var(--text-secondary)]">优先使用桌面系统原生通知与消息中心，按需开启邮箱降级</p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              {[
                ['app_only', '仅独立 App 通知', '零打扰，纯桌面弹窗与消息流'],
                ['app_first', 'App 优先 + 邮箱兜底', 'App 离线时自动发送每日邮件'],
                ['email_only', '仅邮件简报', '每次同步后发送 HTML 求职简报'],
              ].map(([id, title, hint]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => { setNotifyProvider(id); setDirty(true) }}
                  className={cn(
                    'rounded-2xl border p-3.5 text-left cursor-pointer',
                    notifyProvider === id
                      ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]'
                      : 'border-[var(--border-subtle)] bg-[var(--bg-surface-2)] hover:border-[var(--border-strong)]',
                  )}
                >
                  <div className="text-[13px] font-semibold text-[var(--text-primary)]">{title}</div>
                  <div className="mt-1 text-[11px] text-[var(--text-muted)]">{hint}</div>
                </button>
              ))}
            </div>

            <div>
              <label className="text-[11.5px] text-[var(--text-muted)]">接收简报邮箱</label>
              <input
                type="email"
                value={emailTo}
                onChange={(e) => { setEmailTo(e.target.value); setDirty(true) }}
                placeholder="name@example.com"
                className="mt-1 h-9 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-2)] px-3 text-[12.5px] text-[var(--text-primary)] focus:outline-none"
              />
            </div>

            <Button
              variant="outline"
              size="sm"
              onClick={async () => {
                try {
                  const res = await api.testEmail()
                  onToast(res.error ? res.error : '测试邮件已发出', res.status === 'ok' ? 'ok' : 'error')
                } catch (err) {
                  onToast(err instanceof Error ? err.message : '邮件测试失败', 'error')
                }
              }}
            >
              <Mail className="h-3.5 w-3.5" />
              发送测试邮件
            </Button>
          </div>
        )}

        {/* 6. 云端中继（Cloudflare 端到端加密 · 手机异地同步） */}
        {section === 'relay' && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">
                  Cloudflare 零知识端到端加密中继（手机异地审阅）
                </h2>
                <p className="text-[12px] text-[var(--text-secondary)]">
                  本地 AES-GCM 加密后仅上传精简岗位摘要至你的私有 Cloudflare Worker 域名，手机端输入相同账户名与口令即可解密获取岗位并回传审阅指令
                </p>
              </div>
              <Badge tone={relayEnabled ? 'pass' : 'neutral'}>
                {relayEnabled ? '加密中继已开启' : '未开启'}
              </Badge>
            </div>

            <label className="flex items-center justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 py-3 cursor-pointer">
              <div>
                <div className="text-[13px] font-semibold text-[var(--text-primary)]">启用端到端加密云中继</div>
                <div className="text-[11.5px] text-[var(--text-secondary)]">
                  开启后可在「今日脉络」或下方按钮一键将待审岗位加密同步至手机端
                </div>
              </div>
              <input
                type="checkbox"
                checked={relayEnabled}
                onChange={(e) => {
                  setRelayEnabled(e.target.checked)
                  setDirty(true)
                }}
                className="h-4 w-4 accent-[var(--accent)]"
              />
            </label>

            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
              <label className="space-y-1 text-[12px]">
                <span className="font-medium text-[var(--text-primary)]">中继服务模式</span>
                <select
                  value={relayProvider}
                  onChange={(e) => {
                    setRelayProvider(e.target.value)
                    setDirty(true)
                  }}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 text-[12.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                >
                  <option value="cloudflare_worker">Cloudflare Workers 私有中继（推荐）</option>
                  <option value="local_stub">本机回环测试模式（local_stub）</option>
                </select>
              </label>

              <label className="space-y-1 text-[12px]">
                <span className="font-medium text-[var(--text-primary)]">云端密文自动销毁天数（TTL）</span>
                <input
                  type="number"
                  min={1}
                  max={30}
                  value={relayTtlDays}
                  onChange={(e) => {
                    setRelayTtlDays(Number(e.target.value) || 7)
                    setDirty(true)
                  }}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 text-[12.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                />
              </label>

              <label className="space-y-1 text-[12px] sm:col-span-2">
                <span className="font-medium text-[var(--text-primary)]">Cloudflare 指定域名（Endpoint URL）</span>
                <input
                  type="url"
                  value={relayEndpoint}
                  placeholder="例如：https://your-relay.workers.dev"
                  onChange={(e) => {
                    setRelayEndpoint(e.target.value)
                    setDirty(true)
                  }}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 text-[12.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                />
              </label>

              <label className="space-y-1 text-[12px]">
                <span className="font-medium text-[var(--text-primary)]">登录账户名 / 配对 ID（Pairing ID）</span>
                <input
                  type="text"
                  value={relayPairingId}
                  placeholder="电脑端与手机端填写一致的独立账户名"
                  onChange={(e) => {
                    setRelayPairingId(e.target.value)
                    setDirty(true)
                  }}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 text-[12.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                />
                <span className="block text-[10.5px] text-[var(--text-muted)]">
                  账户名全网独立唯一：首次绑定后不可被其他密码重复使用，保存时自动校验。
                </span>
              </label>

              <label className="space-y-1 text-[12px]">
                <div className="flex items-center justify-between">
                  <span className="font-medium text-[var(--text-primary)]">端到端加密密码（仅存本机 .env）</span>
                  {data?.cloud_relay?.relay_secret_set && (
                    <span className="font-mono text-[10.5px] text-emerald-600 dark:text-emerald-400">
                      已设置 {data.cloud_relay.relay_secret_masked}
                    </span>
                  )}
                </div>
                <input
                  type="password"
                  value={relaySecretInput}
                  placeholder={data?.cloud_relay?.relay_secret_set ? '留空保持原密码，输入则更新' : '输入强密码（手机端需填相同密码解密）'}
                  onChange={(e) => {
                    setRelaySecretInput(e.target.value)
                    setDirty(true)
                  }}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-3 py-2 text-[12.5px] text-[var(--text-primary)] outline-none focus:border-[var(--accent)]"
                />
              </label>
            </div>

            <label className="inline-flex items-center gap-2 text-[12px] text-[var(--text-secondary)] cursor-pointer select-none">
              <input
                type="checkbox"
                checked={relayFallbackEmail}
                onChange={(e) => {
                  setRelayFallbackEmail(e.target.checked)
                  setDirty(true)
                }}
                className="accent-[var(--accent)]"
              />
              云端中继不可达时自动回退为邮件简报提醒
            </label>

            <div className="flex flex-wrap items-center gap-2.5 border-t border-[var(--border-subtle)] pt-3.5">
              <Button
                variant="signal"
                size="sm"
                disabled={relayBusy !== null}
                onClick={async () => {
                  if (dirty) {
                    const ok = await handleSave()
                    if (!ok) return
                  }
                  setRelayBusy('push')
                  try {
                    const res = await api.pushRelay(20)
                    if (res.error) {
                      onToast(res.error, 'error')
                    } else {
                      onToast(`已加密推送 ${res.pushed_count ?? 0} 份待审岗位至云端中继`, 'ok')
                    }
                  } catch (err) {
                    onToast(err instanceof Error ? err.message : '推送云端中继失败', 'error')
                  } finally {
                    setRelayBusy(null)
                  }
                }}
              >
                <UploadCloud className="h-3.5 w-3.5" />
                {relayBusy === 'push' ? '加密推送中...' : '立即加密推送至云端'}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={relayBusy !== null}
                onClick={async () => {
                  setRelayBusy('pull')
                  try {
                    const res = await api.pullRelay()
                    if (res.error) {
                      onToast(res.error, 'error')
                    } else {
                      onToast(`已拉取并应用 ${res.applied_count ?? 0} 条手机端审阅决策`, 'ok')
                    }
                  } catch (err) {
                    onToast(err instanceof Error ? err.message : '拉取手机端指令失败', 'error')
                  } finally {
                    setRelayBusy(null)
                  }
                }}
              >
                <DownloadCloud className="h-3.5 w-3.5" />
                {relayBusy === 'pull' ? '拉取中...' : '拉取手机端审阅结果'}
              </Button>
            </div>
          </div>
        )}

        {/* 7. 外观主题 */}
        {section === 'appearance' && (
          <div className="space-y-5">
            <div>
              <h2 className="text-[16px] font-semibold text-[var(--text-primary)]">空间毛玻璃明暗极性与配色矩阵</h2>
              <p className="text-[12px] text-[var(--text-secondary)]">
                支持深浅双极性 × 4 套高对比克制色板实时折射切换，立即持久化至本地偏好
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <button
                type="button"
                onClick={() => onThemeChange('light')}
                className={cn(
                  'rounded-2xl border p-4 text-left cursor-pointer bg-[#EEF4FB] text-[#0F172A]',
                  theme === 'light' ? 'border-[var(--accent)] ring-2 ring-[var(--accent)]/30' : 'border-slate-300',
                )}
              >
                <div className="flex items-center justify-between">
                  <span className="text-[14px] font-semibold">浅色制图空间</span>
                  {theme === 'light' && <CheckCircle2 className="h-4 w-4 text-[var(--accent)]" />}
                </div>
                <p className="mt-1 text-[11.5px] text-[#475569]">透亮 3 阶磨砂玻璃 + 顶部 1px 镜面内高光</p>
                <div className="mt-3 flex items-center gap-2 rounded-xl border border-slate-900/10 bg-white/85 p-2.5">
                  <span className="h-2.5 w-10 rounded-full bg-[#1E5FE8]" />
                  <span className="h-2.5 w-6 rounded-full bg-[#161B24]" />
                  <span className="h-2.5 w-4 rounded-full bg-[#FF8A00]" />
                </div>
              </button>

              <button
                type="button"
                onClick={() => onThemeChange('dark')}
                className={cn(
                  'rounded-2xl border p-4 text-left cursor-pointer bg-[#0B101B] text-[#F1F5F9]',
                  theme === 'dark' ? 'border-[var(--accent)] ring-2 ring-[var(--accent)]/30' : 'border-white/15',
                )}
              >
                <div className="flex items-center justify-between">
                  <span className="text-[14px] font-semibold">深色矿石空间</span>
                  {theme === 'dark' && <CheckCircle2 className="h-4 w-4 text-[var(--accent)]" />}
                </div>
                <p className="mt-1 text-[11.5px] text-[#94A3B8]">沉稳深邃石墨玻璃 + 柔和光场折射景深</p>
                <div className="mt-3 flex items-center gap-2 rounded-xl border border-white/10 bg-[#141B2B] p-2.5">
                  <span className="h-2.5 w-10 rounded-full bg-[#4F8BFF]" />
                  <span className="h-2.5 w-6 rounded-full bg-[#10B981]" />
                  <span className="h-2.5 w-4 rounded-full bg-[#FF9F2E]" />
                </div>
              </button>
            </div>

            {onPaletteChange && (
              <div className="space-y-2.5">
                <h3 className="text-[13px] font-semibold text-[var(--text-primary)]">空间色系搭配方案</h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {PALETTE_OPTIONS.map((opt) => {
                    const active = palette === opt.id
                    const dots = theme === 'dark' ? opt.swatchesDark : opt.swatchesLight
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => onPaletteChange(opt.id)}
                        className={cn(
                          'flex items-center justify-between rounded-2xl border px-4 py-3 text-left cursor-pointer transition-colors',
                          active
                            ? 'border-[var(--accent)] bg-[var(--accent-soft)] ring-1 ring-[var(--accent)]/30'
                            : 'border-[var(--border-subtle)] bg-[var(--bg-surface-1)] hover:border-[var(--border-strong)]',
                        )}
                      >
                        <div className="min-w-0 pr-3">
                          <div className="flex items-center gap-2">
                            <span className="text-[13px] font-semibold text-[var(--text-primary)]">{opt.name}</span>
                            {active && <CheckCircle2 className="h-3.5 w-3.5 text-[var(--accent)]" />}
                          </div>
                          <p className="mt-0.5 truncate text-[11px] text-[var(--text-secondary)]">{opt.subtitle}</p>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1.5">
                          {dots.map((hex, idx) => (
                            <span
                              key={idx}
                              className="h-3 w-3 rounded-full ring-1 ring-black/10"
                              style={{ backgroundColor: hex }}
                            />
                          ))}
                        </div>
                      </button>
                    )
                  })}
                </div>
              </div>
            )}

            {/* 开屏动画（方案 C）背景颜色配置 */}
            <div className="space-y-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                    开屏动画背景配色（方案 C · 瑞士极简光感）
                  </h3>
                  <p className="mt-0.5 text-[11.5px] text-[var(--text-secondary)]">
                    下次启动桌面端时生效，支持与当前外观主题联动或自主搭配颜色
                  </p>
                </div>
                <label className="inline-flex cursor-pointer items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-[12px] font-medium text-[var(--text-primary)] select-none">
                  <input
                    type="checkbox"
                    checked={splashCfg.mode === 'sync'}
                    onChange={(e) => {
                      if (e.target.checked) {
                        updateSplashCfg(deriveSyncSplashTheme(theme, palette), '开屏背景已设为与软件内部外观配色一致')
                      } else {
                        updateSplashCfg(
                          { ...splashCfg, mode: 'custom' },
                          '已切换为自主搭配开屏背景颜色',
                        )
                      }
                    }}
                    className="h-3.5 w-3.5 accent-[var(--accent)]"
                  />
                  <span>与软件内部配色保持一致</span>
                </label>
              </div>

              {/* 实时迷你开屏预览 */}
              <div
                className="relative flex items-center justify-between overflow-hidden rounded-xl border border-[var(--border-subtle)] px-5 py-4"
                style={{
                  background: `radial-gradient(circle at 40% 35%, ${splashCfg.bgStart} 0%, ${splashCfg.bgEnd} 100%)`,
                  color: splashCfg.textMode === 'light' ? '#F8FAFC' : '#0F172A',
                }}
              >
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#121317] text-[13px] font-black text-white shadow-sm">
                    N<span className="ml-0.5 inline-block h-1.5 w-1.5 rounded-full bg-[#FF5E1A]" />
                  </div>
                  <div>
                    <div className="text-[14px] font-bold tracking-wider">下一站 · NextStop</div>
                    <div
                      className="text-[10.5px]"
                      style={{ color: splashCfg.textMode === 'light' ? '#94A3B8' : '#64748B' }}
                    >
                      100% 本地 SQLite 隐私优先 · 方案 C 开屏预览
                    </div>
                  </div>
                </div>
                <span
                  className="rounded-full px-2.5 py-1 text-[10.5px] font-medium"
                  style={{
                    backgroundColor: splashCfg.textMode === 'light' ? 'rgba(255,255,255,0.1)' : 'rgba(15,23,42,0.06)',
                  }}
                >
                  {splashCfg.mode === 'sync' ? '已自动同步当前主题' : '自定义配色'}
                </span>
                <div
                  className="absolute inset-x-0 bottom-0 h-[3px]"
                  style={{ background: `linear-gradient(90deg, ${splashCfg.accent}, #FF5E1A)` }}
                />
              </div>

              {/* 仅当未勾选“与软件内部配色一致”时，显示第二种自主配色配置 */}
              {splashCfg.mode === 'custom' && (
                <div className="space-y-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[11.5px] font-medium text-[var(--text-secondary)]">推荐搭配：</span>
                    {SPLASH_CUSTOM_PRESETS.map((preset) => (
                      <button
                        key={preset.id}
                        type="button"
                        onClick={() =>
                          updateSplashCfg(
                            {
                              mode: 'custom',
                              bgStart: preset.bgStart,
                              bgEnd: preset.bgEnd,
                              accent: preset.accent,
                              textMode: preset.textMode,
                            },
                            `已应用开屏配色「${preset.name}」`,
                          )
                        }
                        className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2.5 py-1 text-[11.5px] text-[var(--text-primary)] hover:border-[var(--accent-border)]"
                      >
                        <span
                          className="h-3 w-3 rounded-full ring-1 ring-black/15"
                          style={{ background: `linear-gradient(135deg, ${preset.bgStart}, ${preset.bgEnd})` }}
                        />
                        {preset.name}
                      </button>
                    ))}
                  </div>

                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <label className="flex flex-col gap-1 text-[11.5px] text-[var(--text-secondary)]">
                      <span>中心背景色</span>
                      <div className="flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 py-1">
                        <input
                          type="color"
                          value={splashCfg.bgStart}
                          onChange={(e) => updateSplashCfg({ ...splashCfg, mode: 'custom', bgStart: e.target.value })}
                          className="h-5 w-6 cursor-pointer border-0 bg-transparent p-0"
                        />
                        <span className="font-mono text-[11px] text-[var(--text-primary)]">{splashCfg.bgStart}</span>
                      </div>
                    </label>
                    <label className="flex flex-col gap-1 text-[11.5px] text-[var(--text-secondary)]">
                      <span>边缘渐变色</span>
                      <div className="flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 py-1">
                        <input
                          type="color"
                          value={splashCfg.bgEnd}
                          onChange={(e) => updateSplashCfg({ ...splashCfg, mode: 'custom', bgEnd: e.target.value })}
                          className="h-5 w-6 cursor-pointer border-0 bg-transparent p-0"
                        />
                        <span className="font-mono text-[11px] text-[var(--text-primary)]">{splashCfg.bgEnd}</span>
                      </div>
                    </label>
                    <label className="flex flex-col gap-1 text-[11.5px] text-[var(--text-secondary)]">
                      <span>光条点缀色</span>
                      <div className="flex items-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 py-1">
                        <input
                          type="color"
                          value={splashCfg.accent}
                          onChange={(e) => updateSplashCfg({ ...splashCfg, mode: 'custom', accent: e.target.value })}
                          className="h-5 w-6 cursor-pointer border-0 bg-transparent p-0"
                        />
                        <span className="font-mono text-[11px] text-[var(--text-primary)]">{splashCfg.accent}</span>
                      </div>
                    </label>
                    <label className="flex flex-col gap-1 text-[11.5px] text-[var(--text-secondary)]">
                      <span>文字对比极性</span>
                      <select
                        value={splashCfg.textMode}
                        onChange={(e) =>
                          updateSplashCfg({
                            ...splashCfg,
                            mode: 'custom',
                            textMode: e.target.value === 'light' ? 'light' : 'dark',
                          })
                        }
                        className="h-[30px] rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-2 text-[11.5px] text-[var(--text-primary)] outline-none"
                      >
                        <option value="dark">深色文字（浅背景）</option>
                        <option value="light">浅色文字（深背景）</option>
                      </select>
                    </label>
                  </div>
                </div>
              )}
            </div>

            {(onOpenOnboarding || onResetClosePref) && (
              <div className="flex flex-wrap items-center gap-2.5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 py-3">
                {onOpenOnboarding && (
                  <Button variant="ghost" size="sm" onClick={onOpenOnboarding}>
                    重新体验初始化欢迎引导
                  </Button>
                )}
                {onResetClosePref && (
                  <Button variant="ghost" size="sm" onClick={onResetClosePref}>
                    重置关闭窗口时托盘/退出询问
                  </Button>
                )}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Bottom Floating Save Bar */}
      <div
        className="reveal-block flex w-full items-center justify-between rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-5 py-3 shrink-0"
        style={{ animationDelay: '120ms' }}
      >
        <span className="text-[12px] text-[var(--text-secondary)]">
          {dirty ? '有未保存的本地配置修改' : '当前配置已与本机 YAML / .env 同步'}
        </span>
        <Button variant="signal" size="sm" disabled={saving} onClick={() => void handleSave()}>
          <Save className="h-3.5 w-3.5" />
          {saving ? '保存中...' : '保存本地配置'}
        </Button>
      </div>
    </div>
  )
}
