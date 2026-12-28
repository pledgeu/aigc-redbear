<template>
  <section class="admin-panel showcase-review">
    <h1>作品审核</h1>
    <p>审核用户分享的节点与画布，选择发布到作品广场、指定用户或共享素材库。</p>
    <label
      >状态<select v-model="status" :disabled="busy">
        <option value="">全部</option>
        <option value="pending">待审核</option>
        <option value="published">已发布</option>
        <option value="rejected">已拒绝</option>
        <option value="offline">已下架</option>
      </select></label
    ><button :disabled="loading || busy" @click="load(0)">刷新列表</button>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="loading" role="status">正在读取…</p>
    <div class="showcase-review-scroll">
      <table>
        <thead>
          <tr>
            <th>作品 / 作者</th>
            <th>类型 / 状态</th>
            <th>处理阶段</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.public_id">
            <td>
              {{ row.title
              }}<small>{{ row.author.username || row.author.id }}</small>
            </td>
            <td>
              {{
                row.share_scope === "node"
                  ? "节点分享"
                  : row.share_scope === "project"
                    ? "画布分享"
                    : row.project_type
              }}
              / {{ row.status }}
              <small>{{
                row.status === "pending" ? "待审核分发" : row.destination === "users"
                  ? `指定用户 · ${row.recipient_user_ids?.length || 0} 人`
                  : row.destination === "library"
                  ? `素材库 · ${row.library_name}`
                  : "素材广场"
              }}</small>
              {{ row.is_featured ? "精选" : "" }}
            </td>
            <td>{{ row.publication_stage || "—" }}</td>
            <td>
              <button :disabled="busy || loadingPreview" @click="preview(row)">
                查看快照
              </button>
              <button
                :disabled="busy"
                @click="review(row, 'approve')"
              >
                {{ row.status === "published" ? "调整分发" : "通过" }}</button
              ><button
                v-if="row.status === 'pending'"
                :disabled="busy"
                @click="review(row, 'reject')"
              >
                拒绝</button
              ><button
                v-if="row.status === 'published'"
                :disabled="busy"
                @click="review(row, 'offline')"
              >
                下架</button
              ><button
                v-if="row.status === 'published' && row.destination !== 'users'"
                :disabled="busy"
                @click="review(row, row.is_featured ? 'unfeature' : 'feature')"
              >
                {{ row.is_featured ? "取消精选" : "设为精选" }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="!loading && !rows.length">没有匹配作品</p>
    <button
      :disabled="loading || busy || offset === 0"
      @click="load(Math.max(0, offset - 20))"
    >
      上一页</button
    ><span> {{ total }} 条 </span
    ><button
      :disabled="loading || busy || offset + 20 >= total"
      @click="load(offset + 20)"
    >
      下一页
    </button>
    <dialog ref="previewDialog">
      <h2>只读审核快照</h2>
      <p>
        {{ previewData?.project_type }} · 版本
        {{ previewData?.snapshot_version }}
      </p>
      <div class="showcase-review-media">
        <article
          v-for="resource in previewData?.resources || []"
          :key="resource.logical_key"
        >
          <video
            v-if="resource.media_type === 'video'"
            :src="resource.access_url"
            controls
            preload="metadata"
          /><img
            v-else-if="resource.media_type === 'image'"
            :src="resource.access_url"
            :alt="resource.resource_role"
          /><audio
            v-else-if="resource.media_type === 'audio'"
            :src="resource.access_url"
            controls
          />
          <p>{{ resource.resource_role }}</p>
        </article>
      </div>
      <details v-if="previewData">
        <summary>节点、提示词与连接记录</summary>
        <pre style="white-space: pre-wrap; max-height: 360px; overflow: auto">{{
          JSON.stringify(previewData.snapshot_payload, null, 2)
        }}</pre>
      </details>
      <p v-if="!previewData?.resources.length">
        此快照暂无媒体资源，请确认资源处理阶段。
      </p>
      <button @click="previewDialog?.close()">关闭快照</button>
    </dialog>
    <dialog ref="dialog" @cancel="busy && $event.preventDefault()">
      <form @submit.prevent="submitReview">
        <h2>确认{{ actionLabels[action] }}</h2>
        <p>{{ selected?.title }}</p>
        <template v-if="action === 'approve'">
          <label
            >发布位置<select v-model="destination" :disabled="busy">
              <option value="square">作品广场</option>
              <option value="users">指定用户</option>
              <option value="library">指定素材库</option>
            </select></label
          >
          <label v-if="destination === 'library'"
            >素材库名称<input
              v-model.trim="libraryName"
              required
              maxlength="50"
              placeholder="例如：角色素材库"
              :disabled="busy"
          /></label>
          <fieldset v-if="destination === 'users'" :disabled="busy">
            <legend>接收用户（已选 {{ recipients.length }} / 100）</legend>
            <div class="recipient-search"><input v-model="userKeyword" aria-label="搜索用户" placeholder="搜索账号或用户名" @keydown.enter.prevent="searchUsers(1)" /><button type="button" :disabled="usersLoading" @click="searchUsers(1)">搜索</button></div>
            <p v-if="usersError" role="alert">{{ usersError }}</p>
            <p v-if="usersLoading" role="status">正在查找用户…</p>
            <label v-for="user in userCandidates" :key="user.id" class="recipient-option">
              <input v-model="recipients" type="checkbox" :value="user.id" :disabled="user.disabled || (!recipients.includes(user.id) && recipients.length >= 100)" />
              {{ user.username || user.account }} · {{ user.account }} (#{{ user.id }}) {{ user.disabled ? '（已禁用）' : '' }}
            </label>
            <p v-if="!usersLoading && !userCandidates.length">没有匹配用户</p>
            <button type="button" :disabled="usersLoading || usersPage <= 1" @click="searchUsers(usersPage - 1)">上一页</button>
            <button type="button" :disabled="usersLoading || usersPage * 20 >= usersTotal" @click="searchUsers(usersPage + 1)">下一页</button>
            <p v-if="recipients.length">已选 ID：{{ recipients.join('、') }} <button type="button" @click="recipients = []">清空</button></p>
          </fieldset>
        </template>
        <p v-if="reviewError" role="alert">{{ reviewError }}</p>
        <label
          >审核说明<textarea v-model="note" maxlength="2000" rows="4" /></label
        ><button type="button" :disabled="busy" @click="dialog?.close()">
          取消</button
        ><button type="submit" :disabled="busy">确认操作</button>
      </form>
    </dialog>
  </section>
</template>
<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, watch } from "vue";
import { fetchAdminUsers, type AdminUser } from "../../../api/admin";
import {
  fetchReviewReplay,
  type ReviewReplay,
  listReviewProjects,
  moderateProject,
  type ShowcaseRow,
  type ModerationAction,
} from "../api/showcase-admin";
const destination = ref<"square" | "library" | "users">("square"),
  libraryName = ref("");
const recipients = ref<number[]>([]), userKeyword = ref(""), userCandidates = ref<AdminUser[]>([]),
  usersLoading = ref(false), usersError = ref(""), usersPage = ref(1), usersTotal = ref(0), reviewError = ref("");
let userSearchVersion = 0;
async function searchUsers(page = 1) {
  const request = ++userSearchVersion;
  usersLoading.value = true;
  usersError.value = "";
  try {
    const result = await fetchAdminUsers({ keyword: userKeyword.value.trim(), page, pageSize: 20 });
    if (!active || request !== userSearchVersion) return;
    userCandidates.value = result.items; usersTotal.value = result.total; usersPage.value = page;
  } catch (cause) {
    if (active && request === userSearchVersion) usersError.value = cause instanceof Error ? cause.message : "用户加载失败";
  } finally {
    if (request === userSearchVersion) usersLoading.value = false;
  }
}
watch(destination, value => { if (value === "users") void searchUsers(1); });
const status = ref("pending"),
  rows = ref<ShowcaseRow[]>([]),
  offset = ref(0),
  total = ref(0),
  loading = ref(false),
  busy = ref(false),
  error = ref(""),
  notice = ref(""),
  selected = ref<ShowcaseRow | null>(null),
  action = ref<ModerationAction>("approve"),
  note = ref(""),
  dialog = ref<HTMLDialogElement | null>(null);
const previewDialog = ref<HTMLDialogElement | null>(null),
  previewData = ref<ReviewReplay | null>(null),
  loadingPreview = ref(false);
async function preview(row: ShowcaseRow) {
  if (loadingPreview.value) return;
  loadingPreview.value = true;
  error.value = "";
  try {
    const data = await fetchReviewReplay(row.public_id);
    if (active) {
      previewData.value = data;
      previewDialog.value?.showModal();
    }
  } catch (cause) {
    if (active)
      error.value = cause instanceof Error ? cause.message : "快照读取失败";
  } finally {
    loadingPreview.value = false;
  }
}
const actionLabels = {
  approve: "通过",
  reject: "拒绝",
  offline: "下架",
  feature: "设为精选",
  unfeature: "取消精选",
};
let active = true,
  version = 0;
async function load(next: number) {
  const request = ++version;
  loading.value = true;
  error.value = "";
  rows.value = [];
  try {
    const result = await listReviewProjects(status.value, next);
    if (active && request === version) {
      rows.value = result.items;
      total.value = result.total;
      offset.value = next;
    }
  } catch (cause) {
    if (active && request === version)
      error.value = cause instanceof Error ? cause.message : "列表读取失败";
  } finally {
    if (active && request === version) loading.value = false;
  }
}
function review(row: ShowcaseRow, next: ModerationAction) {
  reviewError.value = "";
  recipients.value = [...(row.recipient_user_ids || [])];
  selected.value = row;
  action.value = next;
  note.value = "";
  destination.value = row.destination || "square";
  libraryName.value = row.library_name || "";
  dialog.value?.showModal();
}
async function submitReview() {
  if (!selected.value || busy.value) return;
  reviewError.value = "";
  if (action.value === "approve" && destination.value === "users" && !recipients.value.length) { reviewError.value = "请至少选择一位接收用户"; return; }
  busy.value = true;
  error.value = "";
  try {
    await moderateProject(
      selected.value.public_id,
      action.value,
      note.value,
      destination.value,
      libraryName.value,
      selected.value.snapshot_version,
      recipients.value,
      selected.value.submission_key,
    );
    notice.value = "审核操作已保存";
    dialog.value?.close();
    await load(offset.value);
  } catch (cause) {
    reviewError.value = cause instanceof Error ? cause.message : "审核失败";
  } finally {
    busy.value = false;
  }
}
watch(status, () => load(0));
onMounted(() => load(0));
onBeforeUnmount(() => {
  active = false;
  version++;
});
</script>
<style scoped>
.showcase-review {
  padding: 24px;
}
.showcase-review table {
  width: 100%;
  border-collapse: collapse;
}
.showcase-review th,
.showcase-review td {
  padding: 12px;
  text-align: left;
  border-bottom: 1px solid #ddd;
}
.showcase-review small {
  display: block;
}
.showcase-review button,
.showcase-review select,
.showcase-review textarea {
  padding: 8px;
  margin: 4px;
  border: 1px solid #ccc;
  border-radius: 6px;
  font: inherit;
}
.showcase-review-scroll {
  overflow: auto;
}
.showcase-review dialog {
  width: min(560px, calc(100vw - 40px));
  box-sizing: border-box;
  max-height: calc(100vh - 40px);
  overflow: auto;
  border: 1px solid #ccc;
  border-radius: 12px;
}
.showcase-review dialog form,
.showcase-review dialog label {
  display: grid;
  gap: 12px;
}
.showcase-review .recipient-option { display: flex; align-items: center; gap: 8px; margin: 8px 0; }
.showcase-review fieldset { max-height: 360px; overflow: auto; }
.showcase-review input { padding: 8px; }
.showcase-review-media img,
.showcase-review-media video {
  max-width: 100%;
  max-height: 400px;
  object-fit: contain;
}
</style>
