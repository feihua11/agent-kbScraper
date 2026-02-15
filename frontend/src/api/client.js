const API_BASE = '/api'

/**
 * 流式问答 API
 */
export function askStream(query, options = {}) {
  const {
    sessionId,
    userId,
    dept,
    mode = 'auto',
    debug = false,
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
  if (userId) params.append('user_id', userId)
  if (dept) params.append('dept', dept)

  const eventSource = new EventSource(`${API_BASE}/ask/stream?${params}`)

  eventSource.addEventListener('meta', (e) => {
    if (onMeta) onMeta(e.data)
  })

  eventSource.addEventListener('delta', (e) => {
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

