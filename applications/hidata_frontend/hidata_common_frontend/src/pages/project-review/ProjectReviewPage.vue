<template>
  <main class="review-page">
    <header>
      <div>
        <span class="eyebrow">项目查看中心</span>
        <h1>用户项目总览</h1>
        <p>按用户查看画布项目，所有内容均为只读。</p>
      </div>
      <button @click="logout">退出登录</button>
    </header>
    <nav>
      <button @click="navigate({})">全部用户</button
      ><template v-if="owner">
        /
        <button @click="navigate({ user: String(owner.id) })">
          {{ owner.username || owner.account }} · {{ owner.account }}
        </button></template
      ><template v-if="category">
        /
        <button @click="navigate({ user: String(owner?.id), category })">
          {{ categoryLabel }}
        </button></template
      ><span v-if="detail"> / 项目详情</span>
    </nav>
    <div class="sync-status" role="status">
      <span>{{
        syncError ||
        (refreshing
          ? "正在同步最新项目…"
          : `每 30 秒自动同步${lastSynced ? " · 最近同步 " + lastSynced : ""}`)
      }}</span
      ><button :disabled="loading || refreshing" @click="load(true)">
        刷新
      </button>
    </div>
    <div v-if="loading" class="notice" role="status">正在加载…</div>
    <div v-else-if="error" class="notice error" role="alert">
      {{ error }} <button @click="load()">重新加载</button>
    </div>
    <template v-else-if="!owner">
      <form @submit.prevent="searchUsers">
        <input
          v-model="search"
          data-review-browse
          placeholder="搜索用户账号或昵称"
          aria-label="搜索用户"
        /><button>搜索</button>
      </form>
      <div class="cards">
        <button
          v-for="user in users"
          :key="user.id"
          class="card"
          @click="navigate({ user: String(user.id) })"
        >
          <span class="avatar">{{
            (user.username || user.account).slice(0, 1)
          }}</span
          ><strong>{{ user.username || user.account }}</strong
          ><small
            >{{ user.account }} · ID {{ user.id
            }}{{ user.status !== 1 ? " · 已停用" : "" }}</small
          ><span>查看项目 →</span>
        </button>
      </div>
      <p v-if="!users.length" class="notice">没有匹配的用户</p>
      <footer>
        <button :disabled="page <= 1" @click="changePage(-1)">上一页</button
        ><span>第 {{ page }} 页 · 共 {{ total }} 位用户</span
        ><button :disabled="page * 30 >= total" @click="changePage(1)">
          下一页
        </button>
      </footer>
    </template>
    <template v-else-if="!category">
      <div class="cards categories">
        <button
          v-for="item in categories"
          :key="item.key"
          class="card"
          @click="navigate({ user: String(owner.id), category: item.key })"
        >
          <span class="category-icon">{{ item.icon }}</span
          ><strong>{{ item.label }}</strong>
          <p>{{ item.description }}</p>
          <span>查看项目 →</span>
        </button>
      </div>
    </template>
    <template v-else-if="detail">
      <section class="detail">
        <h2>{{ detail.title || detail.name || "项目详情" }}</h2>
        <p class="hint">
          只读 · 展开各项查看完整提示词、输入素材与参数，可选中文本复制。
        </p>
        <nav v-if="detail.assets" class="detail-tabs">
          <button
            v-for="tab in detailTabs"
            :key="tab.key"
            :class="{ selected: detailTab === tab.key }"
            @click="detailTab = tab.key"
          >
            {{ tab.label }}（{{ detailCount(detail[tab.key]) }}）
          </button>
        </nav>
        <ReviewFields
          :key="detailTab"
          :value="detail.workspace || detail[detailTab] || []"
          :depth="1"
        />
      </section>
    </template>
    <template v-else>
      <div class="cards">
        <button
          v-for="project in projects"
          :key="`${project.kind}:${project.id}`"
          class="card project"
          @click="openProject(project)"
        >
          <img
            v-if="project.preview_url"
            :src="canvasMediaThumbnailUrl(project.preview_url)"
            loading="lazy"
            decoding="async"
            alt="项目预览"
          /><span class="tag"
            >{{ categoryLabel }} ·
            只读</span
          ><strong>{{ project.title || project.name || "未命名项目" }}</strong
          ><small>{{ project.update_time || project.updatedAt || "" }}</small
          ><span>打开项目 →</span>
        </button>
      </div>
      <p v-if="!projects.length" class="notice">
        该用户暂无{{ categoryLabel }}
      </p>
      <footer>
        <button :disabled="page <= 1" @click="changePage(-1)">上一页</button
        ><span>第 {{ page }} 页</span
        ><button :disabled="!hasMore" @click="changePage(1)">下一页</button>
      </footer>
    </template>
  </main>
</template>
<script lang="ts" src="./project-review-page.ts"></script>
<style scoped src="./project-review-page.css"></style>
