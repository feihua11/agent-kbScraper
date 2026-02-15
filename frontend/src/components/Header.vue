<template>
  <div class="header">
    <div class="header-content">
      <h1 class="header-title">企业智能助手</h1>
      <div class="header-actions">
        <span class="header-subtitle">Enterprise Intelligent Assistant</span>
      </div>
    </div>
  </div>
</template>

<script setup>
// Header component
</script>

<style scoped>
.header {
  height: 64px;
  background: linear-gradient(135deg, #1890ff 0%, #096dd9 100%);
  color: white;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
  display: flex;
  align-items: center;
  padding: 0 24px;
}

.header-content {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.header-title {
  font-size: 20px;
  font-weight: 600;
  margin: 0;
  color: white;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 16px;
}

.header-subtitle {
  font-size: 14px;
  opacity: 0.9;
  font-weight: 400;
}
</style>

