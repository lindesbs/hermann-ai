import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import ChatView from './views/ChatView.vue'
import MemoryView from './views/MemoryView.vue'
import './style.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'chat', component: ChatView },
    { path: '/c/:id', name: 'conversation', component: ChatView },
    { path: '/gedaechtnis', name: 'memory', component: MemoryView },
    { path: '/gedaechtnis/:id', name: 'memory-detail', component: MemoryView },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

createApp(App).use(router).mount('#app')
