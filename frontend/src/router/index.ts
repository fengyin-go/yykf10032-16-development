import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import ExternalRepairDetailView from '@/views/ExternalRepairDetailView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    // 详情页必须写在 /:moduleKey 之前，避免被动态模块路由抢占。
    {
      path: '/external_repair/:entryId(\\d+)',
      name: 'external-repair-detail',
      component: ExternalRepairDetailView,
      props: (route) => ({
        moduleKey: 'external_repair',
        entryId: Number(route.params.entryId),
      }),
    },
    { path: '/', name: 'overview', component: Overview },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
