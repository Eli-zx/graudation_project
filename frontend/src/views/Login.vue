<template>
  <div class="auth-page">
    <el-card
      class="auth-card"
      shadow="always"
    >
      <h1 class="auth-title">
        保险合同电子归档系统
      </h1>
      <p class="auth-subtitle">
        业务人员 / 理赔人员 / 客服人员 / 管理员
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
        @keyup.enter="submit"
      >
        <el-form-item
          label="用户名"
          prop="username"
        >
          <el-input
            v-model="form.username"
            placeholder="请输入用户名"
            autocomplete="username"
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
            placeholder="请输入密码"
            autocomplete="current-password"
            show-password
          />
        </el-form-item>
        <el-button
          type="primary"
          class="auth-submit"
          :loading="submitting"
          @click="submit"
        >
          登录
        </el-button>
      </el-form>

      <div class="auth-footer">
        <span>没有账号？</span>
        <router-link to="/register">
          去注册
        </router-link>
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { extractErrorMessage } from '@/utils/formatting'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const store = useAuthStore()

const formRef = ref(null)
const submitting = ref(false)
const errorMessage = ref('')
const form = reactive({ username: '', password: '' })

const rules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

function safeRedirectTarget() {
  const target = route.query.redirect
  if (typeof target === 'string' && target.startsWith('/') && !target.startsWith('//')) {
    return target
  }
  return '/'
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
    const data = await store.login({
      username: form.username.trim(),
      password: form.password,
    })
    if (data.must_change_password || store.user?.must_change_password) {
      await router.replace('/change-password')
    } else {
      await router.replace(safeRedirectTarget())
    }
  } catch (error) {
    errorMessage.value = extractErrorMessage(error, '登录失败，请稍后重试')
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
  width: 400px;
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
