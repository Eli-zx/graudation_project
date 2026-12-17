// 全局常量与枚举展示配置（页面不写魔法字符串）
export const TOKEN_KEY = 'ica_token'

export const ARCHIVE_STATUS = {
  pending_archive: { label: '待归档', tagType: 'warning' },
  pending_correction: { label: '待补正', tagType: 'danger' },
  archived: { label: '已归档', tagType: 'success' },
  voided: { label: '已作废', tagType: 'info' },
}

export const ARCHIVE_STATUS_OPTIONS = Object.entries(ARCHIVE_STATUS).map(
  ([value, meta]) => ({ value, label: meta.label }),
)

export const FILE_CATEGORY = {
  main_contract: { label: '主合同' },
  endorsement: { label: '批单' },
  attachment: { label: '附件' },
  image: { label: '影像件' },
}

export const FILE_CATEGORY_OPTIONS = Object.entries(FILE_CATEGORY).map(
  ([value, meta]) => ({ value, label: meta.label }),
)

export const ID_TYPES = {
  id_card: { label: '身份证' },
  passport: { label: '护照' },
  credit_code: { label: '统一社会信用代码' },
  other: { label: '其他' },
}

export const ID_TYPE_OPTIONS = Object.entries(ID_TYPES).map(([value, meta]) => ({
  value,
  label: meta.label,
}))

export const USER_STATUS = {
  pending: { label: '待审核', tagType: 'warning' },
  active: { label: '启用', tagType: 'success' },
  disabled: { label: '停用', tagType: 'info' },
}

export const USER_STATUS_OPTIONS = Object.entries(USER_STATUS).map(
  ([value, meta]) => ({ value, label: meta.label }),
)

export const FILE_EXT = {
  pdf: { label: 'PDF' },
  ofd: { label: 'OFD' },
  jpg: { label: 'JPG' },
  jpeg: { label: 'JPEG' },
  png: { label: 'PNG' },
}

// 状态机按钮配置：与后端 domain/status_machine.py 保持一致
export const ARCHIVE_STATUS_ACTIONS = {
  pending_archive: [
    {
      action: 'archive',
      label: '归档确认',
      needReason: false,
      confirmText: '确认将该档案归档？',
    },
    {
      action: 'return_correction',
      label: '退回补正',
      needReason: true,
      confirmText: '确认退回补正？',
    },
    {
      action: 'void',
      label: '作废',
      needReason: true,
      confirmText: '确认作废该档案？',
    },
  ],
  pending_correction: [
    {
      action: 'resubmit',
      label: '补正提交',
      needReason: false,
      confirmText: '确认提交补正材料？',
    },
    {
      action: 'void',
      label: '作废',
      needReason: true,
      confirmText: '确认作废该档案？',
    },
  ],
  archived: [
    {
      action: 'return_to_pending',
      label: '退回待归档',
      needReason: true,
      confirmText: '确认退回待归档？',
    },
    {
      action: 'void',
      label: '作废',
      needReason: true,
      confirmText: '确认作废该档案？',
    },
  ],
  voided: [],
}

export const ARCHIVE_ACTION_LABELS = {
  register: '登记',
  archive: '归档确认',
  return_correction: '退回补正',
  resubmit: '补正提交',
  return_to_pending: '退回待归档',
  void: '作废',
}

export const AUDIT_ACTIONS = {
  register: '自助注册',
  login_success: '登录成功',
  login_failure: '登录失败',
  password_change: '修改密码',
  user_create: '创建用户',
  user_update: '编辑用户',
  user_approve: '审核用户',
  user_reset_password: '重置密码',
  role_permissions_update: '修改角色权限',
  product_create: '新增险种',
  product_update: '编辑险种',
  product_status: '启停险种',
  policy_register: '保单登记',
  policy_update: '修改保单',
  archive_upload: '上传档案',
  archive_update: '编辑档案',
  archive_status: '状态流转',
  archive_delete: '删除档案',
  file_preview: '在线预览',
  file_download: '文件下载',
  stats_export: '导出统计明细',
}

export const AUDIT_ACTION_OPTIONS = Object.entries(AUDIT_ACTIONS).map(
  ([value, label]) => ({ value, label }),
)

export const AUDIT_RESOURCE_TYPES = {
  auth: '认证',
  user: '用户',
  role: '角色',
  product: '险种',
  policy: '保单',
  archive: '档案',
  file: '文件',
  customer: '客户',
}

export const AUDIT_RESOURCE_OPTIONS = Object.entries(AUDIT_RESOURCE_TYPES).map(
  ([value, label]) => ({ value, label }),
)

export const AUDIT_RESULTS = {
  success: '成功',
  failure: '失败',
}

export const AUDIT_RESULT_OPTIONS = Object.entries(AUDIT_RESULTS).map(
  ([value, label]) => ({ value, label }),
)

export const CHART_COLORS = [
  '#1E3A54',
  '#AD7F43',
  '#3D7868',
  '#B0503D',
  '#64748B',
  '#8C6E4A',
  '#4F6D8A',
  '#A88F6B',
  '#7B6A7D',
  '#5E7F6E',
]

export const PAGE_SIZES = [10, 20, 50, 100]
export const DEFAULT_PAGE_SIZE = 20
