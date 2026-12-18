// 后端 API 的极简封装：统一错误处理。

async function toError(res) {
  let detail = ''
  try {
    const body = await res.json()
    detail = body.detail || JSON.stringify(body)
  } catch {
    detail = res.statusText
  }
  return new Error(detail || `HTTP ${res.status}`)
}

export async function get(url) {
  const res = await fetch(url, { headers: { 'X-PA-Client': '1' } })
  if (!res.ok) throw await toError(res)
  return res.json()
}

export async function post(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-PA-Client': '1' },
    body: JSON.stringify(body ?? {}),
  })
  if (!res.ok) throw await toError(res)
  return res.json()
}

export async function put(url, body) {
  const res = await fetch(url, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', 'X-PA-Client': '1' },
    body: JSON.stringify(body ?? {}),
  })
  if (!res.ok) throw await toError(res)
  return res.json()
}

export async function patch(url, body) {
  const res = await fetch(url, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', 'X-PA-Client': '1' },
    body: JSON.stringify(body ?? {}),
  })
  if (!res.ok) throw await toError(res)
  return res.json()
}

export async function del(url) {
  const res = await fetch(url, { method: 'DELETE', headers: { 'X-PA-Client': '1' } })
  if (!res.ok) throw await toError(res)
  return res.json()
}
