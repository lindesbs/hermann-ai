import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import ChatView from './views/ChatView.vue'
import MemoryView from './views/MemoryView.vue'
import KnowledgeView from './views/KnowledgeView.vue'
import ProjectsView from './views/ProjectsView.vue'
import ProjectDetailView from './views/ProjectDetailView.vue'
import AutomationView from './views/AutomationView.vue'
import SettingsView from './views/SettingsView.vue'
import './style.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'chat', component: ChatView },
    { path: '/c/:id', name: 'conversation', component: ChatView },
    { path: '/gedaechtnis', name: 'memory', component: MemoryView },
    { path: '/gedaechtnis/:id', name: 'memory-detail', component: MemoryView },
    { path: '/wissen', name: 'knowledge', component: KnowledgeView },
    { path: '/projekte', name: 'projects', component: ProjectsView },
    { path: '/projekte/:id', name: 'project', component: ProjectDetailView },
    { path: '/automatisierung', name: 'automation', component: AutomationView },
    { path: '/einstellungen', name: 'settings', component: SettingsView },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

createApp(App).use(router).mount('#app')
