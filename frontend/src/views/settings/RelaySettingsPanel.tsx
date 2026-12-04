import { DownloadCloud, UploadCloud } from 'lucide-react'
import { api, type AppSettingsPayload } from '../../lib/api'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'

interface RelaySettingsPanelProps {
  data: AppSettingsPayload | null
  relayEnabled: boolean
  setRelayEnabled: (v: boolean) => void
  relayProvider: string
  setRelayProvider: (v: string) => void
  relayEndpoint: string
  setRelayEndpoint: (v: string) => void
  relayPairingId: string
  setRelayPairingId: (v: string) => void
  relaySecretInput: string
  setRelaySecretInput: (v: string) => void
  relayTtlDays: number
  setRelayTtlDays: (v: number) => void
  relayFallbackEmail: boolean
  setRelayFallbackEmail: (v: boolean) => void
  relayBusy: 'push' | 'pull' | null
  setRelayBusy: (v: 'push' | 'pull' | null) => void
  dirty: boolean
  setDirty: (v: boolean) => void
  handleSave: () => Promise<boolean>
  onToast: (text: string, tone?: 'ok' | 'error' | 'info') => void
}

export function RelaySettingsPanel({
  data,
  relayEnabled,
  setRelayEnabled,
  relayProvider,
  setRelayProvider,
  relayEndpoint,
  setRelayEndpoint,
  relayPairingId,
  setRelayPairingId,
  relaySecretInput,
  setRelaySecretInput,
  relayTtlDays,
  setRelayTtlDays,
  relayFallbackEmail,
  setRelayFallbackEmail,
  relayBusy,
  setRelayBusy,
  dirty,
  setDirty,
  handleSave,
  onToast,
}: RelaySettingsPanelProps) {
  return (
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
        <Badge tone={relayEnabled ? 'pass' : 'neutral'}>{relayEnabled ? '加密中继已开启' : '未开启'}</Badge>
      </div>

      <label className="flex cursor-pointer items-center justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-1)] px-4 py-3">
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

      <label className="inline-flex cursor-pointer select-none items-center gap-2 text-[12px] text-[var(--text-secondary)]">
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
              if (res.error) onToast(res.error, 'error')
              else onToast(`已加密推送 ${res.pushed_count ?? 0} 份待审岗位至云端中继`, 'ok')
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
              if (res.error) onToast(res.error, 'error')
              else onToast(`已拉取并应用 ${res.applied_count ?? 0} 条手机端审阅决策`, 'ok')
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
  )
}
