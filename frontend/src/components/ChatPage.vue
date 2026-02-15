<template>
  <div class="chat-page">
    <Header />
    <div class="chat-container">
      <div class="chat-sidebar-left">
        <SidebarMenu />
      </div>
      <div class="chat-main">
        <MessageList />
        <Composer />
      </div>
      <div class="chat-sidebar-right">
        <EvidencePanel />
      </div>
    </div>
  </div>
</template>

<script setup>
import Header from './Header.vue'
import SidebarMenu from './SidebarMenu.vue'
import MessageList from './MessageList.vue'
import Composer from './Composer.vue'
import EvidencePanel from './EvidencePanel.vue'
</script>

<style scoped>
.chat-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #f5f5f5;
}

.chat-container {
  display: flex;
  flex: 1;
  overflow: hidden;
}

.chat-sidebar-left {
  width: 240px;
  background: white;
  border-right: 1px solid #e0e0e0;
  overflow-y: auto;
}

.chat-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  background: white;
}

.chat-sidebar-right {
  width: 400px;
  background: #fafafa;
  border-left: 1px solid #e0e0e0;
  overflow-y: auto;
}
</style>
