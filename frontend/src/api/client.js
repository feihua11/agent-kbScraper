const API_BASE = '/api'

// 获取token用于SSE请求
function getAuthToken() {
  return localStorage.getItem('token')
}

/**
 * 流式问答 API（支持会话记忆）
 */
export function askStream(query, options = {}) {
  const {
    sessionId,
    mode = 'auto',
    debug = false,
    slots,
    onMeta,
    onDelta,
    onCitations,
    onGraph,
    onDebug,
    onDone,
    onError
  } = options

  const params = new URLSearchParams({
    query,
    mode,
    debug: debug.toString()
  })

  if (sessionId) params.append('session_id', sessionId)
  if (slots && Object.keys(slots).length > 0) {
    try {
      params.append('slots', encodeURIComponent(JSON.stringify(slots)))
    } catch (e) {
      console.warn('序列化 slots 失败，将忽略 slots 参数', e)
    }
  }

  // SSE需要手动添加token（EventSource不支持自定义header）
  const token = getAuthToken()
  if (token) {
    params.append('token', token)  // 注意：后端需要支持从query参数读取token
  }

  const eventSource = new EventSource(`${API_BASE}/ask/stream?${params}`)

  eventSource.addEventListener('meta', (e) => {
    if (onMeta) onMeta(e.data)
  })

  eventSource.addEventListener('delta', (e) => {
    console.log('SSE delta 事件:', e.data)
    if (onDelta) onDelta(e.data)
  })

  eventSource.addEventListener('citations', (e) => {
    try {
      const citations = JSON.parse(e.data)
      if (onCitations) onCitations(citations)
    } catch (err) {
      console.error('解析 citations 失败:', err)
    }
  })

  eventSource.addEventListener('graph', (e) => {
    try {
      const graph = JSON.parse(e.data)
      if (onGraph) onGraph(graph)
    } catch (err) {
      console.error('解析 graph 失败:', err)
    }
  })

  eventSource.addEventListener('debug', (e) => {
    try {
      const debug = JSON.parse(e.data)
      if (onDebug) onDebug(debug)
    } catch (err) {
      console.error('解析 debug 失败:', err)
    }
  })

  eventSource.addEventListener('done', (e) => {
    eventSource.close()
    if (onDone) {
      try {
        const data = JSON.parse(e.data)
        onDone(data)
      } catch (err) {
        onDone({})
      }
    }
  })

  eventSource.addEventListener('error', (e) => {
    eventSource.close()
    if (onError) {
      try {
        const data = JSON.parse(e.data)
        onError(new Error(data.error || '请求失败'))
      } catch (err) {
        onError(new Error('请求失败'))
      }
    }
  })

  eventSource.onerror = (err) => {
    eventSource.close()
    if (onError) onError(err)
  }

  return eventSource
}

/**
 * 打开来源链接
 */
export async function openSource(rawId) {
  const response = await fetch(`${API_BASE}/source/open?raw_id=${rawId}`)
  
  if (!response.ok) {
    const error = await response.json()
    throw new Error(error.detail || '打开来源失败')
  }

  return response.json()
}



