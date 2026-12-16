<template>
  <div class="auth-page">
    <el-card
      class="auth-card"
      shadow="always"
    >
      <h1 class="auth-title">
        修改密码
      </h1>

      <el-alert
        v-if="mustChangePassword"
        title="首次登录或密码已被重置，请先修改密码"
        type="warning"
        show-icon
        :closable="false"
        class="auth-alert"
      />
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
          label="原密码"
          prop="oldPassword"
        >
          <el-input
            v-model="form.oldPassword"
            type="password"
            placeholder="请输入原密码"
            show-password
          />
        </el-form-item>
        <el-form-item
          label="新密码"
          prop="newPassword"
        >
          <el-input
            v-model="form.newPassword"
            type="password"
            placeholder="8~64 位，至少包含字母和数字"
            show-password
          />
        </el-form-item>
        <el-form-item
          label="确认新密码"
          prop="confirmPassword"
        >
          <el-input
            v-model="form.confirmPassword"
            type="password"
            placeholder="请再次输入新密码"
            show-password
          />
        </el-form-item>
        <el-button
          type="primary"
          class="auth-submit"
          :loading="submitting"
          @click="submit"
        >
          确认修改
        </el-button>
      </el-form>
    </el-card>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { extractErrorMessage } from '@/utils/formatting'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const store = useAuthStore()

const formRef = ref(null)
const submitting = ref(false)
const errorMessage = ref('')
const mustChangePassword = computed(() => Boolean(store.user?.must_change_password))

const form = reactive({
  oldPassword: '',
  newPassword: '',
  confirmPassword: '',
})

function validateNewPassword(_rule, value, callback) {
  if (!value) {
    callback(new Error('请输入新密码'))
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
  if (value === form.oldPassword) {
    callback(new Error('新密码不能与原密码相同'))
    return
  }
  callback()
}

function validateConfirm(_rule, value, callback) {
  if (!value) {
    callback(new Error('请再次输入新密码'))
    return
  }
  if (value !== form.newPassword) {
    callback(new Error('两次输入的密码不一致'))
    return
  }
  callback()
}

const rules = {
  oldPassword: [{ required: true, message: '请输入原密码', trigger: 'blur' }],
  newPassword: [{ validator: validateNewPassword, trigger: 'blur' }],
  confirmPassword: [{ validator: validateConfirm, trigger: 'blur' }],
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
    await store.changePassword({
      old_password: form.oldPassword,
      new_password: form.newPassword,
    })
    ElMessage.success('密码修改成功')
    await router.replace('/')
  } catch (error) {
    const fieldError = error?.errors?.[0]?.message
    errorMessage.value = fieldError || extractErrorMessage(error, '密码修改失败，请稍后重试')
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
  margin: 0 0 16px;
  font-size: 22px;
  text-align: center;
  color: #1f2d3d;
}
.auth-alert {
  margin-bottom: 16px;
}
.auth-submit {
  width: 100%;
  margin-top: 4px;
}
</style>
