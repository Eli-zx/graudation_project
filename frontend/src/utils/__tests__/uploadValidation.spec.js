import { describe, expect, it } from 'vitest'
import {
  ALLOWED_EXTENSIONS,
  MAX_UPLOAD_FILES,
  MAX_UPLOAD_SIZE_BYTES,
  buildUploadMetadata,
  defaultContractName,
  getFileExtension,
  isAllowedExtension,
  validateFile,
  validateFiles,
} from '@/utils/uploadValidation'

function fakeFile(name, size = 1024) {
  return { name, size }
}

describe('uploadValidation 纯函数', () => {
  it('扩展名白名单常量', () => {
    expect(ALLOWED_EXTENSIONS).toEqual(['pdf', 'ofd', 'jpg', 'jpeg', 'png'])
    expect(MAX_UPLOAD_FILES).toBe(10)
    expect(MAX_UPLOAD_SIZE_BYTES).toBe(20 * 1024 * 1024)
  })

  it('getFileExtension 处理大小写、路径与无扩展名', () => {
    expect(getFileExtension('contract.PDF')).toBe('pdf')
    expect(getFileExtension('dir/sub/scan.JPEG')).toBe('jpeg')
    expect(getFileExtension('C:\\tmp\\a.ofd')).toBe('ofd')
    expect(getFileExtension('noext')).toBe('')
    expect(getFileExtension('.hidden')).toBe('')
    expect(getFileExtension('trailing.')).toBe('')
    expect(getFileExtension(null)).toBe('')
  })

  it('defaultContractName 去除扩展名并保留文件名主体', () => {
    expect(defaultContractName('主合同.pdf')).toBe('主合同')
    expect(defaultContractName('dir/contract.ofd')).toBe('contract')
    expect(defaultContractName('noext')).toBe('noext')
    expect(defaultContractName('a.b.PNG')).toBe('a.b')
  })

  it('isAllowedExtension 仅允许白名单类型', () => {
    for (const ext of ['pdf', 'ofd', 'jpg', 'jpeg', 'png']) {
      expect(isAllowedExtension(`file.${ext}`)).toBe(true)
    }
    expect(isAllowedExtension('file.PDF')).toBe(true)
    expect(isAllowedExtension('file.exe')).toBe(false)
    expect(isAllowedExtension('file.docx')).toBe(false)
    expect(isAllowedExtension('noext')).toBe(false)
  })

  it('validateFile 校验格式、空文件与大小上限', () => {
    expect(validateFile(fakeFile('contract.pdf'))).toBe('')
    expect(validateFile(fakeFile('contract.pdf', MAX_UPLOAD_SIZE_BYTES))).toBe('')
    expect(validateFile(fakeFile('contract.pdf', MAX_UPLOAD_SIZE_BYTES + 1))).toBe(
      '文件大小超过 20 MB 限制',
    )
    expect(validateFile(fakeFile('empty.pdf', 0))).toBe('文件内容为空')
    expect(validateFile(fakeFile('evil.exe'))).toBe(
      '不支持的文件格式：仅支持 PDF、OFD、JPG、PNG',
    )
    expect(validateFile(fakeFile('noext'))).toBe(
      '不支持的文件格式：仅支持 PDF、OFD、JPG、PNG',
    )
    expect(validateFile(null)).toBe('文件无效')
    expect(validateFile(fakeFile('big.pdf', 3000), { maxBytes: 2000 })).toContain('超过')
  })

  it('validateFiles 混合校验：非法文件行级报错，合法文件保留', () => {
    const result = validateFiles([
      fakeFile('ok.pdf'),
      fakeFile('bad.exe'),
      fakeFile('huge.pdf', MAX_UPLOAD_SIZE_BYTES + 1),
      fakeFile('scan.png', 2048),
    ])

    expect(result.validFiles.map((file) => file.name)).toEqual(['ok.pdf', 'scan.png'])
    expect(result.errors).toHaveLength(2)
    expect(result.errors[0]).toContain('bad.exe')
    expect(result.errors[1]).toContain('huge.pdf')
  })

  it('validateFiles 限制单次最多 10 个文件（含已有数量）', () => {
    const eleven = Array.from({ length: 11 }, (_, index) => fakeFile(`f${index}.pdf`))
    const overflowing = validateFiles(eleven)
    expect(overflowing.validFiles).toHaveLength(10)
    expect(overflowing.errors).toEqual(['单次最多上传 10 个文件'])

    const withExisting = validateFiles([fakeFile('a.pdf'), fakeFile('b.pdf')], {
      existingCount: 9,
    })
    expect(withExisting.validFiles.map((file) => file.name)).toEqual(['a.pdf'])
    expect(withExisting.errors).toEqual(['单次最多上传 10 个文件'])
  })

  it('buildUploadMetadata 去首尾空白，空备注转 null', () => {
    const payload = buildUploadMetadata([
      { contract_name: ' 主合同 ', category: 'main_contract', remark: '  首份  ' },
      { contract_name: '附件', category: 'attachment', remark: '   ' },
    ])

    expect(payload).toEqual([
      { contract_name: '主合同', category: 'main_contract', remark: '首份' },
      { contract_name: '附件', category: 'attachment', remark: null },
    ])
  })
})
