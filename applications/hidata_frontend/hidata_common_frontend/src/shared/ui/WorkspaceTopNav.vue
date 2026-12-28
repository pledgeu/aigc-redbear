<template>
  <header class="workspace-top-nav" :data-theme="workspaceTheme">
    <nav aria-label="主导航">
      <RouterLink to="/home"
        ><el-icon><House /></el-icon>首页</RouterLink
      >
      <RouterLink to="/projects"
        ><el-icon><Folder /></el-icon>项目</RouterLink
      >
      <RouterLink to="/home#skills"
        ><el-icon><MagicStick /></el-icon>技能</RouterLink
      >
      <i aria-hidden="true"></i>
      <a :href="workspaceUrl('/canvas')"
        ><el-icon><Brush /></el-icon>画布</a
      >
    </nav>
    <button
      class="workspace-top-nav__theme"
      type="button"
      :aria-label="workspaceTheme === 'dark' ? '切换为浅色' : '切换为深色'"
      @click="toggleWorkspaceTheme"
    >
      <el-icon
        ><Sunny v-if="workspaceTheme === 'dark'" /><Moon v-else
      /></el-icon>
    </button>
  </header>
</template>

<script setup lang="ts">
import { workspaceUrl } from "../lib/workspace-navigation";
import { ElIcon } from "element-plus";
import {
  Brush,
  Folder,
  House,
  MagicStick,
  Moon,
  Sunny,
} from "@element-plus/icons-vue";
import { toggleWorkspaceTheme, workspaceTheme } from "../lib/workspace-theme";

</script>

<style>
.workspace-top-nav {
  position: fixed;
  inset: 0 0 auto;
  z-index: 900;
  min-height: 64px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 10px 24px;
  background: #161616e8;
  border-bottom: 1px solid #ffffff26;
  color: #f3f3f3;
  font:
    14px -apple-system,
    BlinkMacSystemFont,
    "Segoe UI",
    "PingFang SC",
    sans-serif;
  backdrop-filter: blur(28px);
}
.workspace-top-nav[data-theme="light"] {
  background: #fffffff0;
  border-color: #0000001c;
  color: #242424;
}
.workspace-top-nav * {
  box-sizing: border-box;
}
.workspace-top-nav nav {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: clamp(14px, 2.2vw, 32px);
}
.workspace-top-nav nav > a {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 8px 0;
  color: #a2a2a2;
  text-decoration: none;
  white-space: nowrap;
}
.workspace-top-nav nav > a:hover,
.workspace-top-nav nav > a.is-active,
.workspace-top-nav nav > a.router-link-active {
  color: inherit;
}
.workspace-top-nav nav > a.is-active,
.workspace-top-nav nav > a.router-link-active {
  font-weight: 600;
}
.workspace-top-nav nav i {
  height: 16px;
  width: 1px;
  background: #ffffff26;
}
.workspace-top-nav[data-theme="light"] nav i {
  background: #0000001c;
}
.workspace-top-nav__theme {
  width: 36px;
  height: 36px;
  flex: 0 0 36px;
  display: grid;
  place-items: center;
  border: 1px solid #ffffff32;
  border-radius: 50%;
  background: #ffffff0b;
  color: inherit;
  cursor: pointer;
}
.workspace-top-nav[data-theme="light"] .workspace-top-nav__theme {
  border-color: #00000026;
  background: #00000008;
}
.workspace-top-nav :is(a, button):focus-visible {
  outline: 2px solid #bba0ff;
  outline-offset: 3px;
}
@media (max-width: 850px) {
  .workspace-top-nav {
    gap: 12px;
    padding: 8px 12px;
    overflow-x: auto;
  }
  .workspace-top-nav nav {
    gap: 14px;
  }
  .workspace-top-nav nav > a {
    font-size: 12px;
  }
  .workspace-top-nav nav > a .el-icon {
    display: none;
  }
}
</style>
