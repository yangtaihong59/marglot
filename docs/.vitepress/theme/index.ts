import DefaultTheme from 'vitepress/theme'
import type { Theme } from 'vitepress'
import MarglotHome from './components/MarglotHome.vue'
import PluginTable from './components/PluginTable.vue'
import './style.css'

export default {
  extends: DefaultTheme,
  enhanceApp({ app }) {
    app.component('MarglotHome', MarglotHome)
    app.component('PluginTable', PluginTable)
  },
} satisfies Theme
