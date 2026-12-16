<template>
  <div class="auth-page">
    <el-card
      class="auth-card"
      shadow="always"
    >
      <h1 class="auth-title">
        账号注册
      </h1>
      <p class="auth-subtitle">
        注册后需等待管理员审核并分配角色
      </p>

      <el-alert
        v-if="errorMessage"
        :title="errorMessage"
        type="error"
        show-icon
        :closable="false"
        class="auth-alert"
      />

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
      >
        <el-form-item
          label="用户名"
          prop="username"
        >
          <el-input
            v-model="form.username"
            placeholder="3~50 位字母、数字或下划线"
            clearable
          />
        </el-form-item>
        <el-form-item
          label="密码"
          prop="password"
        >
          <el-input
            v-model="form.password"
            type="password"
            placeholder="8~64 位，至少包含字母和数字"
            show-password
          />
        </el-form-item>
        <el-form-item
          label="确认密码"
          prop="confirmPassword"
        >
          <el-input
            v-model="form.confirmPassword"
            type="password"
            placeholder="请再次输入密码"
            show-password
          />
        </el-form-item>
        <el-form-item
          label="姓名"
          prop="realName"
        >
          <el-input
            v-model="form.realName"
            placeholder="请输入真实姓名"
            clearable
          />
        </el-form-item>
        <el-form-item
          label="联系电话（选填）"
          prop="phone"
        >
          <el-input
            v-model="form.phone"
            placeholder="6~20 位数字、+ 或 -"
            clearable
          />
        </el-form-item>
        <el-button
          type="primary"
          class="auth-submit"
          :loading="submitting"
          @click="submit"
        >
          注册
        </el-button>
      </el-form>

      <div class="auth-footer">
        <span>已有账号？</span>
        <router-link to="/login">
          返回登录
        </router-link>
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { register } from '@/api/auth'
import { extractErrorMessage } from '@/utils/formatting'

const router = useRouter()
const formRef = ref(null)
const submitting = ref(false)
const errorMessage = ref('')

const form = reactive({
  username: '',
  password: '',
  confirmPassword: '',
  realName: '',
  phone: '',
})

const PHONE_PATTERN = /^[0-9+-]{6,20}$/

function validatePassword(_rule, value, callback) {
  if (!value) {
    callback(new Error('请输入密码'))
    return
  }
  if (value.length < 8 || value.length > 64) {
    callback(new Error('密码长度须为 8~64 位'))
    return
  }
  if (!/[A-Za-z]/.test(value) || !/[0-9]/.test(value)) {
    callback(new Error('密码必须同时包含字母和数字'))
    return
  }
  callback()
}

function validateConfirm(_rule, value, callback) {
  if (!value) {
    callback(new Error('请再次输入密码'))
    return
  }
  if (value !== form.password) {
    callback(new Error('两次输入的密码不一致'))
    return
  }
  callback()
}

function validatePhone(_rule, value, callback) {
  const trimmed = (value || '').trim()
  if (trimmed && !PHONE_PATTERN.test(trimmed)) {
    callback(new Error('联系电话格式不正确'))
    return
  }
  callback()
}

const rules = {
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    {
      pattern: /^[A-Za-z0-9_]{3,50}$/,
      message: '用户名须为 3~50 位字母、数字或下划线',
      trigger: 'blur',
    },
  ],
  password: [{ validator: validatePassword, trigger: 'blur' }],
  confirmPassword: [{ validator: validateConfirm, trigger: 'blur' }],
  realName: [{ required: true, message: '请输入姓名', trigger: 'blur' }],
  phone: [{ validator: validatePhone, trigger: 'blur' }],
}

async function submit() {
  if (!formRef.value) return
  errorMessage.value = ''
  try {
    await formRef.value.validate()
  } catch {
    return
  }
  submitting.value = true
  try {
    const phone = form.phone.trim()
    await register({
      username: form.username.trim(),
      password: form.password,
      real_name: form.realName.trim(),
      phone: phone || null,
    })
    ElMessage.success('注册成功，请等待管理员审核后登录')
    await router.push('/login')
  } catch (error) {
    const fieldError = error?.errors?.[0]?.message
    errorMessage.value = fieldError || extractErrorMessage(error, '注册失败，请稍后重试')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.auth-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  box-sizing: border-box;
  background: linear-gradient(160deg, #eef4ff 0%, #f5f7fa 55%, #ffffff 100%);
}
.auth-card {
  width: 420px;
  max-width: 100%;
  padding: 8px 8px 16px;
}
.auth-title {
  margin: 0 0 8px;
  font-size: 22px;
  text-align: center;
  color: #1f2d3d;
}
.auth-subtitle {
  margin: 0 0 20px;
  text-align: center;
  font-size: 13px;
  color: #909399;
}
.auth-alert {
  margin-bottom: 16px;
}
.auth-submit {
  width: 100%;
  margin-top: 4px;
}
.auth-footer {
  margin-top: 16px;
  text-align: center;
  font-size: 13px;
  color: #909399;
}
</style>
