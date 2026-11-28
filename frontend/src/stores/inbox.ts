import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '@/api/http'

interface UnreadPayload {
  total: number
  by_category: Record<string, number>
  market_review: number
  de_approval: number
  market_result: number
  market_result_approved: number
  market_result_rejected: number
}

export const useInboxStore = defineStore('inbox', () => {
  const total = ref(0)
  const byCategory = ref<Record<string, number>>({})
  const resultApproved = ref(0)
  const resultRejected = ref(0)
  const loaded = ref(false)
  let timer: ReturnType<typeof setInterval> | null = null

  const marketReview = computed(() => byCategory.value.market_review || 0)
  const deApproval = computed(() => byCategory.value.de_approval || 0)
  const marketResult = computed(() => byCategory.value.market_result || 0)
  const hasHighPriority = computed(() => marketReview.value > 0 || deApproval.value > 0)
  const badgeText = computed(() => (total.value > 99 ? '99+' : String(total.value)))

  async function refresh() {
    try {
      const data = await api<UnreadPayload>('/api/v1/inbox/unread-count')
      total.value = data.total || 0
      byCategory.value = data.by_category || {}
      resultApproved.value = data.market_result_approved || 0
      resultRejected.value = data.market_result_rejected || 0
      loaded.value = true
    } catch {
      // 静默失败，不打断主流程
    }
  }

  function startPolling(intervalMs = 45000) {
    stopPolling()
    timer = setInterval(refresh, intervalMs)
  }

  function stopPolling() {
    if (timer) {
      clearInterval(timer)
      timer = null
    }
  }

  function reset() {
    stopPolling()
    total.value = 0
    byCategory.value = {}
    resultApproved.value = 0
    resultRejected.value = 0
    loaded.value = false
  }

  return {
    total,
    byCategory,
    resultApproved,
    resultRejected,
    loaded,
    marketReview,
    deApproval,
    marketResult,
    hasHighPriority,
    badgeText,
    refresh,
    startPolling,
    stopPolling,
    reset,
  }
})
