/** 文档导入共用工具：浏览器 File → base64（兼容大文件，避免栈溢出）。 */
import { errOf } from '../api/client'

// 与后端 convert.py 保持一致
export const ACCEPT_DOCS = '.docx,.pdf,.md,.markdown,.txt,.doc'

export const fileToBase64 = async file => {
  const buf = await file.arrayBuffer()
  const bytes = new Uint8Array(buf)
  let bin = ''
  const CHUNK = 0x8000
  for (let i = 0; i < bytes.length; i += CHUNK) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK))
  }
  return btoa(bin)
}

/** 从后端逐项结果里挑出可读错误。 */
export const itemError = item => item?.error || errOf(item, '导入失败')

/** 供批量导入展示的简短摘要。 */
export const sizeLabel = n => n < 1024 ? `${n} B` : n < 1048576
  ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`
