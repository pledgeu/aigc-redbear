export const readApiResponse = async (response: Response) => {
  const text = await response.text()
  if (!text) return {}
  try {
    const payload = JSON.parse(text)
    return response.ok && payload && typeof payload === 'object' && !('code' in payload) && !('success' in payload)
      ? { code: 200, success: true, data: payload } : payload
  } catch {
    return {
      code: response.status,
      success: false,
      message: text.startsWith('Internal Server Error') ? '服务内部错误，请查看后端日志' : text
    }
  }
}
