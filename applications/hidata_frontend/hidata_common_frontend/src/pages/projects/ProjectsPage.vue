<template>
  <div class="projects-page" :data-theme="theme">
    <main class="projects-main">
      <header class="projects-heading">
        <div class="projects-heading__title">
          <h1>项目</h1>
          <span aria-hidden="true"><i></i><i></i><i></i></span>
        </div>
        <RouterLink class="projects-home-link" to="/home">
          <el-icon><ArrowLeft /></el-icon>
          <span>回到首页</span>
        </RouterLink>
      </header>

      <p v-if="errorMessage" class="projects-error">{{ errorMessage }}</p>

      <section class="projects-grid" aria-label="全部项目">
        <button class="projects-create" type="button" @click="createProject">
          <span>＋</span>
          <strong>新建项目</strong>
        </button>

        <article
          v-for="(project, index) in projects"
          :key="String(project.id)"
          class="projects-card"
          tabindex="0"
          @pointerenter="prefetchProject(project)"
          @focusin="prefetchProject(project)"
          @click="openProject(project)"
          @keydown.enter.self="openProject(project)"
        >
          <div class="projects-card__cover">
            <img
              v-if="projectPreview(project)"
              :src="projectPreview(project)"
              :alt="project.title || 'Untitled'"
              :loading="index < 7 ? 'eager' : 'lazy'"
              :fetchpriority="index < 7 ? 'high' : 'auto'"
              decoding="async"
            >
            <el-icon v-else-if="project.preview_type === 'audio' || project.preview_type === 'music'"><Headset /></el-icon>
          </div>
          <footer>
            <div>
              <strong>{{ project.title?.trim() || 'Untitled' }}</strong>
              <span>{{ formatUpdatedAt(project.update_time || project.create_time) }}</span>
            </div>
            <button class="projects-delete" type="button" :aria-label="`删除项目：${project.title?.trim() || 'Untitled'}`" title="删除项目" @click.stop="deleteProject(project)"><el-icon><Delete /></el-icon><span>删除</span></button>
          </footer>
        </article>
      </section>

      <div v-if="loading" class="projects-loading" role="status">正在加载项目…</div>
      <div v-else-if="!projects.length && !errorMessage" class="projects-empty">还没有项目，点击“新建项目”开始创作。</div>
    </main>
  </div>
</template>
<script lang="ts" src="./projects-page.ts"></script>
<style src="./projects-page.css"></style>
