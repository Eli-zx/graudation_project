import http from './request'

// T21 预览弹窗使用；T22 继续补充列表/详情等接口
export function previewArchive(id) {
  return http.get(`/archives/${id}/preview`, {
    responseType: 'blob',
    timeout: 60000,
  })
}

export function downloadArchive(id) {
  return http.get(`/archives/${id}/download`, {
    responseType: 'blob',
    timeout: 60000,
  })
}
