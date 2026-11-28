import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { api, getToken, setToken } from '@/api/http'
import type { UserInfo } from '@/api/types'

export const useAuthStore = defineStore('auth', () => {
  const token = ref(getToken())
  const user = ref<UserInfo | null>(null)
  const loading = ref(false)

  const isLoggedIn = computed(() => Boolean(token.value))
  const views = computed(() => user.value?.views || [])
  const isAdmin = computed(() => ['platform_admin', 'dept_admin'].includes(user.value?.role || ''))
  const isDeveloper = computed(() =>
    ['platform_admin', 'developer', 'dept_admin'].includes(user.value?.role || ''),
  )

  function apply(data: { token: string; user: UserInfo }) {
    token.value = data.token
    user.value = data.user
    setToken(data.token)
    localStorage.setItem('lingshu_user', JSON.stringify(data.user))
  }

  async function login(username: string, password: string) {
    loading.value = true
    try {
      const data = await api<{ token: string; user: UserInfo }>('/api/v1/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      })
      apply(data)
    } finally {
      loading.value = false
    }
  }

  async function switchMock(username: string) {
    loading.value = true
    try {
      const data = await api<{ token: string; user: UserInfo }>('/api/v1/auth/switch-mock', {
        method: 'POST',
        body: JSON.stringify({ username, password: '' }),
      })
      apply(data)
    } finally {
      loading.value = false
    }
  }

  async function fetchMe() {
    if (!token.value) return null
    const data = await api<UserInfo>('/api/v1/auth/me')
    user.value = { ...data, views: data.views || user.value?.views || [] }
    localStorage.setItem('lingshu_user', JSON.stringify(user.value))
    return user.value
  }

  function restore() {
    const cached = localStorage.getItem('lingshu_user')
    if (cached && !user.value) {
      try {
        user.value = JSON.parse(cached)
      } catch {
        user.value = null
      }
    }
  }

  function logout() {
    token.value = ''
    user.value = null
    setToken('')
    localStorage.removeItem('lingshu_user')
  }

  return {
    token,
    user,
    loading,
    isLoggedIn,
    views,
    isAdmin,
    isDeveloper,
    login,
    switchMock,
    fetchMe,
    restore,
    logout,
  }
})
