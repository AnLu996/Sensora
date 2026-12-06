import { createRouter, createWebHistory } from 'vue-router'

const screens = ['campus', 'architecture', 'events', 'analytics', 'experiments', 'predictions'] as const
const routePlaceholder = { render: () => null }

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/campus' },
    ...screens.map((screen) => ({ path: `/${screen}`, name: screen, component: routePlaceholder })),
    { path: '/:pathMatch(.*)*', redirect: '/campus' },
  ],
})
