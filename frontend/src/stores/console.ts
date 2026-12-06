import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useConsoleStore = defineStore('console', () => {
  const sidebarCollapsed = ref(false)
  const notificationsOpen = ref(false)
  function toggleSidebar() { sidebarCollapsed.value = !sidebarCollapsed.value }
  return { sidebarCollapsed, notificationsOpen, toggleSidebar }
})
