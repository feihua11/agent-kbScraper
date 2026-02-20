<template>
  <div class="login-container">
    <div class="login-box">
      <h1 class="title">企业智能助手</h1>
      <el-form
        :model="form"
        :rules="rules"
        ref="formRef"
        label-width="80px"
        class="login-form"
      >
        <el-form-item label="用户名" prop="username">
          <el-input
            v-model="form.username"
            placeholder="请输入用户名"
            size="large"
            @keyup.enter="handleLogin"
          />
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            placeholder="请输入密码"
            size="large"
            show-password
            @keyup.enter="handleLogin"
          />
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            size="large"
            :loading="loading"
            @click="handleLogin"
            style="width: 100%"
          >
            登录
          </el-button>
        </el-form-item>
      </el-form>
      <div class="footer">
        <el-link type="info" @click="showRegister = true">注册账号</el-link>
      </div>
    </div>

    <!-- 注册对话框 -->
    <el-dialog
      v-model="showRegister"
      title="注册账号"
      width="400px"
    >
      <el-form
        :model="registerForm"
        :rules="registerRules"
        ref="registerFormRef"
        label-width="80px"
      >
        <el-form-item label="用户名" prop="username">
          <el-input v-model="registerForm.username" placeholder="请输入用户名" />
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input
            v-model="registerForm.password"
            type="password"
            placeholder="请输入密码"
            show-password
          />
        </el-form-item>
        <el-form-item label="部门" prop="dept">
          <el-input v-model="registerForm.dept" placeholder="可选" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showRegister = false">取消</el-button>
        <el-button type="primary" :loading="registerLoading" @click="handleRegister">
          注册
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '../stores/auth'

const router = useRouter()
const authStore = useAuthStore()

const formRef = ref(null)
const registerFormRef = ref(null)
const loading = ref(false)
const registerLoading = ref(false)
const showRegister = ref(false)

const form = reactive({
  username: '',
  password: ''
})

const registerForm = reactive({
  username: '',
  password: '',
  dept: ''
})

const rules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }]
}

const registerRules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur', min: 6 }]
}

async function handleLogin() {
  console.log('handleLogin 被调用')
  console.log('formRef.value:', formRef.value)
  
  if (!formRef.value) {
    console.error('formRef 未初始化')
    return
  }
  
  console.log('开始表单验证')
  formRef.value.validate((valid) => {
    console.log('表单验证结果:', valid)
    
    if (!valid) {
      console.log('表单验证失败，停止登录')
      return
    }
    
    console.log('表单验证通过，开始登录流程')
    console.log('用户名:', form.username)
    console.log('密码:', form.password ? '已输入' : '未输入')
    
    loading.value = true
    
    // 使用 async/await 处理异步登录
    authStore.loginUser(form.username, form.password)
      .then((response) => {
        console.log('登录API调用成功，响应:', response)
        console.log('当前认证状态:', authStore.isAuthenticated())
        console.log('Token:', authStore.token ? '存在' : '不存在')
        console.log('User:', authStore.user)
        
        ElMessage.success('登录成功')
        
        // 等待一小段时间确保状态更新
        return new Promise(resolve => setTimeout(resolve, 100))
      })
      .then(() => {
        // 再次检查认证状态
        console.log('跳转前再次检查认证状态:', authStore.isAuthenticated())
        
        // 登录成功后直接跳转
        return router.push('/chat')
      })
      .then(() => {
        console.log('路由跳转成功')
      })
      .catch((error) => {
        console.error('登录失败:', error)
        const err = error || {}
        const errorMsg = (err.response && err.response.data && err.response.data.detail) || err.message || '登录失败'
        console.error('错误详情:', errorMsg)
        ElMessage.error(errorMsg)
      })
      .finally(() => {
        loading.value = false
      })
  })
}

async function handleRegister() {
  console.log('handleRegister 被调用')
  
  if (!registerFormRef.value) {
    console.error('registerFormRef 未初始化')
    return
  }
  
  registerFormRef.value.validate((valid) => {
    if (!valid) {
      console.log('注册表单验证失败')
      return
    }
    
    registerLoading.value = true
    
    authStore.registerUser(
      registerForm.username,
      registerForm.password,
      registerForm.dept || undefined
    )
      .then(() => {
        ElMessage.success('注册成功，请登录')
        showRegister.value = false
        form.username = registerForm.username
      })
      .catch((error) => {
        console.error('注册失败:', error)
        const err = error || {}
        const errorMsg = (err.response && err.response.data && err.response.data.detail) || err.message || '注册失败'
        ElMessage.error(errorMsg)
      })
      .finally(() => {
        registerLoading.value = false
      })
  })
}
</script>

<style scoped>
.login-container {
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 100vh;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
}

.login-box {
  width: 400px;
  padding: 40px;
  background: white;
  border-radius: 8px;
  box-shadow: 0 4px 20px rgba(0, 0, 0, 0.1);
}

.title {
  text-align: center;
  margin-bottom: 30px;
  color: #333;
  font-size: 24px;
}

.login-form {
  margin-top: 20px;
}

.footer {
  text-align: center;
  margin-top: 20px;
}
</style>

