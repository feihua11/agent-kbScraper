import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useChatStore = defineStore('chat', () => {
  const messages = ref([])
  const sessionId = ref(null)
  const loading = ref(false)
  const activeRequestId = ref(null)
  const route = ref(null)
  const intent = ref(null)
  const citations = ref([])
  const graph = ref(null)
  const debug = ref(null)
  const clarifyingQuestion = ref(null)
  const clarifyOptions = ref([])

  function addMessage(message) {
    if (!message.id) {
      message.id = Date.now() + Math.random()
    }
    messages.value.push(message)
  }

  function updateLastMessage(updates) {
    if (messages.value.length > 0) {
      const lastMessage = messages.value[messages.value.length - 1]
      Object.assign(lastMessage, updates)
    }
  }

  function clearMessages() {
    messages.value = []
  }

  function setLoading(value) {
    loading.value = value
  }

  function setRoute(value) {
    route.value = value
  }

  function setIntent(value) {
    intent.value = value
  }

  function setCitations(value) {
    citations.value = value
  }

  function setGraph(value) {
    graph.value = value
  }

  function setDebug(value) {
    debug.value = value
  }

  function setClarifying(question, options = []) {
    clarifyingQuestion.value = question
    clarifyOptions.value = options
  }

  function clearClarifying() {
    clarifyingQuestion.value = null
    clarifyOptions.value = []
  }

  return {
    messages,
    sessionId,
    loading,
    activeRequestId,
    route,
    intent,
    citations,
    graph,
    debug,
    clarifyingQuestion,
    clarifyOptions,
    addMessage,
    updateLastMessage,
    clearMessages,
    setLoading,
    setRoute,
    setIntent,
    setCitations,
    setGraph,
    setDebug,
    setClarifying,
    clearClarifying
  }
})
