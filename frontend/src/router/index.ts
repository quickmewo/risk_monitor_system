import { createRouter, createWebHistory } from 'vue-router'
import AlertCenterPage from '../views/AlertCenterPage.vue'
import MonitorQueryPage from '../views/MonitorQueryPage.vue'
import RuleConfigPage from '../views/RuleConfigPage.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      redirect: '/alerts',
    },
    {
      path: '/alerts',
      name: 'alerts',
      component: AlertCenterPage,
    },
    {
      path: '/query',
      name: 'query',
      component: MonitorQueryPage,
    },
    {
      path: '/rules',
      name: 'rules',
      component: RuleConfigPage,
    },
  ],
})

export default router
