<template>
  <div class="login-page">
    <div class="login-column">
      <div class="login-header">
        <div class="brand-row">
          <span class="brand-seal">档</span>
          <span class="brand-kicker">INSURANCE CONTRACT ARCHIVE</span>
        </div>
        <h1 class="login-title">
          保险合同电子归档
        </h1>
        <p class="login-subtitle">
          保单为纲，合同归卷 · 合同档案管理工作台
        </p>
      </div>

      <el-card
        class="login-card"
        shadow="never"
      >
        <div class="login-card-head">
          <h2 class="login-card-title">
            登录账户
          </h2>
          <p class="login-card-sub">
            使用系统分配的账号进入归档工作台
          </p>
        </div>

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
          size="large"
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
            登 录
          </el-button>
        </el-form>

        <div class="login-card-foot">
          <span>没有账号？</span>
          <router-link to="/register">
            注册新账号
          </router-link>
        </div>
      </el-card>

      <div class="login-foot">
        <span class="foot-rule" />
        <span>华东交通大学 · 毕业设计作品 · 2027</span>
        <span class="foot-rule" />
      </div>
    </div>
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
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 36px 24px;
  background:
    linear-gradient(rgba(27, 51, 72, 0.035) 1px, transparent 1px) 0 0 / 100% 44px,
    var(--paper);
  position: relative;
}
.login-page::before {
  content: '';
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
  width: 10px;
  background: var(--ink);
}
.login-page::after {
  content: '';
  position: fixed;
  right: 0;
  top: 0;
  bottom: 0;
  width: 1px;
  background: var(--line-strong);
}
.login-column {
  width: 100%;
  max-width: 430px;
  display: flex;
  flex-direction: column;
  align-items: stretch;
}
.login-header {
  text-align: center;
  margin-bottom: 24px;
}
.brand-row {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
}
.brand-seal {
  width: 32px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--brass);
  color: var(--brass);
  font-family: var(--serif);
  font-size: 18px;
  font-weight: 700;
  border-radius: 3px;
  background: var(--surface);
}
.brand-kicker {
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.24em;
  color: var(--brass);
}
.login-title {
  margin: 0 0 8px;
  font-family: var(--serif);
  font-size: 28px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: var(--ink);
}
.login-subtitle {
  margin: 0;
  font-size: 12.5px;
  letter-spacing: 0.08em;
  color: var(--muted);
}
.login-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 8px;
  box-shadow: 0 16px 40px rgba(18, 36, 54, 0.09);
}
.login-card :deep(.el-card__body) {
  padding: 30px 32px 24px;
}
.login-card-head {
  margin-bottom: 22px;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--line);
}
.login-card-title {
  margin: 0 0 6px;
  font-family: var(--serif);
  font-size: 21px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--ink);
}
.login-card-sub {
  margin: 0;
  font-size: 12.5px;
  color: var(--muted);
}
.login-card :deep(.el-form-item) {
  margin-bottom: 20px;
}
.login-card :deep(.el-input__wrapper) {
  height: 44px;
  background: var(--surface);
}
.login-card .auth-submit {
  width: 100%;
  height: 46px;
  margin-top: 4px;
  font-size: 14px;
  letter-spacing: 0.2em;
  background: var(--ink);
  border-color: var(--ink);
}
.login-card .auth-submit:hover {
  background: #284963;
  border-color: #284963;
}
.login-card-foot {
  margin-top: 20px;
  text-align: center;
  font-size: 13px;
  color: var(--muted);
}
.login-card-foot a {
  margin-left: 6px;
  color: var(--brass);
  font-weight: 600;
  text-decoration: none;
}
.login-card-foot a:hover {
  color: var(--ink);
}
.login-foot {
  margin-top: 22px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  font-size: 10.5px;
  letter-spacing: 0.12em;
  color: var(--muted);
}
.foot-rule {
  width: 26px;
  height: 1px;
  background: var(--line-strong);
}
@media (max-width: 520px) {
  .login-page {
    padding: 24px 18px;
  }
  .login-card :deep(.el-card__body) {
    padding: 24px 20px 20px;
  }
}
</style>
