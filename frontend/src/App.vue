<template>
  <div id="layout">
    <header class="topbar">
      <div class="logo">
        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>
        </svg>
        风控监控中心
      </div>
      <nav class="top-nav">
        <RouterLink
          to="/alerts"
          class="top-nav-item"
          :class="{ active: route.path === '/alerts' }"
        >预警看板</RouterLink>
        <RouterLink
          to="/query"
          class="top-nav-item"
          :class="{ active: route.path === '/query' }"
        >查询分析</RouterLink>
        <RouterLink
          to="/rules"
          class="top-nav-item"
          :class="{ active: route.path === '/rules' }"
        >规则配置</RouterLink>
      </nav>
      <div class="topbar-right">
        <select
          class="country-select"
          :value="currentCountry"
          @change="setCountry(($event.target as HTMLSelectElement).value)"
        >
          <option
            v-for="c in AVAILABLE_COUNTRIES"
            :key="c.code"
            :value="c.code"
          >{{ c.label }} ({{ c.code }})</option>
        </select>
        <div class="avatar">U</div>
      </div>
    </header>
    <main class="main-content content">
      <RouterView />
    </main>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { RouterLink, RouterView } from 'vue-router'
import { currentCountry, setCountry, AVAILABLE_COUNTRIES, initCountryFromUrl, loadAvailableCountries } from './stores/country'

const route = useRoute()
initCountryFromUrl()

onMounted(async () => {
  await loadAvailableCountries()
})
</script>

<style>
a {
  text-decoration: none;
  color: inherit;
}

#app {
  height: 100vh;
  min-height: 0;
}

#layout {
  display: flex;
  flex-direction: column;
  height: 100vh;
  min-height: 0;
}

.country-select {
  background: #f0f2f8;
  border: 1px solid #d0d6ea;
  border-radius: 4px;
  padding: 4px 8px;
  font-size: 13px;
  color: #1a1d2e;
  cursor: pointer;
  outline: none;
  transition: border-color 140ms;
}

.country-select:focus {
  border-color: #3b6ff0;
}
</style>
