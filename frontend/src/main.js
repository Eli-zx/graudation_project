import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import App from './App.vue'
import router from './router'
import { useAuthStore } from './stores/auth'
import {
  setPasswordChangeRequiredHandler,
  setUnauthorizedHandler,
} from './api/request'

const app = createApp(App)
const pinia = createPinia()

app.use(pinia)
app.use(router)
app.use(ElementPlus)

setUnauthorizedHandler(() => {
  const store = useAuthStore(pinia)
  store.logout()
  const current = router.currentRoute.value
  if (current.path !== '/login') {
    router.replace({ path: '/login', query: { redirect: current.fullPath } })
  }
})

setPasswordChangeRequiredHandler(() => {
  const current = router.currentRoute.value
  if (current.path !== '/change-password') {
    router.replace('/change-password')
  }
})

app.mount('#app')
