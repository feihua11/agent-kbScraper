import axios from 'axios'

const API_BASE = '/api'

// 创建axios实例，自动添加token
const apiClient = axios.create({
  baseURL: API_BASE,
  headers: {
    'Content-Type': 'application/json'
  },
  timeout: 10000  // 10秒超时
})

// 请求拦截器：自动添加token
apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截器：处理401错误
apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      // token过期或无效，清除并跳转登录
      localStorage.removeItem('token')
      window.location.href = '/login'
    }
    return Promise.reject(error)
  }
)

// 导出apiClient供其他模块使用
export default apiClient

export interface LoginRequest {
  username: string
  password: string
}

export interface RegisterRequest {
  username: string
  password: string
  dept?: string
}

export interface User {
  user_id: string
  username: string
  dept?: string
  role: string
}

export interface LoginResponse {
  access_token: string
  token_type: string
  user: User
}

export async function login(username: string, password: string): Promise<LoginResponse> {
  console.log('API login: 发送请求到 /auth/login', { username })
  try {
    const response = await apiClient.post<LoginResponse>('/auth/login', {
      username,
      password
    })
    console.log('API login: 请求成功', response.data)
    return response.data
  } catch (error) {
    console.error('API login: 请求失败', error)
    throw error
  }
}

export async function register(username: string, password: string, dept?: string): Promise<User> {
  const response = await apiClient.post<User>('/auth/register', {
    username,
    password,
    dept
  })
  return response.data
}

export async function getMe(): Promise<User> {
  const response = await apiClient.get<User>('/auth/me')
  return response.data
}

export async function logout(): Promise<void> {
  await apiClient.post('/auth/logout')
}

