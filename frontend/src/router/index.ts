import { createRouter, createWebHistory } from 'vue-router'
import ChatPage from '../components/ChatPage.vue'
import KnowledgePage from '../components/KnowledgePage.vue'

const routes = [
  {
    path: '/',
    redirect: '/chat'
  },
  {
    path: '/chat',
    name: 'Chat',
    component: ChatPage
  },
  {
    path: '/knowledge',
    name: 'Knowledge',
    component: KnowledgePage
  }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

export default router

