import { api } from '@/api/http'

export interface GatewayModelOption {
  value: string
  key?: string
  label: string
  model: string
  available: boolean
  disabled_reason?: string | null
}

export interface GatewayModelsPayload {
  airgap_mode: boolean
  pii_masking: boolean
  models: GatewayModelOption[]
}

const FALLBACK: GatewayModelsPayload = {
  airgap_mode: false,
  pii_masking: true,
  models: [
    {
      value: 'auto_route',
      label: '智能安全双路由（推荐）',
      model: 'auto',
      available: true,
      disabled_reason: null,
    },
    {
      value: 'local',
      label: '本地私有模型',
      model: 'local',
      available: true,
      disabled_reason: null,
    },
    {
      value: 'cloud',
      label: '外部受控云端模型',
      model: 'cloud',
      available: true,
      disabled_reason: null,
    },
  ],
}

let cache: Promise<GatewayModelsPayload> | null = null

export function loadGatewayModels(force = false): Promise<GatewayModelsPayload> {
  if (!cache || force) {
    cache = api<GatewayModelsPayload>('/api/v1/gateway/models').catch(() => FALLBACK)
  }
  return cache
}

/** 兼容历史取值 local_vllm / cloud_api */
export function normalizeModelValue(value?: string | null): string {
  if (value === 'local_vllm') return 'local'
  if (value === 'cloud_api') return 'cloud'
  return value || 'auto_route'
}

export function modelOptionLabel(m: GatewayModelOption): string {
  return m.available ? m.label : `${m.label}（${m.disabled_reason || '不可用'}）`
}
