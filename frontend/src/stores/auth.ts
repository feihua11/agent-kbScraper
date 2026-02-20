import { defineStore } from 'pinia'
import { ref } from 'vue'
import { login, register, getMe, logout } from '../api/auth'

export interface User {
  user_id: string
  username: string
  dept?: string
  role: string
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const token = ref<string | null>(localStorage.getItem('token'))
  const loading = ref(false)
  const initializing = ref(true)  // 添加初始化状态

  // 初始化时从token恢复用户信息
  async function initAuth() {
    if (initializing.value === false) {
      return  // 已经初始化过了
    }
    
    console.log('Auth初始化开始, token存在:', !!token.value)
    
    if (token.value) {
      try {
        console.log('Auth初始化: 开始调用 getMe()')
        const userData = await getMe()
        user.value = userData
        console.log('Auth初始化成功:', userData.username)
      } catch (error) {
        console.warn('Auth初始化失败，token可能无效:', error)
        const err = error || {}
        if (err.code === 'ECONNABORTED' || err.message?.includes('timeout')) {
          console.error('Auth初始化: 请求超时')
        }
        // token无效，清除
        token.value = null
        user.value = null
        localStorage.removeItem('token')
      }
    } else {
      console.log('Auth初始化: 无token')
    }
    initializing.value = false
    console.log('Auth初始化完成')
  }

  // 立即执行初始化（异步，不阻塞）
  initAuth()

  async function loginUser(username: string, password: string) {
    loading.value = true
    try {
      console.log('authStore.loginUser: 开始调用 login API')
      const response = await login(username, password)
      console.log('authStore.loginUser: API 响应:', response)
      
      // 设置 token 和 user
      token.value = response.access_token
      user.value = response.user
      localStorage.setItem('token', response.access_token)
      
      // 登录成功后，确保初始化状态为false
      initializing.value = false
      
      console.log('authStore.loginUser: 登录成功')
      console.log('  - Token:', token.value ? '已设置' : '未设置')
      console.log('  - User:', user.value)
      console.log('  - Initializing:', initializing.value)
      console.log('  - isAuthenticated():', isAuthenticated())
      
      return response
    } catch (error) {
      console.error('authStore.loginUser: 登录失败', error)
      throw error
    } finally {
      loading.value = false
    }
  }

  async function registerUser(username: string, password: string, dept?: string) {
    loading.value = true
    try {
      const userData = await register(username, password, dept)
      return userData
    } catch (error) {
      throw error
    } finally {
      loading.value = false
    }
  }

  async function fetchUser() {
    if (!token.value) return
    try {
      const userData = await getMe()
      user.value = userData
      return userData
    } catch (error) {
      // token无效，清除
      token.value = null
      user.value = null
      localStorage.removeItem('token')
      throw error
    }
  }

  async function logoutUser() {
    try {
      await logout()
    } catch (error) {
      console.error('登出失败:', error)
      // 即使API调用失败，也清除本地状态
    } finally {
      token.value = null
      user.value = null
      localStorage.removeItem('token')
      // 重置初始化状态，以便下次登录时重新初始化
      initializing.value = true
    }
  }

  const isAuthenticated = () => {
    // 如果有token和user，说明已认证
    const hasAuth = !!token.value && !!user.value
    console.log('isAuthenticated检查:', {
      hasToken: !!token.value,
      hasUser: !!user.value,
      initializing: initializing.value,
      result: hasAuth
    })
    return hasAuth
  }

  return {
    user,
    token,
    loading,
    initializing,
    loginUser,
    registerUser,
    fetchUser,
    logoutUser,
    isAuthenticated,
    initAuth
  }
})

