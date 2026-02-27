import { createRouter, createWebHistory } from 'vue-router'
import ChatPage from '../components/ChatPage.vue'
import KnowledgePage from '../components/KnowledgePage.vue'
import SystemMonitoring from '../components/SystemMonitoring.vue'
import LoginView from '../components/LoginView.vue'
import { useAuthStore } from '../stores/auth'

const routes = [
  {
    path: '/',
    redirect: '/chat'
  },
  {
    path: '/login',
    name: 'Login',
    component: LoginView,
    meta: { requiresAuth: false }
  },
  {
    path: '/chat',
    name: 'Chat',
    component: ChatPage,
    meta: { requiresAuth: true }
  },
  {
    path: '/chat-test',
    name: 'ChatTest',
    component: () => import('../components/ChatPageTest.vue'),
    meta: { requiresAuth: true }
  },
  {
    path: '/knowledge',
    name: 'Knowledge',
    component: KnowledgePage,
    meta: { requiresAuth: true }
  },
  {
    path: '/monitoring',
    name: 'Monitoring',
    component: SystemMonitoring,
    meta: { requiresAuth: true }
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

// 路由守卫
router.beforeEach(async (to, from, next) => {
  try {
    const authStore = useAuthStore()
    
    // 如果正在初始化，等待初始化完成（最多等待3秒）
    if (authStore.initializing) {
      const timeoutPromise = new Promise((resolve) => {
        setTimeout(() => {
          console.warn('路由守卫: 初始化超时，继续执行')
          authStore.initializing = false  // 强制结束初始化
          resolve(null)
        }, 3000)  // 3秒超时
      })
      
      try {
        await Promise.race([
          authStore.initAuth(),
          timeoutPromise
        ])
      } catch (err) {
        console.warn('路由守卫: 初始化出错，继续执行:', err)
        authStore.initializing = false
      }
    }
    
    // 检查认证状态
    const isAuth = authStore.isAuthenticated()
    const debugInfo = {
      path: to.path,
      requiresAuth: to.meta.requiresAuth,
      isAuthenticated: isAuth,
      hasToken: !!authStore.token,
      hasUser: !!authStore.user,
      initializing: authStore.initializing,
      tokenValue: authStore.token ? authStore.token.substring(0, 20) + '...' : null,
      userValue: authStore.user ? authStore.user.username : null
    }
    console.log('路由守卫检查:', debugInfo)
    
    if (to.meta.requiresAuth && !isAuth) {
      console.log('路由守卫: 未认证，跳转到登录页')
      next('/login')
    } else if (to.path === '/login' && isAuth) {
      console.log('路由守卫: 已登录，跳转到聊天页')
      next('/chat')
    } else {
      console.log('路由守卫: 允许访问', to.path)
      next()
    }
  } catch (err) {
    console.error('路由守卫错误:', err)
    // 出错时也允许继续，避免阻塞
    next()
  }
})

export default router



